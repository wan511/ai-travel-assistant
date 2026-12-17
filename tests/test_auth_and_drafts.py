import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import SESSION_COOKIE, create_app
from backend.app.schemas import GeneratedItinerary, ItineraryPlanResponse, TripInput


def trip_data() -> dict:
    return {
        "city": "上海", "start_date": "2026-10-01", "end_date": "2026-10-01",
        "budget_fen": 80000, "interests": ["当地美食"],
        "daily_start": "09:00", "daily_end": "20:00", "travel_mode": "walking",
    }


def itinerary_data() -> GeneratedItinerary:
    place = {
        "id": "bund", "name": "外滩", "type": "风景名胜", "address": "中山东一路",
        "province": "上海市", "city": "上海市", "district": "黄浦区", "tel": "",
        "photo_url": "", "business_hours": "09:00-17:00", "rating": 4.5, "cost_yuan": 0,
        "location": {"longitude": 121.49, "latitude": 31.24},
    }
    return GeneratedItinerary.model_validate({
        "city": "上海", "start_date": "2026-10-01", "end_date": "2026-10-01",
        "days": [{
            "day": 1, "date": "2026-10-01", "weekday": "周四", "theme": "城市漫步",
            "summary": "外滩", "items": [{
                "id": "d1-bund", "time": "09:00", "title": "外滩", "type": "游览",
                "duration": "约 2 小时", "note": "高德地点", "estimated_cost_yuan": 0,
                "place": place,
            }],
        }],
        "map": {"city": {"name": "上海", "province": "上海市", "city": "上海市", "district": "黄浦区", "location": place["location"]}, "places": [place], "routes": []},
        "estimated_cost_yuan": 0, "budget_yuan": 800, "budget_remaining_yuan": 800,
        "budget_status": "needs_confirmation", "lodging_recommendations": [], "food_recommendations": [place],
        "budget_assumptions": ["测试估算"],
    })


class StubPlanner:
    async def plan(self, _request, progress=None):
        if progress:
            await progress("understanding", "正在理解需求…")
            await progress("checking", "正在检查预算与营业时间…")
        return ItineraryPlanResponse(
            status="complete", assistant_message="行程已生成", itinerary=itinerary_data(),
        )


class AuthenticationAndDraftTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.settings = Settings(
            app_env="test", database_path=Path(self.temporary_directory.name) / "accounts.sqlite3",
        )
        self.app = create_app(settings=self.settings, itinerary_planner_factory=lambda _: StubPlanner())

    def register(self, client: TestClient, email: str):
        return client.post("/api/auth/register", json={"email": email, "password": "correct horse battery"})

    def test_account_session_is_hashed_and_draft_is_explicitly_saved(self):
        with TestClient(self.app) as client:
            registered = self.register(client, "alice@example.test")
            self.assertEqual(registered.status_code, 201)
            self.assertIn("HttpOnly", registered.headers["set-cookie"])
            self.assertNotIn("password", registered.text.lower())
            self.assertEqual(client.get("/api/auth/me").json()["data"]["email"], "alice@example.test")

            stream = client.post("/api/itineraries/plan/stream", json={
                "trip": trip_data(), "message": "生成步行行程", "persist": False,
            })
            self.assertEqual(stream.status_code, 200)
            self.assertIn("event: progress", stream.text)
            self.assertIn('"delta": "行"', stream.text)
            self.assertIn("event: complete", stream.text)
            self.assertEqual(client.get("/api/trips").json()["data"]["trips"], [])

            saved = client.post("/api/trips/save", json={
                "trip": trip_data(), "itinerary": itinerary_data().model_dump(mode="json"),
                "messages": [{"role": "user", "content": "生成步行行程"}],
            })
            self.assertEqual(saved.status_code, 200)
            trip_id = saved.json()["data"]["trip_id"]
            self.assertTrue(trip_id)
            self.assertEqual(client.get("/api/trips").json()["data"]["trips"][0]["id"], trip_id)

            raw_token = client.cookies.get(SESSION_COOKIE)
            connection = sqlite3.connect(self.settings.database_path)
            try:
                password_hash = connection.execute("SELECT password_hash FROM users WHERE email = ?", ("alice@example.test",)).fetchone()[0]
                stored_token = connection.execute("SELECT token_hash FROM auth_sessions").fetchone()[0]
            finally:
                connection.close()
            self.assertNotEqual(password_hash, "correct horse battery")
            self.assertNotEqual(stored_token, raw_token)

            self.assertEqual(client.post("/api/auth/logout").status_code, 200)
            self.assertEqual(client.get("/api/auth/me").status_code, 401)
            logged_in = client.post("/api/auth/login", json={"email": "alice@example.test", "password": "correct horse battery"})
            self.assertEqual(logged_in.status_code, 200)
            self.assertEqual(client.get(f"/api/trips/{trip_id}").status_code, 200)

    def test_accounts_cannot_open_each_others_drafts_or_log_in_with_wrong_password(self):
        with TestClient(self.app) as alice, TestClient(self.app) as bob:
            self.assertEqual(self.register(alice, "alice@example.test").status_code, 201)
            saved = alice.post("/api/trips/save", json={
                "trip": trip_data(), "itinerary": itinerary_data().model_dump(mode="json"), "messages": [],
            })
            trip_id = saved.json()["data"]["trip_id"]
            self.assertEqual(self.register(bob, "bob@example.test").status_code, 201)
            self.assertEqual(bob.get(f"/api/trips/{trip_id}").status_code, 404)
            self.assertEqual(bob.delete(f"/api/trips/{trip_id}").status_code, 404)

        other_client = TestClient(self.app)
        try:
            failed = other_client.post("/api/auth/login", json={
                "email": "alice@example.test", "password": "definitely-wrong",
            })
            self.assertEqual(failed.status_code, 401)
        finally:
            other_client.close()

    def test_account_data_can_be_exported_and_permanently_deleted(self):
        with TestClient(self.app) as client:
            self.assertEqual(self.register(client, "delete-me@example.test").status_code, 201)
            saved = client.post("/api/trips/save", json={
                "trip": trip_data(), "itinerary": itinerary_data().model_dump(mode="json"), "messages": [],
            })
            self.assertEqual(saved.status_code, 200)
            exported = client.get("/api/account/export")
            self.assertEqual(exported.status_code, 200)
            self.assertIn("attachment;", exported.headers["content-disposition"])
            data = exported.json()["data"]
            self.assertEqual(data["account"]["email"], "delete-me@example.test")
            self.assertEqual(len(data["trips"]), 1)
            self.assertNotIn("password_hash", exported.text)

            deleted = client.delete("/api/account")
            self.assertEqual(deleted.status_code, 200)
            self.assertTrue(deleted.json()["data"]["deleted"])
            self.assertEqual(client.get("/api/auth/me").status_code, 401)
            login = client.post("/api/auth/login", json={"email": "delete-me@example.test", "password": "correct horse battery"})
            self.assertEqual(login.status_code, 401)


if __name__ == "__main__":
    unittest.main()
