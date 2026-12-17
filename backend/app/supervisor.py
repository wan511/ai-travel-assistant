"""Supervisor + specialist-subgraph orchestration for conversational travel tasks.

The itinerary graph remains the source of truth for multi-day plans.  This
module owns *conversational* intent routing, so a request such as "附近有什么
好吃的" does not need to enter the much heavier itinerary workflow first.

Every specialist has a narrow contract.  The visible trace intentionally
contains only agent names, MCP tool names and user-safe summaries; it never
contains hidden reasoning, provider prompts or credentials.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Callable
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from .amap import AmapService, AmapServiceError
from .amap_tools import AmapToolService
from .config import Settings
from .llm import ChatModelClient, ModelClientError
from .schemas import AssistantChatRequest
from .travel_assistant import (
    assistant_system_prompt,
    booking_guidance_system_prompt,
    detect_page_action,
    is_booking_guidance_request,
    local_assistant_reply,
)


AgentName = Literal[
    "navigation",
    "local_explore",
    "city_guide",
    "itinerary_planning",
    "realtime_guard",
    "creative_studio",
    "booking_guidance",
]

AGENT_CATALOG: tuple[dict[str, str], ...] = (
    {"name": "navigation", "label": "导航助理", "description": "执行经过白名单校验的页面导航、保存、定位与搜索操作。"},
    {"name": "local_explore", "label": "周边探索", "description": "通过 MCP POI 工具检索景点、餐饮和附近兴趣点。"},
    {"name": "city_guide", "label": "城市导览", "description": "回答城市主题、文化与使用方式问题，不编造实时地点事实。"},
    {"name": "itinerary_planning", "label": "行程规划", "description": "将明确的行程意图交给 LangGraph 行程子图进行核验与排程。"},
    {"name": "realtime_guard", "label": "实时保障", "description": "读取选定日期天气并给出出行前核对提醒。"},
    {"name": "creative_studio", "label": "创意生成", "description": "生成可用于海报、语音播报和分享卡片的旅行创意简报。"},
    {"name": "booking_guidance", "label": "订票指导", "description": "仅提供官方渠道和风险核对说明，不登录、下单或付款。"},
)


class SupervisorState(TypedDict, total=False):
    request: AssistantChatRequest
    agent: AgentName


def _normalise(text: str) -> str:
    return re.sub(r"\s+", "", text).strip("。！!？?").casefold()


def _explore_keyword(text: str) -> str | None:
    """Extract a bounded POI keyword without trusting model-produced actions."""
    normalized = _normalise(text)
    for prefix in ("附近有什么", "附近推荐", "周边有什么", "周边推荐", "找找", "查找", "搜索"):
        if normalized.startswith(prefix):
            candidate = normalized.removeprefix(prefix).strip("，,。！!？?")
            return candidate[:80] if candidate else "景点"
    if any(word in normalized for word in ("附近", "周边", "好吃", "餐厅", "景点", "去哪")):
        if "好吃" in normalized or "餐厅" in normalized:
            return "当地特色餐厅"
        return "景点"
    return None


def _creative_brief(city: str, text: str) -> str:
    theme = "城市漫步"
    if "美食" in text or "吃" in text:
        theme = "本地美食"
    elif "亲子" in text:
        theme = "亲子慢游"
    elif "夜" in text:
        theme = "夜景时刻"
    city_label = city or "这座城市"
    return (
        f"已为{city_label}生成「{theme}」创意简报：封面建议使用城市地标与暖色渐变，"
        "正文突出 3 个可核对的停留点，并在分享前补充出发日期、预算和天气提醒。"
        "该简报可直接用于行程分享卡片或语音播报文案。"
    )


class TravelSupervisor:
    """A small LangGraph supervisor that delegates to bounded specialist subgraphs."""

    def __init__(
        self,
        settings: Settings,
        *,
        amap_service: AmapService,
        model_client: Callable[[], ChatModelClient],
    ) -> None:
        self._settings = settings
        self._tools = AmapToolService(amap_service)
        self._model_client = model_client
        self._workflow = self._build_workflow()

    @staticmethod
    def catalog() -> list[dict[str, str]]:
        return [dict(item) for item in AGENT_CATALOG]

    @staticmethod
    def _classify(state: SupervisorState) -> dict[str, AgentName]:
        text = _normalise(state["request"].messages[-1].content)
        if is_booking_guidance_request(text):
            agent: AgentName = "booking_guidance"
        elif detect_page_action(text):
            agent = "navigation"
        elif _explore_keyword(text):
            agent = "local_explore"
        elif any(word in text for word in ("天气", "下雨", "路况", "拥堵", "延误", "风险", "安全", "预警")):
            agent = "realtime_guard"
        elif any(word in text for word in ("海报", "文案", "灵感", "打卡", "封面", "播报")):
            agent = "creative_studio"
        elif any(word in text for word in ("行程", "规划", "第", "替换", "减少步行", "安排")):
            agent = "itinerary_planning"
        else:
            agent = "city_guide"
        return {"agent": agent}

    @staticmethod
    def _specialist_subgraph(agent: AgentName):
        """Build a deliberately tiny subgraph for an independently replaceable agent."""
        graph = StateGraph(SupervisorState)

        def mark_handoff(_: SupervisorState) -> dict[str, AgentName]:
            return {"agent": agent}

        graph.add_node("handoff", mark_handoff)
        graph.add_edge(START, "handoff")
        graph.add_edge("handoff", END)
        return graph.compile()

    def _build_workflow(self):
        graph = StateGraph(SupervisorState)
        graph.add_node("supervisor", self._classify)
        for agent in (item["name"] for item in AGENT_CATALOG):
            graph.add_node(agent, self._specialist_subgraph(agent))
        graph.add_edge(START, "supervisor")
        graph.add_conditional_edges(
            "supervisor",
            lambda state: state["agent"],
            {item["name"]: item["name"] for item in AGENT_CATALOG},
        )
        for agent in (item["name"] for item in AGENT_CATALOG):
            graph.add_edge(agent, END)
        return graph.compile()

    async def route(self, request: AssistantChatRequest) -> AgentName:
        result = await self._workflow.ainvoke({"request": request})
        return result["agent"]

    async def stream(self, request: AssistantChatRequest) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        """Yield typed SSE-ready events for one supervisory turn."""
        agent = await self.route(request)
        text = request.messages[-1].content
        context = request.context
        yield "agent", {"name": agent}

        if agent == "local_explore":
            keyword = _explore_keyword(text) or "景点"
            if not context.city:
                yield "delta", {"delta": "请先填写目的地城市，再为你检索附近景点和餐饮。"}
                yield "done", {"status": "complete"}
                return
            yield "tool", {"name": "amap_search_places", "label": "MCP · POI 检索"}
            try:
                result = await self._tools.call("amap_search_places", {
                    "city": context.city, "keywords": keyword, "page": 1,
                })
            except AmapServiceError as exc:
                yield "error", {"code": exc.code, "message": exc.message}
                return
            places = result.get("places", []) if isinstance(result, dict) else []
            names = [str(place.get("name", "")) for place in places[:3] if isinstance(place, dict) and place.get("name")]
            summary = f"已通过地图工具找到{len(places)}个“{keyword}”相关地点"
            if names:
                summary += "，可先查看：" + "、".join(names) + "。"
            else:
                summary += "；可换一个更具体的关键词继续搜索。"
            yield "delta", {"delta": summary}
            yield "action", {"action": {"name": "search_places", "keyword": keyword}}
            yield "done", {"status": "complete"}
            return

        if agent == "realtime_guard":
            if not context.city or not context.start_date or not context.end_date:
                yield "delta", {"delta": "请补充目的地和出发、结束日期，我会查询选定日期的天气并生成出行前提醒。"}
                yield "done", {"status": "complete"}
                return
            yield "tool", {"name": "amap_get_weather", "label": "MCP · 天气保障"}
            try:
                result = await self._tools.call("amap_get_weather", {
                    "city": context.city,
                    "start_date": context.start_date.isoformat(),
                    "end_date": context.end_date.isoformat(),
                })
            except AmapServiceError as exc:
                yield "error", {"code": exc.code, "message": exc.message}
                return
            days = result.get("days", []) if isinstance(result, dict) else []
            rain_days = [str(day.get("date")) for day in days if isinstance(day, dict) and day.get("rain_alert")]
            message = f"已核对{context.city}所选日期天气。"
            if rain_days:
                message += "其中“" + "、".join(rain_days) + "”有降雨提示，建议预留室内备选与更充裕的换乘时间。"
            else:
                message += "当前未发现降雨提示；出发前仍建议再次核对天气、开放时间和交通公告。"
            yield "delta", {"delta": message}
            yield "done", {"status": "complete"}
            return

        if agent == "creative_studio":
            yield "tool", {"name": "creative_brief", "label": "创意卡片生成"}
            yield "delta", {"delta": _creative_brief(context.city or "", text)}
            yield "done", {"status": "complete"}
            return

        action = detect_page_action(text)
        local_reply = local_assistant_reply(text, context, action)
        # Local, deterministic answers keep basic product help responsive when
        # a model provider is temporarily unavailable.
        if local_reply is not None and agent == "navigation" and action is None:
            yield "delta", {"delta": local_reply}
            if action:
                yield "action", {"action": action}
            yield "done", {"status": "complete"}
            return

        if not self._settings.llm_configured:
            raise ModelClientError("MODEL_NOT_CONFIGURED", "模型服务尚未完成配置，请联系管理员设置服务端环境变量。")

        if agent == "booking_guidance":
            system = booking_guidance_system_prompt(context)
        elif agent == "itinerary_planning":
            system = assistant_system_prompt(context) + "\n当前由行程规划子图接手：先确认约束，再提示用户生成或调整行程。"
        else:
            system = assistant_system_prompt(context) + "\n当前由城市导览子图接手：优先说明可验证事实与下一步操作。"
        messages = [{"role": "system", "content": system}]
        messages.extend(message.model_dump() for message in request.messages)
        async for delta in self._model_client().stream_chat(messages):
            yield "delta", {"delta": delta}
        if action:
            yield "action", {"action": action}
        yield "done", {"status": "complete"}
