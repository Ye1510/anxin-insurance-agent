"""pgvector 混合检索消融评测脚本。

对比 3 种检索模式在固定 30 条保险条款评测集上的表现：
  1. dense_only    : 仅 pgvector 余弦稠密检索
  2. hybrid_rrf    : pgvector 稠密 + 进程内中文 BM25 + RRF(k=60)
  3. hybrid_rerank : pgvector 稠密 + 进程内中文 BM25 + 阿里云百炼 qwen3-rerank

判定命中标准（透明且可复现）：
  - 文本匹配：片段正文（子块 content，或父块 section_path + content）包含
    `expected_content_keywords` 中任一关键词；
  - 若 `expected_content_keywords` 为空，则回退匹配 `expected_section_keywords`。

指标：
  - 子块级与父块级 Recall@1 / Recall@3 / Recall@5、MRR@10
  - 单次检索延迟 P50 / P95（ms）
"""
from __future__ import annotations

import asyncio
import json
import statistics
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from app.infra.database import AsyncSessionFactory, close_database
from app.rag import close_rag, retriever
from app.rag.repository import ParentChunkRepository
from app.rag.retriever import RetrieveMode

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

EVAL_DIR = Path(__file__).resolve().parent
CASES_PATH = EVAL_DIR / "retrieval_cases.jsonl"
RESULTS_DIR = EVAL_DIR / "results"
MODES: tuple[RetrieveMode, ...] = ("dense_only", "hybrid_rrf", "hybrid_rerank")
TOP_K_EVAL = 10


@dataclass
class CaseScore:
    case_id: str
    product_id: int
    child_rank: int | None
    parent_rank: int | None
    latency_ms: float


def _is_hit(text: str, case: dict[str, Any]) -> bool:
    content_kws = case.get("expected_content_keywords") or []
    section_kws = case.get("expected_section_keywords") or []
    target_kws = content_kws if content_kws else section_kws
    return any(kw in text for kw in target_kws)


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * (p / 100.0)
    lo = int(idx)
    hi = min(lo + 1, len(ordered) - 1)
    frac = idx - lo
    return ordered[lo] * (1.0 - frac) + ordered[hi] * frac


def _summarize(scores: list[CaseScore]) -> dict[str, float]:
    n = len(scores)
    if n == 0:
        return {}

    def recall_at(ranks: list[int | None], k: int) -> float:
        return sum(1 for r in ranks if r is not None and r <= k) / n

    def mrr_at_10(ranks: list[int | None]) -> float:
        return sum(1.0 / r for r in ranks if r is not None and r <= 10) / n

    c_ranks = [s.child_rank for s in scores]
    p_ranks = [s.parent_rank for s in scores]
    latencies = [s.latency_ms for s in scores]

    return {
        "n_cases": n,
        "child_recall@1": round(recall_at(c_ranks, 1), 4),
        "child_recall@3": round(recall_at(c_ranks, 3), 4),
        "child_recall@5": round(recall_at(c_ranks, 5), 4),
        "child_mrr@10": round(mrr_at_10(c_ranks), 4),
        "parent_recall@1": round(recall_at(p_ranks, 1), 4),
        "parent_recall@3": round(recall_at(p_ranks, 3), 4),
        "parent_recall@5": round(recall_at(p_ranks, 5), 4),
        "parent_mrr@10": round(mrr_at_10(p_ranks), 4),
        "latency_p50_ms": round(statistics.median(latencies), 1),
        "latency_p95_ms": round(_percentile(latencies, 95), 1),
    }


def _load_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for line in CASES_PATH.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped:
            cases.append(json.loads(stripped))
    return cases


async def _evaluate_mode(
    cases: list[dict[str, Any]],
    mode: RetrieveMode,
) -> tuple[dict[str, float], list[dict[str, Any]]]:
    scores: list[CaseScore] = []
    details: list[dict[str, Any]] = []

    for case in cases:
        pid = int(case["product_id"])
        query = case["query"]

        t0 = time.perf_counter()
        child_hits = await retriever.retrieve_children(
            query=query,
            k=TOP_K_EVAL,
            product_id=pid,
            mode=mode,
        )
        latency_ms = (time.perf_counter() - t0) * 1000.0

        # 子块级首次命中排名
        child_rank: int | None = None
        for rank, hit in enumerate(child_hits, start=1):
            if _is_hit(hit.content, case):
                child_rank = rank
                break

        # 按检索顺序去重取父块并判定父块级首次命中排名
        parent_ids = list(dict.fromkeys(hit.parent_id for hit in child_hits))
        parent_map = {}
        if parent_ids:
            async with AsyncSessionFactory() as session:
                repo = ParentChunkRepository(session)
                parents = await repo.query_by_ids(parent_ids)
                parent_map = {p.id: p for p in parents}

        parent_rank: int | None = None
        ordered_parents = [
            parent_map[p_id] for p_id in parent_ids if p_id in parent_map
        ]
        for rank, parent in enumerate(ordered_parents, start=1):
            combined = " ".join(parent.section_path or []) + "\n" + parent.content
            if _is_hit(combined, case):
                parent_rank = rank
                break

        scores.append(
            CaseScore(
                case_id=case["case_id"],
                product_id=pid,
                child_rank=child_rank,
                parent_rank=parent_rank,
                latency_ms=latency_ms,
            )
        )
        details.append(
            {
                "case_id": case["case_id"],
                "product_id": pid,
                "query": query,
                "child_rank": child_rank,
                "parent_rank": parent_rank,
                "latency_ms": round(latency_ms, 1),
                "top1_parent_path": ordered_parents[0].section_path if ordered_parents else [],
            }
        )

    return _summarize(scores), details


def _render_markdown(
    summary_by_mode: dict[str, dict[str, float]],
    details_by_mode: dict[str, list[dict[str, Any]]],
    generated_at: str,
) -> str:
    lines = [
        "# pgvector 混合检索消融评测报告",
        "",
        f"- 生成时间：{generated_at}",
        f"- 评测集：`agent-service/evals/retrieval_cases.jsonl`（共 {next(iter(summary_by_mode.values()))['n_cases']} 条，覆盖全部 12 个产品）",
        "- 向量方案：PostgreSQL + pgvector（`text-embedding-v4`，1024 维，HNSW `vector_cosine_ops`）",
        "- 稀疏方案：进程内中文 BM25（`jieba` + `BM25Okapi(k1=1.2, b=0.75)`）",
        "- 重排方案：阿里云百炼 `qwen3-rerank`（失败降级 RRF `k=60`）",
        "",
        "## 1. 汇总对比表",
        "",
        "| 模式 | 子块 R@1 | 子块 R@3 | 子块 R@5 | 子块 MRR@10 | 父块 R@1 | 父块 R@3 | 父块 R@5 | 父块 MRR@10 | P50 (ms) | P95 (ms) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for mode in MODES:
        m = summary_by_mode[mode]
        lines.append(
            f"| `{mode}` | {m['child_recall@1']:.1%} | {m['child_recall@3']:.1%} | {m['child_recall@5']:.1%} "
            f"| {m['child_mrr@10']:.4f} | {m['parent_recall@1']:.1%} | {m['parent_recall@3']:.1%} "
            f"| {m['parent_recall@5']:.1%} | {m['parent_mrr@10']:.4f} | {m['latency_p50_ms']:.1f} | {m['latency_p95_ms']:.1f} |"
        )

    # 列出 hybrid_rerank 下未进 Top-3 的失败案例供后续优化
    rerank_misses = [
        d for d in details_by_mode["hybrid_rerank"]
        if d["parent_rank"] is None or d["parent_rank"] > 3
    ]
    lines.extend(["", "## 2. `hybrid_rerank` 父块未进 Top-3 案例分析", ""])
    if not rerank_misses:
        lines.append("全部 30 条评测案例均在 `hybrid_rerank` 父块 Top-3 内命中。")
    else:
        lines.append("| 用例 | 产品 ID | 问题 | 父块排名 | Top-1 命中章节 |")
        lines.append("|---|---:|---|---:|---|")
        for d in rerank_misses:
            pr = str(d["parent_rank"]) if d["parent_rank"] is not None else "未命中"
            tp = " > ".join(d["top1_parent_path"])[:60]
            lines.append(f"| {d['case_id']} | {d['product_id']} | {d['query']} | {pr} | {tp} |")

    lines.append("")
    return "\n".join(lines)


async def main() -> None:
    cases = _load_cases()
    print(f"Loaded {len(cases)} eval cases from {CASES_PATH}")
    summary_by_mode: dict[str, dict[str, float]] = {}
    details_by_mode: dict[str, list[dict[str, Any]]] = {}

    try:
        # 预热一次 BM25 缓存与数据库连接（不计入单模式首查冷启动抖动过多）
        for mode in MODES:
            print(f"Running mode: {mode} ...")
            summary, details = await _evaluate_mode(cases, mode)
            summary_by_mode[mode] = summary
            details_by_mode[mode] = details
            print(f"  {mode}: parent_R@1={summary['parent_recall@1']:.1%}, "
                  f"parent_R@3={summary['parent_recall@3']:.1%}, "
                  f"parent_MRR@10={summary['parent_mrr@10']:.4f}, "
                  f"P50={summary['latency_p50_ms']:.1f}ms, P95={summary['latency_p95_ms']:.1f}ms")

        generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        json_path = RESULTS_DIR / "eval_pgvector_ablation.json"
        md_path = RESULTS_DIR / "eval_pgvector_ablation.md"

        payload = {
            "generated_at": generated_at,
            "summary": summary_by_mode,
            "details": details_by_mode,
        }
        json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        md_path.write_text(_render_markdown(summary_by_mode, details_by_mode, generated_at), encoding="utf-8")
        print(f"Saved: {json_path}")
        print(f"Saved: {md_path}")
    finally:
        close_rag()
        await close_database()


if __name__ == "__main__":
    asyncio.run(main())
