# LangGraph 多工作流编排与 SSE 流式对话

本文说明「安心保」智能顾问的 LangGraph 主图编排、上下文感知意图路由、工具调用协议、会话状态持久化以及前端流式交互设计。

---

## 1. 两级控制与多工作流拆分原则

保险商城里的对话意图跨越多个边界：寒暄无需查库、条款问答需强绑定单品知识库、未来售后理赔需查个人保单状态。如果把所有规则和工具塞进单一超大 Prompt，会带来工具误选、边界模糊与提示词失控；反之若按接口数量滥拆 Agent，则会平白增加调度延迟。

本项目采用**两级控制架构**：
- **主图（`orchestrator.py`）**：负责确定性的业务流向分发与跨工作流状态转移（`active_workflow` / `previous_workflow`），不直接接触细粒度检索细节。
- **子 Agent / 子图**：在限定的工具集合与私有 State 内完成具体任务（例如保险顾问仅持有产品查询与条款检索工具，闲聊子图仅维护自身计数状态）。

## 2. 主图编排拓扑

![LangGraph 两级控制编排与五层状态隔离](images/06-langgraph-workflow.png)

核心实现：`agent-service/app/agents/orchestrator.py`

```mermaid
flowchart TD
    S([START]) --> R["route\n(route_node)"]
    R -->|"recommendation_plan"| ADV["recommendation_plan\n(保险顾问 Agent + 工具链)"]
    R -->|"chitchat"| CHI["chitchat\n(闲聊节点)"]
    R -->|"claim"| CLM["claim\n(理赔预留节点)"]
    R -->|"human_handoff"| HUM["human_handoff\n(转人工预留节点)"]
    R -->|"fallback"| FB["fallback\n(兜底节点)"]
    ADV --> E([END])
    CHI --> E
    CLM --> E
    HUM --> E
    FB --> E
```

使用 LangGraph `Command(update=..., goto=...)` 在单次节点执行内同步完成状态更新（`active_workflow` / `previous_workflow`）与条件分支路由，并绑定 `AsyncPostgresSaver` 按 `thread_id` 自动持久化消息与状态。

---

## 3. 两段式意图路由（零成本规则 + 防 JSON 泄露）

核心实现：`agent-service/app/agents/intent_router.py`

1. **第一段：正则精确寒暄匹配（`match_social_intent`）**：
   - 使用 `normalize_message` 去除空白与标点后，通过 `re.fullmatch` 匹配 `greeting`、`thanks`、`goodbye` 三类短语，命中时零模型成本直接返回固定回复。
   - 采用全串匹配（而非子串包含），避免将「你好，我想查达尔文 12 号」这类带业务诉求的消息误判为纯寒暄。
2. **第二段：上下文感知结构化路由**：
   - `find_previous_ai_message` 从历史消息逆序提取上一条非工具调用的 AI 文本回复，连同 `previous_workflow` 一并传给意图路由器，准确识别指代型追问（如「那它的免赔额呢？」「预算降到 2000 怎么办？」）。
   - 调用模型返回受 Pydantic 约束的 `RouteResult(intent, reason)`；遇到模型或解析异常时安全回落至 `fallback`。
3. **阻止内部结构化输出泄露到 SSE**：路由器使用 `with_structured_output(...)` 生成意图 JSON，若不加过滤会被外层 `astream_events` 当作普通模型输出推送到前端气泡中。代码显式附加：
   ```python
   .with_config({"tags": ["nostream"]})
   ```
   确保只有面向用户的最终回复进入 SSE 流。

---

## 4. State 分层、子图隔离与资源边界

| 对象 / 字段 | 定义位置 | 作用范围与生命周期 |
| --- | --- | --- |
| `InsuranceAgentState` | `app/agents/schemas.py` | 主图共享状态：`messages`、`active_workflow`、`previous_workflow`、`additional_info`（自定义累加 reducer `merge_additional_info`，按 `AIMessage.id` 存储条款引用原文）；持久化至 Checkpointer |
| `ChitchatState` | `app/agents/chitchat.py` | 闲聊子图私有状态：扩展 `chitchat_count`（`MAX_COUNT=3`）；子图编译 `checkpointer=True` 按 `thread_id` 隔离，当 `previous_workflow != "chitchat"` 时清零重置 |
| `config.configurable.thread_id` | `app/modules/chat/service.py` | 定位本次请求对应的会话检查点；不同会话互相隔离 |
| `CurrentUser` | `app/middleware/auth.py` | 请求级服务端鉴权身份，用于校验 `chat_threads` 归属 |
| `app.state.agent` | `app/main.py` | FastAPI 应用级共享只读 Graph 实例，不含任何单用户状态 |

> **会话目录与 Checkpointer 的分工**：`chat_threads` 表保存标题、用户归属与更新时间，供侧边栏管理；Checkpointer 保存完整消息与工作流状态。删除会话时（`ChatThreadService.delete`），先校验归属，再调用 `await agent.checkpointer.adelete_thread(thread_id)` 清理状态，最后删除 `chat_threads` 记录。

---

## 5. 保险顾问工具链与防幻觉约束

核心实现：`agent-service/app/agents/insurance_advisor.py`、`agent-service/app/agents/tools.py`

系统提供两个核心工具：

| 工具名 | 参数 | 作用 |
| --- | --- | --- |
| `query_candidate_products` | `categories`, `premium_min`, `limit_per_category` | 从 PostgreSQL `products` 表查询真实在售产品列表与 `product_id` |
| `retrieve_insurance_clause` | `query`, `k`, `product_id` | 按指定 `product_id` 强过滤执行父子块混合检索，返回 `section_path` 与完整条款原文 |

**两项关键 Prompt 与工具约束**：
1. **禁止猜测 `product_id`**：实测中若提示词约束不严，模型可能把「达尔文 **12** 号」误猜为 `product_id=12`（实际为另一款产品）。现强制要求**先调用 `query_candidate_products` 获取准确 `product_id`，再调用 `retrieve_insurance_clause`**。
2. **边界诚实拒答**：对于检索原文中未见约定的问题（如「外星人绑架能否理赔」），要求明确回答「条款中未见相关约定，不在理赔范围内」，禁止编造保障承诺。

---

## 6. 会话持久化与 SSE 流式交互闭环

![AI 智能顾问条款核验实拍效果（零英文工具旁白）](images/02-advisor-qa.png)

### 后端流式推送（`app/modules/chat/service.py`、`router.py`）
- 调用 `self.agent.astream(..., stream_mode=["messages", "custom"], subgraphs=True)` 异步消费消息流与工具自定义事件流。
- 过滤 `nostream` 标签与含 `tool_calls`/`tool_call_chunks` 的中间英文工具调用旁白，仅向外推送纯净中文回复（`event="message"`）、检索实时进度提示（`event="status"`）与原生字典编码的条款引用包（`event="additional_info"`），结束后发送 `event="done"`（`data="END"`）。
- 流结束后优先读取 Checkpointer 持久化的最终 `AIMessage.id`，并将本轮 `clause_sources` 通过 `aupdate_state` 写入 `additional_info` 字段，确保刷新页面后历史引用仍完整可点。
- 路由层在开始推送 SSE 响应之前先执行 `CurrentUser` 鉴权与 `guard_chat_request` 校验，并用 `try ... finally: await release_slot()` 保证客户端中途断开时立即释放并发槽。

### 前端流式消费与体验优化（`frontend/src/api.ts`、`AdvisorPage.tsx`、`ClauseSourceDrawer.tsx`）
- 因对话接口使用 `POST` JSON 请求体与 `Authorization: Bearer` 请求头，前端通过 `fetch` 读取流式响应（非原生 `EventSource`）。
- **实时进度提示与引用原文抽屉**：收到 `event: status` 时展示轻量加载状态并在首字到达后清除；收到 `event: additional_info` 后渲染行内 `[1]` 徽标与底部精简胶囊（去 `.pdf` 后缀 + 章节末级名），点击打开右侧「条款引用原文」抽屉并自动高亮最相关条款段落。
- **安全排版**：`MarkdownMessage.tsx` 将条款原文中的 `<sup>`、`<sub>` 与 `<br>` 解析为原生 JSX 元素，不使用 `dangerouslySetInnerHTML`。
- **可控中断**：`streamChat` 接受 `AbortSignal`，流式生成期间发送按钮切换为「**停止**」按钮，点击后中止请求并保留已生成文本，不触发错误弹窗。
- **渲染性能**：消息项使用 `React.memo`（`ChatMessageItem.tsx`）避免每个 token 到达时重绘整个对话列表。
- **智能滚动**：检测用户与底部距离（阈值 `110px`），用户上翻阅读历史时停止强制拉回底部。
- **自动会话标题持久化**：新建会话发送首条消息时，自动截取前 20 字更新侧边栏并异步调用 `PATCH /api/v1/chat-threads/{thread_id}` 落库。
- **商城 → 顾问无缝预填**：产品详情弹窗与首页快捷问题均通过 `/advisor?q=...` 跳转预填，未登录时经 `returnTo` 参数完整保留并在一键体验演示登录后自动填入输入框。

---

## 7. 架构预留扩展说明

主图中已为后续业务演进预留以下槽位（当前未接入写库副作用或售后查询工具）：
- **`claim` / `human_handoff` / `fallback` 引导节点**：当前已返回礼貌、清晰的中文能力边界与引导提示（如引导查询理赔条件、等待期、免责条款），后续可结合数据库已预置的 `policies` / `claims` 表接入个人理赔查询工具与工单转交逻辑。
- **方案确认 `interrupt` 扩展**：条款引用原文卡片已完成流式推送与历史持久化，后续如需支持方案落库前人工确认，可沿同一主图扩展 `interrupt` 暂停恢复机制。
