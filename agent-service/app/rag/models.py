from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, String, Text, ARRAY
from sqlalchemy.orm import mapped_column, Mapped
from sqlalchemy.dialects.postgresql import UUID as PG_UUID

from app.common.models import Base, CreateAtMixin
from app.core.config import settings


class ParentChunk(Base, CreateAtMixin):
    """父知识块"""
    __tablename__ = "parent_chunks"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
    )

    product_id: Mapped[int] = mapped_column(BigInteger)

    clause_name: Mapped[str] = mapped_column(String(300))

    section_path: Mapped[list[str]] = mapped_column(
        ARRAY(Text),
        default=list,
    )

    content: Mapped[str] = mapped_column(Text)


class ChildChunk(Base, CreateAtMixin):
    """子知识块（用于 pgvector 稠密检索与进程内 BM25 稀疏检索）"""
    __tablename__ = "child_chunks"

    id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True,
        autoincrement=True,
    )

    product_id: Mapped[int] = mapped_column(BigInteger, index=True)

    parent_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True))

    content: Mapped[str] = mapped_column(Text)

    embedding: Mapped[list[float]] = mapped_column(
        Vector(settings.rag.embedding_dim),
    )