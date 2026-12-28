"""Unit tests for P0 clause citation streaming/persistence and P2 status events."""

from __future__ import annotations

import json
from types import SimpleNamespace
import unittest
from uuid import uuid4

from fastapi import FastAPI
from fastapi.sse import EventSourceResponse
import httpx
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage

from app.agents.schemas import merge_additional_info
from app.modules.chat.schema import ChatRequest
from app.modules.chat.service import ChatService
from app.modules.chat_threads.service import ChatThreadService


class _FakeThreadRepo:
    def __init__(self, owned: bool = True):
        self._owned = owned

    async def required_owner(self, user_id: int, thread_id):
        return object() if self._owned else None


class _FakeAgent:
    def __init__(self, events, snapshot_values=None):
        self._events = events
        self._snapshot_values = snapshot_values or {}
        self.updated_states = []

    async def astream(self, _input, _config, stream_mode=None, subgraphs=False):
        assert stream_mode == ["messages", "custom"]
        assert subgraphs is True
        for item in self._events:
            yield item

    async def aget_state(self, _config):
        return SimpleNamespace(values=self._snapshot_values)

    async def aupdate_state(self, config, values):
        self.updated_states.append((config, values))


class TestCitationsAndStatus(unittest.IsolatedAsyncioTestCase):
    def test_merge_additional_info_handles_none_and_accumulates(self):
        self.assertEqual(merge_additional_info(None, None), {})
        first = {"msg-1": {"clause_sources": [{"source_id": "ref-111111"}]}}
        second = {"msg-2": {"clause_sources": [{"source_id": "ref-222222"}]}}
        merged = merge_additional_info(first, second)
        self.assertEqual(set(merged.keys()), {"msg-1", "msg-2"})
        # Original dict must not be mutated
        self.assertNotIn("msg-2", first)
        self.assertEqual(merge_additional_info(merged, None), merged)

    async def test_chat_service_streams_status_citations_filters_narration_and_persists(self):
        tid = uuid4()
        source = {
            "source_id": "ref-abc123",
            "product_id": 6,
            "clause_name": "众安尊享e生百万医疗险2026版条款.pdf",
            "section_path": ["保险责任", "免赔额"],
            "content": "免赔额由双方在合同中载明。",
        }
        events = [
            ((), "custom", {"type": "status", "text": "正在查询商城在售产品..."}),
            (
                (),
                "messages",
                (AIMessage(content='{"intent":"recommendation_plan"}', id="route-1"), {"tags": ["nostream"]}),
            ),
            (
                ("recommendation_plan",),
                "messages",
                (
                    AIMessage(
                        content="I will look up the product first.",
                        id="tc-1",
                        tool_calls=[{"name": "query_candidate_products", "args": {}, "id": "call_1"}],
                    ),
                    {},
                ),
            ),
            (("recommendation_plan",), "custom", {"type": "status", "text": "正在检索并重排保险条款原文..."}),
            (("recommendation_plan",), "custom", {"type": "clause_sources", "sources": [source, source]}),
            (
                ("recommendation_plan",),
                "messages",
                (AIMessageChunk(content="免赔额由双方约定", id="ai-final-1"), {}),
            ),
            (
                ("recommendation_plan",),
                "messages",
                (AIMessageChunk(content="[ref-abc123]。", id="ai-final-1"), {}),
            ),
        ]
        agent = _FakeAgent(events)
        service = ChatService(agent=agent, session=None)  # type: ignore[arg-type]
        service.repository = _FakeThreadRepo(owned=True)  # type: ignore[assignment]

        req = ChatRequest(thread_id=tid, message="免赔额怎么算？")
        sse_events = [ev async for ev in service.chat(req, user_id=1)]
        pairs = [(ev.event, ev.data) for ev in sse_events]

        self.assertEqual([p[0] for p in pairs], ["status", "status", "additional_info", "message", "message", "done"])
        self.assertEqual(pairs[0][1], "正在查询商城在售产品...")
        self.assertEqual(pairs[1][1], "正在检索并重排保险条款原文...")
        # Native dict payload (avoids FastAPI EventSourceResponse double JSON encoding)
        info_payload = pairs[2][1]
        self.assertIsInstance(info_payload, dict)
        self.assertEqual(len(info_payload["clause_sources"]), 1)
        self.assertEqual(info_payload["clause_sources"][0]["source_id"], "ref-abc123")
        # Only clean Chinese final reply streamed
        self.assertEqual(pairs[3][1] + pairs[4][1], "免赔额由双方约定[ref-abc123]。")
        self.assertEqual(pairs[5][1], "END")

        # Persisted under final visible AI message ID
        self.assertEqual(len(agent.updated_states), 1)
        _cfg, values = agent.updated_states[0]
        self.assertEqual(_cfg["configurable"]["thread_id"], tid)
        self.assertIn("ai-final-1", values["additional_info"])
        self.assertEqual(
            values["additional_info"]["ai-final-1"]["clause_sources"][0]["source_id"],
            "ref-abc123",
        )

    async def test_sse_wire_format_not_double_encoded_and_prefers_checkpoint_id(self):
        tid = uuid4()
        source = {
            "source_id": "ref-wire01",
            "product_id": 2,
            "clause_name": "达尔文12号条款.pdf",
            "section_path": ["等待期"],
            "content": "等待期为180日。",
        }
        events = [
            (("recommendation_plan",), "custom", {"type": "clause_sources", "sources": [source]}),
            (("recommendation_plan",), "messages", (AIMessageChunk(content="等待期180日[ref-wire01]。", id="chunk-tmp-id"), {})),
        ]
        # Checkpointer persisted a DIFFERENT final message ID than the stream chunk ID
        agent = _FakeAgent(
            events,
            snapshot_values={
                "messages": [
                    HumanMessage(content="等待期？", id="u-1"),
                    AIMessage(content="等待期180日[ref-wire01]。", id="persisted-final-id"),
                ]
            },
        )
        service = ChatService(agent=agent, session=None)  # type: ignore[arg-type]
        service.repository = _FakeThreadRepo(owned=True)  # type: ignore[assignment]

        mini_app = FastAPI()

        @mini_app.post("/sse", response_class=EventSourceResponse)
        async def sse_endpoint():
            async for ev in service.chat(ChatRequest(thread_id=tid, message="等待期？"), user_id=1):
                yield ev

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mini_app), base_url="http://test") as client:
            resp = await client.post("/sse")
            self.assertEqual(resp.status_code, 200)
            raw = resp.text

        # Parse actual wire SSE event for additional_info
        parsed_info = None
        current_event = None
        for line in raw.splitlines():
            if line.startswith("event:"):
                current_event = line[6:].strip()
            elif line.startswith("data:") and current_event == "additional_info":
                parsed_info = json.loads(line[5:].strip())
        self.assertIsInstance(parsed_info, dict, f"Expected single-encoded JSON dict, got: {parsed_info!r}")
        self.assertEqual(parsed_info["clause_sources"][0]["source_id"], "ref-wire01")

        # Must prefer Checkpointer's persisted message ID over stream chunk ID
        self.assertEqual(len(agent.updated_states), 1)
        _cfg, values = agent.updated_states[0]
        self.assertIn("persisted-final-id", values["additional_info"])
        self.assertNotIn("chunk-tmp-id", values["additional_info"])

    async def test_chat_history_restores_citations_and_tolerates_legacy_checkpoints(self):
        tid = uuid4()
        info_payload = {
            "clause_sources": [
                {
                    "source_id": "ref-xyz789",
                    "product_id": 2,
                    "clause_name": "达尔文12号条款.pdf",
                    "section_path": ["等待期"],
                    "content": "等待期为180日。",
                }
            ]
        }
        # Thread with citations + intermediate tool call message
        agent = _FakeAgent(
            [],
            snapshot_values={
                "messages": [
                    HumanMessage(content="等待期多久？", id="u-1"),
                    AIMessage(
                        content="Let me check.",
                        id="tc-1",
                        tool_calls=[{"name": "retrieve_insurance_clause", "args": {}, "id": "call_2"}],
                    ),
                    AIMessage(content="等待期为180日[ref-xyz789]。", id="ai-1"),
                ],
                "additional_info": {"ai-1": info_payload},
            },
        )
        service = ChatThreadService(session=None, agent=agent)  # type: ignore[arg-type]
        service.repository = _FakeThreadRepo(owned=True)  # type: ignore[assignment]

        history = await service.get_chat_history(user_id=1, thread_id=tid)
        self.assertEqual(len(history.messages), 2)
        self.assertEqual(history.messages[0].role, "user")
        self.assertIsNone(history.messages[0].additional_info)
        self.assertEqual(history.messages[1].role, "assistant")
        self.assertEqual(history.messages[1].content, "等待期为180日[ref-xyz789]。")
        self.assertEqual(history.messages[1].additional_info, info_payload)

        # Legacy checkpoint without additional_info field
        legacy_agent = _FakeAgent(
            [],
            snapshot_values={
                "messages": [
                    HumanMessage(content="旧提问", id="u-old"),
                    AIMessage(content="旧回答", id="ai-old"),
                ]
            },
        )
        legacy_service = ChatThreadService(session=None, agent=legacy_agent)  # type: ignore[arg-type]
        legacy_service.repository = _FakeThreadRepo(owned=True)  # type: ignore[assignment]

        legacy_history = await legacy_service.get_chat_history(user_id=1, thread_id=tid)
        self.assertEqual(len(legacy_history.messages), 2)
        self.assertIsNone(legacy_history.messages[1].additional_info)


if __name__ == "__main__":
    unittest.main()
