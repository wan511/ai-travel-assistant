"""Server-side AMap Web Service client shared by HTTP and MCP interfaces."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from datetime import date, datetime, timedelta, timezone
from time import monotonic
from typing import Any

import httpx

from .config import Settings
from .resilience import CircuitBreaker, CircuitOpenError, retry_async

AMAP_API_BASE = "https://restapi.amap.com/v3"

# A narrowly scoped continuity fallback for the default product city. It is
# used only when AMap's geocoding engine itself returns a 3xxxx server error;
# POIs, routes, weather and user-facing place facts still come from AMap.
_KNOWN_CITY_FALLBACKS: dict[str, dict[str, Any]] = {
    "上海": {
        "name": "上海", "province": "上海市", "city": "上海市", "district": "",
        "adcode": "310000", "location": {"longitude": 121.4737, "latitude": 31.2304},
        "source": "fallback_city_center",
    },
    "上海市": {
        "name": "上海", "province": "上海市", "city": "上海市", "district": "",
        "adcode": "310000", "location": {"longitude": 121.4737, "latitude": 31.2304},
        "source": "fallback_city_center",
    },
}


class AmapServiceError(Exception):
    """An AMap failure with a predefined, browser-safe message."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def _coordinate(value: str | None) -> dict[str, float] | None:
    if not isinstance(value, str):
        return None
    parts = value.split(",")
    if len(parts) != 2:
        return None
    try:
        return {"longitude": float(parts[0]), "latitude": float(parts[1])}
    except ValueError:
        return None


def _number(value: object) -> float | None:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _known_city_fallback(city: str) -> dict[str, Any] | None:
    value = _KNOWN_CITY_FALLBACKS.get(city.strip())
    return dict(value) if value is not None else None


def _has_rain(weather: str) -> bool:
    return "雨" in weather or "雷" in weather


def _outfit_advice(*, weather: str, low: float | None, high: float | None, wind_power: str) -> str:
    reference = high if high is not None else low
    if reference is None:
        advice = "天气温度待更新，建议出发前按当地体感增减衣物。"
    elif reference >= 32:
        advice = "短袖或轻薄速干衣更合适，注意防晒和补水。"
    elif reference >= 25:
        advice = "短袖搭配轻薄外层即可，早晚可备一件薄衫。"
    elif reference >= 15:
        advice = "长袖或薄外套更舒适，早晚注意保暖。"
    elif reference >= 8:
        advice = "建议穿夹克、卫衣或针织外套，早晚加一层。"
    else:
        advice = "建议保暖外套和长裤，注意颈部与手部保暖。"
    if _has_rain(weather):
        advice += " 有降水可能，请带伞并注意路滑。"
    elif "雪" in weather:
        advice += " 可能有降雪，请穿防滑鞋并留意交通变化。"
    if wind_power and any(mark in wind_power for mark in ("5", "6", "7", "8", "9")):
        advice += " 风力较明显，可准备防风外层。"
    return advice


def _safe_amap_error(data: dict[str, Any]) -> AmapServiceError:
    code = str(data.get("infocode", ""))
    if code in {"10001", "10002", "10003", "10007", "10008"}:
        return AmapServiceError("AMAP_AUTH_FAILED", "地图服务认证失败，请联系管理员检查服务端配置。")
    if code in {"10003", "10004", "10020", "10021"}:
        return AmapServiceError("AMAP_RATE_LIMITED", "地图服务当前繁忙，请稍后重试。")
    return AmapServiceError("AMAP_REQUEST_FAILED", "地图服务请求失败，请稍后重试。")


class AmapService:
    """A small adapter for AMap's V3 geocode, POI and multi-mode routes."""

    def __init__(self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._api_key = settings.amap_web_service_key.get_secret_value()
        self._timeout_seconds = settings.amap_timeout_seconds
        self._transport = transport
        self._cache_seconds = settings.amap_cache_seconds
        self._cache_max_entries = settings.amap_cache_max_entries
        self._max_connections = settings.amap_max_connections
        self._max_retries = settings.amap_max_retries
        self._retry_base_seconds = settings.amap_retry_base_seconds
        self._circuit_breaker = CircuitBreaker(
            failure_threshold=settings.amap_circuit_failure_threshold,
            reset_seconds=settings.amap_circuit_reset_seconds,
        )
        self._client: httpx.AsyncClient | None = None
        self._cache: OrderedDict[tuple[str, tuple[tuple[str, str], ...]], tuple[float, dict[str, Any]]] = OrderedDict()

    async def aclose(self) -> None:
        """Release the connection pool when the owning application shuts down."""
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()

    def _client_for_request(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=AMAP_API_BASE,
                timeout=httpx.Timeout(self._timeout_seconds),
                transport=self._transport,
                limits=httpx.Limits(
                    max_connections=self._max_connections,
                    max_keepalive_connections=min(10, self._max_connections),
                ),
            )
        return self._client

    @staticmethod
    def _cache_key(path: str, params: dict[str, Any]) -> tuple[str, tuple[tuple[str, str], ...]]:
        return path, tuple(sorted((name, str(value)) for name, value in params.items()))

    def _cached_response(self, key: tuple[str, tuple[tuple[str, str], ...]]) -> dict[str, Any] | None:
        if self._cache_seconds <= 0 or self._cache_max_entries <= 0:
            return None
        item = self._cache.get(key)
        if item is None:
            return None
        expires_at, value = item
        if expires_at <= monotonic():
            self._cache.pop(key, None)
            return None
        self._cache.move_to_end(key)
        return value

    def _store_cached_response(self, key: tuple[str, tuple[tuple[str, str], ...]], value: dict[str, Any]) -> None:
        if self._cache_seconds <= 0 or self._cache_max_entries <= 0:
            return
        self._cache[key] = (monotonic() + self._cache_seconds, value)
        self._cache.move_to_end(key)
        while len(self._cache) > self._cache_max_entries:
            self._cache.popitem(last=False)

    async def geocode_city(self, city: str) -> dict[str, Any]:
        try:
            data = await self._request("/geocode/geo", {"address": city, "city": city})
        except AmapServiceError as exc:
            fallback = _known_city_fallback(city)
            if exc.code == "AMAP_REQUEST_FAILED" and fallback is not None:
                return fallback
            raise
        geocodes = data.get("geocodes")
        if not isinstance(geocodes, list) or not geocodes:
            raise AmapServiceError("AMAP_NOT_FOUND", "未找到该城市的位置，请调整城市名称后重试。")
        geocode = geocodes[0]
        if not isinstance(geocode, dict):
            raise AmapServiceError("AMAP_NOT_FOUND", "未找到该城市的位置，请调整城市名称后重试。")
        location = _coordinate(geocode.get("location"))
        if not location:
            raise AmapServiceError("AMAP_NOT_FOUND", "未找到该城市的位置，请调整城市名称后重试。")
        return {
            "name": geocode.get("formatted_address") or city,
            "province": geocode.get("province") or "",
            "city": geocode.get("city") or city,
            "district": geocode.get("district") or "",
            "adcode": str(geocode.get("adcode") or ""),
            "location": location,
        }

    async def get_weather(self, *, city: str, start_date: date, end_date: date) -> dict[str, Any]:
        """Return only selected dates; AMap supplies today plus two future days."""
        try:
            geocode_data = await self._request("/geocode/geo", {"address": city, "city": city})
            geocodes = geocode_data.get("geocodes")
            first = geocodes[0] if isinstance(geocodes, list) and geocodes else None
            adcode = str(first.get("adcode") or "") if isinstance(first, dict) else ""
        except AmapServiceError as exc:
            fallback = _known_city_fallback(city)
            if exc.code != "AMAP_REQUEST_FAILED" or fallback is None:
                raise
            adcode = str(fallback["adcode"])
        if not adcode:
            raise AmapServiceError("AMAP_NOT_FOUND", "未找到可查询天气的城市编码，请调整城市名称后重试。")

        live_data, forecast_data = await asyncio.gather(
            self._request("/weather/weatherInfo", {"city": adcode, "extensions": "base"}),
            self._request("/weather/weatherInfo", {"city": adcode, "extensions": "all"}),
        )
        lives = live_data.get("lives")
        live = lives[0] if isinstance(lives, list) and lives and isinstance(lives[0], dict) else {}
        forecasts = forecast_data.get("forecasts")
        forecast = forecasts[0] if isinstance(forecasts, list) and forecasts and isinstance(forecasts[0], dict) else {}
        casts = forecast.get("casts") if isinstance(forecast, dict) else []
        cast_by_date = {
            str(item.get("date")): item for item in casts
            if isinstance(item, dict) and isinstance(item.get("date"), str)
        } if isinstance(casts, list) else {}
        china_timezone = timezone(timedelta(hours=8))
        local_today = datetime.now(china_timezone).date()
        days: list[dict[str, Any]] = []
        span = (end_date - start_date).days + 1
        for offset in range(span):
            selected_date = start_date.fromordinal(start_date.toordinal() + offset)
            day_key = selected_date.isoformat()
            cast = cast_by_date.get(day_key)
            if selected_date == local_today and live:
                weather = str(live.get("weather") or (cast or {}).get("dayweather") or "")
                low = _number((cast or {}).get("nighttemp"))
                high = _number((cast or {}).get("daytemp"))
                wind_power = str(live.get("windpower") or (cast or {}).get("daypower") or "")
                days.append({
                    "date": day_key, "status": "live", "weather": weather,
                    "temperature_c": _number(live.get("temperature")),
                    "temperature_low_c": low, "temperature_high_c": high,
                    "wind_direction": str(live.get("winddirection") or (cast or {}).get("daywind") or ""),
                    "wind_power": wind_power, "rain_alert": _has_rain(weather),
                    "outfit_advice": _outfit_advice(weather=weather, low=low, high=high, wind_power=wind_power),
                })
            elif cast:
                weather = str(cast.get("dayweather") or "")
                low = _number(cast.get("nighttemp"))
                high = _number(cast.get("daytemp"))
                wind_power = str(cast.get("daypower") or "")
                days.append({
                    "date": day_key, "status": "forecast", "weather": weather,
                    "temperature_low_c": low, "temperature_high_c": high,
                    "wind_direction": str(cast.get("daywind") or ""), "wind_power": wind_power,
                    "rain_alert": _has_rain(weather),
                    "outfit_advice": _outfit_advice(weather=weather, low=low, high=high, wind_power=wind_power),
                })
            else:
                days.append({
                    "date": day_key, "status": "unavailable", "rain_alert": False,
                    "outfit_advice": "该日期尚不在高德可用预报范围内，请临近出发前再次查看。",
                    "note": "高德天气预报目前提供当天至未来两天的信息。",
                })
        return {
            "city": str(live.get("city") or forecast.get("city") or city),
            "report_time": str(live.get("reporttime") or forecast.get("reporttime") or ""),
            "days": days,
        }

    async def search_places(self, *, city: str, keywords: str, page: int = 1) -> dict[str, Any]:
        data = await self._request("/place/text", {
            "keywords": keywords,
            "city": city,
            "citylimit": "true",
            "offset": 20,
            "page": page,
            "extensions": "all",
        })
        pois = data.get("pois")
        results: list[dict[str, Any]] = []
        if isinstance(pois, list):
            for poi in pois:
                if not isinstance(poi, dict):
                    continue
                location = _coordinate(poi.get("location"))
                if not location:
                    continue
                photos = poi.get("photos")
                photo_url = ""
                if isinstance(photos, list) and photos and isinstance(photos[0], dict):
                    photo_url = str(photos[0].get("url") or "")
                business = poi.get("business")
                business_data = business if isinstance(business, dict) else {}
                biz_ext = poi.get("biz_ext")
                biz_data = biz_ext if isinstance(biz_ext, dict) else {}
                results.append({
                    "id": str(poi.get("id") or ""),
                    "name": str(poi.get("name") or "未命名地点"),
                    "type": str(poi.get("type") or ""),
                    "address": str(poi.get("address") or ""),
                    "province": str(poi.get("pname") or ""),
                    "city": str(poi.get("cityname") or city),
                    "district": str(poi.get("adname") or ""),
                    "tel": str(poi.get("tel") or ""),
                    "location": location,
                    "photo_url": photo_url,
                    "business_hours": str(
                        business_data.get("opentime_today") or business_data.get("opentime_week") or business or ""
                    ),
                    "rating": _number(biz_data.get("rating")),
                    "cost_yuan": _number(biz_data.get("cost")),
                })
        return {"keyword": keywords, "city": city, "total": int(data.get("count") or len(results)), "places": results}

    async def plan_route(
        self,
        *,
        origin: dict[str, float],
        destination: dict[str, float],
        strategy: int = 10,
        travel_mode: str = "driving",
        city: str | None = None,
    ) -> dict[str, Any]:
        origin_text = f"{origin['longitude']},{origin['latitude']}"
        destination_text = f"{destination['longitude']},{destination['latitude']}"
        if travel_mode == "walking":
            return await self._plan_standard_route(
                "/direction/walking", {"origin": origin_text, "destination": destination_text}, "walking", "步行"
            )
        if travel_mode == "transit":
            if not city:
                raise AmapServiceError("INVALID_INPUT", "公交路线需要提供出发城市。")
            return await self._plan_transit_route({
                "origin": origin_text,
                "destination": destination_text,
                "city": city,
                "strategy": 3,
                "extensions": "all",
            })
        return await self._plan_standard_route("/direction/driving", {
            "origin": f"{origin['longitude']},{origin['latitude']}",
            "destination": f"{destination['longitude']},{destination['latitude']}",
            "strategy": strategy,
            "extensions": "all",
        }, "driving", "驾车")

    async def _plan_standard_route(
        self, path_name: str, params: dict[str, Any], travel_mode: str, travel_mode_label: str,
    ) -> dict[str, Any]:
        data = await self._request(path_name, params)
        route = data.get("route")
        paths = route.get("paths") if isinstance(route, dict) else None
        if not isinstance(paths, list) or not paths or not isinstance(paths[0], dict):
            raise AmapServiceError("AMAP_NOT_FOUND", "未找到可用路线，请调整起终点后重试。")
        path = paths[0]
        steps: list[dict[str, Any]] = []
        polylines: list[str] = []
        for step in path.get("steps", []):
            if not isinstance(step, dict):
                continue
            polyline = str(step.get("polyline") or "")
            if polyline:
                polylines.append(polyline)
            steps.append({
                "instruction": str(step.get("instruction") or "继续前行"),
                "road": str(step.get("road") or ""),
                "distance_m": int(step.get("distance") or 0),
                "duration_s": int(step.get("duration") or 0),
            })
        return {
            "distance_m": int(path.get("distance") or 0),
            "duration_s": int(path.get("duration") or 0),
            "tolls_yuan": float(path.get("tolls") or 0),
            "traffic_lights": int(path.get("traffic_lights") or 0),
            "polyline": ";".join(polylines),
            "steps": steps,
            "travel_mode": travel_mode,
            "travel_mode_label": travel_mode_label,
        }

    async def _plan_transit_route(self, params: dict[str, Any]) -> dict[str, Any]:
        data = await self._request("/direction/transit/integrated", params)
        route = data.get("route")
        transits = route.get("transits") if isinstance(route, dict) else None
        if not isinstance(transits, list) or not transits or not isinstance(transits[0], dict):
            raise AmapServiceError("AMAP_NOT_FOUND", "未找到可用公交路线，请调整起终点后重试。")
        transit = transits[0]
        steps: list[dict[str, Any]] = []
        polylines: list[str] = []
        for segment in transit.get("segments", []):
            if not isinstance(segment, dict):
                continue
            walking = segment.get("walking")
            if isinstance(walking, dict):
                for step in walking.get("steps", []):
                    if not isinstance(step, dict):
                        continue
                    polyline = str(step.get("polyline") or "")
                    if polyline:
                        polylines.append(polyline)
                    steps.append({
                        "instruction": str(step.get("instruction") or "步行换乘"),
                        "road": str(step.get("road") or ""),
                        "distance_m": int(step.get("distance") or 0),
                        "duration_s": int(step.get("duration") or 0),
                    })
            bus = segment.get("bus")
            if isinstance(bus, dict):
                for line in bus.get("buslines", []):
                    if not isinstance(line, dict):
                        continue
                    polyline = str(line.get("polyline") or "")
                    if polyline:
                        polylines.append(polyline)
                    name = str(line.get("name") or "公共交通")
                    steps.append({
                        "instruction": f"乘坐{name}",
                        "road": "公共交通",
                        "distance_m": int(line.get("distance") or 0),
                        "duration_s": int(line.get("duration") or 0),
                    })
        return {
            "distance_m": int(transit.get("distance") or 0),
            "duration_s": int(transit.get("duration") or 0),
            "tolls_yuan": float(transit.get("cost") or 0),
            "traffic_lights": 0,
            "polyline": ";".join(polylines),
            "steps": steps,
            "travel_mode": "transit",
            "travel_mode_label": "公交",
        }

    async def _request(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        if not self._api_key:
            raise AmapServiceError("AMAP_NOT_CONFIGURED", "地图服务未完成配置，请联系管理员设置服务端环境变量。")
        cache_key = self._cache_key(path, params)
        if cached := self._cached_response(cache_key):
            return cached
        try:
            self._circuit_breaker.allow_request()
        except CircuitOpenError as exc:
            raise AmapServiceError("AMAP_CIRCUIT_OPEN", "地图服务正在短暂恢复，请稍后重试。") from exc

        async def fetch() -> dict[str, Any]:
            try:
                response = await self._client_for_request().get(path, params={"key": self._api_key, **params})
                if response.status_code == 429:
                    raise AmapServiceError("AMAP_RATE_LIMITED", "地图服务当前繁忙，请稍后重试。")
                if response.status_code >= 500:
                    raise AmapServiceError("AMAP_UNAVAILABLE", "暂时无法连接地图服务，请稍后重试。")
                response.raise_for_status()
                data = response.json()
            except httpx.TimeoutException as exc:
                raise AmapServiceError("AMAP_TIMEOUT", "地图服务响应超时，请稍后重试。") from exc
            except (httpx.HTTPError, ValueError) as exc:
                raise AmapServiceError("AMAP_UNAVAILABLE", "暂时无法连接地图服务，请稍后重试。") from exc
            if not isinstance(data, dict):
                raise AmapServiceError("AMAP_REQUEST_FAILED", "地图服务请求失败，请稍后重试。")
            if data.get("status") != "1":
                raise _safe_amap_error(data)
            return data

        try:
            data = await retry_async(
                fetch,
                max_retries=self._max_retries,
                base_delay_seconds=self._retry_base_seconds,
                is_retryable=lambda exc: isinstance(exc, AmapServiceError) and exc.code in {
                    "AMAP_TIMEOUT", "AMAP_UNAVAILABLE", "AMAP_RATE_LIMITED",
                },
            )
        except AmapServiceError as exc:
            if exc.code in {"AMAP_TIMEOUT", "AMAP_UNAVAILABLE", "AMAP_RATE_LIMITED"}:
                self._circuit_breaker.record_failure()
            raise
        self._circuit_breaker.record_success()
        self._store_cached_response(cache_key, data)
        return data
