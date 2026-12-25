"""Unit and ASGI middleware tests for public anti-abuse guards (no live DB/LLM)."""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys
import unittest

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
import httpx
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import GuardSettings
from app.middleware.guard import ChatGuard, extract_client_ip, is_host_allowed
from app.modules.chat.schema import ChatRequest


def _make_config(**overrides) -> GuardSettings:
    defaults = {
        "GUARD_CHAT_MAX_CHARS": 500,
        "GUARD_CHAT_IP_PER_MIN": 8,
        "GUARD_CHAT_USER_PER_MIN": 10,
        "GUARD_CHAT_DAILY_QUOTA": 200,
        "GUARD_CHAT_MAX_CONCURRENT": 4,
        "GUARD_AUTH_IP_PER_MIN": 20,
        "GUARD_ALLOWED_HOSTS": "",
        "GUARD_TRUST_PROXY": True,
    }
    defaults.update(overrides)
    return GuardSettings(_env_file=None, **defaults)


def _fake_request(peer_host: str, headers: dict[str, str] | None = None) -> Request:
    raw_headers = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/chat",
        "headers": raw_headers,
        "client": (peer_host, 50000),
    }
    return Request(scope)


class TestAntiAbuseGuards(unittest.IsolatedAsyncioTestCase):
    async def test_message_length_and_blank_rejection(self) -> None:
        guard = ChatGuard(_make_config(GUARD_CHAT_MAX_CHARS=10))
        with self.assertRaises(HTTPException) as ctx_blank:
            await guard.acquire_chat_slot("1.2.3.4", 1, "   \n\t  ")
        self.assertEqual(ctx_blank.exception.status_code, 400)

        with self.assertRaises(HTTPException) as ctx_long:
            await guard.acquire_chat_slot("1.2.3.4", 1, "测" * 11)
        self.assertEqual(ctx_long.exception.status_code, 400)
        self.assertIn("10", ctx_long.exception.detail)

        # Schema outer guard rejects empty / whitespace / huge payload
        with self.assertRaises(ValidationError):
            ChatRequest(thread_id="00000000-0000-0000-0000-000000000001", message="   ")
        with self.assertRaises(ValidationError):
            ChatRequest(thread_id="00000000-0000-0000-0000-000000000001", message="a" * 2001)

    async def test_per_ip_rate_limit(self) -> None:
        now = [100.0]
        guard = ChatGuard(_make_config(GUARD_CHAT_IP_PER_MIN=2, GUARD_CHAT_USER_PER_MIN=10), clock=lambda: now[0])
        await guard.acquire_chat_slot("1.2.3.4", 1, "你好")
        await guard.release_chat_slot()
        await guard.acquire_chat_slot("1.2.3.4", 2, "你好")
        await guard.release_chat_slot()

        with self.assertRaises(HTTPException) as ctx:
            await guard.acquire_chat_slot("1.2.3.4", 3, "你好")
        self.assertEqual(ctx.exception.status_code, 429)

        # Window advances after 60s
        now[0] += 61.0
        await guard.acquire_chat_slot("1.2.3.4", 3, "你好")
        await guard.release_chat_slot()

    async def test_per_user_rate_limit_across_ips(self) -> None:
        guard = ChatGuard(_make_config(GUARD_CHAT_IP_PER_MIN=10, GUARD_CHAT_USER_PER_MIN=2))
        await guard.acquire_chat_slot("10.0.0.1", 7, "问题1")
        await guard.release_chat_slot()
        await guard.acquire_chat_slot("10.0.0.2", 7, "问题2")
        await guard.release_chat_slot()

        with self.assertRaises(HTTPException) as ctx:
            await guard.acquire_chat_slot("10.0.0.3", 7, "问题3")
        self.assertEqual(ctx.exception.status_code, 429)

    async def test_daily_global_quota_and_midnight_reset(self) -> None:
        day = ["2026-12-25"]
        guard = ChatGuard(
            _make_config(GUARD_CHAT_DAILY_QUOTA=2, GUARD_CHAT_IP_PER_MIN=10, GUARD_CHAT_USER_PER_MIN=10),
            day_provider=lambda: day[0],
        )
        await guard.acquire_chat_slot("1.1.1.1", 1, "q1")
        await guard.release_chat_slot()
        await guard.acquire_chat_slot("1.1.1.2", 2, "q2")
        await guard.release_chat_slot()
        self.assertEqual(guard.daily_used, 2)

        with self.assertRaises(HTTPException) as ctx:
            await guard.acquire_chat_slot("1.1.1.3", 3, "q3")
        self.assertEqual(ctx.exception.status_code, 429)
        self.assertIn("明日", ctx.exception.detail)

        # Next day resets quota automatically
        day[0] = "2026-12-26"
        await guard.acquire_chat_slot("1.1.1.3", 3, "q3")
        await guard.release_chat_slot()
        self.assertEqual(guard.daily_used, 1)

    async def test_concurrency_cap_and_release_on_error(self) -> None:
        guard = ChatGuard(_make_config(GUARD_CHAT_MAX_CONCURRENT=1))
        await guard.acquire_chat_slot("1.1.1.1", 1, "q1")
        self.assertEqual(guard.active_streams, 1)

        with self.assertRaises(HTTPException) as ctx:
            await guard.acquire_chat_slot("1.1.1.2", 2, "q2")
        self.assertEqual(ctx.exception.status_code, 503)

        # Simulate finally-block release on disconnect/exception
        await guard.release_chat_slot()
        self.assertEqual(guard.active_streams, 0)
        await guard.acquire_chat_slot("1.1.1.2", 2, "q2")
        await guard.release_chat_slot()
        # Extra release never goes negative
        await guard.release_chat_slot()
        self.assertEqual(guard.active_streams, 0)

    async def test_auth_endpoint_rate_limit(self) -> None:
        guard = ChatGuard(_make_config(GUARD_AUTH_IP_PER_MIN=2))
        await guard.check_auth_rate("2.2.2.2")
        await guard.check_auth_rate("2.2.2.2")
        with self.assertRaises(HTTPException) as ctx:
            await guard.check_auth_rate("2.2.2.2")
        self.assertEqual(ctx.exception.status_code, 429)

    def test_extract_client_ip_anti_spoof(self) -> None:
        # Direct non-loopback client attempting to spoof X-Forwarded-For / X-Real-IP
        spoofed = _fake_request(
            "203.0.113.9",
            {"X-Forwarded-For": "8.8.8.8, 1.1.1.1", "X-Real-IP": "9.9.9.9"},
        )
        self.assertEqual(extract_client_ip(spoofed, trust_proxy=True), "203.0.113.9")

        # Loopback Nginx proxy forwarding real client IP
        proxied_real = _fake_request("127.0.0.1", {"X-Real-IP": "198.51.100.22"})
        self.assertEqual(extract_client_ip(proxied_real, trust_proxy=True), "198.51.100.22")

        proxied_xff = _fake_request("127.0.0.1", {"X-Forwarded-For": "198.51.100.33, 127.0.0.1"})
        self.assertEqual(extract_client_ip(proxied_xff, trust_proxy=True), "198.51.100.33")

        # Disabled proxy trust ignores headers even from loopback
        untrusted = _fake_request("127.0.0.1", {"X-Real-IP": "198.51.100.44"})
        self.assertEqual(extract_client_ip(untrusted, trust_proxy=False), "127.0.0.1")

    def test_host_allowlist_helper(self) -> None:
        allowed = {"203.0.113.10", "127.0.0.1", "localhost"}
        self.assertTrue(is_host_allowed("203.0.113.10", allowed))
        self.assertTrue(is_host_allowed("203.0.113.10:80", allowed))
        self.assertTrue(is_host_allowed("LOCALHOST:8001", allowed))
        self.assertFalse(is_host_allowed("evil-proxy.example", allowed))
        self.assertFalse(is_host_allowed("", allowed))
        self.assertTrue(is_host_allowed("anything.example", set()))

    async def test_asgi_host_middleware_and_security_headers(self) -> None:
        test_app = FastAPI()
        allowed_hosts = {"203.0.113.10", "127.0.0.1"}

        @test_app.middleware("http")
        async def _guard(request: Request, call_next):
            if not is_host_allowed(request.headers.get("host"), allowed_hosts):
                return JSONResponse(status_code=403, content={"code": "FORBIDDEN_HOST"})
            response = await call_next(request)
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("X-Frame-Options", "DENY")
            return response

        @test_app.get("/ping")
        async def _ping():
            return {"ok": True}

        transport = httpx.ASGITransport(app=test_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://203.0.113.10") as client:
            ok_resp = await client.get("/ping")
            self.assertEqual(ok_resp.status_code, 200)
            self.assertEqual(ok_resp.headers.get("x-content-type-options"), "nosniff")
            self.assertEqual(ok_resp.headers.get("x-frame-options"), "DENY")

            bad_resp = await client.get("/ping", headers={"Host": "evil-proxy.example"})
            self.assertEqual(bad_resp.status_code, 403)

    async def test_chat_route_accepts_flat_body_and_guards_before_sse(self) -> None:
        from types import SimpleNamespace
        from fastapi.sse import ServerSentEvent
        import app.main as main_mod
        from app.middleware.auth import get_current_user
        from app.middleware.guard import chat_guard
        from app.modules.chat.router import get_chat_service

        class FakeChatService:
            async def chat(self, req, user_id):
                yield ServerSentEvent(data="OK_" + req.message, event="message")
                yield ServerSentEvent(data="END", event="done")

        saved_overrides = dict(main_mod.app.dependency_overrides)
        main_mod.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id=999, username="tester"
        )
        main_mod.app.dependency_overrides[get_chat_service] = lambda: FakeChatService()
        chat_guard.reset()
        try:
            transport = httpx.ASGITransport(app=main_mod.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
                ok_resp = await client.post(
                    "/api/v1/chat",
                    json={"thread_id": "00000000-0000-0000-0000-000000000001", "message": "hi"},
                )
                self.assertEqual(ok_resp.status_code, 200)
                self.assertIn("OK_hi", ok_resp.text)
                self.assertEqual(chat_guard.active_streams, 0)

                long_resp = await client.post(
                    "/api/v1/chat",
                    json={"thread_id": "00000000-0000-0000-0000-000000000001", "message": "a" * 501},
                )
                self.assertEqual(long_resp.status_code, 400)
        finally:
            main_mod.app.dependency_overrides.clear()
            main_mod.app.dependency_overrides.update(saved_overrides)
            chat_guard.reset()


if __name__ == "__main__":
    unittest.main()
