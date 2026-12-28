# 安心保｜轻量级保险商城与 AI 智能顾问

基于 **React + FastAPI + LangGraph + PostgreSQL (pgvector)** 构建的保险商城与条款级智能顾问项目。采用单库 **PostgreSQL 16 + pgvector (HNSW) + 进程内中文 BM25 + 直连 HTTP Rerank** 的轻量级 RAG 架构，在 **2 核 2 GB** 云服务器上即可稳定原生部署（应用栈实测常驻内存仅 **329.3 MiB**）。

> **项目三链接**：
> - 在线体验：<http://47.109.96.157/>（支持「一键体验演示账号」免注册进入对话）
> - 项目介绍文档：<https://ecn75garkr75.feishu.cn/wiki/I1GvwzkReibBZJkOq7McgKH8nFf>（架构设计、检索评测与演示说明）
> - GitHub 源码：<https://github.com/Ye1510/anxin-insurance-agent>

---

## 核心亮点

- **单库轻量化 RAG 底座（2C2G 友好）**：使用 **PostgreSQL 16 + pgvector（HNSW）** 存储 1024 维向量，结合进程内中文 BM25（`jieba` + `BM25Okapi`）与直连 HTTP Rerank（失败自动平滑降级至 RRF `k=60`），全栈仅需单个 PostgreSQL 实例，兼顾检索精度与低资源占用。
- **父子块切分与严格产品隔离**：条款经 MinerU 解析与零截断结构化切分后入库（12 款在售产品，**1,004 个父块 / 1,625 个子块**，索引占 **30 MB**）；检索强制过滤 `product_id` 防止跨条款串台，未约定责任明确拒答。
- **可复现的 30 条检索消融评测**：内置评测集与脚本（`agent-service/evals/`），量化对比 `dense_only`、`hybrid_rrf` 与 `hybrid_rerank` 三模式效果。
- **清爽商业级前端与交互优化**：模块化样式与组件（`AdvisorPage` 拆解为 6 个子组件），支持首屏可交互核验示例卡、产品即时搜索、流式进度提示（`status`）、**条款引用原文侧边抽屉（点击 `[1]` 展开并高亮依据段落）**、流式停止生成、智能滚动不抢读、首条消息自动重命名持久化与移动端适配；路由级懒加载（首页入口 chunk 仅 `28.24 kB`），并按 Modern Web Guidance 优化图片尺寸、异步解码与离屏渲染（`content-visibility: auto`）。
- **LangGraph 多工作流与状态持久化**：拆分意图路由（防路由 JSON 与英文工具旁白泄露）、保险顾问工具链、闲聊子图及礼貌能力引导节点（理赔/人工/兜底），基于 PostgreSQL Checkpointer 持久化多轮会话与引用来源，支持 SSE 流式输出与前端随时中断。
- **完整 JWT Bearer 用户隔离 + 一键演示**：严格遵循 `docs/user-auth.md` 契约，提供注册、登录、会话归属隔离、本地 JWT 过期自动清理（避免无效 `401 /auth/me`），以及 `POST /api/v1/auth/demo` 免注册一键体验入口。
- **公网防盗刷与防反代加固**：内置单条提问字数上限（500 字）、IP/用户双滑动窗口限流、全站日配额熔断（UTC+8 跨日重置）、SSE 并发上限、防伪造代理头、`Host` 白名单、生产关闭 Swagger 及 Nginx / systemd / PostgreSQL 2C2G 配置模板。

---

## 界面与架构预览

![安心保系统分层架构总览](docs/images/04-system-architecture.png)

| 商城首页（桌面端 `1440×900`） | AI 智能顾问条款核验（纯净中文单气泡） |
| --- | --- |
| ![安心保商城首页](docs/images/01-home-desktop.png) | ![AI 智能顾问对话界面](docs/images/02-advisor-qa.png) |

---

## 技术文档

| 文档 | 内容 |
| --- | --- |
| [`docs/architecture.md`](docs/architecture.md) | 业务旅程、系统分层架构图、全链路时序图、连接池生命周期与 2C2G 低内存设计 |
| [`docs/api-and-schema.md`](docs/api-and-schema.md) | 单库 ER 图、核心/扩展表结构、数据字典、13 个 HTTP/SSE 接口契约与错误规范 |
| [`docs/rag-and-eval.md`](docs/rag-and-eval.md) | 离线/在线流程图、核心设计权衡、30 条消融评测、5 步排障清单与排障记录 |
| [`docs/agent-workflow.md`](docs/agent-workflow.md) | 两级控制编排、两段式意图路由、State/子图隔离、SSE 流式交互与扩展预留 |
| [`docs/security-and-deploy.md`](docs/security-and-deploy.md) | 四层纵深防盗刷/防反代架构、18 项后端单测清单、2C2G 实测与验收命令 |
| [`docs/user-auth.md`](docs/user-auth.md) | 前后端 JWT Bearer 登录鉴权与多用户隔离契约 |

---

## 检索消融评测与内存实测

![30 条检索消融评测与线上 2C2G 内存实测](docs/images/07-eval-and-memory-chart.png)

### 30 条条款检索消融对比

数据来源：[`agent-service/evals/results/eval_pgvector_ablation.md`](agent-service/evals/results/eval_pgvector_ablation.md)（30 条评测案例覆盖全部 12 款产品，向量模型 `text-embedding-v4` 1024 维，重排模型 `qwen3-rerank`）：

| 检索模式 | 子块 R@1 | 子块 R@3 | 子块 R@5 | 子块 MRR@10 | 父块 R@1 | 父块 R@3 | 父块 R@5 | 父块 MRR@10 | P50 (ms) | P95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `dense_only` | 80.0% | 90.0% | 96.7% | 0.8667 | 90.0% | 96.7% | 100.0% | 0.9417 | 152.5 | 315.6 |
| `hybrid_rrf` | 86.7% | 96.7% | 100.0% | 0.9194 | 93.3% | 100.0% | 100.0% | 0.9667 | 167.6 | 504.9 |
| `hybrid_rerank` | **96.7%** | **100.0%** | **100.0%** | **0.9778** | **96.7%** | **100.0%** | **100.0%** | **0.9833** | 516.6 | 653.9 |

在 `hybrid_rerank` 模式下，全部 30 条案例均在父块 Top-3 内命中。

### 本地实测常驻内存

| 组件 | 实测占用 | 说明 |
| --- | ---: | --- |
| PostgreSQL 16 + pgvector | `84.79 MiB` | 含业务表、Checkpointer、1,004 父块 + 1,625 子块及 HNSW 索引（30 MB） |
| FastAPI 后端（单进程） | `244.5 MiB` | 含 LangGraph / LangChain / `jieba` 进程内 BM25 索引 |
| **合计** | **`329.3 MiB`** | 可在 2 核 2 GB 云服务器原生部署并留足安全余量 |

---

## 技术栈

| 层级 | 技术选型 |
| --- | --- |
| 前端 | React 18、TypeScript、Vite 6、Ant Design 5、CSS Design Tokens |
| 后端 | Python 3.11、FastAPI、SQLAlchemy (asyncpg)、Pydantic Settings |
| Agent | LangChain、LangGraph、PostgreSQL Checkpointer、DeepSeek 兼容接口 |
| RAG | PostgreSQL 16 + pgvector (HNSW)、`jieba` + `rank-bm25`、HTTP Rerank (RRF 降级)、MinerU + `pypdf` 兜底 |
| 安全与鉴权 | JWT Bearer、Argon2 (`pwdlib`)、滑动窗口限流、日配额熔断、Host 白名单 |
| 部署（2C2G） | 原生 Ubuntu 22.04 + PostgreSQL 16 + systemd (`MemoryMax=512M`) + Nginx；本地开发单容器 Compose |

---

## 项目结构

```text
.
├── agent-service/
│   ├── app/
│   │   ├── agents/          # 意图路由、保险顾问、闲聊与工具函数
│   │   ├── core/            # 配置（含 GuardSettings）、JWT、密码哈希、日志
│   │   ├── infra/           # PostgreSQL 连接池与 LangGraph Checkpointer
│   │   ├── middleware/      # Bearer 鉴权依赖与公网防盗刷守卫
│   │   ├── modules/         # product / user / chat_threads / chat 接口模块
│   │   ├── rag/             # pgvector 存储、BM25、Rerank/RRF、父子块检索与入库管线
│   │   └── scripts/         # 离线条款入库脚本 ingest_rag.py
│   ├── evals/               # 30 条检索评测集、消融脚本与评测报告
│   ├── tests/               # 防盗刷中间件自动化单元测试
│   └── data/kb/             # 本地条款 PDF（已被 .gitignore 忽略）
├── deploy/
│   ├── docker-compose.yml   # 本地开发用单容器 PostgreSQL + pgvector
│   ├── nginx/anxinbao.conf  # 生产 Nginx（限流、444 防反代、SSE 透传）
│   ├── postgres/
│   │   ├── init/            # 业务表、Agent 表、pgvector 向量表初始化 SQL
│   │   └── postgresql-2c2g.conf
│   └── systemd/anxinbao-agent.service
├── docs/
│   ├── architecture.md        # 业务旅程、系统总体架构、时序图与生命周期
│   ├── api-and-schema.md      # 单库 ER 图、表结构、数据字典与 HTTP/SSE 契约
│   ├── rag-and-eval.md        # 混合检索 RAG、设计权衡、消融分析与排障清单
│   ├── agent-workflow.md      # LangGraph 两级编排、意图路由与 SSE 流式交互
│   ├── security-and-deploy.md # 安全防护、防盗刷与 2C2G 原生部署验收
│   └── user-auth.md           # 前后端鉴权与用户隔离契约
├── frontend/                # React + Ant Design 前端（含 modular components/styles）
├── pyproject.toml           # Python 依赖定义
└── uv.lock                  # 依赖锁定文件
```

---

## 本地快速启动

> 仓库不包含任何保险条款 PDF、向量数据或真实 API 密钥；请按下方模板自行创建本地 `.env` 文件，切勿提交到公开仓库。

### 环境要求

- Python 3.10+ 与 [uv](https://docs.astral.sh/uv/)
- Node.js 20+ 与 npm
- Docker（仅用于本地快速拉起单容器 PostgreSQL + pgvector）
- DeepSeek 兼容对话模型 API Key、Embedding/Rerank API Key（如阿里云百炼）、可选 MinerU Token

### 1. 配置环境变量

创建 `deploy/.env`：

```dotenv
POSTGRES_DB=insurance
POSTGRES_USER=insurance
POSTGRES_PASSWORD=替换为你的数据库密码
POSTGRES_PORT=5432
# 如需国内镜像加速，可按需设置：
# POSTGRES_IMAGE=pgvector/pgvector:pg16
```

创建 `agent-service/.env`：

```dotenv
APP_NAME=AnxinBao
APP_HOST=127.0.0.1
APP_PORT=8001
APP_DEBUG=true
APP_ENABLE_DEMO_LOGIN=true

# JWT 签名密钥（请生成足够长的随机字符串）
JWT_SECRETE=替换为你的随机密钥

# 数据库（需与 deploy/.env 保持一致）
DB_HOST=127.0.0.1
DB_PORT=5432
DB_NAME=insurance
DB_USER=insurance
DB_PASSWORD=替换为你的数据库密码

# 对话模型（OpenAI 兼容接口）
DEEPSEEK_API_KEY=替换为你的对话模型密钥
CHAT_MODEL=deepseek-flash
BASE_URL=https://api.deepseek.com/v1

# 向量化、重排与 PDF 解析（以阿里云百炼为例）
EMBEDDING_API_KEY=替换为你的百炼密钥
EMBEDDING_MODEL=text-embedding-v4
EMBEDDING_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
EMBEDDING_DIM=1024

RERANK_API_KEY=替换为你的百炼密钥
RERANK_MODEL=qwen3-rerank
RERANK_API_URL=https://dashscope.aliyuncs.com/compatible-api/v1/reranks
RERANK_ON_FAILURE=rrf

# 可选：留空时自动降级本地 pypdf 解析
MINERU_TOKEN=

# 公网防盗刷守卫（可选，以下为内置默认值）
GUARD_CHAT_MAX_CHARS=500
GUARD_CHAT_IP_PER_MIN=8
GUARD_CHAT_USER_PER_MIN=10
GUARD_CHAT_DAILY_QUOTA=200
GUARD_CHAT_MAX_CONCURRENT=4
GUARD_AUTH_IP_PER_MIN=20
GUARD_ALLOWED_HOSTS=
GUARD_TRUST_PROXY=true
```

### 2. 启动单容器 PostgreSQL + pgvector

```powershell
docker compose --env-file deploy/.env -f deploy/docker-compose.yml up -d
```

首次启动会自动执行 `deploy/postgres/init/` 下的 3 个 SQL 脚本，建好业务表、示例产品、Agent 会话表以及 `child_chunks`（`vector(1024)` + HNSW 索引）。

### 3. 安装依赖并启动后端

```powershell
uv sync
Set-Location agent-service
# 通过 python -m app.main 启动（Windows 下自动启用 SelectorEventLoop 以兼容 psycopg）
uv run --project .. python -m app.main
```

- 健康检查：<http://127.0.0.1:8001/healthy>
- 接口文档（仅 `APP_DEBUG=true` 时开启）：<http://127.0.0.1:8001/docs>

### 4. 启动前端

另开终端：

```powershell
Set-Location frontend
npm ci
npm run dev
```

打开 <http://127.0.0.1:5173>。前端开发服务器默认代理 `/api` 到 `http://127.0.0.1:8001`；如需覆盖，复制 `frontend/.env.example` 为 `frontend/.env.local`。

---

## 条款入库、评测与测试

1. 将有权使用的保险条款 PDF 放入 `agent-service/data/kb/`，文件名需与 PostgreSQL `products.clause_name` 一致。
2. 执行离线解析与入库（按 `product_id` 单事务原子替换）：

```powershell
Set-Location agent-service
uv run --project .. python -m app.scripts.ingest_rag
```

3. 运行 30 条检索消融评测：

```powershell
uv run --project .. python -m evals.run_retrieval_eval
```

4. 运行全部后端单元测试（无需连接数据库或外部 API，当前 **18 项**全通过）：

```powershell
uv run --project .. python -m unittest discover -s tests -v
```

---

## 生产 2C2G 原生部署参考

在 2 核 2 GB 的 Ubuntu 22.04 服务器上，推荐**停用 Docker 引擎、采用宿主机原生服务**并配合 2 GB Swap：

1. **PostgreSQL 16 + pgvector**：引入 [`deploy/postgres/postgresql-2c2g.conf`](deploy/postgres/postgresql-2c2g.conf)（`listen_addresses = 'localhost'`、`shared_buffers = 128MB`、`work_mem = 4MB`），从本地 `pg_dump` 恢复已入库数据。
2. **FastAPI 单进程服务**：使用 [`deploy/systemd/anxinbao-agent.service`](deploy/systemd/anxinbao-agent.service)（单 worker、`MemoryMax=512M`、密钥文件最小权限隔离、`APP_DEBUG=false`、配置 `GUARD_ALLOWED_HOSTS`）。
3. **前端构建与 Nginx**：构建时可通过 `VITE_GITHUB_URL` 与 `VITE_DOCS_URL` 注入页脚互链；使用 [`deploy/nginx/anxinbao.conf`](deploy/nginx/anxinbao.conf) 配置 `default_server return 444` 防反代、`Origin` 校验、IP 限流与 SSE `proxy_buffering off`。
4. **防火墙与平台兜底**：遵循最小暴露原则，仅开放 Web 入口，管理端口按需收紧来源 IP，应用与数据库端口严禁暴露公网；模型平台仅保留小额余额并关闭自动续费。

---

## 主要 API

完整鉴权与用户隔离约定见 [`docs/user-auth.md`](docs/user-auth.md)。受保护接口均使用 `Authorization: Bearer <access_token>`。

| 方法 | 路径 | 鉴权 | 说明 |
| --- | --- | --- | --- |
| `GET` | `/healthy` | 公开 | 健康检查 |
| `GET` | `/api/v1/products` | 公开 | 查询产品列表（支持 `category` 筛选） |
| `POST` | `/api/v1/auth/register` | 公开（限流） | 注册账号 |
| `POST` | `/api/v1/auth/login` | 公开（限流） | 用户名密码登录 |
| `POST` | `/api/v1/auth/demo` | 公开（限流） | 一键体验演示账号登录 |
| `GET` | `/api/v1/auth/me` | Bearer | 查询当前登录用户 |
| `POST` | `/api/v1/chat-threads` | Bearer | 创建会话 |
| `GET` | `/api/v1/chat-threads` | Bearer | 查询本人会话列表 |
| `GET` | `/api/v1/chat-threads/{thread_id}/messages` | Bearer | 查询本人会话历史 |
| `PATCH` | `/api/v1/chat-threads/{thread_id}` | Bearer | 重命名本人会话 |
| `DELETE` | `/api/v1/chat-threads/{thread_id}` | Bearer | 删除本人会话 |
| `POST` | `/api/v1/chat` | Bearer（限流/熔断） | 发送提问并接收 SSE 流式回复 |

---

## 许可证与联系

- 本项目采用 [MIT License](LICENSE)，版权归 `LiangJun Ye` 所有。
- 项目交流与反馈：[`1541241510@qq.com`](mailto:1541241510@qq.com)
