import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.llm import ModelClientError
from backend.app.main import create_app
from backend.app.travel_assistant import detect_page_action


class StreamingModel:
    async def stream_chat(self, messages):
        self.messages = messages
        yield "这是"
        yield "流式回复。"


class FailingModel:
    async def stream_chat(self, messages):
        raise ModelClientError("MODEL_TIMEOUT", "模型服务响应超时，请稍后重试。")
        yield ""  # Makes this an async generator for the test double.


class BrokenModel:
    async def stream_chat(self, messages):
        raise RuntimeError("config-sentinel-must-not-appear")
        yield ""  # Makes this an async generator for the test double.


class ApplicationTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(create_app(settings=Settings(
            llm_api_key="", llm_base_url="", llm_model="qwen-plus",
            amap_web_service_key="", amap_js_key="", amap_security_code="",
        )))
        self.valid = {
            "city": "上海", "start_date": "2026-10-30", "end_date": "2026-11-01",
            "budget_fen": 90000, "interests": [], "daily_start": "09:00", "daily_end": "21:00",
        }

    def test_health_reports_actual_capabilities_without_secrets(self):
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["request_id"], response.headers["X-Request-ID"])
        self.assertTrue(data["capabilities"]["trip_validation"])
        self.assertFalse(data["capabilities"]["itinerary_generation"])
        self.assertNotIn("api_key", response.text)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    def test_rate_limit_is_scoped_to_client_cost_category_and_returns_safe_response(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings(
                database_path=Path(directory) / "rate-limit.sqlite3",
                api_rate_limit=2,
                costly_api_rate_limit=1,
                rate_limit_window_seconds=60,
            )
            client = TestClient(create_app(settings=settings))
            first = client.post("/api/trips/validate", json=self.valid)
            second = client.post("/api/trips/validate", json=self.valid)
            limited = client.post("/api/trips/validate", json=self.valid)

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(limited.status_code, 429)
        self.assertEqual(limited.json()["code"], "RATE_LIMITED")
        self.assertEqual(limited.json()["request_id"], limited.headers["X-Request-ID"])
        self.assertEqual(limited.headers["Retry-After"], "60")
        self.assertEqual(limited.headers["X-RateLimit-Remaining"], "0")

    def test_request_body_limit_rejects_large_input_before_parsing(self):
        with tempfile.TemporaryDirectory() as directory:
            client = TestClient(create_app(settings=Settings(
                database_path=Path(directory) / "body-limit.sqlite3", max_request_body_bytes=1024,
            )))
            response = client.post("/api/trips/validate", content=b"x" * 2048, headers={"content-type": "application/json"})
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json()["code"], "REQUEST_TOO_LARGE")
        self.assertEqual(response.json()["request_id"], response.headers["X-Request-ID"])

    def test_production_security_headers_include_a_restrictive_baseline(self):
        with tempfile.TemporaryDirectory() as directory:
            client = TestClient(create_app(settings=Settings(
                app_env="production", database_path=Path(directory) / "production.sqlite3",
            )))
            response = client.get("/api/health")

        self.assertEqual(response.status_code, 200)
        self.assertIn("default-src 'self'", response.headers["Content-Security-Policy"])
        self.assertEqual(response.headers["Strict-Transport-Security"], "max-age=31536000; includeSubDomains")

    def test_production_rejects_untrusted_hosts(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings(
                app_env="production", trusted_hosts="testserver,travel.example",
                database_path=Path(directory) / "trusted-hosts.sqlite3",
            )
            with TestClient(create_app(settings=settings)) as client:
                self.assertEqual(client.get("/api/health", headers={"host": "travel.example"}).status_code, 200)
                self.assertEqual(client.get("/api/health", headers={"host": "attacker.example"}).status_code, 400)

    def test_cross_month_dates_and_explicit_defaults(self):
        response = self.client.post("/api/trips/validate", json=self.valid)
        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(data["days"], 3)
        self.assertEqual(data["budget_fen"], 90000)
        self.assertEqual(data["interests"], ["历史文化", "当地美食"])
        self.assertTrue(any("默认" in item for item in data["assumptions"]))

    def test_past_dates_are_rejected_by_the_server(self):
        response = self.client.post("/api/trips/validate", json=self.valid | {
            "start_date": "2020-01-01", "end_date": "2020-01-03",
        })
        self.assertEqual(response.status_code, 422)
        self.assertTrue(any(issue["field"] == "start_date" for issue in response.json()["field_errors"]))

    def test_invalid_ranges_budget_and_unknown_interests(self):
        cases = [
            {"end_date": "2026-10-29"}, {"end_date": "2026-11-07"},
            {"daily_end": "08:00"}, {"daily_end": "09:00"},
            {"daily_start": "99:00"}, {"budget_fen": 0}, {"budget_fen": -100},
            {"budget_fen": 10.5}, {"city": " "}, {"interests": ["不存在的标签"]},
            {"start_date": "2026-02-30"}, {"unexpected_secret": "must-not-echo"},
        ]
        for change in cases:
            with self.subTest(change=change):
                response = self.client.post("/api/trips/validate", json=self.valid | change)
                self.assertEqual(response.status_code, 422)
                self.assertTrue(response.json()["field_errors"])
                self.assertNotIn("must-not-echo", response.text)

    def test_one_day_and_seven_day_boundaries(self):
        for end, expected in [("2026-10-30", 1), ("2026-11-05", 7)]:
            with self.subTest(days=expected):
                data = self.client.post("/api/trips/validate", json=self.valid | {"end_date": end}).json()
                self.assertEqual(data["data"]["days"], expected)

    def test_missing_budget_is_not_silently_defaulted(self):
        del self.valid["budget_fen"]
        response = self.client.post("/api/trips/validate", json=self.valid)
        self.assertEqual(response.status_code, 422)

    def test_built_homepage_does_not_swallow_unknown_api(self):
        with tempfile.TemporaryDirectory() as directory:
            static = Path(directory)
            (static / "index.html").write_text("<!doctype html><title>Travel</title>", encoding="utf-8")
            client = TestClient(create_app(static_dir=static))
            self.assertEqual(client.get("/").status_code, 200)
            response = client.get("/api/missing")
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json()["code"], "NOT_FOUND")
            self.assertEqual(client.get("/missing.js").status_code, 404)

    def test_chat_requires_server_side_model_configuration(self):
        settings = Settings(llm_api_key="", llm_base_url="", llm_model="qwen-plus")
        client = TestClient(create_app(settings=settings))
        response = client.post("/api/chat/stream", json={"messages": [{"role": "user", "content": "你好"}]})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "MODEL_NOT_CONFIGURED")
        self.assertNotIn("api_key", response.text)

    def test_chat_relays_safe_sse_deltas_without_configuration_values(self):
        model = StreamingModel()
        settings = Settings(
            llm_api_key="config-sentinel-must-not-appear",
            llm_base_url="https://example.invalid/v1",
            llm_model="test-model",
        )
        client = TestClient(create_app(settings=settings, model_client_factory=lambda _: model))
        response = client.post("/api/chat/stream", json={"messages": [{"role": "user", "content": "你好"}]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"].split(";", 1)[0], "text/event-stream")
        self.assertIn('event: delta', response.text)
        self.assertIn('这是', response.text)
        self.assertIn('event: done', response.text)
        self.assertNotIn("config-sentinel-must-not-appear", response.text)
        self.assertEqual(model.messages, [{"role": "user", "content": "你好"}])

    def test_kimi_assistant_streams_help_and_only_emits_allowlisted_actions(self):
        model = StreamingModel()
        settings = Settings(
            llm_api_key="config-sentinel-must-not-appear",
            llm_base_url="https://example.invalid/v1",
            llm_model="kimi-test-model",
        )
        client = TestClient(create_app(settings=settings, model_client_factory=lambda _: model))
        response = client.post("/api/assistant/stream", json={
            "messages": [{"role": "user", "content": "生成行程"}],
            "context": {"city": "上海", "has_draft": False, "has_saved_trip": False, "map_available": True},
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn("event: delta", response.text)
        self.assertIn("event: action", response.text)
        self.assertIn('"name": "generate_itinerary"', response.text)
        self.assertEqual(model.messages[0]["role"], "system")
        self.assertEqual(model.messages[1], {"role": "user", "content": "生成行程"})
        self.assertNotIn("config-sentinel-must-not-appear", response.text)

        booking = client.post("/api/assistant/stream", json={
            "messages": [{"role": "user", "content": "帮我订票"}],
        })
        self.assertEqual(booking.status_code, 200)
        self.assertIn('event: agent', booking.text)
        self.assertIn('"name": "booking_guidance"', booking.text)
        self.assertIn("订票指导智能体", model.messages[0]["content"])
        self.assertNotIn("event: action", booking.text)
        self.assertEqual(detect_page_action("搜索外滩"), {"name": "search_places", "keyword": "外滩"})
        self.assertIsNone(detect_page_action("如何保存行程？"))
        self.assertIsNone(detect_page_action("帮我订票"))

    def test_chat_stream_reports_safe_timeout_event(self):
        settings = Settings(
            llm_api_key="config-sentinel-must-not-appear",
            llm_base_url="https://example.invalid/v1",
            llm_model="test-model",
        )
        client = TestClient(create_app(settings=settings, model_client_factory=lambda _: FailingModel()))
        response = client.post("/api/chat/stream", json={"messages": [{"role": "user", "content": "你好"}]})
        self.assertEqual(response.status_code, 200)
        self.assertIn('"code": "MODEL_TIMEOUT"', response.text)
        self.assertNotIn("config-sentinel-must-not-appear", response.text)

    def test_chat_stream_does_not_reflect_upstream_failure_details(self):
        settings = Settings(
            llm_api_key="config-sentinel-must-not-appear",
            llm_base_url="https://example.invalid/v1",
            llm_model="test-model",
        )
        client = TestClient(create_app(settings=settings, model_client_factory=lambda _: BrokenModel()))
        response = client.post("/api/chat/stream", json={"messages": [{"role": "user", "content": "你好"}]})
        self.assertEqual(response.status_code, 200)
        self.assertIn('"code": "MODEL_REQUEST_FAILED"', response.text)
        self.assertNotIn("config-sentinel-must-not-appear", response.text)


if __name__ == "__main__":
    unittest.main()
