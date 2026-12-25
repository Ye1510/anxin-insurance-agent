from langchain_openai import OpenAIEmbeddings

from app.core.config import settings
from app.rag.bm25 import ProductBM25Index
from app.rag.pipeline import RagPipeline
from app.rag.rerank import RerankClient
from app.rag.retriever import ParentChunkRetriever
from app.rag.store import PgVectorChildStore

# 初始化 Embedding / 子块存储 / 进程内 BM25 / Rerank 客户端（导入时不连库、不初始化 MinerU）
embeddings = OpenAIEmbeddings(
    model=settings.rag.embedding_model,
    base_url=settings.rag.embedding_base_url,
    api_key=settings.rag.embedding_api_key,
    dimensions=settings.rag.embedding_dim,
    check_embedding_ctx_length=False,
)

child_store = PgVectorChildStore(embeddings)

bm25_index = ProductBM25Index(k1=1.2, b=0.75)

rerank_client = RerankClient(
    api_url=settings.rag.rerank_api_url,
    model=settings.rag.rerank_model,
    api_key=settings.rag.rerank_api_key,
    timeout=settings.rag.rerank_timeout,
    on_failure=settings.rag.rerank_on_failure,
)

rag_pipeline = RagPipeline(child_store, bm25_index)

retriever = ParentChunkRetriever(
    child_store=child_store,
    bm25_index=bm25_index,
    rerank_client=rerank_client,
    fetch_k=settings.rag.rerank_fetch_k,
)


def close_rag() -> None:
    rag_pipeline.close()
