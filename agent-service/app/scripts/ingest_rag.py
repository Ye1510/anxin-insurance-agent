import argparse
import asyncio

from app.core.logging import get_logger
from app.infra.database import AsyncSessionFactory, close_database
from app.modules.product.service import ProductService
from app.rag import close_rag, rag_pipeline

logger = get_logger(__name__)


async def main(*, force_parse: bool = False) -> None:
    ingested = 0
    skipped = 0
    try:
        async with AsyncSessionFactory() as session:
            service = ProductService(session)
            products = await service.list_products()
        logger.info(f"查询到 {len(products)} 个产品（force_parse={force_parse}）")

        for product in products:
            logger.info(f"正在构建知识库：{product.name}")
            ok = await rag_pipeline.ingest(product, force_parse=force_parse)
            if ok:
                ingested += 1
                logger.info(f"完成：{product.name}")
            else:
                skipped += 1

        logger.info(f"RAG 知识库构建完毕：成功 {ingested} 个，跳过 {skipped} 个")
    finally:
        close_rag()
        await close_database()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="构建安心保 RAG 条款知识库")
    parser.add_argument(
        "--force-parse",
        action="store_true",
        help="忽略已有 parsed_md 缓存，使用 MinerU 重新解析每份 PDF（单次运行内共用 PDF 自动去重）",
    )
    args = parser.parse_args()
    asyncio.run(main(force_parse=args.force_parse))
