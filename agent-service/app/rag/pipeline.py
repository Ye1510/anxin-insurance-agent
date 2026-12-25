from typing import Any
from uuid import uuid4

from langchain.chat_models import init_chat_model
from langchain_core.documents import Document
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

from app.core.config import APP_ROOT, settings
from app.core.logging import get_logger
from app.modules.product.models import Product
from app.rag.bm25 import ProductBM25Index
from app.rag.models import ParentChunk
from app.rag.store import PgVectorChildStore

logger = get_logger(__name__)

MARKDOWN_OPTIMIZATION_PROMPT = """
下面这份Markdown文档是从保险条款PDF解析得来，由于PDF中各个小节是表格形式存在，所以解析时出现所乱。
分析内容，帮我转为格式化Markdown文本
- 标题等级要从1级标题开始，逐层增加，目录和文档名不计入标题等级
- 输出结果中不要包含正文开始之前的部分
- 输出结果只包含Markdown正文，不要解释或代码围栏
- 不要修改保险条款
""".strip()


class RagPipeline:
    """保险条款离线解析与父子块入库管线（父子块同事务写入 PostgreSQL + pgvector）。"""

    def __init__(
        self,
        child_store: PgVectorChildStore,
        bm25_index: ProductBM25Index,
    ):
        self._mineru: Any = None
        self._llm: Any = None

        self._markdown_splitter = MarkdownHeaderTextSplitter(
            headers_to_split_on=[
                ("#", "h1"),
                ("##", "h2"),
                ("###", "h3"),
                ("####", "h4"),
            ],
            strip_headers=True,
        )

        self._child_splitter = RecursiveCharacterTextSplitter(
            chunk_size=500,
            chunk_overlap=50,
            separators=["\n\n", "\n", "。", "；", ";", "，", ","],
            keep_separator="end",
        )

        self._child_store = child_store
        self._bm25_index = bm25_index

    def _get_mineru(self) -> Any:
        if self._mineru is None:
            if not settings.rag.mineru_token:
                raise RuntimeError("未配置 MINERU_TOKEN，无法执行 PDF 解析入库。")
            from mineru import MinerU

            self._mineru = MinerU(settings.rag.mineru_token)
        return self._mineru

    def _get_llm(self) -> Any:
        if self._llm is None:
            self._llm = init_chat_model(
                settings.llm.chat_model,
                api_key=settings.llm.api_key,
                extra_body={
                    "thinking": {
                        "type": "disabled",
                    }
                },
                max_tokens=10000,
            )
        return self._llm

    async def ingest(self, product: Product) -> bool:
        """解析并原子替换单个产品的父子块知识库；缺失条款 PDF 时跳过并返回 False。"""
        file_path = APP_ROOT / "data" / "kb" / product.clause_name
        if not file_path.exists():
            logger.warning(
                "未找到保险条款 PDF，跳过入库",
                product_id=product.id,
                product_name=product.name,
                clause_name=product.clause_name,
            )
            return False

        markdown = self._parse_document(str(file_path))
        parent_chunks, child_chunks = self._split_documents(markdown, product)

        child_count = await self._child_store.replace_product_chunks(
            product_id=product.id,
            parent_chunks=parent_chunks,
            child_docs=child_chunks,
        )
        self._bm25_index.invalidate(product.id)

        logger.info(
            "产品知识库入库完成",
            product_id=product.id,
            product_name=product.name,
            parent_count=len(parent_chunks),
            child_count=child_count,
        )
        return True

    def _parse_document(self, file_path: str) -> str | list[str | dict[Any, Any]]:
        result = self._get_mineru().extract(str(file_path))
        response = self._get_llm().invoke([
            SystemMessage(MARKDOWN_OPTIMIZATION_PROMPT),
            HumanMessage(result.markdown),
        ])
        return response.content

    def _split_documents(
        self,
        markdown: str | list[str | dict[Any, Any]],
        product: Product,
    ) -> tuple[list[ParentChunk], list[Document]]:
        sections = self._markdown_splitter.split_text(markdown)
        parent_chunks: list[ParentChunk] = []
        child_chunks: list[Document] = []

        for section in sections:
            section_path = list(section.metadata.values())
            parent = ParentChunk(
                id=uuid4(),
                product_id=product.id,
                content=section.page_content,
                section_path=section_path,
                clause_name=product.clause_name,
            )
            parent_chunks.append(parent)

            section.metadata = {
                "product_id": product.id,
                "parent_id": str(parent.id),
            }
            children = self._child_splitter.split_documents([section])
            section_path_header = "\n".join(section_path) + "\n" if section_path else ""
            for child in children:
                child.page_content = section_path_header + child.page_content

            child_chunks.extend(children)

        return parent_chunks, child_chunks

    def close(self) -> None:
        if self._mineru is not None:
            self._mineru.close()
            self._mineru = None
