# 安全隔离、公网防盗刷与 2C2G 原生部署指南

本文档说明「安心保」面向公网 IP 直接开放时的四层纵深防护体系、自动化守卫单元测试，以及 Ubuntu 22.04（2 核 2 GB）原生无 Docker 部署流程。

---

## 1. 四层纵深防御架构

| 防护层 | 关键措施 | 对应文件 / 位置 |
| --- | --- | --- |
| **边缘层（Nginx）** | `default_server return 444` 断开非法 `Host` / 恶意反代；`/api/v1/chat` 校验同源 `Origin`；按 IP 限流（chat `10r/m`、auth `20r/m`、api `60r/m`）与连接数限制（`10/IP`）；`server_tokens off`；禁用隐藏文件（`/.env`、`/.git` 返回 `403`）；`client_max_body_size 1m` | `deploy/nginx/anxinbao.conf` |
| **应用守卫层（FastAPI）** | 单条提问 `500` 字符上限；有界内存 IP/用户双滑动窗口限流；全站 UTC+8 日配额熔断（`200/日`）；SSE 最大并发控制（`4` 路，`try...finally` 必释放）；仅对 loopback 对端信任 `X-Real-IP` / `X-Forwarded-For` 防伪造；`Host` 白名单（`403`）；生产环境（`APP_DEBUG=false`）关闭 `/docs` 与 `/openapi.json`；安全响应头 | `app/middleware/guard.py`、`app/core/config.py`、`app/main.py` |
| **数据与权限层** | 标准 JWT Bearer 鉴权 + Argon2 密码哈希；所有会话操作强校验 `user_id` 归属；演示入口 `/api/v1/auth/demo` 使用不可通过密码直登的哈希；数据库仅本机回环监听（不暴露公网）；后端密钥文件按最小权限隔离；前端产物零后端密钥 | `app/middleware/auth.py`、`docs/user-auth.md`、`deploy/postgres/postgresql-2c2g.conf` |
| **平台与网络层** | 云防火墙遵循最小暴露原则，仅开放 Web 入口，管理端口按需收紧来源 IP，应用与数据库端口严禁暴露公网；模型平台（DeepSeek / 阿里云百炼）仅保留小额余额、关闭自动续费并开启预警 | 云控制台 |

---

## 2. 应用层守卫配置参数（`GuardSettings`）

所有参数均有安全默认值，可通过 `agent-service/.env` 按需覆盖：

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `GUARD_CHAT_MAX_CHARS` | `500` | 单条提问最大字符数（与前端 `ChatComposer.tsx` 同步） |
| `GUARD_CHAT_IP_PER_MIN` | `8` | 单 IP 每分钟对话上限 |
| `GUARD_CHAT_USER_PER_MIN` | `10` | 单用户每分钟对话上限（防轮换 IP 刷号） |
| `GUARD_CHAT_DAILY_QUOTA` | `200` | 全站每日对话熔断上限（UTC+8 00:00 自动重置） |
| `GUARD_CHAT_MAX_CONCURRENT` | `4` | 同时进行的 SSE 流式对话最大并发数（超限返回 `503`） |
| `GUARD_AUTH_IP_PER_MIN` | `20` | 单 IP 每分钟认证请求上限（`/register`、`/login`、`/demo`） |
| `GUARD_ALLOWED_HOSTS` | `""` | 线上必填公网 IP/域名（如 `<YOUR_SERVER_IP>,127.0.0.1,localhost`） |
| `GUARD_TRUST_PROXY` | `true` | 仅当连接对端为 `127.0.0.1`/`::1`/`localhost` 时解析代理头 |

### 设计细节说明
- **有界滑窗防内存增长**：`SlidingWindowLimiter` 限制最大追踪键数量并定期清理过期桶，防止随机 IP 扫描打爆 2C2G 内存。
- **FastAPI 请求体参数对齐**：`guard_chat_request` 依赖与路由 `chat` 函数统一使用参数名 `request: ChatRequest`，确保 FastAPI 正确解析单层 JSON 请求体，同时保证鉴权与全部防盗刷校验严格在 **SSE 响应头发出之前**完成。

---

## 3. 自动化单元测试（18 项）

位于 `agent-service/tests/`（无需连接数据库或外部 API，共 **18 项测试**）：

- **`test_guard.py`（10 项）**：空消息/超长拦截、单 IP 滑窗限流、单用户跨 IP 限流、全站日配额熔断与 UTC+8 跨日重置、最大并发与槽位释放、认证防爆破限流、防伪造代理头、`Host` 白名单、ASGI 中间件安全响应头、真实 `/api/v1/chat` 平铺 Body 与 SSE 回归。
- **`test_citations.py`（4 项）**：`merge_additional_info` 累加隔离、`status` + `additional_info` + 英文旁白过滤 + 持久化、FastAPI `EventSourceResponse` ASGI 线路级单层 JSON 编码与 Checkpointer 最终消息 ID 优先校验、历史消息引用恢复与旧检查点兼容。
- **`test_orchestrator.py`（4 项）**：规则寒暄识别、`claim`/`human_handoff`/`fallback` 礼貌非空引导回复、`find_previous_ai_message` 过滤工具调用、`ChitChatWorkflow` 计数重置与 `MAX_COUNT=3` 上限拦截。

运行方式：

```powershell
Set-Location agent-service
uv run --project .. python -m unittest discover -s tests -v
```

---

## 4. Ubuntu 22.04（2C2G）原生部署步骤

1. **基础环境与 Swap**：确认至少 **2 GB Swap**，停用无关服务与容器引擎，安装 `postgresql-16`、`postgresql-16-pgvector`、`nginx`、`python3-venv`、`python3-pip`。
2. **PostgreSQL 调优与数据恢复**：
   - 将 `deploy/postgres/postgresql-2c2g.conf` 复制到 `/etc/postgresql/16/main/conf.d/99-anxinbao-2c2g.conf` 并重启 `postgresql`。
   - 创建业务角色与数据库，导入本地离线生成的 `pg_dump` 快照（含 12 款产品、`1,004` 父块、`1,625` 子块与 HNSW 索引），授权并清理临时快照文件。
3. **后端服务**：
   - 准备 `<APP_DIR>/agent-service/.env`（最小读写权限），设置 `APP_DEBUG=false`、`DB_HOST=127.0.0.1`、`GUARD_ALLOWED_HOSTS=<YOUR_SERVER_IP>,127.0.0.1,localhost`。
   - 执行 `uv sync --frozen --no-dev` 安装生产依赖。
   - 启用 `deploy/systemd/anxinbao-agent.service`（单 worker、`MemoryHigh=420M`、`MemoryMax=512M`），通过本机回环地址校验 `/healthy` 返回 `{"status":"ok"}`。
4. **前端与 Nginx**：
   - 构建前端（按需注入 `VITE_GITHUB_URL` 与 `VITE_DOCS_URL`），部署 `frontend/dist` 至静态站点目录 `<WEB_ROOT>/dist`。
   - 复制 `deploy/nginx/anxinbao.conf` 至 `/etc/nginx/sites-available/anxinbao.conf`，替换 `YOUR_SERVER_IP` 并启用站点，执行 `nginx -t && systemctl reload nginx`。
5. **线上 2C2G 实测资源与调优参数对照**：

![30 条检索消融评测与线上 2C2G 内存实测](images/07-eval-and-memory-chart.png)

| 组件 / 指标 | 关键调优参数 | 线上实测占用 |
| --- | --- | ---: |
| FastAPI 后端（`uvicorn` 单进程） | `--workers 1 --no-access-log`、`MemoryHigh=420M`、`MemoryMax=512M`、`NoNewPrivileges=true` | `~181.5 MiB` |
| PostgreSQL 16 + pgvector | `listen_addresses='localhost'`、`max_connections=30`、`shared_buffers=128MB`、`effective_cache_size=384MB`、`work_mem=4MB` | `~107 MiB` |
| Nginx | 静态托管 + 反向代理 + IP 限流 + `default_server return 444` | `~33 MiB` |
| **整机总已用内存（含 OS）** | 配置 **2 GB Swap** 安全气囊 | **`410 MiB / 1.6 GiB`**（可用 `978 MiB`，Swap `0B` 已用） |
| 磁盘占用 | 含数据库、依赖环境与前端静态产物 | `7.8G / 40G`（可用 `30G`） |

6. **上线验收检查与复用命令**：
   - 将下方 `<YOUR_SERVER_IP>` 替换为实际公网 IP 执行验证：

```bash
# 1. 首页安全头与健康检查（预期 200 + nosniff + DENY）
curl -sI http://<YOUR_SERVER_IP>/ | grep -iE 'HTTP/|X-Content-Type-Options|X-Frame-Options'
curl -s -o /dev/null -w "%{http_code}\n" http://<YOUR_SERVER_IP>/healthy

# 2. 产品列表（12 条）与一键演示登录（预期 200）
curl -s http://<YOUR_SERVER_IP>/api/v1/products | python3 -c "import sys,json; print(len(json.load(sys.stdin)))"
curl -s -X POST http://<YOUR_SERVER_IP>/api/v1/auth/demo -w "\nHTTP %{http_code}\n"

# 3. 隐藏文件拦截（预期 403）
curl -s -o /dev/null -w "%{http_code}\n" http://<YOUR_SERVER_IP>/.env

# 4. 伪造 Host 反代拦截（预期 Nginx 444 空响应断开）
curl -s -H "Host: evil-proxy.example" -o /dev/null -w "%{http_code}\n" http://<YOUR_SERVER_IP>/ || echo "closed(444)"

# 5. 跨站 Origin 调 /api/v1/chat 拦截（预期 403）
curl -s -o /dev/null -w "%{http_code}\n" -X POST http://<YOUR_SERVER_IP>/api/v1/chat \
  -H "Origin: https://evil.example" -H "Content-Type: application/json" -d '{}'

# 6. 在服务器本机校验生产关闭 Swagger / OpenAPI（预期均 404）
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:<APP_PORT>/docs
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:<APP_PORT>/openapi.json
```

   - **浏览器端到端核验**：真实 SSE 提问返回准确条款依据，无依据问题明确拒答，浏览器控制台零报错、零 `4xx/5xx`。
