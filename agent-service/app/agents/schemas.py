from typing import Annotated, Any, Literal

from langgraph.graph import MessagesState
from pydantic import BaseModel, Field

Intent = Literal[
    "chitchat",
    "recommendation_plan",
    "claim",
    "human_handoff",
    "fallback",
]


def merge_additional_info(
    left: dict[str, Any] | None,
    right: dict[str, Any] | None,
) -> dict[str, Any]:
    """按 AI 消息 ID 合并引用附加信息，兼容历史检查点缺省或 None。"""
    merged: dict[str, Any] = dict(left) if isinstance(left, dict) else {}
    if isinstance(right, dict):
        merged.update(right)
    return merged


class RouteResult(BaseModel):
    """意图识别结果"""
    intent: Intent = Field(description="本轮消息应该进入的工作流")
    reason: str = Field(description="判断该意图的理由")


class InsuranceAgentState(MessagesState):
    """保险顾问主graph状态"""
    previous_workflow: Intent
    active_workflow: Intent
    additional_info: Annotated[dict[str, Any], merge_additional_info]