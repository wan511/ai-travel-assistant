import sqlite3
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend.app.amap import AmapService
from backend.app.config import Settings
from backend.app.itinerary import ItineraryPlanner
from backend.app.main import create_app
from backend.app.schemas import TripInput
from test_itinerary_graph import JsonModel, amap_response


class SharingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.settings = Settings(
            database_path=Path(self.directory.name) / "sharing.sqlite3",
            llm_api_key="never-export-model-key", llm_model="test", llm_base_url="https://example.invalid/v1",
            amap_web_service_key="never-export-map-key", amap_js_key="", amap_security_code="",
        )
        self.owner = {"X-User-ID": "share-owner-alpha"}
        self.other = {"X-User-ID": "share-owner-bravo"}
        self.trip = TripInput(city="上海", start_date="2026-10-01", end_date="2026-10-03",
                              budget_fen=90000, interests=["历史文化"])
        self.client = TestClient(self.app())
        self.addCleanup(self.client.close)
        created = self.client.post("/api/itineraries/plan", headers=self.owner, json={
            "trip": self.trip.model_dump(mode="json"), "message": "私人聊天暗号不要公开", "persist": True,
        })
        self.assertEqual(created.status_code, 200)
        self.trip_id = created.json()["data"]["trip_id"]
        self.url = f"/api/trips/{self.trip_id}"

    def app(self):
        return create_app(settings=self.settings, itinerary_planner_factory=lambda _: ItineraryPlanner(
            self.settings, amap_service=AmapService(self.settings, transport=httpx.MockTransport(amap_response)),
            model_client_factory=lambda _: JsonModel(),
        ))

    def create_share(self):
        response = self.client.post(f"{self.url}/shares", headers=self.owner)
        self.assertEqual(response.status_code, 201)
        return response.json()["data"]

    def test_snapshot_stays_fixed_after_edit_and_restart_and_exports_same_version(self):
        first = self.create_share()
        self.assertRegex(first["token"], r"^[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}$")
        self.assertTrue(first["expires_at"])
        snapshot_url = f"/api/shares/{first['token']}"
        before = self.client.get(snapshot_url)
        self.assertEqual(before.status_code, 200)  # No owner header required.
        self.assertEqual(before.headers["Cache-Control"], "no-store")
        self.assertEqual(before.headers["Referrer-Policy"], "no-referrer")
        data = before.json()["data"]
        self.assertEqual(set(data), {"title", "created_at", "source_updated_at", "expires_at", "itinerary"})
        for private in ["私人聊天暗号不要公开", "never-export-model-key", "never-export-map-key", "share-owner-alpha", "budget_fen", "messages", "interests"]:
            self.assertNotIn(private, before.text)
        updated = self.client.post("/api/itineraries/plan", headers=self.owner, json={
            "trip": self.trip.model_dump(mode="json"), "trip_id": self.trip_id,
            "current_itinerary": self.client.get(self.url, headers=self.owner).json()["data"]["itinerary"],
            "message": "将第二天换成博物馆", "persist": True,
        })
        self.assertEqual(updated.status_code, 200)
        self.client.patch(self.url, headers=self.owner, json={"title": "修改后的博物馆之旅"})
        self.assertEqual(self.client.get(snapshot_url).json()["data"], data)
        second = self.create_share()
        self.assertNotEqual(second["token"], first["token"])
        self.assertEqual(len(self.client.get(f"{self.url}/shares", headers=self.owner).json()["data"]["shares"]), 2)
        latest = self.client.get(f"{self.url}/export", headers=self.owner)
        exported = self.client.get(f"{snapshot_url}/export")
        self.assertEqual(exported.status_code, 200)
        self.assertTrue(exported.headers["content-type"].startswith("text/plain"))
        self.assertIn("attachment;", exported.headers["content-disposition"])
        self.assertTrue(exported.content.startswith(b"\xef\xbb\xbf"))  # Windows-friendly UTF-8 BOM.
        self.assertIn("外滩", exported.text)
        self.assertIn("路线：", exported.text)
        self.assertIn("1200 米", exported.text)
        self.assertNotIn("修改后的博物馆之旅", exported.text)
        self.assertIn("修改后的博物馆之旅", latest.text)
        self.assertNotIn("私人聊天暗号不要公开", latest.text + exported.text)
        calendar = self.client.get(f"{self.url}/export?export_format=ics", headers=self.owner)
        self.assertEqual(calendar.status_code, 200)
        self.assertTrue(calendar.headers["content-type"].startswith("text/calendar"))
        self.assertIn("BEGIN:VCALENDAR", calendar.text)
        self.assertIn("SUMMARY:", calendar.text)
        map_collection = self.client.get(f"{self.url}/export?export_format=geojson", headers=self.owner)
        self.assertEqual(map_collection.status_code, 200)
        self.assertTrue(map_collection.headers["content-type"].startswith("application/geo+json"))
        self.assertEqual(map_collection.json()["type"], "FeatureCollection")
        self.assertTrue(map_collection.json()["features"])
        pdf = self.client.get(f"{self.url}/export?export_format=pdf", headers=self.owner)
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.headers["content-type"].startswith("application/pdf"))
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        connection = sqlite3.connect(self.settings.database_path)
        try:
            stored_tokens = [row[0] for row in connection.execute("SELECT token FROM trip_shares").fetchall()]
        finally:
            connection.close()
        self.assertIn(first["token"].split(".", 1)[0], stored_tokens)
        self.assertNotIn(first["token"], stored_tokens)
        with TestClient(self.app()) as restarted:
            self.assertEqual(restarted.get(snapshot_url).json()["data"], data)
            self.assertEqual(restarted.get(f"{snapshot_url}/export").content, exported.content)

    def test_sharing_and_owner_export_enforce_ownership_and_revocation(self):
        share = self.create_share()
        path = f"{self.url}/shares/{share['token']}"
        for method, endpoint in [("post", f"{self.url}/shares"), ("get", f"{self.url}/shares"),
                                 ("get", f"{self.url}/export"), ("delete", path)]:
            self.assertEqual(getattr(self.client, method)(endpoint, headers=self.other).status_code, 404)
            self.assertEqual(getattr(self.client, method)(endpoint).status_code, 400)
        self.assertEqual(self.client.delete(path, headers=self.owner).status_code, 200)
        self.assertEqual(self.client.get(f"/api/shares/{share['token']}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/shares/{share['token']}/export").status_code, 404)
        self.assertEqual(self.client.get(f"{self.url}/shares", headers=self.owner).json()["data"]["shares"], [])
        self.assertEqual(self.client.get(self.url, headers=self.owner).status_code, 200)

    def test_share_creation_is_idempotent_when_the_client_retries(self):
        headers = {**self.owner, "Idempotency-Key": "share-retry-key-2026"}
        first = self.client.post(f"{self.url}/shares", headers=headers)
        second = self.client.post(f"{self.url}/shares", headers=headers)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(first.json()["data"], second.json()["data"])
        shares = self.client.get(f"{self.url}/shares", headers=self.owner).json()["data"]["shares"]
        self.assertEqual(len(shares), 1)
        invalid = self.client.post(f"{self.url}/shares", headers={**self.owner, "Idempotency-Key": "bad key"})
        self.assertEqual(invalid.status_code, 400)

    def test_delete_cascades_all_snapshots_and_invalid_links_fail_safely(self):
        shares = [self.create_share(), self.create_share()]
        self.assertEqual(self.client.delete(self.url, headers=self.owner).status_code, 200)
        for share in shares:
            self.assertEqual(self.client.get(f"/api/shares/{share['token']}").status_code, 404)
        self.assertEqual(self.client.get("/api/shares/" + "x" * 43).json()["code"], "SHARE_NOT_FOUND")
        self.assertEqual(self.client.get("/api/shares/invalid").status_code, 422)

    def test_expired_share_is_deleted_and_cannot_be_read_or_exported(self):
        share = self.create_share()
        connection = sqlite3.connect(self.settings.database_path)
        try:
            connection.execute("UPDATE trip_shares SET expires_at = ? WHERE token = ?", (
                "2000-01-01T00:00:00+00:00", share["token"].split(".", 1)[0],
            ))
            connection.commit()
        finally:
            connection.close()

        self.assertEqual(self.client.get(f"/api/shares/{share['token']}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/shares/{share['token']}/export").status_code, 404)
        self.assertEqual(self.client.get(f"{self.url}/shares", headers=self.owner).json()["data"]["shares"], [])

    def test_public_page_deep_link_and_share_indexes(self):
        # Exercise the built-server route without requiring build artifacts in a clean checkout.
        share = self.create_share()
        static = Path(self.directory.name) / "static"
        static.mkdir()
        (static / "index.html").write_text('<html><div id="root"></div></html>', encoding="utf-8")
        with TestClient(create_app(settings=self.settings, static_dir=static)) as built:
            response = built.get(share["path"])
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers["content-type"])
        self.assertIn("noindex", response.headers["X-Robots-Tag"])
        self.assertEqual(self.client.get("/api/shares/does-not-exist").status_code, 422)
        connection = sqlite3.connect(self.settings.database_path)
        try:
            query = connection.execute("EXPLAIN QUERY PLAN SELECT token FROM trip_shares WHERE trip_id = ? AND user_id = ? ORDER BY created_at DESC", (self.trip_id, "share-owner-alpha")).fetchall()
            lookup = connection.execute(
                "EXPLAIN QUERY PLAN SELECT title FROM trip_shares WHERE token = ?",
                (share["token"].split(".", 1)[0],),
            ).fetchall()
        finally:
            connection.close()
        self.assertIn("idx_trip_shares_trip_user_created", str(query))
        self.assertIn("USING INDEX", str(lookup))


if __name__ == "__main__":
    unittest.main()
