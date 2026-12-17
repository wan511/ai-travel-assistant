import asyncio
import json
import unittest
from datetime import date

import httpx
from fastapi.testclient import TestClient

from backend.app.amap import AmapService
from backend.app.amap_tools import AmapToolService
from backend.app.config import Settings
from backend.app.main import create_app
from backend.mcp_server import handle_mcp_request


def mock_amap_response(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/geocode/geo"):
        return httpx.Response(200, json={
            "status": "1",
            "geocodes": [{
                "formatted_address": "上海市", "province": "上海市", "city": "上海市",
                "district": "黄浦区", "adcode": "310101", "location": "121.4737,31.2304",
            }],
        })
    if request.url.path.endswith("/place/text"):
        return httpx.Response(200, json={
            "status": "1", "count": "1", "pois": [{
                "id": "poi-1", "name": "外滩", "type": "风景名胜", "address": "中山东一路",
                "pname": "上海市", "cityname": "上海市", "adname": "黄浦区", "tel": "",
                "location": "121.4903,31.2417", "business": "全天开放",
                "photos": [{"url": "https://example.invalid/bund.jpg"}],
            }],
        })
    if request.url.path.endswith("/direction/driving"):
        return httpx.Response(200, json={
            "status": "1", "route": {"paths": [{
                "distance": "2200", "duration": "540", "tolls": "0", "traffic_lights": "3",
                "steps": [{
                    "instruction": "沿中山东一路向北", "road": "中山东一路", "distance": "2200",
                    "duration": "540", "polyline": "121.4737,31.2304;121.4903,31.2417",
                }],
            }]},
        })
    if request.url.path.endswith("/direction/walking"):
        return httpx.Response(200, json={
            "status": "1", "route": {"paths": [{
                "distance": "800", "duration": "600", "tolls": "0", "traffic_lights": "1",
                "steps": [{
                    "instruction": "步行前往", "road": "测试步道", "distance": "800",
                    "duration": "600", "polyline": "121.4737,31.2304;121.4800,31.2350",
                }],
            }]},
        })
    if request.url.path.endswith("/direction/transit/integrated"):
        return httpx.Response(200, json={
            "status": "1", "route": {"transits": [{
                "distance": "3200", "duration": "1500", "cost": "3",
                "segments": [{
                    "walking": {"steps": [{
                        "instruction": "步行至车站", "road": "测试路", "distance": "200", "duration": "180",
                        "polyline": "121.4737,31.2304;121.4740,31.2310",
                    }]},
                    "bus": {"buslines": [{
                        "name": "地铁 1 号线", "distance": "3000", "duration": "1200",
                        "polyline": "121.4740,31.2310;121.4903,31.2417",
                    }]},
                }],
            },
            ]},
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


class AmapToolsTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(
            amap_web_service_key="config-sentinel-must-not-appear",
            amap_js_key="public-browser-key",
            amap_security_code="browser-security-code",
        )
        self.transport = httpx.MockTransport(mock_amap_response)

    def service(self):
        return AmapService(self.settings, transport=self.transport)

    def test_service_geocodes_searches_and_plans_route(self):
        async def run():
            service = self.service()
            city = await service.geocode_city("上海")
            places = await service.search_places(city="上海", keywords="外滩")
            route = await service.plan_route(origin=city["location"], destination=places["places"][0]["location"])
            return city, places, route

        city, places, route = asyncio.run(run())
        self.assertEqual(city["location"], {"longitude": 121.4737, "latitude": 31.2304})
        self.assertEqual(places["places"][0]["name"], "外滩")
        self.assertEqual(route["distance_m"], 2200)
        self.assertIn("121.4903", route["polyline"])

    def test_service_supports_walking_and_transit_routes(self):
        async def run():
            service = self.service()
            origin = {"longitude": 121.4737, "latitude": 31.2304}
            destination = {"longitude": 121.4903, "latitude": 31.2417}
            walking = await service.plan_route(
                origin=origin, destination=destination, travel_mode="walking",
            )
            transit = await service.plan_route(
                origin=origin, destination=destination, travel_mode="transit", city="上海",
            )
            return walking, transit

        walking, transit = asyncio.run(run())
        self.assertEqual((walking["travel_mode"], walking["distance_m"]), ("walking", 800))
        self.assertEqual((transit["travel_mode"], transit["tolls_yuan"]), ("transit", 3.0))
        self.assertIn("地铁", transit["steps"][1]["instruction"])

    def test_service_weather_returns_selected_dates_and_rain_advice(self):
        report = asyncio.run(self.service().get_weather(
            city="上海", start_date=date(2026, 10, 1), end_date=date(2026, 10, 4),
        ))
        self.assertEqual(len(report["days"]), 4)
        self.assertTrue(report["days"][0]["rain_alert"])
        self.assertIn("带伞", report["days"][0]["outfit_advice"])
        self.assertEqual(report["days"][-1]["status"], "unavailable")

    def test_service_reuses_its_client_and_caches_identical_requests(self):
        requests: list[httpx.Request] = []

        def count_then_respond(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return mock_amap_response(request)

        async def run():
            service = AmapService(self.settings, transport=httpx.MockTransport(count_then_respond))
            first = await service.geocode_city("上海")
            second = await service.geocode_city("上海")
            client = service._client
            await service.aclose()
            return first, second, client

        first, second, client = asyncio.run(run())
        self.assertEqual(first, second)
        self.assertEqual(len(requests), 1)
        self.assertIsNotNone(client)
        self.assertTrue(client.is_closed)

    def test_mcp_tools_list_and_call_are_independently_valid(self):
        async def run():
            tools = AmapToolService(self.service())
            initialized = await handle_mcp_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, tools)
            listed = await handle_mcp_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, tools)
            called = await handle_mcp_request({
                "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": "amap_geocode_city", "arguments": {"city": "上海"}},
            }, tools)
            return initialized, listed, called

        initialized, listed, called = asyncio.run(run())
        self.assertEqual(initialized["result"]["serverInfo"]["name"], "amap-tools")
        self.assertEqual({tool["name"] for tool in listed["result"]["tools"]}, {
            "amap_geocode_city", "amap_search_places", "amap_plan_route", "amap_get_weather",
        })
        self.assertEqual(called["result"]["structuredContent"]["name"], "上海市")

    def test_http_map_api_uses_shared_service_and_keeps_web_key_server_side(self):
        services: list[AmapService] = []

        def make_service(_: Settings) -> AmapService:
            service = self.service()
            services.append(service)
            return service

        client = TestClient(create_app(
            settings=self.settings,
            amap_service_factory=make_service,
        ))
        config = client.get("/api/maps/client-config")
        self.assertEqual(config.status_code, 200)
        self.assertTrue(config.json()["enabled"])
        self.assertNotIn("config-sentinel-must-not-appear", config.text)

        response = client.post("/api/maps/places/search", json={"city": "上海", "keywords": "外滩"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["places"][0]["id"], "poi-1")
        self.assertNotIn("config-sentinel-must-not-appear", response.text)
        weather = client.post("/api/weather", json={
            "city": "上海", "start_date": "2026-10-01", "end_date": "2026-10-01",
        })
        self.assertEqual(weather.status_code, 200)
        self.assertTrue(weather.json()["data"]["days"][0]["rain_alert"])
        self.assertEqual(len(services), 1)

    def test_mcp_tool_error_does_not_reflect_configuration_values(self):
        settings = Settings(amap_web_service_key="")
        tools = AmapToolService(AmapService(settings))
        response = asyncio.run(handle_mcp_request({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "amap_geocode_city", "arguments": {"city": "上海"}},
        }, tools))
        payload = json.loads(response["result"]["content"][0]["text"])
        self.assertTrue(response["result"]["isError"])
        self.assertEqual(payload["code"], "AMAP_NOT_CONFIGURED")
        self.assertNotIn("api_key", response["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
