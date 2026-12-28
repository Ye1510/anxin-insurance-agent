# 系统总体架构与技术设计

本文档说明「安心保｜轻量级保险商城与 AI 智能顾问」的分层架构、核心请求链路、单库数据模型、模块边界以及面向 **2 核 2 GB** 云服务器的低内存工程设计。

---

## 0. 业务定位与典型用户旅程

「安心保」是一个面向个人与家庭的在线保险商城与条款级 AI 智能顾问系统，围绕「**商城承载确定性业务操作，AI 顾问负责自然语言理解、条款核验与工具编排**」的双主线构建：

- **业务痛点**：保险条款通常长达 **50–66 页**，充满等待期、免赔额、特需用药与责任免除等严谨约束；用户了解自己的年龄、预算和保障偏好，但难以独立对照几十页合同核验细节。
- **典型用户旅程**：
  1. **商城浏览与初筛**：在首页按医疗、重疾、寿险、意外四大分类浏览 **12 款**在售产品，或通过关键词即时搜索锁定目标产品。
  2. **带问题直达顾问**：点击首页「条款实时核验示例」或产品详情弹窗里的预设问题，经 `/advisor?q=...` 跳转；未登录时弹窗置顶「**一键体验演示账号**」，免注册一秒进入对话并保留原问题。
  3. **多轮咨询与精准核验**：顾问通过 `query_candidate_products` 获取真实 `product_id`，再按产品强过滤调用 `retrieve_insurance_clause` 检索父级完整条款段落，以 SSE 流式返回结构化解答。
  4. **边界诚实拒答**：遇到合同未约定的保障责任时，明确告知「条款中未见相关约定」，避免编造理赔承诺。
  5. **会话延续与管理**：刷新页面后可从 PostgreSQL Checkpointer 恢复历史消息，支持侧边栏切换、首条消息自动标题落库与一键删除清理。

---

## 1. 分层架构总览

![安心保系统分层架构与四层纵深防御总览](images/04-system-architecture.png)

项目以**简洁、低资源占用、强边界隔离**为核心设计目标：前端构建为纯静态资源由宿主机 Nginx 托管，后端为单进程 FastAPI 服务，业务数据、会话检查点与向量索引统一收敛在单个 **PostgreSQL 16 + pgvector** 实例中。

```mermaid
flowchart LR
    U["用户浏览器\n(React 18 + TypeScript + AntD 5)"] --> N["Nginx 反向代理\n静态托管 / IP 限流 / 444 防反代 / SSE 透传"]
    N --> API["FastAPI 单进程服务\n(systemd MemoryMax=512M)"]
    API --> G["安全守卫与鉴权\nJWT Bearer / 字数上限 / 双滑窗 / 日配额 / 并发槽"]
    G --> LG["LangGraph 多工作流\n意图路由(nostream) + 保险顾问工具链"]
    LG --> LLM["DeepSeek 兼容 API\n(对话与工具调用)"]
    LG --> PG[("PostgreSQL 16 + pgvector\n业务表 / Checkpointer\n1,004 父块 + 1,625 子块 + HNSW")]
    LG --> BM25["进程内中文 BM25\n(jieba + BM25Okapi)"]
    LG --> RR["HTTP Rerank (qwen3-rerank)\n异常自动降级 RRF k=60"]
```

---

## 2. 单次条款问答全链路时序

```mermaid
sequenceDiagram
    participant C as React 前端
    participant N as Nginx
    participant F as FastAPI / Guard
    participant R as IntentRouter
    participant A as InsuranceAdvisor
    participant D as PostgreSQL + pgvector
    participant M as Rerank / LLM

    C->>N: POST /api/v1/chat (Bearer JWT + thread_id + message)
    N->>N: Origin 校验 + IP 限流 + proxy_buffering off
    N->>F: 内部回环转发至后端服务
    F->>F: JWT 验签 + 字数/滑窗/日配额/并发槽校验
    F->>D: required_owner(user_id, thread_id)
    F->>R: route_node (nostream 防止 JSON 泄露)
    R-->>A: Command(goto="recommendation_plan")
    A->>D: query_candidate_products (获取真实 product_id)
    A->>D: retrieve_insurance_clause (强过滤 product_id)
    D-->>A: pgvector 稠密召回 + 进程内 BM25 召回
    A->>M: qwen3-rerank 重排 (失败平滑降级 RRF k=60)
    M-->>A: Top-K 子块 -> 按 parent_id 回查完整父块
    A->>M: 基于父块原文生成解答
    M-->>C: SSE 流式输出 (支持 AbortController 随时中断)
    F->>F: finally 释放并发槽
```

---

## 3. 单库 PostgreSQL 16 数据模型设计

通过单个 PostgreSQL 16 实例承载三类数据，消除跨库事务不一致与多组件运维开销：

| 数据域 | 核心表 | 初始化脚本 | 作用与关键索引 |
| --- | --- | --- | --- |
| **业务域** | `users`、`products`、`rate_table_files`、`rate_plans`、`rate_table_items`、`insurance_plans`、`policies`、`claims` | `deploy/postgres/init/01-init-biz-schema.sql` | 存储用户账户（Argon2 哈希）、12 款产品元信息、费率与保单演示数据；`users` 唯一约束 `username`/`email` |
| **会话与状态域** | `chat_threads`、`checkpoints`、`checkpoint_blobs`、`checkpoint_writes` | `deploy/postgres/init/02-init-agent-schema.sql` | 管理用户所属会话列表与 LangGraph `AsyncPostgresSaver` 检查点状态 |
| **条款检索域** | `parent_chunks`、`child_chunks` | `deploy/postgres/init/02-init-agent-schema.sql`、`03-init-vector-schema.sql` | `parent_chunks` 保存完整条款父段落（UUID 主键 + `product_id` + `section_path`）；`child_chunks` 保存切分子块、`vector(1024)` 向量、`product_id` B-Tree 索引与 HNSW `vector_cosine_ops` 索引 |

---

## 4. 连接池生命周期与并发隔离

后端在 FastAPI `lifespan`（`agent-service/app/main.py`）中统一初始化与释放应用级共享资源，严格区分「**共享不可变对象**」与「**请求级用户状态**」：

| 资源 / 状态 | 管理位置 | 生命周期与并发语义 |
| --- | --- | --- |
| 业务数据库连接池 | `app/infra/database.py`（SQLAlchemy + `asyncpg`） | `lifespan` 管理；`pool_size=5`、`max_overflow=10`、`pool_recycle=1800` |
| 检查点连接池 | `app/infra/checkpointer.py`（`AsyncPostgresSaver` + `psycopg`） | 与业务池共连同一 PostgreSQL 库，但使用独立客户端；启动阶段完成初始化，避免模块导入期依赖事件循环 |
| 主 Graph 与模型客户端 | `app.state.agent`、`app.rag` | 应用级共享只读拓扑与客户端实例；关闭时调用 `close_rag()`、`close_database()`、`close_checkpointer()` |
| 用户身份 | `CurrentUser`（JWT Bearer 解析） | 按请求注入；绝不存入进程全局变量，也不能交由模型自行填写 |
| 会话状态 | `config.configurable.thread_id` | 每次调用前先执行 `required_owner(user_id, thread_id)` 归属校验，再交由 Checkpointer 按 `thread_id` 隔离读写 |

---

## 5. 代码模块边界

### 后端 (`agent-service/app/`)

| 目录 / 模块 | 职责 |
| --- | --- |
| `core/` | 配置管理（`AppSettings` / `DatabaseSettings` / `RAGSettings` / `LLMSettings` / `JWTSettings` / `GuardSettings`）、JWT 签发与校验、Argon2 密码哈希、结构化日志 |
| `infra/` | SQLAlchemy 异步连接池（`asyncpg`）与 LangGraph `AsyncPostgresSaver` 生命周期管理 |
| `middleware/` | `auth.py`（Bearer 鉴权依赖 `CurrentUser`）、`guard.py`（限流、日配额熔断、并发槽、防伪造代理头、Host 白名单） |
| `modules/product/` | 产品列表查询、分类筛选与候选产品工具底层服务 |
| `modules/user/` | 注册、登录、一键演示登录（`/api/v1/auth/demo`）、`/auth/me` 查询 |
| `modules/chat_threads/` | 会话 CRUD 与严格 `user_id` 归属校验 |
| `modules/chat/` | `POST /api/v1/chat` SSE 流式入口，与 `guard_chat_request` 绑定并在 `finally` 释放并发槽 |
| `agents/` | `orchestrator.py`（主图编排）、`intent_router.py`（上下文感知意图路由）、`insurance_advisor.py`（工具链顾问）、`chitchat.py`、`tools.py` |
| `rag/` | `pipeline.py`（解析与单事务原子入库）、`store.py`（pgvector 写入与余弦检索）、`bm25.py`（进程内中文 BM25）、`rerank.py`（HTTP Rerank + RRF 融合）、`retriever.py`（三模式统一检索器） |
| `scripts/ingest_rag.py` | 离线条款解析与入库 CLI（支持 `--force-parse`） |

### 前端 (`frontend/src/`)

| 目录 / 文件 | 职责 |
| --- | --- |
| `App.tsx` / `main.tsx` | 路由级懒加载（`React.lazy` + `Suspense`，首页入口 `28.24 kB`）、路由守卫（`/advisor`、`/apply` 进入前校验登录态）、AntD 主题令牌、全局 `ErrorBoundary` |
| `api.ts` / `auth.ts` | 统一 `apiFetch` Bearer 请求封装、SSE 流式消费（`status` / `additional_info` / `message` / `done` + `AbortSignal`）、会话缓存与本地 JWT `exp` 过期预判清理 |
| `HomePage.tsx` / `ProductCard.tsx` | 商城首页、可交互「条款实时核验示例」首屏卡片、客户端即时产品搜索、分类筛选、可选 `VITE_GITHUB_URL` / `VITE_DOCS_URL` 页脚互链（参考 Modern Web Guidance 落地图片尺寸异步解码、`dns-prefetch` 与 `content-visibility: auto`） |
| `AuthModal.tsx` / `AuthPage.tsx` | 置顶「一键体验演示账号」+ 完整登录/注册表单 |
| `AdvisorPage.tsx` + `components/advisor/` | 薄编排容器 + 6 个模块化子组件（`ThreadSidebar`、`ChatMessageItem`、`ClauseSourceDrawer`、`PlanInterruptCard`、`ChatComposer`、`types`）；`MarkdownMessage.tsx` 安全解析 `<sup>`/`<sub>`/`<br>` 为原生 JSX（无 `dangerouslySetInnerHTML`） |
| `styles/` | 模块化 CSS 设计令牌（`tokens.css`、`base.css`、`home.css`、`auth.css`、`advisor.css`、`application.css`） |

---

## 6. 2 核 2 GB 低内存工程实践

为了在仅 **2 GiB**（Linux 可见约 `1.6 GiB`）物理内存的云服务器上稳定运行生产全栈，采用以下四项工程措施：

1. **宿主机原生部署**：停用容器运行时开销，直接运行 systemd 托管的单进程 `uvicorn`（`--workers 1`，`MemoryMax=512M`）、原生 `postgresql-16` 与宿主机 `nginx`。
2. **数据库内存调优**：`deploy/postgres/postgresql-2c2g.conf` 将 `shared_buffers` 控制在 `128MB`、`work_mem=4MB`、`max_connections=30`，充分利用充裕的磁盘空间做缓冲。
3. **离线解析与在线服务解耦**：PDF 解析与批量 Embedding 均在离线脚本执行，线上服务仅加载轻量 `jieba` 词典与文本 BM25 索引（不常驻高维向量矩阵）。
4. **2 GB Swap 安全气囊**：避免突发请求峰值触发 OOM Killer。

**生产 2C2G 实测常驻占用**：

| 组件 | 实测 RSS | 备注 |
| --- | ---: | --- |
| FastAPI 后端（`uvicorn` 单进程） | `~181.5 MiB` | 含 LangGraph / LangChain / `jieba` BM25 |
| PostgreSQL 16 + pgvector | `~107 MiB` | 含 1,004 父块 + 1,625 子块 + 30 MB 向量索引 |
| Nginx | `~33 MiB` | 静态托管 + 反向代理 + 限流 |
| **整机总已用内存（含 OS）** | **`410 MiB / 1.6 GiB`** | 可用内存 **`978 MiB`**，Swap **`0B` 已用** |

---

## 7. 相关文档

- 数据模型与全量 API 契约：[`api-and-schema.md`](api-and-schema.md)
- 条款检索与消融评测：[`rag-and-eval.md`](rag-and-eval.md)
- 多工作流编排与流式交互：[`agent-workflow.md`](agent-workflow.md)
- 安全隔离、防盗刷与部署：[`security-and-deploy.md`](security-and-deploy.md)
- 用户模块与鉴权契约：[`user-auth.md`](user-auth.md)
