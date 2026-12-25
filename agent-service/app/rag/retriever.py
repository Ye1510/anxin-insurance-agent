from typing import Literal

from app.core.config import settings
from app.infra.database import AsyncSessionFactory
from app.rag.bm25 import ProductBM25Index
from app.rag.models import ParentChunk
from app.rag.repository import ParentChunkRepository
from app.rag.rerank import RerankClient, merge_candidates, rrf_fuse
from app.rag.store import ChildChunkHit, PgVectorChildStore

RetrieveMode = Literal["hybrid_rerank", "hybrid_rrf", "dense_only"]


class ParentChunkRetriever:
    """父子块混合检索器：支持稠密、混合+RRF、混合+Rerank 三模式（供线上与消融评测共用）。"""

    def __init__(
        self,
        child_store: PgVectorChildStore,
        bm25_index: ProductBM25Index,
        rerank_client: RerankClient,
        fetch_k: int | None = None,
    ):
        self.child_store = child_store
        self.bm25_index = bm25_index
        self.rerank_client = rerank_client
        self.fetch_k = fetch_k if fetch_k is not None else settings.rag.rerank_fetch_k

    async def retrieve_children(
        self,
        query: str,
        k: int,
        product_id: int,
        mode: RetrieveMode = "hybrid_rerank",
    ) -> list[ChildChunkHit]:
        if k <= 0:
            return []

        if mode == "dense_only":
            return await self.child_store.search_dense(
                query=query,
                product_id=product_id,
                limit=k,
            )

        recall_limit = max(self.fetch_k, k)
        dense_hits = await self.child_store.search_dense(
            query=query,
            product_id=product_id,
            limit=recall_limit,
        )
        sparse_hits = await self.bm25_index.search(
            product_id=product_id,
            query=query,
            limit=recall_limit,
            loader=self.child_store.list_texts,
        )

        rrf_hits = rrf_fuse(dense_hits, sparse_hits, k=60)
        if mode == "hybrid_rrf":
            return rrf_hits[:k]

        candidates = merge_candidates(dense_hits, sparse_hits)
        return await self.rerank_client.rerank(
            query=query,
            candidates=candidates,
            top_n=k,
            fallback_hits=rrf_hits,
        )

    async def retrieve(
        self,
        query: str,
        k: int,
        product_id: int,
        mode: RetrieveMode = "hybrid_rerank",
    ) -> list[ParentChunk]:
        child_chunks = await self.retrieve_children(
            query=query,
            k=k,
            product_id=product_id,
            mode=mode,
        )

        parent_ids = list(dict.fromkeys(hit.parent_id for hit in child_chunks))
        if not parent_ids:
            return []

        async with AsyncSessionFactory() as session:
            repo = ParentChunkRepository(session)
            parents = await repo.query_by_ids(parent_ids)

        parent_id_dict = {parent.id: parent for parent in parents}
        return [
            parent
            for parent_id in parent_ids
            if (parent := parent_id_dict.get(parent_id)) is not None
        ]
