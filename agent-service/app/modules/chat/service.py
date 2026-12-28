from typing import Any

from fastapi.sse import ServerSentEvent
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.modules.chat.schema import ChatRequest
from app.modules.chat_threads.exceptions import ChatThreadNotFoundError
from app.modules.chat_threads.repository import ChatThreadRepository

logger = get_logger(__name__)


class ChatService:
    def __init__(
            self,
            agent: CompiledStateGraph,
            session: AsyncSession
    ):
        self.agent = agent
        self.repository = ChatThreadRepository(session)

    async def chat(
            self,
            request: ChatRequest,
            user_id: int
    ):
        chat_threads = await self.repository.required_owner(user_id, request.thread_id)

        if not chat_threads:
            raise ChatThreadNotFoundError

        _input = {
            "messages": [
                HumanMessage(request.message)
            ]
        }
        _config = {
            "configurable": {
                "thread_id": request.thread_id
            }
        }

        collected_sources: dict[str, dict[str, Any]] = {}
        last_visible_ai_msg_id: str | None = None

        async for _namespace, mode, chunk in self.agent.astream(
            _input,
            _config,
            stream_mode=["messages", "custom"],
            subgraphs=True,
        ):
            if mode == "custom":
                if not isinstance(chunk, dict):
                    continue
                event_type = chunk.get("type")
                if event_type == "status":
                    text = chunk.get("text")
                    if isinstance(text, str) and text.strip():
                        yield ServerSentEvent(data=text, event="status")
                elif event_type == "clause_sources":
                    raw_sources = chunk.get("sources")
                    if isinstance(raw_sources, list):
                        new_items: list[dict[str, Any]] = []
                        for item in raw_sources:
                            if not isinstance(item, dict):
                                continue
                            sid = str(item.get("source_id") or "").strip()
                            if not sid or sid in collected_sources:
                                continue
                            collected_sources[sid] = item
                            new_items.append(item)
                        if new_items:
                            yield ServerSentEvent(
                                data={"clause_sources": new_items},
                                event="additional_info",
                            )
                continue

            if mode == "messages":
                if not isinstance(chunk, tuple) or len(chunk) != 2:
                    continue
                msg, metadata = chunk
                tags = metadata.get("tags") if isinstance(metadata, dict) else None
                if tags and "nostream" in tags:
                    continue
                if not isinstance(msg, AIMessage):
                    continue
                if getattr(msg, "tool_calls", None) or getattr(msg, "tool_call_chunks", None):
                    continue
                if msg.text:
                    if msg.id is not None:
                        last_visible_ai_msg_id = str(msg.id)
                    yield ServerSentEvent(data=msg.text, event="message")

        if collected_sources:
            try:
                target_msg_id: str | None = None
                snapshot = await self.agent.aget_state(_config)
                for message in reversed((snapshot.values or {}).get("messages", [])):
                    if isinstance(message, AIMessage) and not message.tool_calls and message.text and message.id is not None:
                        target_msg_id = str(message.id)
                        break
                if not target_msg_id:
                    target_msg_id = last_visible_ai_msg_id
                if target_msg_id:
                    await self.agent.aupdate_state(
                        _config,
                        {
                            "additional_info": {
                                target_msg_id: {
                                    "clause_sources": list(collected_sources.values())
                                }
                            }
                        },
                    )
            except Exception as exc:
                logger.warning("持久化条款引用来源失败", error=f"{type(exc).__name__}: {exc}")

        yield ServerSentEvent(data="END", event="done")