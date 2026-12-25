import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

import jieba
from rank_bm25 import BM25Okapi

from app.rag.store import ChildChunkHit

_VALID_TOKEN_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")

TextLoader = Callable[[int], Awaitable[list[tuple[int, UUID, str]]]]


def tokenize_chinese(text: str) -> list[str]:
    """中文 jieba 分词并过滤空白与纯标点，英文统一转小写。"""
    tokens: list[str] = []
    for raw in jieba.lcut(text):
        tok = raw.strip().lower()
        if tok and _VALID_TOKEN_RE.search(tok):
            tokens.append(tok)
    return tokens


@dataclass
class _CachedProductIndex:
    rows: list[tuple[int, UUID, str]]
    bm25: BM25Okapi


class ProductBM25Index:
    """按产品缓存的进程内中文 BM25 索引（仅缓存文本，不存向量，适配 2C2G）。"""

    def __init__(self, k1: float = 1.2, b: float = 0.75):
        self._k1 = k1
        self._b = b
        self._cache: dict[int, _CachedProductIndex | None] = {}
        self._locks: dict[int, asyncio.Lock] = {}

    def _get_lock(self, product_id: int) -> asyncio.Lock:
        lock = self._locks.get(product_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[product_id] = lock
        return lock

    async def _get_or_build(
        self,
        product_id: int,
        loader: TextLoader,
    ) -> _CachedProductIndex | None:
        if product_id in self._cache:
            return self._cache[product_id]

        async with self._get_lock(product_id):
            if product_id in self._cache:
                return self._cache[product_id]

            rows = await loader(product_id)
            if not rows:
                self._cache[product_id] = None
                return None

            corpus = [tokenize_chinese(content) for _, _, content in rows]
            bm25 = BM25Okapi(corpus, k1=self._k1, b=self._b)
            entry = _CachedProductIndex(rows=rows, bm25=bm25)
            self._cache[product_id] = entry
            return entry

    async def search(
        self,
        product_id: int,
        query: str,
        limit: int,
        loader: TextLoader,
    ) -> list[ChildChunkHit]:
        if limit <= 0:
            return []

        query_tokens = tokenize_chinese(query)
        if not query_tokens:
            return []

        entry = await self._get_or_build(product_id, loader)
        if entry is None:
            return []

        scores = entry.bm25.get_scores(query_tokens)
        ranked_indices = sorted(
            (i for i, score in enumerate(scores) if score > 0),
            key=lambda i: float(scores[i]),
            reverse=True,
        )[:limit]

        return [
            ChildChunkHit(
                id=entry.rows[idx][0],
                parent_id=entry.rows[idx][1],
                content=entry.rows[idx][2],
                score=float(scores[idx]),
            )
            for idx in ranked_indices
        ]

    def invalidate(self, product_id: int | None = None) -> None:
        """入库更新后清除单产品或全部 BM25 缓存。"""
        if product_id is None:
            self._cache.clear()
        else:
            self._cache.pop(product_id, None)
