import logging
import re
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from langchain_core.documents import Document
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

from app.core.config import APP_ROOT, settings
from app.core.logging import get_logger
from app.modules.product.models import Product
from app.rag.bm25 import ProductBM25Index
from app.rag.models import ParentChunk
from app.rag.store import PgVectorChildStore

logger = get_logger(__name__)

_MINERU_CDN_PREFLIGHT_URL = "https://cdn-mineru.openxlab.org.cn/"

_PAGE_NOISE_RES = (
    re.compile(r"^\s*第\s*\d+\s*页(?:\s*共\s*\d+\s*页)?\s*$"),
    re.compile(r"^\s*[-—–]\s*\d+\s*[-—–]\s*$"),
)
_TOC_DOTS_RE = re.compile(r"(?:\.{4,}|…{3,})")

_H1_RES = (
    re.compile(r"^第[一二三四五六七八九十百]+[部分章]\b.*$"),
    re.compile(r"^(?:阅读指引|保险条款|术语释义|释义|附表[\d一二三四五六七八九十]*)$"),
    re.compile(r"^[一二三四五六七八九十]+、.{1,35}$"),
)
_H2_RES = (
    re.compile(r"^第[一二三四五六七八九十百千]+[节条]\s*.{0,40}$"),
    re.compile(r"^\d+\.\d+\s+[^\s]{1,35}$"),
    re.compile(r"^\d+\s+[\u4e00-\u9fff]{2,20}$"),
)
_H3_RES = (
    re.compile(r"^\d+\.\d+\.\d+\s+[^\s]{1,35}$"),
    re.compile(r"^（[一二三四五六七八九十]+）.{1,35}$"),
)


def _extract_with_pypdf(file_path: str) -> str:
    """使用本地 pypdf 提取原生文字版 PDF 全文（静音 fontTools 字体提示日志）。"""
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    from pypdf import PdfReader

    reader = PdfReader(file_path)
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n".join(text for text in pages if text.strip())


def _structure_clause_markdown(raw_text: str, doc_title: str) -> str:
    """零截断、零改写的中文保险条款 Markdown 标题结构化处理。"""
    out_lines: list[str] = []
    has_h1 = False

    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line:
            if out_lines and out_lines[-1] != "":
                out_lines.append("")
            continue

        if any(rx.match(line) for rx in _PAGE_NOISE_RES):
            continue
        if _TOC_DOTS_RE.search(line):
            continue

        # 已是 Markdown 标题则原样保留
        if line.startswith("#"):
            if line.startswith("# "):
                has_h1 = True
            out_lines.append(line)
            continue

        if len(line) <= 50 and any(rx.match(line) for rx in _H1_RES):
            has_h1 = True
            out_lines.append(f"\n# {line}\n")
        elif len(line) <= 50 and any(rx.match(line) for rx in _H2_RES):
            out_lines.append(f"\n## {line}\n")
        elif len(line) <= 50 and any(rx.match(line) for rx in _H3_RES):
            out_lines.append(f"\n### {line}\n")
        else:
            out_lines.append(line)

    body = "\n".join(out_lines)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()

    if not body:
        return f"# {doc_title}\n"
    if not has_h1 and not body.startswith("# "):
        return f"# {doc_title}\n\n{body}\n"
    return f"{body}\n"


class RagPipeline:
    """保险条款离线解析与父子块入库管线（父子块同事务写入 PostgreSQL + pgvector）。"""

    def __init__(
        self,
        child_store: PgVectorChildStore,
        bm25_index: ProductBM25Index,
    ):
        self._mineru: Any = None
        self._mineru_unavailable = False
        self._parsed_in_run: set[str] = set()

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
                raise RuntimeError("未配置 MINERU_TOKEN，无法使用 MinerU 解析。")
            from mineru import MinerU

            client = MinerU(settings.rag.mineru_token)
            # 国内 MinerU CDN 走 Windows 系统代理易断连，优先直连下载（trust_env=False），失败再回退默认下载
            auth = client._require_auth()
            orig_download = auth.download

            def _direct_download(url: str) -> bytes:
                try:
                    with httpx.Client(
                        timeout=httpx.Timeout(30.0, read=300.0),
                        follow_redirects=True,
                        trust_env=False,
                    ) as http_client:
                        resp = http_client.get(url)
                        resp.raise_for_status()
                        return resp.content
                except Exception as exc:
                    logger.warning(
                        "MinerU 直连下载失败，回退默认客户端",
                        error=f"{type(exc).__name__}: {exc}",
                    )
                    return orig_download(url)

            auth.download = _direct_download
            self._mineru = client
        return self._mineru

    def _is_mineru_cdn_reachable(self) -> bool:
        try:
            with httpx.Client(timeout=4.0, follow_redirects=True, trust_env=False) as client:
                client.head(_MINERU_CDN_PREFLIGHT_URL)
            return True
        except Exception as exc:
            logger.warning(
                "MinerU 结果下载 CDN 不可达，自动降级为本地 pypdf 解析",
                error=f"{type(exc).__name__}: {exc}",
            )
            return False

    async def ingest(self, product: Product, *, force_parse: bool = False) -> bool:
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

        markdown = self._parse_document(str(file_path), force_parse=force_parse)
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

    def _parse_document(self, file_path: str, *, force_parse: bool = False) -> str:
        doc_title = Path(file_path).stem
        cache_dir = APP_ROOT / "data" / "parsed_md"
        cache_path = cache_dir / f"{doc_title}.md"
        use_cache = cache_path.exists() and cache_path.stat().st_size > 0 and (
            not force_parse or doc_title in self._parsed_in_run
        )
        if use_cache:
            logger.info("命中本地条款 Markdown 缓存", cache_path=str(cache_path))
            return cache_path.read_text(encoding="utf-8")

        parser = "pypdf"
        raw_text: str | None = None

        if settings.rag.mineru_token and not self._mineru_unavailable:
            if self._is_mineru_cdn_reachable():
                try:
                    result = self._get_mineru().extract(str(file_path))
                    raw_text = result.markdown if isinstance(result.markdown, str) else str(result.markdown)
                    parser = "mineru"
                except Exception as exc:
                    self._mineru_unavailable = True
                    logger.warning(
                        "MinerU 解析失败，已熔断并降级为本地 pypdf",
                        error=f"{type(exc).__name__}: {exc}",
                    )
            else:
                self._mineru_unavailable = True

        if raw_text is None:
            raw_text = _extract_with_pypdf(file_path)

        content = _structure_clause_markdown(raw_text, doc_title)
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(content, encoding="utf-8")
        self._parsed_in_run.add(doc_title)
        logger.info(
            "条款 PDF 解析并缓存完成",
            parser=parser,
            cache_path=str(cache_path),
            raw_chars=len(raw_text),
            structured_chars=len(content),
        )
        return content

    def _split_documents(
        self,
        markdown: str,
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
