import asyncio
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

# Provide mock for redis if not installed in the test environment
try:
    import redis
except ImportError:
    mock_redis = MagicMock()
    sys.modules["redis"] = mock_redis

from langchain_core.messages import AIMessage, HumanMessage

from app.agent.graph import build_graph


class TestGraphSyncAsync(unittest.TestCase):
    def test_graph_compiles(self):
        graph = build_graph()
        self.assertIsNotNone(graph)

    @patch("app.agent.nodes.security_node.SecurityPipeline")
    @patch("app.agent.nodes.intent_classifier_node._get_classifier_client")
    def test_graph_sync_and_async_conversational_path(self, mock_client_getter, mock_sec_pipe):
        # Mock security pipeline to bypass gRPC network delay
        mock_pipe_inst = MagicMock()
        mock_pipe_inst.process.return_value = MagicMock(sanitized_input="hello")
        mock_sec_pipe.return_value = mock_pipe_inst

        # Mock classifier client to route to conversational_node
        mock_client = MagicMock()
        mock_resp = AIMessage(content='{"route": "conversational_node", "is_answerable": true, "suggested_chart": "none"}')
        mock_client.invoke.return_value = mock_resp
        mock_client.ainvoke = AsyncMock(return_value=mock_resp)
        mock_client_getter.return_value = mock_client

        graph = build_graph()

        state_input = {"user_input": "hello"}
        config = {
            "configurable": {
                "thread_id": "test_thread",
                "user_context": {"user_id": "admin", "full_name": "Admin", "allowed_branches": ["001"]},
            }
        }

        # 1. Test synchronous invoke
        result_sync = graph.invoke(state_input, config=config)
        self.assertIn("messages", result_sync)
        self.assertTrue(len(result_sync["messages"]) > 0)

        # 2. Test asynchronous ainvoke
        async def _test_async():
            result_async = await graph.ainvoke(state_input, config=config)
            self.assertIn("messages", result_async)
            self.assertTrue(len(result_async["messages"]) > 0)

            # 3. Test asynchronous astream
            events = []
            async for event in graph.astream(state_input, config=config):
                events.append(event)
            self.assertTrue(len(events) > 0)

        asyncio.run(_test_async())


if __name__ == "__main__":
    unittest.main()
