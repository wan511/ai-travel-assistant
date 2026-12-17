"""Small, read-only live probes. Never print credentials, URLs or upstream bodies."""
import asyncio
import json

from backend.app.amap import AmapService, AmapServiceError
from backend.app.config import Settings
from backend.app.llm import ModelClientError, create_model_client


async def verify():
    settings = Settings()
    result = {"model_fields_present": settings.llm_configured,
              "map_web_fields_present": settings.amap_web_service_configured,
              "map_browser_fields_present": settings.amap_client_configured}
    async def model():
        try:
            content = ""
            async for delta in create_model_client(settings).stream_chat([{"role": "user", "content": "请只回复：连接成功"}]):
                content += delta
            result["model_stream"] = "PASS" if content.strip() else "EMPTY_RESPONSE"
        except ModelClientError as exc:
            result["model_stream"] = exc.code
        except Exception:
            result["model_stream"] = "UNEXPECTED_FAILURE"
    async def maps():
        service = AmapService(settings)
        stage = "map_geocode"
        try:
            await service.geocode_city("上海")
            result[stage] = "PASS"
            stage = "map_search"
            places = (await service.search_places(city="上海", keywords="博物馆"))["places"]
            result[stage] = "PASS" if len(places) >= 2 else "INSUFFICIENT_RESULTS"
            if len(places) >= 2:
                stage = "map_route"
                await service.plan_route(origin=places[0]["location"], destination=places[1]["location"])
                result[stage] = "PASS"
        except AmapServiceError as exc:
            result[stage] = exc.code
        except Exception:
            result[stage] = "UNEXPECTED_FAILURE"
    await asyncio.gather(model(), maps())
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(verify())
