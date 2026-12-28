# 数据模型与 API 接口契约

本文档给出「安心保」当前线上实现的 **PostgreSQL 16 + pgvector** 单库数据模型、数据字典、全量 HTTP / SSE 接口契约以及统一错误响应规范。所有字段与路径均与后端源码（`agent-service/app/` 及 `deploy/postgres/init/`）保持严格一致。

> **说明**：当前已上线版本聚焦「**保险商城浏览 + 鉴权与会话管理 + 条款级 AI 智能顾问**」核心闭环。初始化脚本中同时预置了面向保费试算、方案、订单、保单与理赔的扩展表结构，本文档明确区分「**核心活跃表**」与「**预置业务扩展表**」。

---

## 1. 单库数据模型与 ER 关系

所有业务数据、条款父子块与 LangGraph 检查点均收敛在同一个 PostgreSQL 16 实例中，通过**表域隔离 + 独立异步连接池**解耦职责：

```mermaid
erDiagram
    users ||--o{ chat_threads : "owns (user_id)"
    products ||--o{ parent_chunks : "has clauses"
    products ||--o{ child_chunks : "scopes vector search"
    parent_chunks ||--o{ child_chunks : "parent_id"

    users {
        bigint id PK
        varchar username UK
        varchar email UK
        varchar password_hash
        varchar display_name
        varchar status
        timestamptz created_at
        timestamptz updated_at
    }

    products {
        bigint id PK
        varchar name
        varchar clause_name
        varchar category
        varchar insurer
        numeric min_premium
        numeric max_premium
        varchar target_group
        text_array highlights
        varchar status
    }

    chat_threads {
        uuid id PK "LangGraph thread_id"
        bigint user_id FK
        varchar title
        timestamptz created_at
        timestamptz updated_at
    }

    parent_chunks {
        uuid id PK
        bigint product_id FK
        varchar clause_name
        text_array section_path
        text content
        timestamptz created_at
    }

    child_chunks {
        bigserial id PK
        bigint product_id FK
        uuid parent_id FK
        text content
        vector_1024 embedding
        timestamptz created_at
    }
```

### 1.1 核心活跃表结构

初始化脚本：`deploy/postgres/init/01-init-biz-schema.sql`、`02-init-agent-schema.sql`、`03-init-vector-schema.sql`。

#### `users`（用户账户）
| 列名 | 类型 | 约束 / 默认值 | 说明 |
| --- | --- | --- | --- |
| `id` | `BIGSERIAL` | `PRIMARY KEY` | 用户主键，写入 JWT `sub` |
| `username` | `VARCHAR(80)` | `NOT NULL UNIQUE` | 登录用户名 |
| `email` | `VARCHAR(160)` | `NOT NULL UNIQUE` | 用户邮箱 |
| `password_hash` | `VARCHAR(255)` | `NOT NULL` | Argon2 密码哈希（演示账号使用不可登录占位哈希） |
| `display_name` | `VARCHAR(100)` | 可空 | 页面展示昵称（API 输出别名 `displayName`） |
| `status` | `VARCHAR(30)` | `NOT NULL DEFAULT 'active'` | 账户状态 |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | `DEFAULT CURRENT_TIMESTAMP` | 创建与更新时间 |

#### `products`（保险产品）
| 列名 | 类型 | 约束 / 默认值 | 说明 |
| --- | --- | --- | --- |
| `id` | `BIGSERIAL` | `PRIMARY KEY` | 产品主键（当前种子数据 `1–12`） |
| `name` | `VARCHAR(200)` | `NOT NULL` | 商城展示名称 |
| `clause_name` | `VARCHAR(300)` | `NOT NULL` | 主条款 PDF 文件名（离线入库匹配键） |
| `category` | `VARCHAR(50)` | `CHECK IN ('medical','critical_illness','accident','life')` | 险种分类 |
| `insurer` | `VARCHAR(120)` | `NOT NULL` | 承保保险公司 |
| `image_url` / `description` | `TEXT` | 可空 | 封面图与产品简介 |
| `min_premium` / `max_premium` | `DECIMAL(14,2)` | 可空 | 年缴参考保费区间 |
| `target_group` | `VARCHAR(300)` | 可空 | 适用人群与职业类别说明 |
| `highlights` | `TEXT[]` | 可空 | 产品亮点标签数组 |
| `status` | `VARCHAR(30)` | `NOT NULL DEFAULT 'active'` | 上架状态 |

关键索引：`idx_products_category(category)`、`idx_products_status(status)`。

#### `chat_threads`（会话目录元数据）
| 列名 | 类型 | 约束 / 默认值 | 说明 |
| --- | --- | --- | --- |
| `id` | `UUID` | `PRIMARY KEY` | 会话主键，同时作为 LangGraph `thread_id` |
| `user_id` | `BIGINT` | `NOT NULL` | 所属用户 ID（从 JWT 解析） |
| `title` | `VARCHAR(200)` | `NOT NULL DEFAULT '新会话'` | 侧边栏展示标题 |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | `DEFAULT CURRENT_TIMESTAMP` | 创建与最后更新时间 |

关键索引：`idx_chat_threads_user_updated(user_id, updated_at DESC)`。

#### `parent_chunks`（完整条款父段落）
| 列名 | 类型 | 约束 / 默认值 | 说明 |
| --- | --- | --- | --- |
| `id` | `UUID` | `PRIMARY KEY` | 父块主键（切分阶段预生成 UUID） |
| `product_id` | `BIGINT` | `NOT NULL` | 关联保险产品主键 |
| `clause_name` | `VARCHAR(300)` | `NOT NULL` | 主条款文件名，便于引用展示无需回表 |
| `section_path` | `TEXT[]` | `NOT NULL DEFAULT '{}'` | Markdown `h1–h4` 标题层级路径 |
| `content` | `TEXT` | `NOT NULL` | 完整条款段落正文（回传 LLM 作答依据） |
| `created_at` | `TIMESTAMPTZ` | `DEFAULT CURRENT_TIMESTAMP` | 入库时间 |

关键索引：`idx_parent_chunks_product(product_id)`。

#### `child_chunks`（检索用子块与向量）
| 列名 | 类型 | 约束 / 默认值 | 说明 |
| --- | --- | --- | --- |
| `id` | `BIGSERIAL` | `PRIMARY KEY` | 子块自增主键 |
| `product_id` | `BIGINT` | `NOT NULL` | 检索前置强过滤键（防跨产品串台） |
| `parent_id` | `UUID` | `NOT NULL` | 关联 `parent_chunks.id` |
| `content` | `TEXT` | `NOT NULL` | 带 `section_path` 前缀的子块文本（兼供 BM25 索引） |
| `embedding` | `vector(1024)` | `NOT NULL` | 1024 维稠密向量（`text-embedding-v4`） |
| `created_at` | `TIMESTAMPTZ` | `DEFAULT CURRENT_TIMESTAMP` | 入库时间 |

关键索引：
- `idx_child_chunks_product(product_id)`（B-Tree 前置过滤）
- `idx_child_chunks_embedding_hnsw`（`USING hnsw (embedding vector_cosine_ops)` 余弦近邻索引）

> **LangGraph Checkpointer 表**：由 `AsyncPostgresSaver.setup()` 在服务启动阶段自动维护（`checkpoints`、`checkpoint_blobs`、`checkpoint_writes` 等），按 `thread_id` 存储多轮消息与工作流状态。

### 1.2 预置业务扩展表（Schema 已就绪，接口按需扩展）

`01-init-biz-schema.sql` 中同时定义了以下面向商城交易与售后的表结构，便于后续迭代直接接入，无需重构主库：

| 业务域 | 表名 | 扩展用途 |
| --- | --- | --- |
| 费率与试算 | `rate_table_files`、`rate_plans`、`rate_table_items`、`product_pricing_schemas`、`insurer_api_adapters`、`product_pricing_bindings`、`premium_quotes` | 动态试算表单 Schema、适配器映射与试算结果快照 |
| 保险方案 | `insurance_plans`、`insurance_plan_items` | 用户保存的产品组合方案及单品优先级/预算 |
| 交易与售后 | `orders`、`policies`、`claims` | 幂等订单创建、承保保单与理赔进度查询 |

### 1.3 为什么三类数据同库但职责严格隔离？

| 数据类别 | 存储位置 | 读写特征与隔离理由 |
| --- | --- | --- |
| **业务事实**（产品、用户、会话目录） | `products`、`users`、`chat_threads` | 强调精确查询、唯一约束、归属校验与事务一致性，不能依赖语义相似度 |
| **条款知识依据**（父块与子块向量） | `parent_chunks`、`child_chunks` | 强调 `product_id` 范围过滤、余弦近邻与关键词混合召回，离线原子替换 |
| **会话执行状态**（消息历史、工作流字段） | LangGraph Checkpointer | 面向 `thread_id` 序列化状态快照，支持多轮上下文延续与子图私有状态隔离 |

---

## 2. 核心数据字典

| 字段 | 合法值 | 含义 |
| --- | --- | --- |
| `products.category` | `medical` / `critical_illness` / `accident` / `life` | 医疗险 / 重疾险 / 意外险 / 寿险 |
| `users.status` | `active` | 账户可用状态 |
| `Intent`（Agent 路由） | `recommendation_plan` / `chitchat` / `claim` / `human_handoff` / `fallback` | 保险咨询与条款问答 / 闲聊 / 理赔（预留） / 转人工（预留） / 兜底 |

---

## 3. HTTP API 与 SSE 接口全量清单

除特别说明外，受保护接口均需携带请求头 `Authorization: Bearer <access_token>`。生产环境（`APP_DEBUG=false`）默认关闭 `/docs`、`/redoc` 与 `/openapi.json`。

| 模块 | 方法 | 路径 | 鉴权 | 限流 / 守卫 | 说明 |
| --- | --- | --- | --- | --- | --- |
| 系统 | `GET` | `/healthy` | 公开 | 无 | 健康检查，返回 `{"status": "ok"}` |
| 产品 | `GET` | `/api/v1/products` | 公开 | Nginx `60r/m` | 查询在售产品列表，可选 Query `category` |
| 产品 | `GET` | `/api/v1/products/candidates` | 公开 | Nginx `60r/m` | 按 `categories`（必填多值）、`premium_min`、`limit_per_category` 筛选候选 |
| 认证 | `POST` | `/api/v1/auth/register` | 公开 | `guard_auth_request` | 注册新账号（成功返回 `201`） |
| 认证 | `POST` | `/api/v1/auth/login` | 公开 | `guard_auth_request` | 用户名密码登录，签发 JWT |
| 认证 | `POST` | `/api/v1/auth/demo` | 公开 | `guard_auth_request` | 一键体验演示账号登录（受 `APP_ENABLE_DEMO_LOGIN` 控制） |
| 认证 | `GET` | `/api/v1/auth/me` | Bearer | Nginx `60r/m` | 获取当前登录用户信息 |
| 会话 | `POST` | `/api/v1/chat-threads` | Bearer | Nginx `60r/m` | 新建会话 |
| 会话 | `GET` | `/api/v1/chat-threads` | Bearer | Nginx `60r/m` | 查询当前用户会话列表（按更新时间倒序） |
| 会话 | `PATCH` | `/api/v1/chat-threads/{thread_id}` | Bearer | Nginx `60r/m` | 重命名本人会话 |
| 会话 | `DELETE` | `/api/v1/chat-threads/{thread_id}` | Bearer | Nginx `60r/m` | 删除本人会话及对应 Checkpointer 状态（`204`） |
| 会话 | `GET` | `/api/v1/chat-threads/{thread_id}/messages` | Bearer | Nginx `60r/m` | 查询本人会话的历史可见消息 |
| 对话 | `POST` | `/api/v1/chat` | Bearer | `guard_chat_request` | 发送问题并以 **SSE** 流式返回回复 |

---

### 3.1 关键接口示例

#### `POST /api/v1/auth/register`（注册）
请求体（`displayName` 支持驼峰别名输入）：
```json
{
  "username": "alice",
  "email": "alice@example.com",
  "password": "your-password-here",
  "displayName": "Alice"
}
```
响应 `201 Created`：
```json
{
  "id": 2,
  "username": "alice",
  "email": "alice@example.com",
  "displayName": "Alice"
}
```

#### `POST /api/v1/auth/login` 与 `POST /api/v1/auth/demo`（签发令牌）
`/login` 请求体为 `{"username": "...", "password": "..."}`，`/demo` 无需请求体。  
响应 `200 OK`：
```json
{
  "access_token": "<JWT>",
  "token_type": "bearer",
  "expires_in": 1800,
  "user": {
    "id": 1,
    "username": "demo",
    "email": "demo@example.com",
    "displayName": "演示用户"
  }
}
```

#### `GET /api/v1/products?category=critical_illness`
响应 `200 OK`（数组元素与 `ProductResponse` 严格一致，可空字段允许 `null`）：
```json
[
  {
    "id": 2,
    "name": "达尔文12号重大疾病保险",
    "clause_name": "复星联合优选K重疾险(达尔文12号)条款.pdf",
    "category": "critical_illness",
    "insurer": "复星联合健康保险",
    "image_url": "https://...",
    "description": "120种重疾+30种中症+45种轻症，可选多项责任。",
    "min_premium": "561.00",
    "max_premium": "4815.00",
    "target_group": "28天-35周岁（1-4类职业）",
    "highlights": ["120种重疾", "中轻症保障", "可选责任丰富"],
    "status": "active"
  }
]
```

#### `POST /api/v1/chat-threads` / `PATCH /api/v1/chat-threads/{thread_id}`
请求体（`title` 自动 `strip()`，长度 `1–200`）：
```json
{ "title": "达尔文12号等待期咨询" }
```
响应 `200 OK`：
```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "title": "达尔文12号等待期咨询",
  "created_at": "2026-12-25T10:00:00Z",
  "updated_at": "2026-12-25T10:00:00Z"
}
```

#### `GET /api/v1/chat-threads/{thread_id}/messages`
响应 `200 OK`（仅暴露 `HumanMessage` 与非空 `AIMessage` 文本，过滤 `ToolMessage` 与内部调度事件；含条款引用时附带 `additional_info.clause_sources`，兼容旧检查点返回 `null`）：
```json
{
  "thread_id": "550e8400-e29b-41d4-a716-446655440000",
  "messages": [
    { "role": "user", "content": "达尔文12号重大疾病保险的等待期是多久？", "additional_info": null },
    {
      "role": "assistant",
      "content": "根据合同条款约定，本合同的等待期为 180 日 [ref-804320]……",
      "additional_info": {
        "clause_sources": [
          {
            "source_id": "ref-804320",
            "product_id": 2,
            "clause_name": "复星联合优选K重疾险(达尔文12号)条款.pdf",
            "section_path": ["复星联合优选 K 重大疾病保险（互联网）条款", "2.3.1 等待期"],
            "content": "……"
          }
        ]
      }
    }
  ]
}
```

#### `POST /api/v1/chat`（SSE 流式对话）
因需要携带 `POST` JSON 请求体与 `Authorization` 请求头，前端通过 `fetch` 消费响应流（支持传入 `AbortSignal` 随时中断），而非原生 `EventSource`。

请求体（平铺 JSON）：
```json
{
  "thread_id": "550e8400-e29b-41d4-a716-446655440000",
  "message": "达尔文12号重大疾病保险的等待期是多久？"
}
```

响应头 `Content-Type: text/event-stream; charset=utf-8`，事件帧格式（`additional_info` 为原生单层 JSON 对象）：
```text
event: status
data: "正在查询商城在售产品..."

event: status
data: "正在检索并重排保险条款原文..."

event: additional_info
data: {"clause_sources":[{"source_id":"ref-804320","product_id":2,"clause_name":"复星联合优选K重疾险(达尔文12号)条款.pdf","section_path":["复星联合优选 K 重大疾病保险（互联网）条款","2.3.1 等待期"],"content":"……"}]}

event: message
data: 根据合同条款约定，

event: message
data: 本合同的等待期为 180 日 [ref-804320]……

event: done
data: END
```

> **参数对齐说明**：后端依赖 `guard_chat_request` 与路由函数 `chat` 均使用参数名 `request: ChatRequest`，确保 FastAPI 解析为平铺单层 JSON Body，同时保证 JWT 鉴权、字数限制、滑窗限流、日配额与并发槽申请均在 **SSE 响应头发出之前**完成。

---

## 4. 统一错误处理与 HTTP 状态码

后端存在两类标准错误信封：
- 全局异常处理器捕获 `ApplicationError`（如会话归属错误）：返回 `{"code": "<ERROR_CODE>", "message": "<中文提示>"}`
- 路由显式抛出或中间件/守卫触发的 `HTTPException`（如认证错误、限流熔断）：返回 `{"detail": "<中文提示>"}`
- 中间件非法 `Host` 校验：返回 `{"code": "FORBIDDEN_HOST", "message": "非法访问来源"}`

| 状态码 | 场景 / 错误码 | 触发来源 |
| --- | --- | --- |
| `400` | `CHAT_THREAD_NOT_FOUND` | 会话不存在或不属于当前登录用户 |
| `400` | 提问为空或超过 `GUARD_CHAT_MAX_CHARS`（默认 `500`） | `guard.py` |
| `401` | 未携带/过期/无效 Bearer Token；用户名或密码错误 | `middleware/auth.py`、`user/router.py` |
| `403` | `DEMO_DISABLED`（关闭演示登录）；`FORBIDDEN_HOST`（非法 `Host`）；跨站 `Origin` 调 `/api/v1/chat` | `user/router.py`、`main.py`、Nginx |
| `409` | 用户名或邮箱已存在（`USER_CONFLICT`） | `user/router.py` |
| `422` | Pydantic 请求参数/UUID 格式校验失败 | FastAPI |
| `429` | IP/用户每分钟滑窗超限，或全站 UTC+8 日配额熔断（`200/日`） | `guard.py`、Nginx |
| `503` | SSE 并发对话达到上限（默认 `4` 路） | `guard.py` |

---

## 5. 相关文档

- 系统总体架构：[`architecture.md`](architecture.md)
- 条款检索与消融评测：[`rag-and-eval.md`](rag-and-eval.md)
- LangGraph 编排与流式交互：[`agent-workflow.md`](agent-workflow.md)
- 安全隔离与 2C2G 部署：[`security-and-deploy.md`](security-and-deploy.md)
- 登录鉴权契约：[`user-auth.md`](user-auth.md)
