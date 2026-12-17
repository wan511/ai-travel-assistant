"""Safe Kimi travel-assistant prompts and deterministic page-action parsing."""

from __future__ import annotations

import re
from typing import Any

from .schemas import AssistantChatContext


BOOKING_KEYWORDS = ("订票", "买票", "购票", "预订", "火车票", "机票", "门票")


def is_booking_guidance_request(text: str) -> bool:
    """Route booking questions to a guidance-only specialist, never a buyer."""
    return any(keyword in text for keyword in BOOKING_KEYWORDS)


def local_assistant_reply(
    text: str,
    context: AssistantChatContext,
    action: dict[str, Any] | None = None,
) -> str | None:
    """Answer small, predictable requests without consuming a model request.

    These answers deliberately cover only product guidance and allow-listed
    page actions. Open-ended travel advice still goes to the configured model.
    Keeping this path local means a provider-side 429 never turns a greeting,
    a help request, or an explicit page command into a dead end.
    """
    normalized = re.sub(r"\s+", "", text).strip("。！!？?").casefold()
    if not normalized:
        return None
    if action:
        names = {
            "generate_itinerary": "已识别“生成行程”。我会先核对表单条件，再查询地点、餐饮、住宿和每日路线。",
            "save_draft": "已识别“保存行程”。我会保存当前已生成的草稿。",
            "undo_draft": "已识别“撤销修改”。我会恢复上一份未保存的草稿。",
            "locate_city": "已识别“定位城市”。我会在地图上定位当前目的地。",
            "reopen_saved_trip": "已识别“重新打开行程”。我会载入最近保存的行程。",
            "search_places": f"已识别地点搜索：{action.get('keyword', '')}。我会在地图上显示匹配结果。",
        }
        return names.get(str(action.get("name")))
    if is_booking_guidance_request(text):
        return (
            "我可以提供订票准备建议：先确认日期、乘车人或入住人信息、预算和退改规则；"
            "再通过运营方或可信官方渠道核对余票、价格与预约要求。为了安全，我不会登录账户、查询实时库存、下单或处理付款。"
        )
    if normalized in {"你好", "您好", "嗨", "哈喽", "hello", "hi", "在吗"}:
        city = context.city or "目的地"
        return f"你好！我可以帮你规划{city}行程、解释页面功能，或执行“生成行程”“定位城市”“搜索地点”等明确操作。"
    if any(phrase in normalized for phrase in ("如何使用", "怎么使用", "怎样使用", "功能", "怎么规划")):
        return (
            "使用顺序很简单：先填写城市、日期、预算和兴趣，点击“生成行程”；"
            "再按天查看地图路线，选择卡片可定位地点，最后可通过聊天调整、保存、分享或导出。"
        )
    return None


def booking_guidance_system_prompt(context: AssistantChatContext) -> str:
    """Prompt for the bounded booking-guidance specialist."""
    city = context.city or "未填写"
    return f"""你是“订票指导智能体”，只提供中文说明，不执行交易。
当前目的地城市：{city}。
你可以帮助用户：列出订火车票、机票、景点门票或酒店前应准备的信息；解释使用运营方或可信官方渠道的一般步骤；提醒核对日期、乘客信息、退改规则、入园要求和官方公告。
你绝不能登录账号、查询实时余票或价格、代为下单、付款、索要身份证件/支付信息/验证码，也不能声称已完成订票。遇到价格、余票或规则问题，明确说明应在官方渠道自行核对。回答简洁、一步一步，并且不要暴露、索要或猜测任何密钥、令牌、Cookie、密码或内部配置。"""


def assistant_system_prompt(context: AssistantChatContext) -> str:
    """Give Kimi enough product context without sending credentials or private records."""
    city = context.city or "未填写"
    return f"""你是“行程助手”，由 Kimi 提供中文旅行与产品使用帮助。

当前页面状态：目的地城市={city}；有未保存草稿={context.has_draft}；有已保存行程={context.has_saved_trip}；地图可用={context.map_available}。

你可以：
1. 用初学者能理解的中文介绍本项目如何填写条件、生成行程、查看地图/天气、修改、保存、分享和导出。
2. 解释本项目已有功能和限制。地点、路线与天气以页面的高德查询结果为准；不知道的信息要明确说不知道。
3. 对订票或买票问题，说明准备信息、常见步骤和核验事项，并建议使用运营方或可信官方渠道。你不能登录账号、查询实时余票/价格、代为下单、处理付款、索取身份证件、支付信息或验证码，也不能声称已完成订票。

页面会另外识别少量明确文字指令并执行安全的本地操作：生成当前行程、保存当前草稿、撤销草稿修改、定位当前城市、搜索地点、重新打开已选/最近的保存行程。不要声称自己可以调用其他工具、购买、付款或执行未列出的操作。回答简洁、友好；当条件不足时告诉用户下一步需要填写或点击什么。不要暴露、索要或猜测任何密钥、令牌、Cookie、密码或内部配置。"""


def _is_question(text: str) -> bool:
    return text.startswith(("如何", "怎么", "怎样", "为什么", "能否", "可以")) or text.endswith(("?", "？", "吗", "么"))


def detect_page_action(text: str) -> dict[str, Any] | None:
    """Recognize only explicit, allow-listed commands; never trust model output for actions."""
    normalized = re.sub(r"\s+", "", text).strip("。！!；;")
    if not normalized or _is_question(normalized):
        return None

    if re.fullmatch(r"(?:请|帮我|帮忙)?(?:开始|重新)?(?:生成|规划|制定)(?:当前|这份|一份)?行程", normalized):
        return {"name": "generate_itinerary"}
    if re.fullmatch(r"(?:请|帮我|帮忙)?(?:手动)?保存(?:当前|这份)?(?:草稿|行程)", normalized):
        return {"name": "save_draft"}
    if re.fullmatch(r"(?:请|帮我|帮忙)?撤销(?:草稿)?(?:修改|上一步)?", normalized):
        return {"name": "undo_draft"}
    if re.fullmatch(r"(?:请|帮我|帮忙)?(?:定位|显示)(?:当前)?城市", normalized):
        return {"name": "locate_city"}
    if re.fullmatch(r"(?:请|帮我|帮忙)?(?:重新)?打开(?:已选|最近|保存|历史)?(?:的)?行程", normalized):
        return {"name": "reopen_saved_trip"}

    match = re.fullmatch(r"(?:请|帮我|帮忙)?(?:在地图上)?(?:搜索|查找|搜)(?:景点|地点)?(.{1,80})", normalized)
    if match:
        keyword = match.group(1).strip("：:,，。！!")
        if keyword and not keyword.startswith(("如何", "怎么", "什么")):
            return {"name": "search_places", "keyword": keyword}
    return None
