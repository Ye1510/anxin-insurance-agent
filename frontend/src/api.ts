import type {
  AuthSession,
  ChatHistory,
  ChatThread,
  InsuranceCategory,
  LoginInput,
  PlanInterrupt,
  Product,
  RegisterInput,
  UserSummary,
} from './types';
import { readSession } from './auth';

export const API_BASE = '/api/v1';

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

interface ApiFetchOptions extends RequestInit {
  auth?: boolean;
}

async function apiFetch<T>(path: string, options: ApiFetchOptions = {}): Promise<T> {
  const { auth = false, headers, ...init } = options;
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(auth ? authorizationHeaders() : {}),
      ...headers,
    },
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new ApiError(errorMessage(error), response.status);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

function errorMessage(error: unknown): string {
  if (error && typeof error === 'object') {
    const payload = error as { message?: unknown; detail?: unknown };
    if (typeof payload.message === 'string') return payload.message;
    if (typeof payload.detail === 'string') return payload.detail;
    if (Array.isArray(payload.detail)) return '提交的信息格式不正确，请检查后重试';
  }
  return '请求失败，请稍后重试';
}

function authorizationHeaders(): Record<string, string> {
  const session = readSession();
  if (!session) throw new ApiError('请先登录', 401);
  return { Authorization: `Bearer ${session.access_token}` };
}

function validateAuthSession(session: AuthSession): AuthSession {
  if (
    !session
    || typeof session.access_token !== 'string'
    || !session.access_token.trim()
    || session.token_type !== 'bearer'
    || !session.user
    || typeof session.user.id !== 'number'
  ) {
    throw new ApiError('登录响应格式不正确，请联系管理员', 502);
  }
  return session;
}

export async function login(input: LoginInput): Promise<AuthSession> {
  const session = await apiFetch<AuthSession>('/auth/login', {
    method: 'POST',
    body: JSON.stringify(input),
  });
  return validateAuthSession(session);
}

export async function demoLogin(): Promise<AuthSession> {
  const session = await apiFetch<AuthSession>('/auth/demo', {
    method: 'POST',
  });
  return validateAuthSession(session);
}

export async function register(input: RegisterInput): Promise<void> {
  await apiFetch<unknown>('/auth/register', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export async function getCurrentUser(signal?: AbortSignal): Promise<UserSummary> {
  const user = await apiFetch<UserSummary>('/auth/me', { auth: true, signal });
  if (!user || typeof user.id !== 'number' || typeof user.username !== 'string') {
    throw new ApiError('身份验证响应格式不正确，请稍后重试', 502);
  }
  return user;
}

export function listProducts(
  category: InsuranceCategory | 'all',
  signal?: AbortSignal,
): Promise<Product[]> {
  const params = new URLSearchParams();
  if (category !== 'all') {
    params.set('category', category);
  }
  const query = params.toString();
  return apiFetch<Product[]>(`/products${query ? `?${query}` : ''}`, { signal });
}

export function markPlanItemInsured(
  planId: string,
  itemId: string,
): Promise<unknown> {
  return apiFetch<unknown>(
    `/insurance-plans/${encodeURIComponent(planId)}/items/${encodeURIComponent(itemId)}/insured`,
    { method: 'PATCH', auth: true },
  );
}

export function getInsurancePlan(planId: string): Promise<unknown> {
  return apiFetch<unknown>(
    `/insurance-plans/${encodeURIComponent(planId)}`,
    { auth: true },
  );
}

export function listChatThreads(): Promise<ChatThread[]> {
  return apiFetch<ChatThread[]>('/chat-threads', { auth: true });
}

export function createChatThread(title = '保险咨询'): Promise<ChatThread> {
  return apiFetch<ChatThread>('/chat-threads', {
    method: 'POST',
    auth: true,
    body: JSON.stringify({ title }),
  });
}

export function getChatHistory(threadId: string): Promise<ChatHistory> {
  return apiFetch<ChatHistory>(`/chat-threads/${threadId}/messages`, { auth: true });
}

export function renameChatThread(
  threadId: string,
  title: string,
): Promise<ChatThread> {
  return apiFetch<ChatThread>(`/chat-threads/${threadId}`, {
    method: 'PATCH',
    auth: true,
    body: JSON.stringify({ title }),
  });
}

export async function deleteChatThread(threadId: string): Promise<void> {
  await apiFetch<void>(`/chat-threads/${threadId}`, {
    method: 'DELETE',
    auth: true,
  });
}

export interface StreamChatHandlers {
  onMessage: (chunk: string) => void;
  onStatus?: (status: string) => void;
  onAdditionalInfo?: (info: unknown) => void;
  onInterrupt?: (interrupt: PlanInterrupt) => void;
}

export async function streamChat(
  threadId: string,
  input: { message?: string; decision?: Record<string, unknown> },
  handlers: StreamChatHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${API_BASE}/chat`, {
    method: 'POST',
    signal,
    headers: {
      'Content-Type': 'application/json',
      ...authorizationHeaders(),
    },
    body: JSON.stringify({ thread_id: threadId, ...input }),
  });
  if (!response.ok || !response.body) {
    const error = await response.json().catch(() => null);
    throw new ApiError(errorMessage(error), response.status);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split(/\r?\n\r?\n/);
      buffer = parts.pop() ?? '';
      parts.forEach((eventText) => handleSseEvent(eventText, handlers));
    }
    if (buffer.trim()) {
      handleSseEvent(buffer, handlers);
    }
  } catch (reason) {
    if (signal?.aborted || (reason instanceof DOMException && reason.name === 'AbortError')) {
      return;
    }
    throw reason;
  } finally {
    reader.releaseLock();
  }
}

function handleSseEvent(eventText: string, handlers: StreamChatHandlers) {
  const lines = eventText.split(/\r?\n/);
  const event = lines.find((line) => line.startsWith('event:'))?.slice(6).trim();
  const data = lines
    .filter((line) => line.startsWith('data:'))
    .map((line) => line.slice(5).trimStart())
    .join('\n');
  if (!data) return;
  if (event === 'message') {
    handlers.onMessage(parseSseMessage(data));
    return;
  }
  if (event === 'status') {
    handlers.onStatus?.(parseSseMessage(data));
    return;
  }
  if (event === 'interrupt') {
    const interrupt = parseInterrupt(data);
    if (interrupt) handlers.onInterrupt?.(interrupt);
    return;
  }
  if (event === 'additional_info') {
    handlers.onAdditionalInfo?.(parseJsonLike(data) ?? data);
  }
}

function parseSseMessage(data: string): string {
  try {
    const value = JSON.parse(data) as unknown;
    return typeof value === 'string' ? value : JSON.stringify(value);
  } catch {
    return data;
  }
}

function parseInterrupt(data: string): PlanInterrupt | null {
  const parsed = parseJsonLike(data);
  const value = Array.isArray(parsed) ? parsed[0] : parsed;
  if (!value || typeof value !== 'object') return null;
  const candidate = value as Partial<PlanInterrupt>;
  if (!('plan' in candidate) || typeof candidate.confirm_info !== 'string') return null;
  return {
    plan: candidate.plan,
    confirm_info: candidate.confirm_info,
    action: Array.isArray(candidate.action)
      ? candidate.action.filter((item): item is 'approve' | 'reject' =>
          item === 'approve' || item === 'reject',
        )
      : ['approve', 'reject'],
  };
}

function parseJsonLike(data: string): unknown {
  try {
    return JSON.parse(data);
  } catch {
    return null;
  }
}
