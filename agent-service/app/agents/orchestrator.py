from langchain_core.messages import AIMessage, BaseMessage
from langgraph.constants import START, END
from langgraph.graph import StateGraph
from langgraph.types import Command

from .chitchat import init_chitchat_agent
from .insurance_advisor import init_insurance_advisor
from .intent_router import router
from .schemas import InsuranceAgentState, Intent


def find_previous_ai_message(
        messages: list[BaseMessage],
)->str:
    for message in reversed(messages[:-1]):
        if not isinstance(message, AIMessage):
            continue
        if message.tool_calls:
            continue
        if message.text:
            return message.text
    return ""


def route_node(state: InsuranceAgentState) -> Command[Intent]:
    previous_workflow = state.get("active_workflow", "")
    messages = state.get("messages")
    query = messages[-1].content
    previous_ai_message = find_previous_ai_message(messages)
    context = f"上一轮工作流：{previous_workflow}\n上一轮ai_message：{previous_ai_message}"
    result = router.route(query, context)

    if isinstance(result, str):
        return Command(
            update={
                "messages": [AIMessage(content=result)],
                "active_workflow": "chitchat",
                "previous_workflow": previous_workflow
            },
            goto=END
        )

    return Command(
        update={
            "active_workflow": result.intent,
            "previous_workflow": previous_workflow
        },
        goto=result.intent
    )

def claim_node(state: InsuranceAgentState):
    return {
        "messages": [
            AIMessage(
                "当前演示环境暂未接入在线报案与理赔进度查询系统。"
                "您可以直接问我某款产品的理赔条件、等待期、免责条款或所需理赔材料，我会为您检索合同原文逐条核验。"
            )
        ]
    }


def human_handoff_node(state: InsuranceAgentState):
    return {
        "messages": [
            AIMessage(
                "当前演示环境暂未接入人工坐席通道，无法为您直接转接人工客服。"
                "如果您有具体产品的保障责任、等待期、免赔额或报销比例问题，可以继续直接问我，我会基于已入库条款原文为您说明。"
            )
        ]
    }


def fallback_node(state: InsuranceAgentState):
    return {
        "messages": [
            AIMessage(
                "抱歉，我暂时没有理解您的具体需求。我可以帮您：\n"
                "- 查询指定保险产品的条款原文（如等待期、免责条款、赔付比例与免赔额）\n"
                "- 了解常见投保规则、保障责任差异与理赔材料\n"
                "- 按年龄、医保和预算思路为您梳理配置方向\n\n"
                "您可以直接说明想了解的产品名称或具体问题。"
            )
        ]
    }

async def init_insurance_agent(check_pointer):
    builder = StateGraph(InsuranceAgentState)

    builder.add_node("route", route_node)
    builder.add_node("recommendation_plan", init_insurance_advisor())
    builder.add_node("chitchat", init_chitchat_agent())
    builder.add_node("claim", claim_node)
    builder.add_node("human_handoff", human_handoff_node)
    builder.add_node("fallback", fallback_node)

    builder.add_edge(START, "route")
    builder.add_edge("recommendation_plan", END)
    builder.add_edge("chitchat", END)
    builder.add_edge("claim", END)
    builder.add_edge("human_handoff", END)
    builder.add_edge("fallback", END)

    return builder.compile(
        checkpointer=check_pointer,
    )






