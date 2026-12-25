import asyncio

from app.core.logging import get_logger
from app.infra.database import AsyncSessionFactory, close_database
from app.modules.product.service import ProductService
from app.rag import close_rag, rag_pipeline

logger = get_logger(__name__)


async def main() -> None:
    ingested = 0
    skipped = 0
    try:
        async with AsyncSessionFactory() as session:
            service = ProductService(session)
            products = await service.list_products()
        logger.info(f"查询到 {len(products)} 个产品")

        for product in products:
            logger.info(f"正在构建知识库：{product.name}")
            ok = await rag_pipeline.ingest(product)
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
    asyncio.run(main())
