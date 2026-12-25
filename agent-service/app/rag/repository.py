from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.rag.models import ChildChunk, ParentChunk


class ParentChunkRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    def add_all(
            self,
            parent_chunks: list[ParentChunk],
    ) -> None:
        self.session.add_all(parent_chunks)

    async def delete_by_product(
            self,
            product_id: int,
    ) -> None:
        await self.session.execute(
            delete(ParentChunk)
            .where(ParentChunk.product_id == product_id)
        )

    async def query_by_ids(
            self,
            ids: Iterable[UUID | str],
    ) -> list[ParentChunk]:
        id_list = list(ids)
        if not id_list:
            return []
        result = await self.session.scalars(
            select(ParentChunk)
            .where(ParentChunk.id.in_(id_list))
        )
        return list(result.all())


class ChildChunkRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    def add_all(
            self,
            child_chunks: list[ChildChunk],
    ) -> None:
        self.session.add_all(child_chunks)

    async def delete_by_product(
            self,
            product_id: int,
    ) -> None:
        await self.session.execute(
            delete(ChildChunk)
            .where(ChildChunk.product_id == product_id)
        )

    async def list_texts_by_product(
            self,
            product_id: int,
    ) -> list[tuple[int, UUID, str]]:
        """仅查询文本列，避免将 1024 维向量拉入内存，专供进程内 BM25 索引构建。"""
        result = await self.session.execute(
            select(ChildChunk.id, ChildChunk.parent_id, ChildChunk.content)
            .where(ChildChunk.product_id == product_id)
            .order_by(ChildChunk.id.asc())
        )
        return [(row[0], row[1], row[2]) for row in result.all()]

    async def search_dense(
            self,
            product_id: int,
            query_embedding: list[float],
            limit: int,
    ) -> list[tuple[int, UUID, str, float]]:
        """按余弦距离做稠密检索（命中 HNSW vector_cosine_ops 索引）。"""
        distance = ChildChunk.embedding.cosine_distance(query_embedding)
        result = await self.session.execute(
            select(ChildChunk.id, ChildChunk.parent_id, ChildChunk.content, distance)
            .where(ChildChunk.product_id == product_id)
            .order_by(distance.asc())
            .limit(limit)
        )
        return [(row[0], row[1], row[2], float(row[3])) for row in result.all()]
