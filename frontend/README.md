# frontend

React 18 + TypeScript + Vite 6 + Ant Design 5 保险商城与 AI 智能顾问前端。

已接入完整 JWT Bearer 登录/注册/身份验证、一键体验演示账号登录、产品即时搜索、流式对话中断与移动端适配。

## 登录与鉴权接口

登录弹窗及 `/login`、`/register` 页面共用表单（支持顶部「一键体验演示账号」免注册进入）。注册成功后回到登录表单，不自动登录。

- `POST /api/v1/auth/login`：JSON 请求 `{ username, password }`；返回 `{ access_token, token_type, expires_in, user }`，`token_type` 为 `bearer`。
- `POST /api/v1/auth/demo`：无需参数，直接返回演示用户的标准登录响应（受后端 `APP_ENABLE_DEMO_LOGIN` 控制）。
- `POST /api/v1/auth/register`：JSON 请求 `{ username, password, email, displayName? }`；成功返回 JSON 对象或 `204`。确认密码仅在前端校验。
- `GET /api/v1/auth/me`：携带 `Authorization: Bearer <access_token>`；直接返回 `{ id, username, email, displayName }`，不包裹 `user` 或 `data`。
- 错误返回非 2xx 状态及 `{ message }` 或 `{ detail }`；无效或过期凭证返回 `401`。

进入 `/advisor`、`/apply` 前先通过 `/auth/me` 验证身份；聊天（含 SSE）和会话管理统一携带 Bearer 凭证，不再发送 `x-user-id`。

## 本地运行与构建

```powershell
npm ci
npm run dev
```

访问 <http://127.0.0.1:5173>。生产构建：

```powershell
npm run build
```

## 环境变量配置

复制 `.env.example` 为 `.env.local` 按需配置：

- `VITE_BACKEND_HOST` / `VITE_BACKEND_PORT`：本地开发代理目标，默认 `127.0.0.1:8001`。
- `VITE_GITHUB_URL` / `VITE_DOCS_URL`（可选）：生产构建时注入页脚互链；留空则不渲染。
