import asyncio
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
from backend.app.schemas import ItineraryPlanRequest, TripConstraints, TripInput


class JsonModel:
    async def stream_chat(self, messages):
        self.messages = messages
        yield "{}"


def amap_response(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/geocode/geo"):
        return httpx.Response(200, json={
            "status": "1",
            "geocodes": [{
                "formatted_address": "上海市", "province": "上海市", "city": "上海市",
                "district": "黄浦区", "adcode": "310101", "location": "121.4737,31.2304",
            }],
        })
    if request.url.path.endswith("/place/text"):
        keyword = request.url.params.get("keywords", "")
        museum = "博物馆" in keyword
        park = "公园" in keyword
        names = (
            ["上海博物馆", "上海自然博物馆"] if museum
            else ["世纪公园", "复兴公园"] if park
            else ["外滩", "豫园", "南京路步行街"]
        )
        pois = [{
            "id": f"{keyword}-{index}", "name": name, "type": "博物馆" if museum else "公园" if park else "风景名胜",
            "address": f"测试地址 {index}", "pname": "上海市", "cityname": "上海市",
            "adname": "黄浦区", "tel": "", "business": "09:00-17:00",
            "location": f"121.{4800 + index},31.{2300 + index}", "photos": [],
        } for index, name in enumerate(names, start=1)]
        return httpx.Response(200, json={"status": "1", "count": str(len(pois)), "pois": pois})
    if request.url.path.endswith("/direction/driving"):
        return httpx.Response(200, json={
            "status": "1", "route": {"paths": [{
                "distance": "1200", "duration": "360", "tolls": "0", "traffic_lights": "2",
                "steps": [{
                    "instruction": "沿测试道路前行", "road": "测试道路", "distance": "1200",
                    "duration": "360", "polyline": "121.4801,31.2301;121.4802,31.2302",
                }],
            }]},
        })
    if request.url.path.endswith("/direction/walking"):
        return httpx.Response(200, json={
            "status": "1", "route": {"paths": [{
                "distance": "900", "duration": "720", "tolls": "0", "traffic_lights": "1",
                "steps": [{
                    "instruction": "步行前往", "road": "测试步道", "distance": "900",
                    "duration": "720", "polyline": "121.4801,31.2301;121.4802,31.2302",
                }],
            }]},
        })
    if request.url.path.endswith("/weather/weatherInfo"):
        if request.url.params.get("extensions") == "base":
            return httpx.Response(200, json={
                "status": "1", "lives": [{
                    "city": "上海市", "weather": "小雨", "temperature": "18", "winddirection": "东",
                    "windpower": "3", "reporttime": "2026-10-01 08:00:00",
                }],
            })
        return httpx.Response(200, json={
            "status": "1", "forecasts": [{"city": "上海市", "reporttime": "2026-10-01 08:00:00", "casts": [
                {"date": "2026-10-01", "dayweather": "小雨", "nightweather": "阴", "daytemp": "20", "nighttemp": "16", "daywind": "东", "daypower": "3"},
                {"date": "2026-10-02", "dayweather": "晴", "nightweather": "晴", "daytemp": "24", "nighttemp": "15", "daywind": "北", "daypower": "2"},
                {"date": "2026-10-03", "dayweather": "多云", "nightweather": "阴", "daytemp": "22", "nighttemp": "14", "daywind": "北", "daypower": "3"},
            ]}],
        })
    return httpx.Response(404)


class ItineraryGraphTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.settings = Settings(
            llm_api_key="config-sentinel-must-not-appear",
            llm_base_url="https://example.invalid/v1",
            llm_model="test-model",
            amap_web_service_key="web-service-sentinel",
            database_path=Path(self.temporary_directory.name) / "travel.sqlite3",
        )
        self.trip = TripInput(
            city="上海", start_date="2026-10-01", end_date="2026-10-03", budget_fen=90000,
            interests=["历史文化", "当地美食"], daily_start="09:00", daily_end="20:00",
        )

    def planner(self):
        service = AmapService(self.settings, transport=httpx.MockTransport(amap_response))
        return ItineraryPlanner(self.settings, amap_service=service, model_client_factory=lambda _: JsonModel())

    def test_graph_builds_a_structured_plan_from_tool_results_and_routes(self):
        result = asyncio.run(self.planner().plan(ItineraryPlanRequest(
            trip=self.trip, message="请安排三天历史文化旅行",
        )))
        self.assertEqual(result.status, "complete")
        self.assertIsNotNone(result.itinerary)
        itinerary = result.itinerary
        assert itinerary is not None
        self.assertEqual(itinerary.source, "amap-tools")
        self.assertEqual(len(itinerary.days), 3)
        self.assertEqual(itinerary.days[0].items[0].title, "外滩")
        self.assertEqual(itinerary.map.places[0].city, "上海市")
        self.assertTrue(itinerary.map.routes)
        self.assertEqual(itinerary.map.routes[0].distance_m, 1200)
        self.assertTrue(itinerary.weather)
        self.assertTrue(itinerary.weather.days[0].rain_alert)
        self.assertIn("带伞", itinerary.weather.days[0].outfit_advice)
        self.assertEqual(
            [handoff.agent for handoff in itinerary.collaboration],
            ["requirements", "scheduler", "places_routes", "budget_risk", "reviewer", "coordinator"],
        )
        self.assertTrue(all(handoff.summary for handoff in itinerary.collaboration))
        self.assertNotIn("config-sentinel-must-not-appear", result.model_dump_json())

    def test_walk_plan_includes_budget_opening_checks_and_progress(self):
        events: list[str] = []

        async def progress(stage: str, _text: str):
            events.append(stage)

        walking_trip = self.trip.model_copy(update={"travel_mode": "walking", "daily_end": "14:00"})
        result = asyncio.run(self.planner().plan(
            ItineraryPlanRequest(trip=walking_trip, message="生成步行行程", persist=False), progress=progress,
        ))
        assert result.itinerary is not None
        itinerary = result.itinerary
        self.assertTrue(itinerary.map.routes)
        self.assertTrue(all(route.travel_mode == "walking" for route in itinerary.map.routes))
        self.assertGreater(itinerary.estimated_cost_yuan, 0)
        self.assertEqual(itinerary.budget_yuan, 900)
        self.assertTrue(any(item.opening_conflict for day in itinerary.days for item in day.items))
        self.assertEqual(events, [
            "requirements", "places_routes", "scheduling", "places_routes", "weather", "budget_risk", "reviewing", "checking",
        ])

    def test_explicit_constraints_are_applied_and_explained_without_model_facts(self):
        constrained_trip = self.trip.model_copy(update={
            "constraints": TripConstraints(
                must_visit=["外滩"], avoid_places=["豫园"], reduced_walking=True,
                lunch_break=True, seniors=1, dietary_requirements=["素食"],
                return_transport="上海虹桥站 18:00 高铁",
            ),
        })
        result = asyncio.run(self.planner().plan(ItineraryPlanRequest(
            trip=constrained_trip, message="生成行程",
        )))
        assert result.itinerary is not None
        itinerary = result.itinerary
        planned_names = [item.title for day in itinerary.days for item in day.items]
        self.assertIn("外滩", planned_names)
        self.assertNotIn("豫园", planned_names)
        self.assertTrue(any("必去地点" in item.effect for item in itinerary.explanations))
        self.assertTrue(any("轻松节奏" in item.effect for item in itinerary.explanations))
        self.assertTrue(any(check.category == "transport" and "虹桥" in check.text for check in itinerary.pre_trip_checks))
        self.assertTrue(itinerary.data_sources)

    def test_unverified_must_visit_returns_clarification_instead_of_substitution(self):
        constrained_trip = self.trip.model_copy(update={
            "constraints": TripConstraints(must_visit=["不存在的虚构景点"]),
        })
        result = asyncio.run(self.planner().plan(ItineraryPlanRequest(
            trip=constrained_trip, message="生成行程",
        )))
        self.assertEqual(result.status, "needs_information")
        self.assertIsNone(result.itinerary)
        self.assertIn("必去地点", result.missing_fields[0])

    def test_plan_style_is_serialized_and_changes_deterministic_candidate_focus(self):
        rainy_trip = self.trip.model_copy(update={"plan_style": "rainy"})
        result = asyncio.run(self.planner().plan(ItineraryPlanRequest(trip=rainy_trip, message="生成行程")))
        assert result.itinerary is not None
        self.assertEqual(result.itinerary.plan_style, "rainy")
        self.assertEqual(result.itinerary.days[0].theme, "博物馆探索")

    def test_follow_up_replaces_day_two_with_verified_museums_and_reduces_stops(self):
        initial = asyncio.run(self.planner().plan(ItineraryPlanRequest(trip=self.trip, message="生成行程")))
        assert initial.itinerary is not None
        updated = asyncio.run(self.planner().plan(ItineraryPlanRequest(
            trip=self.trip,
            current_itinerary=initial.itinerary,
            message="减少步行，并将第二天换成博物馆",
        )))
        assert updated.itinerary is not None
        second_day = updated.itinerary.days[1]
        self.assertEqual(second_day.theme, "博物馆探索")
        self.assertTrue(all("博物馆" in item.title for item in second_day.items))
        self.assertLessEqual(len(second_day.items), 2)
        self.assertIn("少走路", updated.assistant_message)

    def test_targeted_theme_edit_only_requeries_and_replaces_the_named_day(self):
        initial = asyncio.run(self.planner().plan(ItineraryPlanRequest(trip=self.trip, message="生成行程")))
        assert initial.itinerary is not None
        first_day_before = initial.itinerary.days[0].model_dump()
        updated = asyncio.run(self.planner().plan(ItineraryPlanRequest(
            trip=self.trip,
            current_itinerary=initial.itinerary,
            message="将第二天换成公园",
        )))
        assert updated.itinerary is not None
        self.assertEqual(updated.itinerary.days[0].model_dump(), first_day_before)
        self.assertEqual(updated.itinerary.days[1].theme, "公园")
        self.assertTrue(all("公园" in item.title for item in updated.itinerary.days[1].items))
        self.assertIn("第 2 天", updated.assistant_message)

    def test_ambiguous_follow_up_is_clarified_without_rewriting_the_plan(self):
        initial = asyncio.run(self.planner().plan(ItineraryPlanRequest(trip=self.trip, message="生成行程")))
        assert initial.itinerary is not None
        result = asyncio.run(self.planner().plan(ItineraryPlanRequest(
            trip=self.trip,
            current_itinerary=initial.itinerary,
            message="帮我改得更好玩",
        )))
        self.assertEqual(result.status, "needs_information")
        self.assertIsNone(result.itinerary)
        self.assertIn("目前支持", result.assistant_message)

    def test_one_unavailable_route_keeps_verified_places_and_marks_a_warning(self):
        def unavailable_route(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/direction/driving"):
                return httpx.Response(503, json={"status": "0"})
            return amap_response(request)

        service = AmapService(self.settings, transport=httpx.MockTransport(unavailable_route))
        planner = ItineraryPlanner(self.settings, amap_service=service, model_client_factory=lambda _: JsonModel())
        result = asyncio.run(planner.plan(ItineraryPlanRequest(trip=self.trip, message="生成行程")))
        assert result.itinerary is not None
        self.assertEqual(result.status, "complete")
        self.assertTrue(result.itinerary.map.places)
        self.assertTrue(result.itinerary.warnings)
        self.assertIn("部分路线", result.assistant_message)

    def test_graph_asks_for_missing_information_before_calling_services(self):
        result = asyncio.run(self.planner().plan(ItineraryPlanRequest(message="帮我安排行程")))
        self.assertEqual(result.status, "needs_information")
        self.assertIn("目的地", result.missing_fields)
        self.assertIsNone(result.itinerary)

    def test_http_endpoint_returns_graph_result_without_credentials(self):
        client = TestClient(create_app(
            settings=self.settings,
            itinerary_planner_factory=lambda _: self.planner(),
        ))
        response = client.post("/api/itineraries/plan", json={
            "trip": self.trip.model_dump(mode="json"), "message": "生成行程",
        }, headers={"X-User-ID": "test-user-123"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["status"], "complete")
        self.assertEqual(response.json()["data"]["itinerary"]["source"], "amap-tools")
        self.assertNotIn("config-sentinel-must-not-appear", response.text)
        self.assertNotIn("web-service-sentinel", response.text)

    def test_place_feedback_is_owned_and_becomes_a_next_plan_exclusion(self):
        client = TestClient(create_app(
            settings=self.settings,
            itinerary_planner_factory=lambda _: self.planner(),
        ))
        headers = {"X-User-ID": "feedback-user-123"}
        saved = client.post("/api/preferences/place-feedback", headers=headers, json={
            "city": "上海", "place_id": "外滩-id", "place_name": "外滩", "feedback": "far",
        })
        self.assertEqual(saved.status_code, 200)
        feedback = client.get("/api/preferences/place-feedback?city=上海", headers=headers)
        self.assertEqual(feedback.status_code, 200)
        self.assertEqual(feedback.json()["data"]["feedback"][0]["feedback"], "far")
        response = client.post("/api/itineraries/plan", headers=headers, json={
            "trip": self.trip.model_dump(mode="json"), "message": "生成行程",
        })
        self.assertEqual(response.status_code, 200)
        names = [item["title"] for day in response.json()["data"]["itinerary"]["days"] for item in day["items"]]
        self.assertNotIn("外滩", names)

    def test_sqlite_records_are_owned_by_user_and_survive_app_restart(self):
        user_a = {"X-User-ID": "local-user-alpha"}
        user_b = {"X-User-ID": "local-user-bravo"}
        app = create_app(
            settings=self.settings,
            itinerary_planner_factory=lambda _: self.planner(),
        )
        with TestClient(app) as client:
            created = client.post("/api/itineraries/plan", json={
                "trip": self.trip.model_dump(mode="json"), "message": "生成行程", "persist": True,
            }, headers=user_a)
            self.assertEqual(created.status_code, 200)
            trip_id = created.json()["data"]["trip_id"]
            self.assertTrue(trip_id)
            history = client.get("/api/trips", headers=user_a)
            self.assertEqual(history.json()["data"]["trips"][0]["id"], trip_id)
            connection = sqlite3.connect(self.settings.database_path)
            try:
                query_plan = connection.execute(
                    "EXPLAIN QUERY PLAN SELECT id FROM trips WHERE user_id = ? ORDER BY updated_at DESC",
                    ("local-user-alpha",),
                ).fetchall()
            finally:
                connection.close()
            self.assertIn("idx_trips_user_updated", " ".join(str(row) for row in query_plan))
            self.assertEqual(client.get(f"/api/trips/{trip_id}", headers=user_b).status_code, 404)
            self.assertEqual(client.patch(f"/api/trips/{trip_id}", json={"title": "越权修改"}, headers=user_b).status_code, 404)
            self.assertEqual(client.delete(f"/api/trips/{trip_id}", headers=user_b).status_code, 404)
            renamed = client.patch(f"/api/trips/{trip_id}", json={"title": "国庆上海行"}, headers=user_a)
            self.assertEqual(renamed.status_code, 200)
            preferences = client.get("/api/preferences", headers=user_a).json()["data"]
            self.assertEqual(preferences["default_city"], "上海")
            self.assertEqual(preferences["interests"], ["历史文化", "当地美食"])

        restarted_app = create_app(
            settings=self.settings,
            itinerary_planner_factory=lambda _: self.planner(),
        )
        with TestClient(restarted_app) as restarted:
            restored = restarted.get(f"/api/trips/{trip_id}", headers=user_a)
            self.assertEqual(restored.status_code, 200)
            self.assertEqual(restored.json()["data"]["title"], "国庆上海行")
            self.assertEqual(len(restored.json()["data"]["messages"]), 2)
            deleted = restarted.delete(f"/api/trips/{trip_id}", headers=user_a)
            self.assertEqual(deleted.status_code, 200)
            self.assertEqual(restarted.get("/api/trips", headers=user_a).json()["data"]["trips"], [])


if __name__ == "__main__":
    unittest.main()
