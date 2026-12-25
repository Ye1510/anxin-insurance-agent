"""Public-facing anti-abuse, quota circuit-breaker, and Host validation guards."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
import time

from fastapi import Depends, HTTPException, Request, status

from app.core.config import GuardSettings, settings
from app.middleware.auth import CurrentUser
from app.modules.chat.schema import ChatRequest

_CHINA_TZ = timezone(timedelta(hours=8))
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def _normalize_host(host_header: str | None) -> str:
    if not host_header:
        return ""
    value = host_header.strip().lower()
    if value.startswith("[") and "]" in value:
        return value[1 : value.index("]")]
    return value.split(":", 1)[0]


def is_host_allowed(host_header: str | None, allowed_hosts: set[str]) -> bool:
    """Validate HTTP Host header against configured allowlist (empty = allow all)."""
    if not allowed_hosts:
        return True
    return _normalize_host(host_header) in allowed_hosts


def extract_client_ip(request: Request, trust_proxy: bool = True) -> str:
    """Extract client IP safely, trusting proxy headers only from loopback peer."""
    peer_host = (request.client.host if request.client else "") or "unknown"
    if trust_proxy and peer_host in _LOOPBACK_HOSTS:
        real_ip = request.headers.get("x-real-ip", "").strip()
        if real_ip:
            return real_ip
        forwarded_for = request.headers.get("x-forwarded-for", "").strip()
        if forwarded_for:
            first = forwarded_for.split(",", 1)[0].strip()
            if first:
                return first
    return peer_host


class SlidingWindowLimiter:
    """Bounded in-memory sliding-window rate limiter with stale-key pruning."""

    def __init__(self, limit: int, window_seconds: float = 60.0, max_keys: int = 4096):
        self.limit = limit
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._buckets: dict[str, deque[float]] = {}
        self._last_prune = 0.0

    def _prune(self, now: float) -> None:
        cutoff = now - self.window_seconds
        stale_keys = [
            key
            for key, timestamps in self._buckets.items()
            if not timestamps or timestamps[-1] <= cutoff
        ]
        for key in stale_keys:
            del self._buckets[key]
        # Hard cap against random-IP flood memory growth
        if len(self._buckets) > self.max_keys:
            overflow = len(self._buckets) - self.max_keys
            for key in list(self._buckets.keys())[:overflow]:
                del self._buckets[key]
        self._last_prune = now

    def is_allowed(self, key: str, now: float) -> bool:
        if now - self._last_prune >= self.window_seconds or len(self._buckets) > self.max_keys:
            self._prune(now)
        bucket = self._buckets.get(key)
        if bucket is None:
            return True
        cutoff = now - self.window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if not bucket:
            del self._buckets[key]
            return True
        return len(bucket) < self.limit

    def record(self, key: str, now: float) -> None:
        bucket = self._buckets.setdefault(key, deque())
        bucket.append(now)

    def reset(self) -> None:
        self._buckets.clear()
        self._last_prune = 0.0


class ChatGuard:
    """Coordinates length checks, rate limits, daily quota, and concurrency caps."""

    def __init__(
        self,
        config: GuardSettings | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        day_provider: Callable[[], str] | None = None,
    ):
        self._config = config or settings.guard
        self._clock = clock
        self._day_provider = day_provider or (lambda: datetime.now(_CHINA_TZ).strftime("%Y-%m-%d"))
        self._lock = asyncio.Lock()
        self._ip_chat_limiter = SlidingWindowLimiter(self._config.chat_per_ip_per_minute, 60.0)
        self._user_chat_limiter = SlidingWindowLimiter(self._config.chat_per_user_per_minute, 60.0)
        self._auth_ip_limiter = SlidingWindowLimiter(self._config.auth_per_ip_per_minute, 60.0)
        self._quota_day = self._day_provider()
        self._daily_used = 0
        self._active_streams = 0

    def _roll_day_if_needed(self) -> None:
        today = self._day_provider()
        if today != self._quota_day:
            self._quota_day = today
            self._daily_used = 0

    @property
    def daily_used(self) -> int:
        return self._daily_used

    @property
    def active_streams(self) -> int:
        return self._active_streams

    async def check_auth_rate(self, ip: str) -> None:
        async with self._lock:
            now = self._clock()
            if not self._auth_ip_limiter.is_allowed(ip, now):
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="请求过于频繁，请稍后再试",
                )
            self._auth_ip_limiter.record(ip, now)

    async def acquire_chat_slot(self, ip: str, user_id: int, message: str) -> None:
        cleaned = message.strip()
        if not cleaned:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="提问内容不能为空",
            )
        max_chars = self._config.chat_max_message_chars
        if len(cleaned) > max_chars:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"单条提问最多 {max_chars} 个字符，请精简后再试",
            )

        user_key = str(user_id)
        async with self._lock:
            now = self._clock()
            self._roll_day_if_needed()

            if not self._ip_chat_limiter.is_allowed(ip, now):
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="当前访问过于频繁，请 1 分钟后再试",
                )
            if not self._user_chat_limiter.is_allowed(user_key, now):
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="提问频率过高，请稍后再试",
                )
            if self._daily_used >= self._config.chat_daily_global_quota:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="今日全站 AI 演示体验额度已用完，明日 00:00 自动恢复，感谢理解",
                )
            if self._active_streams >= self._config.chat_max_concurrent:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="当前咨询人数较多，请稍候几秒再试",
                )

            self._ip_chat_limiter.record(ip, now)
            self._user_chat_limiter.record(user_key, now)
            self._daily_used += 1
            self._active_streams += 1

    async def release_chat_slot(self) -> None:
        async with self._lock:
            if self._active_streams > 0:
                self._active_streams -= 1

    def reset(self) -> None:
        self._ip_chat_limiter.reset()
        self._user_chat_limiter.reset()
        self._auth_ip_limiter.reset()
        self._quota_day = self._day_provider()
        self._daily_used = 0
        self._active_streams = 0


chat_guard = ChatGuard(settings.guard)


async def guard_auth_request(request: Request) -> None:
    """FastAPI dependency limiting bursts on /auth/register, /login, /demo."""
    ip = extract_client_ip(request, settings.guard.trust_proxy_headers)
    await chat_guard.check_auth_rate(ip)


async def guard_chat_request(
    http_request: Request,
    chat_request: ChatRequest,
    user: CurrentUser,
) -> Callable[[], Awaitable[None]]:
    """FastAPI dependency running all chat guards BEFORE SSE response starts."""
    ip = extract_client_ip(http_request, settings.guard.trust_proxy_headers)
    await chat_guard.acquire_chat_slot(ip, user.id, chat_request.message)
    released = False

    async def release_once() -> None:
        nonlocal released
        if not released:
            released = True
            await chat_guard.release_chat_slot()

    return release_once
