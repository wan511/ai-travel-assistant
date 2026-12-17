import asyncio
import unittest

from backend.app.amap import AmapService
from backend.app.config import Settings
from backend.app.schemas import AssistantChatRequest
from backend.app.supervisor import TravelSupervisor


class UnusedModel:
    async def stream_chat(self, _messages):  # pragma: no cover - routing only
        if False:
            yield ""


class TravelSupervisorTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(
            llm_api_key="test-key", llm_base_url="https://example.invalid/v1", llm_model="test-model",
        )
        self.amap = AmapService(self.settings)
        self.supervisor = TravelSupervisor(
            self.settings, amap_service=self.amap, model_client=lambda: UnusedModel(),
        )

    def tearDown(self):
        asyncio.run(self.amap.aclose())

    def route_for(self, content: str) -> str:
        request = AssistantChatRequest.model_validate({
            "messages": [{"role": "user", "content": content}],
            "context": {"city": "上海"},
        })
        return asyncio.run(self.supervisor.route(request))

    def test_supervisor_routes_distinct_travel_intents_to_specialists(self):
        self.assertEqual(self.route_for("附近推荐什么好吃的"), "local_explore")
        self.assertEqual(self.route_for("下雨天出行要注意什么"), "realtime_guard")
        self.assertEqual(self.route_for("帮我做一张夜景海报文案"), "creative_studio")
        self.assertEqual(self.route_for("帮我订票"), "booking_guidance")
        self.assertEqual(self.route_for("生成当前行程"), "navigation")

    def test_catalog_describes_supervisor_subgraph_product_roles(self):
        names = {item["name"] for item in TravelSupervisor.catalog()}
        self.assertTrue({"navigation", "local_explore", "realtime_guard", "creative_studio"}.issubset(names))


if __name__ == "__main__":
    unittest.main()
