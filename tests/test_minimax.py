import asyncio
import base64
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.minimax import MiniMaxService


class MiniMaxServiceTests(unittest.TestCase):
    def settings(self, **changes):
        return Settings(
            minimax_api_key="minimax-secret-must-not-appear",
            minimax_tts_model="speech-2.8-turbo",
            minimax_tts_voice_id="Chinese (Mandarin)_Warm_Girl",
            minimax_image_model="image-01",
            **changes,
        )

    def test_tts_and_cover_are_bounded_server_side_provider_calls(self):
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if request.url.path.endswith("t2a_v2"):
                return httpx.Response(200, json={
                    "data": {"audio": b"fake-mp3".hex()}, "base_resp": {"status_code": 0},
                })
            return httpx.Response(200, json={
                "data": {"image_base64": [base64.b64encode(b"fake-jpeg").decode()]},
                "base_resp": {"status_code": 0},
            })

        service = MiniMaxService(self.settings(), transport=httpx.MockTransport(handler))

        async def run():
            try:
                audio = await service.synthesize("上海第一天，外滩漫步。")
                image = await service.generate_trip_cover(city="上海", theme="初遇魔都", places=["外滩", "豫园"])
                return audio, image
            finally:
                await service.aclose()

        audio, image = asyncio.run(run())
        self.assertEqual(audio, b"fake-mp3")
        self.assertEqual(image, b"fake-jpeg")
        self.assertEqual(len(requests), 2)
        self.assertNotIn("minimax-secret-must-not-appear", requests[0].content.decode())
        self.assertEqual(requests[0].headers["authorization"], "Bearer minimax-secret-must-not-appear")
        self.assertIn(b"A premium editorial travel cover", requests[1].content)

    def test_multimodal_http_endpoints_require_configuration_and_keep_media_transient(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = self.settings(database_path=Path(directory) / "multimodal.sqlite3")

            def handler(request: httpx.Request) -> httpx.Response:
                if request.url.path.endswith("t2a_v2"):
                    return httpx.Response(200, json={"data": {"audio": b"fake-mp3".hex()}, "base_resp": {"status_code": 0}})
                return httpx.Response(200, json={
                    "data": {"image_base64": [base64.b64encode(b"fake-jpeg").decode()]}, "base_resp": {"status_code": 0},
                })

            app = create_app(
                settings=settings,
                minimax_service_factory=lambda configured: MiniMaxService(configured, transport=httpx.MockTransport(handler)),
            )
            with TestClient(app) as client:
                headers = {"X-User-ID": "multimodal-user-123"}
                narration = client.post("/api/multimodal/narration", headers=headers, json={"text": "上海第一天。"})
                cover = client.post("/api/multimodal/trip-cover", headers=headers, json={
                    "city": "上海", "theme": "初遇魔都", "places": ["外滩", "豫园"],
                })
            with TestClient(create_app(settings=Settings(database_path=Path(directory) / "disabled.sqlite3"))) as client:
                disabled_response = client.post(
                    "/api/multimodal/narration",
                    headers={"X-User-ID": "multimodal-user-123"},
                    json={"text": "上海第一天。"},
                )

        self.assertEqual(narration.status_code, 200)
        self.assertEqual(narration.headers["content-type"], "audio/mpeg")
        self.assertEqual(narration.content, b"fake-mp3")
        self.assertEqual(narration.headers["Cache-Control"], "no-store")
        self.assertEqual(cover.status_code, 200)
        self.assertEqual(cover.headers["content-type"], "image/jpeg")
        self.assertEqual(cover.content, b"fake-jpeg")
        self.assertNotIn("minimax-secret-must-not-appear", narration.text)

        self.assertEqual(disabled_response.status_code, 503)
        self.assertEqual(disabled_response.json()["code"], "MINIMAX_NOT_CONFIGURED")


if __name__ == "__main__":
    unittest.main()
