from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

INTERESTS = {"历史文化", "当地美食", "自然风光", "艺术展览", "城市漫步", "购物休闲"}
PlanStyle = Literal["classic", "budget", "relaxed", "family", "food", "rainy"]
CityName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=40)]
ChatText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4_000)]
EmailAddress = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=254)]
PasswordText = Annotated[str, StringConstraints(min_length=8, max_length=128)]
PlaceKeywords = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
StoredTripId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
TripTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
# Version 1 links were random 43-character values. Version 2 links consist
# of a public row identifier and an HMAC signature; only the identifier is
# persisted, so a database copy cannot be used as a bearer link.
ShareToken = Annotated[
    str,
    StringConstraints(
        min_length=43,
        max_length=66,
        pattern=r"^(?:[A-Za-z0-9_-]{43}|[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43})$",
    ),
]


class ChatMessageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: ChatText


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    messages: list[ChatMessageInput] = Field(min_length=1, max_length=20)


class NarrationSynthesisRequest(BaseModel):
    """A bounded, user-triggered narration request for the current day only."""

    model_config = ConfigDict(extra="forbid")

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3_000)]


class TripVisualRequest(BaseModel):
    """Verified itinerary fields used to create a non-persistent cover image."""

    model_config = ConfigDict(extra="forbid")

    city: CityName
    theme: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    places: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]] = Field(
        min_length=1, max_length=4,
    )


class AssistantChatContext(BaseModel):
    """Small, non-sensitive page state supplied to the conversational assistant."""

    model_config = ConfigDict(extra="forbid")

    city: CityName | None = None
    # Dates are optional for ordinary product questions, but let the real-time
    # safety specialist limit weather lookups to the user's selected trip.
    start_date: date | None = None
    end_date: date | None = None
    has_draft: bool = False
    has_saved_trip: bool = False
    map_available: bool = False


class AssistantChatRequest(ChatRequest):
    context: AssistantChatContext = Field(default_factory=AssistantChatContext)


class CityGeocodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    city: CityName


class PlaceSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    city: CityName
    keywords: PlaceKeywords
    page: int = Field(default=1, ge=1, le=5)


class WeatherRequest(BaseModel):
    """Weather lookup limited to the same 1–7 day planning range."""

    model_config = ConfigDict(extra="forbid")

    city: CityName
    start_date: date
    end_date: date

    @model_validator(mode="after")
    def validate_range(self):
        days = (self.end_date - self.start_date).days + 1
        if not 1 <= days <= 7:
            raise ValueError("天气查询日期范围须为 1—7 天，且结束日期不得早于开始日期")
        return self


class Coordinate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    longitude: float = Field(ge=70, le=140)
    latitude: float = Field(ge=0, le=60)


class RouteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    origin: Coordinate
    destination: Coordinate
    strategy: int = Field(default=10, ge=0, le=20)
    travel_mode: Literal["driving", "walking", "transit"] = "driving"
    city: CityName | None = None


class ItineraryPlace(BaseModel):
    """A point selected from a server-side AMap POI tool result."""

    model_config = ConfigDict(extra="forbid")

    id: str = ""
    name: str
    type: str = ""
    address: str = ""
    province: str = ""
    city: str = ""
    district: str = ""
    tel: str = ""
    photo_url: str = ""
    business_hours: str = ""
    rating: float | None = Field(default=None, ge=0, le=5)
    cost_yuan: float | None = Field(default=None, ge=0, le=100_000)
    location: Coordinate


class ItineraryActivity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    time: str
    title: str
    type: Literal["游览", "餐饮", "交通", "休息"]
    duration: str
    note: str
    transport: str | None = None
    cost: str | None = None
    estimated_cost_yuan: float = Field(default=0, ge=0)
    opening_conflict: bool = False
    opening_note: str | None = None
    place: ItineraryPlace


class TripConstraints(BaseModel):
    """Explicit, serializable planning constraints.

    These fields are intentionally separate from the free-form planning
    message: deterministic scheduling and review code can enforce or explain
    them without asking a model to infer a safety, mobility, or timing need.
    """

    model_config = ConfigDict(extra="forbid")

    origin: str = Field(default="", max_length=160)
    accommodation: str = Field(default="", max_length=160)
    return_transport: str = Field(default="", max_length=160)
    adults: int = Field(default=1, ge=1, le=20)
    seniors: int = Field(default=0, ge=0, le=20)
    children: int = Field(default=0, ge=0, le=20)
    accessible: bool = False
    reduced_walking: bool = False
    lunch_break: bool = False
    must_visit: list[str] = Field(default_factory=list, max_length=6)
    avoid_places: list[str] = Field(default_factory=list, max_length=6)
    daily_intensity: Literal["relaxed", "standard", "full"] = "standard"
    dietary_requirements: list[str] = Field(default_factory=list, max_length=6)
    rainy_day_backup: bool = True
    # Place IDs are data supplied by the AMap tool, never model-generated.
    # Keeping locks here lets a follow-up preserve selected POIs exactly.
    locked_place_ids: list[str] = Field(default_factory=list, max_length=24)

    @field_validator("must_visit", "avoid_places", "dietary_requirements")
    @classmethod
    def normalize_constraint_text(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(
            value.strip() for value in values
            if isinstance(value, str) and 1 <= len(value.strip()) <= 80
        ))

    @field_validator("locked_place_ids")
    @classmethod
    def normalize_locked_place_ids(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(
            value.strip() for value in values
            if isinstance(value, str) and 1 <= len(value.strip()) <= 160
        ))


class PlanningExplanation(BaseModel):
    """A user-visible, factual explanation of a planning decision."""

    model_config = ConfigDict(extra="forbid")

    factor: Literal["constraints", "route", "opening_hours", "budget", "weather", "preference", "data"]
    effect: str = Field(min_length=1, max_length=240)


class ItineraryChangeSummary(BaseModel):
    """Safe comparison with the immediately preceding itinerary revision."""

    model_config = ConfigDict(extra="forbid")

    added_places: list[str] = Field(default_factory=list, max_length=20)
    removed_places: list[str] = Field(default_factory=list, max_length=20)
    walking_distance_change_m: int | None = None
    estimated_cost_change_yuan: float | None = None
    affected_locked_places: list[str] = Field(default_factory=list, max_length=12)
    notes: list[str] = Field(default_factory=list, max_length=8)


class DataSourceStatus(BaseModel):
    """Freshness/provenance summary; facts never silently imply live status."""

    model_config = ConfigDict(extra="forbid")

    name: str
    retrieved_at: str
    status: Literal["verified", "partial", "unavailable"]
    note: str = ""


class PreTripCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: Literal["reservation", "tickets", "documents", "transport", "weather", "opening_hours", "payment"]
    status: Literal["todo", "attention", "checked"] = "todo"
    text: str = Field(min_length=1, max_length=240)


class ItineraryDay(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: int = Field(ge=1, le=7)
    date: str
    weekday: str
    theme: str
    summary: str
    image: str = "高德实查"
    items: list[ItineraryActivity] = Field(min_length=1, max_length=4)


class ItineraryRoute(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_activity_id: str
    to_activity_id: str
    distance_m: int = Field(ge=0)
    duration_s: int = Field(ge=0)
    tolls_yuan: float = Field(ge=0)
    traffic_lights: int = Field(ge=0)
    travel_mode: Literal["driving", "walking", "transit"] = "driving"
    travel_mode_label: str = "驾车"
    polyline: str = ""
    steps: list[dict[str, str | int]] = Field(default_factory=list)


class ItineraryMap(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city: dict[str, object]
    places: list[ItineraryPlace]
    routes: list[ItineraryRoute]


class WeatherDay(BaseModel):
    """One user-selected date, including an explicit unavailable state."""

    model_config = ConfigDict(extra="forbid")

    date: str
    status: Literal["forecast", "live", "unavailable"]
    weather: str = ""
    temperature_c: float | None = None
    temperature_low_c: float | None = None
    temperature_high_c: float | None = None
    wind_direction: str = ""
    wind_power: str = ""
    rain_alert: bool = False
    outfit_advice: str
    note: str | None = None


class WeatherReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city: str
    report_time: str = ""
    days: list[WeatherDay] = Field(default_factory=list, max_length=7)
    source: Literal["amap-web-service"] = "amap-web-service"
    today_departure_recommendation: str | None = None


class AgentHandoff(BaseModel):
    """A short, user-visible record of one specialist's bounded contribution."""

    model_config = ConfigDict(extra="forbid")

    agent: Literal[
        "coordinator",
        "requirements",
        "places_routes",
        "scheduler",
        "budget_risk",
        "reviewer",
    ]
    status: Literal["complete", "fallback", "skipped"]
    summary: str = Field(min_length=1, max_length=240)


class GeneratedItinerary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city: str
    start_date: str
    end_date: str
    days: list[ItineraryDay] = Field(min_length=1, max_length=7)
    map: ItineraryMap
    source: Literal["amap-tools"] = "amap-tools"
    # Non-fatal tool problems are kept with the plan instead of being hidden.
    # Existing SQLite rows omit this field and therefore load with an empty list.
    warnings: list[str] = Field(default_factory=list, max_length=8)
    travel_mode: Literal["driving", "walking", "transit"] = "driving"
    plan_style: PlanStyle = "classic"
    estimated_cost_yuan: float = Field(default=0, ge=0)
    budget_yuan: float = Field(default=0, ge=0)
    budget_remaining_yuan: float = 0
    budget_status: Literal["within_budget", "over_budget", "needs_confirmation"] = "needs_confirmation"
    lodging_recommendations: list[ItineraryPlace] = Field(default_factory=list, max_length=3)
    food_recommendations: list[ItineraryPlace] = Field(default_factory=list, max_length=9)
    budget_assumptions: list[str] = Field(default_factory=list, max_length=8)
    # Old saved plans do not carry a weather report and remain readable.
    weather: WeatherReport | None = None
    # This is an explanation trace, not model chain-of-thought.  It records
    # which bounded specialist supplied the displayed itinerary facts.
    collaboration: list[AgentHandoff] = Field(default_factory=list, max_length=8)
    # Deterministic, user-visible decision trace. This never contains hidden
    # model reasoning or credentials.
    explanations: list[PlanningExplanation] = Field(default_factory=list, max_length=12)
    change_summary: ItineraryChangeSummary | None = None
    data_sources: list[DataSourceStatus] = Field(default_factory=list, max_length=6)
    pre_trip_checks: list[PreTripCheck] = Field(default_factory=list, max_length=12)


class ItineraryPlanResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["complete", "needs_information"]
    assistant_message: str
    missing_fields: list[str] = Field(default_factory=list)
    itinerary: GeneratedItinerary | None = None
    trip_id: StoredTripId | None = None


class TripInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    city: CityName
    start_date: date
    end_date: date
    budget_fen: int = Field(strict=True, gt=0, le=100_000_000)
    interests: list[str] = Field(default_factory=list, max_length=6)
    daily_start: str = Field(default="09:00", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    daily_end: str = Field(default="21:00", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    # API callers that omit this legacy field keep the earlier driving default.
    # The page always supplies the visitor's explicit walking/transit choice.
    travel_mode: Literal["driving", "walking", "transit"] = "driving"
    plan_style: PlanStyle = "classic"
    constraints: TripConstraints = Field(default_factory=TripConstraints)

    @field_validator("interests")
    @classmethod
    def validate_interests(cls, values: list[str]) -> list[str]:
        if any(value not in INTERESTS for value in values):
            raise ValueError("请选择有效的兴趣标签")
        return list(dict.fromkeys(values))

    @model_validator(mode="after")
    def validate_constraint_consistency(self):
        overlap = set(self.constraints.must_visit) & set(self.constraints.avoid_places)
        if overlap:
            raise ValueError(f"地点不能同时设为必去和绝不去：{'、'.join(sorted(overlap))}")
        return self


class FieldIssue(BaseModel):
    field: str
    message: str


class TripSummary(TripInput):
    days: int
    timezone: str = "Asia/Shanghai"
    budget_scope: str = "每人全程的门票、餐饮与市内交通，不含住宿、往返城市交通及购物"
    assumptions: list[str]


class ItineraryPlanRequest(BaseModel):
    """Generation and follow-up request.  A missing trip triggers clarification."""

    model_config = ConfigDict(extra="forbid")

    trip: TripInput | None = None
    message: ChatText = "请生成行程"
    current_itinerary: GeneratedItinerary | None = None
    trip_id: StoredTripId | None = None
    # A generated plan is a draft unless the caller deliberately opts in to
    # persistence.  The page uses /api/trips/save for its explicit save action.
    persist: bool = False


class SavedDraftRequest(BaseModel):
    """The complete client-side draft saved by the explicit Save action."""

    model_config = ConfigDict(extra="forbid")

    trip: TripInput
    itinerary: GeneratedItinerary
    messages: list[ChatMessageInput] = Field(default_factory=list, max_length=40)
    trip_id: StoredTripId | None = None


class AuthRegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailAddress
    password: PasswordText

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        normalized = value.lower()
        if "@" not in normalized or normalized.startswith("@") or normalized.endswith("@"):
            raise ValueError("请输入有效的邮箱地址")
        return normalized


class AuthSession(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailAddress
    authenticated: bool = True


class UserPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_city: str = ""
    interests: list[str] = Field(default_factory=list, max_length=6)
    walking_preference: Literal["standard", "low"] = "standard"
    updated_at: str | None = None

    @field_validator("interests")
    @classmethod
    def validate_preference_interests(cls, values: list[str]) -> list[str]:
        if any(value not in INTERESTS for value in values):
            raise ValueError("请选择有效的兴趣标签")
        return list(dict.fromkeys(values))


class UserPreferencesUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_city: CityName | None = None
    interests: list[str] | None = Field(default=None, max_length=6)
    walking_preference: Literal["standard", "low"] | None = None

    @field_validator("interests")
    @classmethod
    def validate_updated_preference_interests(cls, values: list[str] | None) -> list[str] | None:
        if values is not None and any(value not in INTERESTS for value in values):
            raise ValueError("请选择有效的兴趣标签")
        return list(dict.fromkeys(values)) if values is not None else values


class PlaceFeedbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city: CityName
    place_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    place_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    feedback: Literal["keep", "dislike", "expensive", "far"]


class PlaceFeedback(PlaceFeedbackInput):
    updated_at: str


class TripTitleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: TripTitle


class SavedChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: StoredTripId
    role: Literal["user", "assistant"]
    content: str
    created_at: str


class TripHistoryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: StoredTripId
    title: str
    city: str
    start_date: str
    end_date: str
    updated_at: str
    message_count: int = Field(ge=0)


class SavedTrip(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: StoredTripId
    title: str
    trip: TripInput
    itinerary: GeneratedItinerary
    created_at: str
    updated_at: str


class SavedTripDetail(SavedTrip):
    messages: list[SavedChatMessage]


class PublicItinerary(BaseModel):
    """Explicit public fields; never serialize the saved trip or chat wholesale."""

    model_config = ConfigDict(extra="forbid")
    city: str
    start_date: str
    end_date: str
    days: list[ItineraryDay]
    routes: list[ItineraryRoute]
    source: Literal["amap-tools"] = "amap-tools"


class SharedTrip(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str
    created_at: str
    source_updated_at: str
    expires_at: str
    itinerary: PublicItinerary


class TripShare(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: ShareToken
    path: str
    created_at: str
    source_updated_at: str
    expires_at: str


def validate_trip(value: TripInput) -> tuple[TripSummary | None, list[FieldIssue]]:
    issues: list[FieldIssue] = []
    # China has one national UTC+8 time zone.  A fixed offset avoids requiring
    # an optional IANA time-zone database on Windows installations.
    china_timezone = timezone(timedelta(hours=8))
    today = datetime.now(china_timezone).date()
    days = (value.end_date - value.start_date).days + 1
    if value.start_date < today:
        issues.append(FieldIssue(field="start_date", message="出发日期不得早于今天"))
    if value.end_date < today:
        issues.append(FieldIssue(field="end_date", message="结束日期不得早于今天"))
    if not 1 <= days <= 7:
        issues.append(FieldIssue(field="end_date", message="结束日期须不早于开始日期，且行程须为 1—7 天"))
    if value.daily_start >= value.daily_end:
        issues.append(FieldIssue(field="daily_end", message="每日结束时间须晚于开始时间"))
    if issues:
        return None, issues
    assumptions = ["按 1 位成人计算", "每天活动时间使用所选时段"]
    interests = value.interests
    if not interests:
        interests = ["历史文化", "当地美食"]
        assumptions.append("未选择兴趣，默认采用经典景点与当地美食")
    data = value.model_dump()
    data["interests"] = interests
    return TripSummary(**data, days=days, assumptions=assumptions), []
