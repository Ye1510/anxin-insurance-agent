"""Unit tests for orchestrator nodes, rule-based social routing, and chitchat limits."""

from __future__ import annotations

from unittest.mock import MagicMock, patch
import unittest

from langchain_core.messages import AIMessage, HumanMessage

from app.agents.chitchat import ChitChatWorkflow, MAX_COUNT
from app.agents.intent_router import match_social_intent, response_by_social_intent
from app.agents.orchestrator import (
    claim_node,
    fallback_node,
    find_previous_ai_message,
    human_handoff_node,
)


class TestOrchestratorAndRouting(unittest.TestCase):
    def test_match_social_intent_rules(self):
        self.assertEqual(match_social_intent("你好！"), "greeting")
        self.assertEqual(match_social_intent("嗨～"), "greeting")
        self.assertEqual(match_social_intent("Hello!"), "greeting")
        self.assertEqual(match_social_intent("谢谢您"), "thanks")
        self.assertEqual(match_social_intent("辛苦了。"), "thanks")
        self.assertEqual(match_social_intent("拜拜"), "goodbye")
        self.assertEqual(match_social_intent("先这样吧"), None)
        self.assertEqual(match_social_intent("达尔文12号等待期多久？"), None)

        self.assertTrue(response_by_social_intent("greeting"))
        self.assertTrue(response_by_social_intent("thanks"))
        self.assertTrue(response_by_social_intent("goodbye"))

    def test_polite_non_empty_stub_nodes(self):
        for node_fn in (claim_node, human_handoff_node, fallback_node):
            result = node_fn({"messages": [HumanMessage(content="测试")]})
            messages = result["messages"]
            self.assertEqual(len(messages), 1)
            self.assertIsInstance(messages[0], AIMessage)
            content = messages[0].content
            self.assertTrue(content.strip(), f"{node_fn.__name__} returned empty content")
            self.assertNotIn("不知道您要干嘛", content)

        self.assertIn("理赔", claim_node({"messages": []})["messages"][0].content)
        self.assertIn("人工", human_handoff_node({"messages": []})["messages"][0].content)
        self.assertIn("条款", fallback_node({"messages": []})["messages"][0].content)

    def test_find_previous_ai_message_skips_tool_calls_and_last_message(self):
        messages = [
            HumanMessage(content="hi"),
            AIMessage(content="第一条有效回复"),
            AIMessage(
                content="internal tool call narration",
                tool_calls=[{"name": "query_candidate_products", "args": {}, "id": "call_1"}],
            ),
            HumanMessage(content="下一问"),
        ]
        self.assertEqual(find_previous_ai_message(messages), "第一条有效回复")
        self.assertEqual(find_previous_ai_message([HumanMessage(content="唯一消息")]), "")

    def test_chitchat_workflow_resets_count_and_enforces_max_count(self):
        fake_model = MagicMock()
        fake_model.invoke.return_value = AIMessage(content="好的，请问想了解哪款保险产品？")

        with patch("app.agents.chitchat.init_chat_model", return_value=fake_model):
            workflow = ChitChatWorkflow()

        # Coming from a different workflow resets chitchat_count to 0, then increments to 1
        reset_result = workflow.chitchat(
            {
                "previous_workflow": "recommendation_plan",
                "chitchat_count": MAX_COUNT,
                "messages": [HumanMessage(content="今天天气真好")],
            }
        )
        self.assertEqual(reset_result["chitchat_count"], 1)
        self.assertEqual(fake_model.invoke.call_count, 1)

        # Continuing in chitchat past MAX_COUNT returns polite guide without invoking LLM
        capped_result = workflow.chitchat(
            {
                "previous_workflow": "chitchat",
                "chitchat_count": MAX_COUNT,
                "messages": [HumanMessage(content="继续闲聊")],
            }
        )
        self.assertEqual(fake_model.invoke.call_count, 1)
        self.assertIn("保险产品", capped_result["messages"][0].content)


if __name__ == "__main__":
    unittest.main()
