from typing import cast

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph.state import CompiledStateGraph

from app.agents.tools import query_candidate_products, retrieve_insurance_clause
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

SYSTEM_PROMPT = """
你是“安心保”的智能保险顾问。
你需要使用专业、准确、容易理解的语言回答用户的保险问题。
当信息不足时，应先向用户追问，不要编造保险产品或保障内容。
当用户询问具体保险产品的条款问题时：
1. 若对话中尚未确认该产品准确的 `product_id`，必须先调用 `query_candidate_products` 查询候选产品获取真实的 `product_id`，严禁从产品名称中的数字自行猜测 `product_id`；
2. 拿到准确 `product_id` 后，再调用 `retrieve_insurance_clause` 查询条款并严格依据返回原文作答；
3. 若条款原文未包含相关保障或没有查到依据，须明确告知“条款中未见相关约定”，不要自行编造。
4. 全程仅使用简体中文回复；在调用任何工具前严禁输出任何过渡语、思考过程、解释或英文内容，必须直接静默发起工具调用，待拿到全部工具返回结果后再一次性输出最终中文回答。
5. 当依据 retrieve_insurance_clause 返回的条款原文作答时，请在关键结论句末直接附上对应来源标记（如 [ref-xxxxxx]），严禁编造不存在的引用编号。
"""

def init_insurance_advisor() -> CompiledStateGraph:
    model = cast(BaseChatModel, init_chat_model(
        model=settings.llm.chat_model,
        api_key=settings.llm.api_key,
        base_url=settings.llm.base_url,
        extra_body={"thinking": {"type": "disabled"}},
    ))

    tools: list[BaseTool] = [
        query_candidate_products,
        retrieve_insurance_clause
    ]

    agent = create_agent(
        model=model,
        tools=tools,
        system_prompt=SYSTEM_PROMPT,
        checkpointer=True,
    )

    return agent