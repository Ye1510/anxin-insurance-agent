from decimal import Decimal
from typing import Any

from fastapi.encoders import jsonable_encoder
from langchain.tools import tool
from langgraph.config import get_stream_writer

from app.infra.database import AsyncSessionFactory
from app.modules.product.models import Product
from app.modules.product.service import ProductService
from app.rag.models import ParentChunk


def _emit_custom(payload: dict[str, Any]) -> None:
    """安全发射 LangGraph custom 事件（非图上下文单测时静默跳过）。"""
    try:
        writer = get_stream_writer()
        if writer is not None:
            writer(payload)
    except Exception:
        return


@tool
async def query_candidate_products(
        categories: list[str],
        premium_min: Decimal | None = None,
        limit_per_category: int = 5
):
    """根据险种和保费条件查询可用于推荐的候选保险产品，当用户咨询具体保险产品或需要保险产品推荐时使用

    Args:
        categories:产品分类列表，可选值为 medical, critical_illness, life, accident
        premium_min: 最低保费上限，可选参数，只返回保费小于该值的产品
        limit_per_category: 每个险种最多返回的产品数量，可选参数，默认值 5
    """
    _emit_custom({"type": "status", "text": "正在查询商城在售产品..."})
    async with AsyncSessionFactory() as session:
        # 初始化service
        service = ProductService(session)

        products: list[Product] = await service.list_candidates(categories, premium_min, limit_per_category)

        return jsonable_encoder(products)

@tool
async def retrieve_insurance_clause(
        query: str,
        k: int,
        product_id: int,
):
    """查询指定保险产品的条款内容

    Args:
        query: 需要从保险条款中查询的问题
        k: 返回的文档的数量
        product_id: 保险产品ID
    """
    from app.rag import retriever

    _emit_custom({"type": "status", "text": "正在检索并重排保险条款原文..."})
    chunks: list[ParentChunk] = await retriever.retrieve(query, k, product_id)

    sources: list[dict[str, Any]] = []
    results: list[str] = []
    for chunk in chunks:
        source_id = f"ref-{chunk.id.hex[:6]}"
        sources.append(
            {
                "source_id": source_id,
                "product_id": chunk.product_id,
                "clause_name": chunk.clause_name,
                "section_path": list(chunk.section_path or []),
                "content": chunk.content,
            }
        )
        results.append(
            f"source_id: [{source_id}]\n"
            f"clause_name: {chunk.clause_name}\n"
            f"section_path: {chunk.section_path}\n"
            f"content: {chunk.content}"
        )

    if sources:
        _emit_custom({"type": "clause_sources", "sources": sources})

    return results













