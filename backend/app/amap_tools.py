"""MCP tool definitions backed by the shared AMap service."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from .amap import AmapService, AmapServiceError
from .schemas import CityGeocodeRequest, PlaceSearchRequest, RouteRequest, WeatherRequest


class AmapToolService:
    def __init__(self, amap: AmapService) -> None:
        self._amap = amap

    @staticmethod
    def definitions() -> list[dict[str, Any]]:
        return [
            {
                "name": "amap_geocode_city",
                "description": "将中国城市名称解析为高德坐标和行政区信息。",
                "inputSchema": CityGeocodeRequest.model_json_schema(),
            },
            {
                "name": "amap_search_places",
                "description": "在指定城市内搜索景点、餐厅或其他 POI，并返回坐标和详情。",
                "inputSchema": PlaceSearchRequest.model_json_schema(),
            },
            {
                "name": "amap_plan_route",
                "description": "查询两个高德坐标之间的步行、公交或驾车路线、距离、时长和分步指引。",
                "inputSchema": RouteRequest.model_json_schema(),
            },
            {
                "name": "amap_get_weather",
                "description": "查询指定城市在所选旅行日期内的实况或天气预报，并返回温度、降雨提醒和穿搭建议。",
                "inputSchema": WeatherRequest.model_json_schema(),
            },
        ]

    async def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        try:
            if name == "amap_geocode_city":
                value = CityGeocodeRequest.model_validate(arguments)
                return await self._amap.geocode_city(value.city)
            if name == "amap_search_places":
                value = PlaceSearchRequest.model_validate(arguments)
                return await self._amap.search_places(city=value.city, keywords=value.keywords, page=value.page)
            if name == "amap_plan_route":
                value = RouteRequest.model_validate(arguments)
                return await self._amap.plan_route(
                    origin=value.origin.model_dump(),
                    destination=value.destination.model_dump(),
                    strategy=value.strategy,
                    travel_mode=value.travel_mode,
                    city=value.city,
                )
            if name == "amap_get_weather":
                value = WeatherRequest.model_validate(arguments)
                return await self._amap.get_weather(
                    city=value.city, start_date=value.start_date, end_date=value.end_date,
                )
        except ValidationError as exc:
            raise AmapServiceError("INVALID_INPUT", "请检查地图工具的输入参数。") from exc
        raise AmapServiceError("TOOL_NOT_FOUND", "请求的地图工具不存在。")
