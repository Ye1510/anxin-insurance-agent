CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS child_chunks (
    id          BIGSERIAL PRIMARY KEY,
    product_id  BIGINT NOT NULL,
    parent_id   UUID NOT NULL,
    content     TEXT NOT NULL,
    embedding   vector(1024) NOT NULL,
    created_at  TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_child_chunks_product
    ON child_chunks (product_id);

CREATE INDEX IF NOT EXISTS idx_child_chunks_embedding_hnsw
    ON child_chunks USING hnsw (embedding vector_cosine_ops);

COMMENT ON TABLE child_chunks IS '用于 pgvector 稠密检索与进程内 BM25 稀疏检索的子知识块';
COMMENT ON COLUMN child_chunks.id IS '子块自增主键';
COMMENT ON COLUMN child_chunks.product_id IS '关联的保险产品主键（检索强过滤防串台）';
COMMENT ON COLUMN child_chunks.parent_id IS '关联的 parent_chunks.id';
COMMENT ON COLUMN child_chunks.content IS '带章节路径前缀的子块正文';
COMMENT ON COLUMN child_chunks.embedding IS '1024 维稠密向量（余弦距离 HNSW 索引）';
COMMENT ON COLUMN child_chunks.created_at IS '创建时间';
