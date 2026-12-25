from typing import Any, Literal

import httpx

from app.core.logging import get_logger
from app.rag.store import ChildChunkHit

logger = get_logger(__name__)


def merge_candidates(
    dense_hits: list[ChildChunkHit],
    sparse_hits: list[ChildChunkHit],
) -> list[ChildChunkHit]:
    """按子块 ID 去重合并两路候选，稠密检索结果优先在前。"""
    seen: set[int] = set()
    merged: list[ChildChunkHit] = []
    for hit in (*dense_hits, *sparse_hits):
        if hit.id not in seen:
            seen.add(hit.id)
            merged.append(hit)
    return merged


def rrf_fuse(
    dense_hits: list[ChildChunkHit],
    sparse_hits: list[ChildChunkHit],
    k: int = 60,
) -> list[ChildChunkHit]:
    """Reciprocal Rank Fusion（RRF），用于 Rerank 失败降级与消融实验。"""
    rrf_scores: dict[int, float] = {}
    hit_map: dict[int, ChildChunkHit] = {}

    for hits in (dense_hits, sparse_hits):
        for rank, hit in enumerate(hits, start=1):
            rrf_scores[hit.id] = rrf_scores.get(hit.id, 0.0) + 1.0 / (k + rank)
            if hit.id not in hit_map:
                hit_map[hit.id] = hit

    ranked_ids = sorted(
        rrf_scores.keys(),
        key=lambda cid: rrf_scores[cid],
        reverse=True,
    )
    return [
        ChildChunkHit(
            id=hit_map[cid].id,
            parent_id=hit_map[cid].parent_id,
            content=hit_map[cid].content,
            score=rrf_scores[cid],
        )
        for cid in ranked_ids
    ]


class RerankClient:
    """直连 HTTP Rerank 客户端。

    自动兼容两种协议：
    - 阿里云百炼原生嵌套协议（URL 含 `/services/rerank/`，如 `gte-rerank-v2`）
    - 标准扁平协议（阿里云百炼 `qwen3-rerank` `/compatible-api/v1/reranks`、SiliconFlow、Cohere）
    """

    def __init__(
        self,
        api_url: str,
        model: str,
        api_key: str,
        timeout: float = 15.0,
        on_failure: Literal["rrf", "raise"] = "rrf",
    ):
        self.api_url = api_url.strip()
        self.model = model.strip()
        self.api_key = api_key.strip()
        self.timeout = timeout
        self.on_failure = on_failure

    def _is_dashscope_native(self) -> bool:
        return "/services/rerank/" in self.api_url

    def _build_payload(
        self,
        query: str,
        documents: list[str],
        top_n: int,
    ) -> dict[str, Any]:
        if self._is_dashscope_native():
            return {
                "model": self.model,
                "input": {
                    "query": query,
                    "documents": documents,
                },
                "parameters": {
                    "top_n": top_n,
                    "return_documents": False,
                },
            }
        return {
            "model": self.model,
            "query": query,
            "documents": documents,
            "top_n": top_n,
        }

    def _parse_results(self, data: dict[str, Any]) -> list[tuple[int, float]]:
        raw_results = data.get("results")
        if raw_results is None and isinstance(data.get("output"), dict):
            raw_results = data["output"].get("results")
        if not isinstance(raw_results, list):
            raise ValueError("Rerank 响应缺少 results 列表")

        parsed: list[tuple[int, float]] = []
        for item in raw_results:
            if not isinstance(item, dict) or "index" not in item:
                continue
            idx = int(item["index"])
            score_val = item.get("relevance_score", item.get("score", 0.0))
            parsed.append((idx, float(score_val)))

        parsed.sort(key=lambda pair: pair[1], reverse=True)
        return parsed

    def _fallback(
        self,
        candidates: list[ChildChunkHit],
        fallback_hits: list[ChildChunkHit] | None,
        top_n: int,
        reason: str,
    ) -> list[ChildChunkHit]:
        if self.on_failure == "raise":
            raise RuntimeError(f"Rerank 调用失败：{reason}")
        logger.warning("Rerank 不可用，降级至 RRF 排序", reason=reason, model=self.model)
        source = fallback_hits if fallback_hits is not None else candidates
        return source[:top_n]

    async def rerank(
        self,
        query: str,
        candidates: list[ChildChunkHit],
        top_n: int,
        fallback_hits: list[ChildChunkHit] | None = None,
    ) -> list[ChildChunkHit]:
        if not candidates or top_n <= 0:
            return []

        if not self.api_url or not self.api_key:
            return self._fallback(
                candidates,
                fallback_hits,
                top_n,
                "未配置 RERANK_API_URL 或 RERANK_API_KEY",
            )

        payload = self._build_payload(
            query=query,
            documents=[hit.content for hit in candidates],
            top_n=min(top_n, len(candidates)),
        )
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        try:
            # 每次请求使用独立 AsyncClient，避免 Windows SelectorEventLoop 下的跨循环关闭问题
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(self.api_url, json=payload, headers=headers)
                resp.raise_for_status()
                data = resp.json()

            ranked = self._parse_results(data)
            results: list[ChildChunkHit] = []
            for idx, score in ranked:
                if 0 <= idx < len(candidates):
                    base = candidates[idx]
                    results.append(
                        ChildChunkHit(
                            id=base.id,
                            parent_id=base.parent_id,
                            content=base.content,
                            score=score,
                        )
                    )
                if len(results) >= top_n:
                    break

            if not results:
                return self._fallback(candidates, fallback_hits, top_n, "Rerank 返回结果为空")
            return results
        except Exception as exc:
            return self._fallback(
                candidates,
                fallback_hits,
                top_n,
                f"{type(exc).__name__}: {exc}",
            )
