# 条款级混合检索 RAG 引擎与消融评测

保险条款具有**篇幅长（50–66 页/份）、术语严谨、版本差异细微**的特点。本文说明「安心保」的离线条款解析入库管线、在线父子块混合检索链路、30 条评测集消融实验以及关键工程排障记录。

---

## 1. 离线解析与单事务原子入库

![离线单事务原子入库与在线三阶段混合检索链路](images/05-rag-pipeline.png)

入口脚本：`agent-service/app/scripts/ingest_rag.py`  
核心实现：`agent-service/app/rag/pipeline.py`、`agent-service/app/rag/store.py`

```mermaid
flowchart LR
    PDF["条款 PDF\n(data/kb/)"] --> PARSE["MinerU 云端解析\n(trust_env=False 预检)\n不可达降级本地 pypdf"]
    PARSE --> STRUCT["零截断结构化规整\n(正则识别 h1-h3 + 清理页码/目录噪声)"]
    STRUCT --> CACHE["本地缓存\ndata/parsed_md/*.md"]
    CACHE --> PSPLIT["MarkdownHeaderTextSplitter\n(h1-h4 生成父块 + 预分配 UUID)"]
    PSPLIT --> CSPLIT["RecursiveCharacterTextSplitter\n(500 / 50 + section_path 前缀)"]
    CSPLIT --> EMB["text-embedding-v4\n(1024 维, batch_size=10)"]
    EMB --> TX["PgVectorChildStore 单事务原子替换\nDELETE 旧块 -> INSERT 新 parent/child"]
    TX --> INV["ProductBM25Index.invalidate\n(失效单产品进程内缓存)"]
```

1. **云端解析 + 自动兜底**：
   - 优先使用 **MinerU** 云端 SDK 解析复杂版式 PDF（直连 CDN 预检，绕开不稳定代理超时）；
   - 当未配置 `MINERU_TOKEN` 或网络不可达时，自动平滑降级到本地 `pypdf` 提取文本。
2. **零截断结构化切分与缓存**：
   - 针对长条款 PDF（单份 5.5 万–7.4 万字符），采用确定性中文保险条款 Markdown 结构化规整逻辑，避免单次 LLM 重写触发 `max_tokens` 截断。
   - 解析结果缓存在本地 `agent-service/data/parsed_md/`，共享主条款的产品直接命中缓存；支持 `--force-parse` 强制重解析。
3. **父子块切分与单事务原子替换**：
   - 父块保留完整条款语境存入 `parent_chunks`，子块细粒度切分并批量计算 1024 维向量（`text-embedding-v4`，`batch_size=10`）存入 `child_chunks`。
   - `PgVectorChildStore.replace_product_chunks(...)` 先完成全部向量化，再在**同一个 PostgreSQL 事务**中删除该 `product_id` 的旧父/子块并写入新数据，消除跨库先删后写产生的数据不一致风险。
   - 入库提交后立即调用 `ProductBM25Index.invalidate(product.id)` 刷新进程内 BM25 索引。

**当前入库规模**：覆盖 **12 款**在售产品（10 份独立 PDF，2 对共用条款命中缓存），共 **`1,004` 条 `parent_chunks`**、**`1,625` 条 `child_chunks`**，`child_chunks` 表连同 HNSW 索引仅占 **`30 MB`**。

---

## 2. 在线三阶段混合检索链路

核心实现：`agent-service/app/rag/retriever.py`（`ParentChunkRetriever`）  
统一支持 `dense_only`、`hybrid_rrf` 与 `hybrid_rerank` 三种模式，线上默认使用 `hybrid_rerank`，并直接复用同一套代码执行消融评测。

```mermaid
flowchart LR
    Q["query + product_id"] --> DENSE["pgvector 余弦检索\nWHERE product_id = ?\nHNSW (fetch_k=10)"]
    Q --> BM25["进程内中文 BM25\njieba + BM25Okapi(k1=1.2, b=0.75)\n(fetch_k=10)"]
    DENSE --> MERGE["按 child_id 去重合并\n(同时计算 RRF k=60 备用序列)"]
    BM25 --> MERGE
    MERGE --> RR["qwen3-rerank 双协议精排\n(超时/异常自动降级 RRF)"]
    RR --> DEDUP["提取 parent_id\nlist(dict.fromkeys) 有序去重"]
    DEDUP --> FETCH["PostgreSQL WHERE id IN (...) 批量回查\nPython 端按相关性顺序重组返回"]
```

### 2.1 稠密向量召回（`store.py`）
- 使用 `OpenAIEmbeddings` 调用 `text-embedding-v4` 生成 1024 维查询向量。
- 在 PostgreSQL 执行 `embedding <=> query_vec` 余弦距离检索，**强制携带 `WHERE product_id = :product_id`** 过滤，利用 `product_id` B-Tree 与 HNSW `vector_cosine_ops` 索引快速召回候选子块。

### 2.2 进程内中文 BM25 召回（`bm25.py`）
- 保险问答中大量出现精确专有名词（如「180 日」「免赔额」「猝死」「豁免」「特需」），纯向量召回易被语义泛化稀释。
- `ProductBM25Index` 按 `product_id` 懒加载并缓存分词索引：使用 `jieba.lcut` 过滤空白与标点，构建 `BM25Okapi(corpus, k1=1.2, b=0.75)`。
- 为控制 2C2G 内存占用，BM25 装载查询仅拉取 `(id, parent_id, content)` 文本列，**不加载 1024 维向量**。

### 2.3 融合重排与平滑降级（`rerank.py`）
- **候选合并**：稠密路与稀疏路按 `child_id` 去重合并。
- **双协议 Rerank 客户端**：`RerankClient` 通过 `httpx.AsyncClient` 自动识别目标接口格式——支持标准扁平 `/compatible-api/v1/reranks`（如 `qwen3-rerank`）以及原生嵌套 `/services/rerank/` 协议。
- **熔断降级**：未配置 `RERANK_API_KEY`、接口超时或 HTTP 异常时，记录告警日志并自动平滑降级到 **RRF（Reciprocal Rank Fusion，`k=60`）** 排序结果，确保问答主链路可用。
- **父块还原**：从最终 Top-K 子块中提取有序去重的 `parent_id`，通过 `ParentChunkRepository.query_by_ids` 回查完整父段落，并在 Python 端严格按重排顺序还原输出。

---

## 3. 核心设计权衡（Why）

| 设计问题 | 方案选择 | 核心权衡与依据 |
| --- | --- | --- |
| **为什么用 RAG + 业务工具，而不是微调或纯大模型？** | 条款走 RAG，产品清单走 `query_candidate_products` | 保险条款按产品与版本严谨更新，用户需要可核查的原文依据；微调既无法实时更新条款，也不能替代数据库精确查询。RAG 负责知识依据，业务工具负责实时事实，LLM 负责理解与表达 |
| **为什么父子块（章节父块 + `500/50` 子块），而非固定长度切分？** | 父块保留完整条款段落，子块用于精准匹配；切分阶段预生成父块 `UUID` | 固定长度切分容易只命中结论而截断前置条件或例外条款。父子块解耦了「检索粒度」与「生成上下文粒度」；预生成 UUID 让父子关系在内存中即闭合，无需先插库回填自增 ID |
| **`section_path` 与 `product_id` 有何区别？为何必须前置过滤？** | `section_path` 拼入子块正文作语义前缀；`product_id` 作为 `WHERE` 前置标量过滤 | 单独子块常出现「上述情形」「本条责任」等指代，拼入当前章节路径可提升可读性与关键词得分（但不拼整篇目录以免稀释权重）。多款产品均含「等待期」「责任免除」等高度相似章节，若全局召回后再剔除，Top-K 会被其他产品占满，因此必须在 SQL 中前置 `WHERE product_id = :product_id` |
| **稠密向量、BM25、RRF 与 Rerank 如何分工？** | 稠密处理口语语义改写，BM25 命中专有名词与数字，Rerank 做联合精排（`fetch_k=10`） | 用户问「哪些情况不赔」而条款写「责任免除」时靠稠密召回；问「180 日」「免赔额」「猝死」等精确词项时靠 BM25 互补。`Rerank`（Cross-Encoder 思路）将问题与候选联合打分，但逐对推理有成本，因此先由双路各取 `fetch_k=10` 召回候选，再精排 Top-K；异常时自动回落至无量纲依赖的 RRF（`k=60`） |
| **回查父块为何必须有序去重并重建顺序？** | `list(dict.fromkeys(...))` + `parent_id_dict` 映射重组 | 多个高分命中子块常属于同一个父段落，去重避免重复长文撑大上下文。SQL `WHERE id IN (...)` 不保证按输入列表顺序返回结果，因此在 Python 端按去重后的 `parent_id` 顺序重建最终输出 |
| **为什么采用 Agentic RAG？** | 检索时机交由 Agent 决定，检索执行由确定性 `ParentChunkRetriever` 封装 | 寒暄、产品初筛等请求无需访问条款库；由保险顾问按需调用工具最贴合商城多工具协作场景，同时把过滤、双路召回、重排与父块回查全部固化在 Retriever 内，确保检索确定性 |

---

## 4. 30 条评测集消融实验

![30 条检索消融评测与线上 2C2G 内存实测](images/07-eval-and-memory-chart.png)

评测集：`agent-service/evals/retrieval_cases.jsonl`（30 条，覆盖全部 12 款产品）  
评测脚本：`agent-service/evals/run_retrieval_eval.py`  
原始结果：[`agent-service/evals/results/eval_pgvector_ablation.md`](../agent-service/evals/results/eval_pgvector_ablation.md)

| 检索模式 | 子块 R@1 | 子块 R@3 | 子块 R@5 | 子块 MRR@10 | 父块 R@1 | 父块 R@3 | 父块 R@5 | 父块 MRR@10 | P50 (ms) | P95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `dense_only` | 80.0% | 90.0% | 96.7% | 0.8667 | 90.0% | 96.7% | 100.0% | 0.9417 | 152.5 | 315.6 |
| `hybrid_rrf` | 86.7% | 96.7% | 100.0% | 0.9194 | 93.3% | 100.0% | 100.0% | 0.9667 | 167.6 | 504.9 |
| `hybrid_rerank` | **96.7%** | **100.0%** | **100.0%** | **0.9778** | **96.7%** | **100.0%** | **100.0%** | **0.9833** | 516.6 | 653.9 |

### 结论与权衡
1. **引入中文 BM25 + RRF（`dense_only` → `hybrid_rrf`）**：仅增加约 **`15 ms`** P50 延迟，子块 R@1 提升 **+6.7pp**（`80.0% → 86.7%`），父块 R@3 即达到 **`100.0%`**。
2. **引入语义重排（`hybrid_rrf` → `hybrid_rerank`）**：子块 R@1 再提升 **+10.0pp**（`86.7% → 96.7%`），父块 R@1 达 **`96.7%`**、MRR@10 达 **`0.9833`**，全部 30 条案例在父块 Top-3 内命中；代价是 P50 延迟升至 **`516.6 ms`**，对于面向 C 端的流式保险问答体验完全可接受。

---

## 5. 五步端到端排障定位清单

当某条条款问答出现偏差时，不把所有错误笼统归结为「模型幻觉」，而是沿数据流逐段区分**「未召回」**与**「召回后误读」**：

1. **原文核查**：确认对应 PDF 原文中是否存在目标依据及适用条件、否定词。
2. **解析与结构化核查**：检查 `data/parsed_md/<clause>.md` 是否完整保留数字、表格关系与「不适用/除外」等否定表述。
3. **父子切分归属核查**：检查目标段落是否落在正确的 `section_path` 与 `parent_id` 下，子块是否携带对应章节前缀。
4. **检索条件与排序核查**：验证 Agent 传入的 `product_id` 是否正确，分别观察 `dense_only`、`hybrid_rrf` 与 `hybrid_rerank` 是否把目标子块召回并排进 Top-K，以及回查父块是否包含完整例外条件。
5. **生成与提示约束核查**：仅在正确父块已进入上下文仍答错时，检查是否存在跨轮指代混淆、多产品条件混写或 System Prompt 约束不足。

---

## 6. 关键工程排障记录

| 问题现象 | 根因定位 | 解决方案 |
| --- | --- | --- |
| `asyncpg.DataError`（`embedding <=> $1` 报错） | `pgvector.sqlalchemy.VECTOR` 输出文本格式 `'[...]'`，与连接事件中手动注册的 `pgvector.asyncpg.register_vector` 二进制编解码冲突 | 移除冗余的 `register_vector` 钩子，统一由 SQLAlchemy `VECTOR` 类型处理 |
| 超长 PDF（50–66 页）解析截断风险 | 单次 LLM 文本规整受 `max_tokens` 限制导致后半段条款丢失 | 改用确定性正则/规则结构化为 Markdown + 本地 `data/parsed_md/` 缓存 |
| 国内环境下 MinerU CDN TLS 断连 | `httpx` 默认 `trust_env=True` 走了本地代理，导致国内 CDN `SSL: UNEXPECTED_EOF_WHILE_READING` | 对 CDN 探测与下载显式设置 `trust_env=False` 直连，并保留 `pypdf` 自动兜底 |
| Windows 下 `psycopg` 连接 `localhost` 超时 | 端口绑定 IPv4 `127.0.0.1:5432` 时，解析 `localhost` 优先尝试 IPv6 `::1` 导致连接池超时 | 在 `DatabaseSettings.build_url()` 中将 `localhost` 规范化为 `127.0.0.1` |
