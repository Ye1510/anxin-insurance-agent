from dataclasses import dataclass
from uuid import UUID

from langchain_core.documents import Document
from langchain_openai import OpenAIEmbeddings

from app.core.config import settings
from app.infra.database import AsyncSessionFactory
from app.rag.models import ChildChunk, ParentChunk
from app.rag.repository import ChildChunkRepository, ParentChunkRepository


@dataclass(frozen=True)
class ChildChunkHit:
    id: int
    parent_id: UUID
    content: str
    score: float


class PgVectorChildStore:
    """基于 PostgreSQL + pgvector 的子知识块存储与稠密检索。"""

    def __init__(self, embeddings: OpenAIEmbeddings):
        self._embeddings = embeddings

    def _validate_dimension(self, vector: list[float]) -> None:
        expected = settings.rag.embedding_dim
        if len(vector) != expected:
            raise ValueError(
                f"Embedding 维度不匹配：预期 {expected}，实际返回 {len(vector)}。"
                "请核对 EMBEDDING_MODEL / EMBEDDING_DIM 与 child_chunks.embedding 列定义。"
            )

    async def aembed_texts(
        self,
        texts: list[str],
        batch_size: int = 10,
    ) -> list[list[float]]:
        """分批向量化文本（默认批大小 10，兼容阿里云百炼 text-embedding-v4 上限）。"""
        if not texts:
            return []

        vectors: list[list[float]] = []
        for start in range(0, len(texts), batch_size):
            batch = texts[start : start + batch_size]
            batch_vectors = await self._embeddings.aembed_documents(batch)
            for vec in batch_vectors:
                self._validate_dimension(vec)
            vectors.extend(batch_vectors)
        return vectors

    async def replace_product_chunks(
        self,
        product_id: int,
        parent_chunks: list[ParentChunk],
        child_docs: list[Document],
    ) -> int:
        """先在事务外批量计算向量，再在单个 PostgreSQL 事务内原子替换父子块。"""
        texts = [doc.page_content for doc in child_docs]
        vectors = await self.aembed_texts(texts)

        child_rows = [
            ChildChunk(
                product_id=product_id,
                parent_id=UUID(str(doc.metadata["parent_id"])),
                content=doc.page_content,
                embedding=vec,
            )
            for doc, vec in zip(child_docs, vectors, strict=True)
        ]

        async with AsyncSessionFactory() as session:
            async with session.begin():
                child_repo = ChildChunkRepository(session)
                parent_repo = ParentChunkRepository(session)
                await child_repo.delete_by_product(product_id)
                await parent_repo.delete_by_product(product_id)
                parent_repo.add_all(parent_chunks)
                child_repo.add_all(child_rows)

        return len(child_rows)

    async def search_dense(
        self,
        query: str,
        product_id: int,
        limit: int,
    ) -> list[ChildChunkHit]:
        """按余弦相似度（1 - cosine_distance）检索指定产品的子块。"""
        if limit <= 0:
            return []

        query_vec = await self._embeddings.aembed_query(query)
        self._validate_dimension(query_vec)

        async with AsyncSessionFactory() as session:
            repo = ChildChunkRepository(session)
            rows = await repo.search_dense(
                product_id=product_id,
                query_embedding=query_vec,
                limit=limit,
            )

        return [
            ChildChunkHit(
                id=chunk_id,
                parent_id=parent_id,
                content=content,
                score=1.0 - distance,
            )
            for chunk_id, parent_id, content, distance in rows
        ]

    async def list_texts(
        self,
        product_id: int,
    ) -> list[tuple[int, UUID, str]]:
        """仅加载子块文本列（不拉向量），专供进程内 BM25 构建。"""
        async with AsyncSessionFactory() as session:
            repo = ChildChunkRepository(session)
            return await repo.list_texts_by_product(product_id)
