import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, AutoComplete, Button, Checkbox, Form, Input, InputNumber, Popconfirm, Segmented, Select, Tag } from 'antd';
import {
  ArrowRightOutlined,
  CheckCircleFilled,
  DeleteOutlined,
  EnvironmentOutlined,
  FolderOpenOutlined,
  LockOutlined,
  StarFilled,
  UnlockOutlined,
} from '@ant-design/icons';
import type {
  AmapPlace,
  AmapRoute,
  AmapSearchResult,
  AssistantPageAction,
  CityLocation,
  ChatMessage,
  AuthSession,
  ExampleDay,
  GeneratedItinerary,
  HealthResponse,
  ItineraryPlanResponse,
  ItineraryRoute,
  MapClientConfig,
  SavedTripDetail,
  TripHistoryItem,
  TripForm,
  TripSummary,
} from './types';
import { coordinateToPosition, loadAmap, polylineToPath, type AmapMap } from './amap';
import { apiErrorCode, consumeSse } from './api';
import MapPanel from './features/map/MapPanel';
import ChatPanel from './features/chat/ChatPanel';
import PlanningInsights from './features/planner/PlanningInsights';
import PlanVariantComparison from './features/planner/PlanVariantComparison';
import TripConstraintsFields from './features/planner/TripConstraintsFields';
import ItineraryCard from './features/planner/ItineraryCard';
import ItineraryNarrator from './features/planner/ItineraryNarrator';
import ItineraryVisual from './features/planner/ItineraryVisual';
import AuthPanel from './AuthPanel';
import NetworkStatus from './components/NetworkStatus';

const TripSharing = lazy(() => import('./TripSharing'));

const interests = ['历史文化', '当地美食', '自然风光', '艺术展览', '城市漫步', '购物休闲'];
const defaultConstraints: TripForm['constraints'] = {
  origin: '', accommodation: '', return_transport: '', adults: 1, seniors: 0, children: 0,
  accessible: false, reduced_walking: false, lunch_break: false, must_visit: [], avoid_places: [],
  daily_intensity: 'standard', dietary_requirements: [], rainy_day_backup: true, locked_place_ids: [],
};

type PlannerStage = 'requirements' | 'places_routes' | 'scheduling' | 'weather' | 'budget_risk' | 'reviewing' | 'checking' | 'assistant' | 'idle';

const plannerStages: Array<{ id: Exclude<PlannerStage, 'assistant' | 'idle'>; label: string }> = [
  { id: 'requirements', label: '核对需求' },
  { id: 'places_routes', label: '查询地点与路线' },
  { id: 'scheduling', label: '安排每日时间' },
  { id: 'weather', label: '检查天气' },
  { id: 'budget_risk', label: '核对预算' },
  { id: 'reviewing', label: '复核行程' },
  { id: 'checking', label: '整理结果' },
];

const quickStartTemplates: Array<{
  id: string;
  label: string;
  detail: string;
  days: number;
  budget: number;
  interests: string[];
  travel_mode: TripForm['travel_mode'];
  plan_style: TripForm['plan_style'];
}> = [
  { id: 'weekend', label: '周末轻松游', detail: '2 天 · 少走路', days: 2, budget: 1800, interests: ['当地美食', '城市漫步'], travel_mode: 'transit', plan_style: 'relaxed' },
  { id: 'culture', label: '文化深度游', detail: '3 天 · 博物馆与历史', days: 3, budget: 2800, interests: ['历史文化', '艺术展览'], travel_mode: 'transit', plan_style: 'classic' },
  { id: 'family', label: '亲子慢游', detail: '3 天 · 节奏更从容', days: 3, budget: 3600, interests: ['自然风光', '当地美食'], travel_mode: 'driving', plan_style: 'family' },
];

const oneDay = 86_400_000;
const modelErrorMessages: Record<string, string> = {
  MODEL_NOT_CONFIGURED: '模型服务尚未完成配置，请联系管理员设置服务端环境变量。',
  MODEL_AUTH_FAILED: '模型服务认证失败，请联系管理员检查服务端配置。',
  MODEL_RATE_LIMITED: '模型服务繁忙，请稍后重试。',
  MODEL_TIMEOUT: '模型服务响应超时，请稍后重试。',
  MODEL_UNAVAILABLE: '暂时无法连接模型服务，请稍后重试。',
  MODEL_REQUEST_FAILED: '模型服务请求失败，请稍后重试。',
  ITINERARY_REQUEST_FAILED: '行程生成请求失败，请稍后重试。',
};
const mapErrorMessages: Record<string, string> = {
  AMAP_NOT_CONFIGURED: '地图服务尚未完成配置，请联系管理员设置服务端环境变量。',
  AMAP_AUTH_FAILED: '地图服务认证失败，请联系管理员检查服务端配置。',
  AMAP_RATE_LIMITED: '地图服务当前繁忙，请稍后重试。',
  AMAP_TIMEOUT: '地图服务响应超时，请稍后重试。',
  AMAP_UNAVAILABLE: '暂时无法连接地图服务，请稍后重试。',
  AMAP_REQUEST_FAILED: '地图服务请求失败，请稍后重试。',
  AMAP_NOT_FOUND: '未找到匹配的位置或路线，请调整条件后重试。',
  INVALID_INPUT: '请检查地图查询条件。',
};

const exampleDays: ExampleDay[] = [
  {
    day: 1,
    date: '5月1日',
    weekday: '周四',
    theme: '初遇魔都',
    summary: '外滩 · 南京东路 · 豫园',
    image: '外滩风光',
    items: [
      {
        id: 'd1-1', time: '09:30', title: '外滩漫步', type: '游览', duration: '1.5 小时',
        note: '从陈毅广场向南慢走，留出拍摄浦江两岸的时间。', transport: '步行', cost: '免费',
      },
      {
        id: 'd1-2', time: '11:30', title: '老城隍庙午餐', type: '餐饮', duration: '1 小时',
        note: '示例：小吃与本帮菜二选一，建议避开正午排队高峰。', transport: '步行 12 分钟', cost: '约 ¥60',
      },
      {
        id: 'd1-3', time: '14:00', title: '豫园与老城厢', type: '游览', duration: '2.5 小时',
        note: '示例安排，实际开放时间、门票和预约要求需出行前确认。', transport: '地铁 10 号线 / 步行', cost: '约 ¥40',
      },
      {
        id: 'd1-4', time: '18:30', title: '南京东路夜间散步', type: '休息', duration: '1.5 小时',
        note: '晚餐后回到江边看夜景，方便结束当天行程。', transport: '地铁 10 号线', cost: '约 ¥4',
      },
    ],
  },
  {
    day: 2,
    date: '5月2日',
    weekday: '周五',
    theme: '法租界慢行',
    summary: '武康路 · 安福路 · 新天地',
    image: '梧桐街区',
    items: [
      {
        id: 'd2-1', time: '10:00', title: '武康路街区散步', type: '游览', duration: '2 小时',
        note: '以建筑和城市漫步为主，步行距离较短。', transport: '地铁 10 号线', cost: '约 ¥4',
      },
      {
        id: 'd2-2', time: '12:30', title: '安福路简餐', type: '餐饮', duration: '1 小时',
        note: '示例餐饮预算可按偏好调整。', transport: '步行 8 分钟', cost: '约 ¥80',
      },
      {
        id: 'd2-3', time: '15:00', title: '新天地与石库门', type: '游览', duration: '2 小时',
        note: '保留自由逛店和休息的弹性时间。', transport: '地铁 10 号线', cost: '约 ¥4',
      },
    ],
  },
  {
    day: 3,
    date: '5月3日',
    weekday: '周六',
    theme: '江岸与告别',
    summary: '陆家嘴 · 美术馆 · 江景晚餐',
    image: '浦东天际线',
    items: [
      {
        id: 'd3-1', time: '10:00', title: '陆家嘴滨江', type: '游览', duration: '1.5 小时',
        note: '示例路线从东昌路一带开始，可按天气调整。', transport: '地铁 2 号线', cost: '约 ¥4',
      },
      {
        id: 'd3-2', time: '13:00', title: '美术馆下午场', type: '游览', duration: '2 小时',
        note: '展览、票价与预约信息均为占位示例。', transport: '步行 / 地铁', cost: '约 ¥80',
      },
      {
        id: 'd3-3', time: '18:00', title: '江景晚餐与返程准备', type: '餐饮', duration: '1.5 小时',
        note: '为返程预留充足时间。', transport: '步行', cost: '约 ¥120',
      },
    ],
  },
];

const starterMessages: ChatMessage[] = [
  {
    id: 'welcome', role: 'assistant', time: '刚刚', isExample: true,
    text: '你好！我已经根据你的偏好准备了一份上海 3 天示例行程。你可以告诉我想调整的地方，例如“把明天的行程轻松一点”。',
  },
  {
    id: 'user-1', role: 'user', time: '刚刚', isExample: true,
    text: '第一天晚上想去看夜景，可以安排一下吗？',
  },
  {
    id: 'reply-1', role: 'assistant', time: '刚刚', isExample: true,
    text: '好的，示例中已在第一天 18:30 留出南京东路至外滩的夜间散步时间。登录并生成真实行程后，可以继续让我减少步行或替换指定日期的主题。',
  },
];

type DraftSnapshot = {
  itinerary: GeneratedItinerary;
  messages: ChatMessage[];
};

function shiftDate(value: string, days: number) {
  const date = new Date(`${value}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return Number.isNaN(date.getTime()) ? '' : date.toISOString().slice(0, 10);
}

function shanghaiToday() {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(new Date());
  const values = Object.fromEntries(parts.map((part) => [part.type, part.value]));
  return `${values.year}-${values.month}-${values.day}`;
}

function weatherTemperature(day: import('./types').WeatherDay) {
  if (day.temperature_c !== undefined && day.temperature_c !== null) return `当前 ${day.temperature_c}℃`;
  if (day.temperature_low_c !== undefined && day.temperature_high_c !== undefined
    && day.temperature_low_c !== null && day.temperature_high_c !== null) {
    return `${day.temperature_low_c}—${day.temperature_high_c}℃`;
  }
  return '温度待更新';
}

function isItineraryAdjustment(text: string) {
  return /减少步行|少走路|第[一二三四五六七1234567]天|换成|替换|调整.*行程|添加.*(?:地点|景点)|删除.*(?:地点|景点)/.test(text);
}

function assistantAction(value: unknown): AssistantPageAction | null {
  if (!value || typeof value !== 'object') return null;
  const action = value as { name?: unknown; keyword?: unknown };
  if (action.name === 'generate_itinerary' || action.name === 'save_draft' || action.name === 'undo_draft'
    || action.name === 'locate_city' || action.name === 'reopen_saved_trip') return { name: action.name };
  if (action.name === 'search_places' && typeof action.keyword === 'string' && action.keyword.trim().length <= 80) {
    return { name: 'search_places', keyword: action.keyword.trim() };
  }
  return null;
}

function collaborationAgentLabel(agent: GeneratedItinerary['collaboration'][number]['agent']) {
  return {
    coordinator: '总协调智能体',
    requirements: '需求分析智能体',
    places_routes: '地点与路线智能体',
    scheduler: '行程排程智能体',
    budget_risk: '预算与风险智能体',
    reviewer: '审核智能体',
  }[agent];
}

function supervisorAgentLabel(agent: string) {
  return {
    navigation: '导航助理',
    local_explore: '周边探索',
    city_guide: '城市导览',
    itinerary_planning: '行程规划',
    realtime_guard: '实时保障',
    creative_studio: '创意生成',
    booking_guidance: '订票指导',
  }[agent] ?? '旅行助手';
}

function supervisorToolLabel(tool: string) {
  return {
    amap_search_places: 'MCP · POI 检索',
    amap_get_weather: 'MCP · 天气保障',
    creative_brief: '创意卡片生成',
  }[tool] ?? 'MCP · 工具调用';
}

function safeMapError(code: string) {
  return mapErrorMessages[code] ?? mapErrorMessages.AMAP_REQUEST_FAILED;
}

function safePlannerError(code: string) {
  return modelErrorMessages[code] ?? mapErrorMessages[code] ?? modelErrorMessages.ITINERARY_REQUEST_FAILED;
}

async function mapRequest<T>(url: string, body?: Record<string, unknown>, signal?: AbortSignal, headers?: Record<string, string>): Promise<T> {
  const response = await fetch(url, {
    method: body ? 'POST' : 'GET',
    headers: { ...(body ? { 'Content-Type': 'application/json' } : {}), ...headers },
    body: body ? JSON.stringify(body) : undefined,
    signal,
    credentials: 'same-origin',
  });
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok || !payload || typeof payload !== 'object' || !('data' in payload)) {
    throw new Error(apiErrorCode(payload));
  }
  return (payload as { data: T }).data;
}

export default function App() {
  const [form] = Form.useForm<TripForm>();
  const minimumDate = useMemo(() => shanghaiToday(), []);
  const initialEndDate = useMemo(() => shiftDate(minimumDate, 2), [minimumDate]);
  const [connection, setConnection] = useState<'checking' | 'ready' | 'error'>('checking');
  const [checking, setChecking] = useState(false);
  const [multimodalCapabilities, setMultimodalCapabilities] = useState({ tts: false, tripVisual: false });
  const [summary, setSummary] = useState<TripSummary | null>(null);
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [activeDay, setActiveDay] = useState(1);
  const [selectedItem, setSelectedItem] = useState('d1-1');
  const [messages, setMessages] = useState<ChatMessage[]>(starterMessages);
  const [messageText, setMessageText] = useState('');
  const [chatStreaming, setChatStreaming] = useState(false);
  const [chatError, setChatError] = useState('');
  const [generatedItinerary, setGeneratedItinerary] = useState<GeneratedItinerary | null>(null);
  const [planVariants, setPlanVariants] = useState<GeneratedItinerary[]>([]);
  const [currentTripId, setCurrentTripId] = useState<string | null>(null);
  const [savedTrips, setSavedTrips] = useState<TripHistoryItem[]>([]);
  const [selectedHistoryId, setSelectedHistoryId] = useState<string | undefined>();
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState('');
  const [mapConfig, setMapConfig] = useState<MapClientConfig | null>(null);
  const [mapCity, setMapCity] = useState<CityLocation | null>(null);
  const [mapPlaces, setMapPlaces] = useState<AmapPlace[]>([]);
  const [placeKeyword, setPlaceKeyword] = useState('景点');
  const [selectedPlace, setSelectedPlace] = useState<AmapPlace | null>(null);
  const [mapRoute, setMapRoute] = useState<AmapRoute | null>(null);
  const [plannedRoutes, setPlannedRoutes] = useState<ItineraryRoute[]>([]);
  const [mapLoading, setMapLoading] = useState(true);
  const [mapBusy, setMapBusy] = useState(false);
  const [mapError, setMapError] = useState('');
  const [mapInitAttempt, setMapInitAttempt] = useState(0);
  const [lastMapAction, setLastMapAction] = useState<'initialize' | 'locate' | 'search' | 'route'>('initialize');
  const [account, setAccount] = useState<AuthSession | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [draftDirty, setDraftDirty] = useState(false);
  const [undoStack, setUndoStack] = useState<DraftSnapshot[]>([]);
  const [planProgress, setPlanProgress] = useState('');
  const [plannerStage, setPlannerStage] = useState<PlannerStage>('idle');
  const [chatActivity, setChatActivity] = useState('准备好回答旅行问题或执行页面操作。');
  const [agentTrail, setAgentTrail] = useState<string[]>([]);
  const [lastChatInput, setLastChatInput] = useState('');
  const [exampleNotice, setExampleNotice] = useState('已载入本地示例数据；路线、时间和费用均为演示内容。');
  const [loginRequest, setLoginRequest] = useState(0);
  const [mobileWorkspace, setMobileWorkspace] = useState<'itinerary' | 'map' | 'assistant'>('itinerary');
  const healthController = useRef<AbortController | null>(null);
  const submitController = useRef<AbortController | null>(null);
  const chatController = useRef<AbortController | null>(null);
  const mapElement = useRef<HTMLDivElement | null>(null);
  const amapInstance = useRef<AmapMap | null>(null);
  const formVersion = useRef(0);

  const selectedDays = Form.useWatch('days', form) ?? 3;
  const city = Form.useWatch('city', form) || '上海';
  const travelMode = Form.useWatch('travel_mode', form) ?? 'transit';
  const lockedPlaceIds = Form.useWatch(['constraints', 'locked_place_ids'], form) ?? [];
  const visibleDays = useMemo(
    () => generatedItinerary?.days ?? exampleDays.slice(0, Math.min(selectedDays, exampleDays.length)),
    [generatedItinerary, selectedDays],
  );
  const currentDay = visibleDays.find((day) => day.day === activeDay) ?? visibleDays[0] ?? exampleDays[0];
  const storageHeaders = useMemo(() => ({}), []);

  const requestLogin = (notice = '登录后即可生成、保存并保护你的行程。') => {
    setError(notice);
    setLoginRequest((current) => current + 1);
  };

  const checkHealth = useCallback(async () => {
    healthController.current?.abort();
    const controller = new AbortController();
    healthController.current = controller;
    setChecking(true);
    const timer = window.setTimeout(() => controller.abort('timeout'), 5000);
    try {
      const response = await fetch('/api/health', { signal: controller.signal });
      if (!response.ok) throw new Error('health');
      const health: HealthResponse = await response.json();
      if (health.status !== 'ok' || !health.capabilities.trip_validation) throw new Error('health');
      setConnection('ready');
      setMultimodalCapabilities({
        tts: health.capabilities.minimax_tts === true,
        tripVisual: health.capabilities.minimax_trip_visual === true,
      });
    } catch {
      if (!controller.signal.aborted || controller.signal.reason === 'timeout') setConnection('error');
      setMultimodalCapabilities({ tts: false, tripVisual: false });
    } finally {
      clearTimeout(timer);
      if (healthController.current === controller) setChecking(false);
    }
  }, []);

  useEffect(() => {
    void checkHealth();
    return () => { healthController.current?.abort(); submitController.current?.abort(); chatController.current?.abort(); };
  }, [checkHealth]);

  useEffect(() => {
    if (!draftDirty) return undefined;
    const warnBeforeLeaving = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', warnBeforeLeaving);
    return () => window.removeEventListener('beforeunload', warnBeforeLeaving);
  }, [draftDirty]);

  const refreshAccount = useCallback(async () => {
    setAuthLoading(true);
    try {
      const response = await fetch('/api/auth/me', { credentials: 'same-origin' });
      const payload: unknown = await response.json().catch(() => null);
      if (!response.ok || !payload || typeof payload !== 'object' || !('data' in payload)) {
        setAccount(null);
        return;
      }
      setAccount((payload as { data: AuthSession }).data);
    } finally {
      setAuthLoading(false);
    }
  }, []);

  const logout = async () => {
    await fetch('/api/auth/logout', { method: 'POST', credentials: 'same-origin' }).catch(() => undefined);
    setAccount(null);
    setSavedTrips([]);
    setCurrentTripId(null);
    setSelectedHistoryId(undefined);
  };

  useEffect(() => { void refreshAccount(); }, [refreshAccount]);

  useEffect(() => {
    let cancelled = false;
    const startMap = async () => {
      try {
        const response = await fetch('/api/maps/client-config');
        const payload: unknown = await response.json().catch(() => null);
        if (!response.ok || !payload || typeof payload !== 'object') throw new Error(apiErrorCode(payload));
        const config = payload as MapClientConfig;
        if (!config.enabled || !config.js_api_key || !config.security_js_code) {
          throw new Error('AMAP_NOT_CONFIGURED');
        }
        const AMap = await loadAmap(config);
        if (cancelled || !mapElement.current) return;
        amapInstance.current?.destroy();
        amapInstance.current = new AMap.Map(mapElement.current, {
          zoom: 4,
          center: [104.1954, 35.8617],
          viewMode: '2D',
        });
        setMapConfig(config);
        setMapError('');
      } catch (reason) {
        if (!cancelled) setMapError(safeMapError(reason instanceof Error ? reason.message : 'AMAP_REQUEST_FAILED'));
      } finally {
        if (!cancelled) setMapLoading(false);
      }
    };
    void startMap();
    return () => {
      cancelled = true;
      amapInstance.current?.destroy();
      amapInstance.current = null;
    };
  }, [mapInitAttempt]);

  const drawMap = (locatedCity: CityLocation, places: AmapPlace[], routes: AmapRoute[] = []) => {
    const map = amapInstance.current;
    const AMap = window.AMap;
    if (!map || !AMap) return;
    map.clearMap();
    const overlays = [new AMap.Marker({
      position: coordinateToPosition(locatedCity.location),
      title: locatedCity.name,
      zIndex: 120,
    })];
    places.forEach((place, index) => overlays.push(new AMap.Marker({
      position: coordinateToPosition(place.location),
      title: `${index + 1}. ${place.name}`,
      label: { content: String(index + 1), direction: 'top' },
    })));
    routes.forEach((route) => {
      const path = polylineToPath(route.polyline);
      if (path.length > 1) {
        overlays.push(new AMap.Polyline({
          path,
          strokeColor: '#516ddd',
          strokeWeight: 6,
          strokeOpacity: 0.86,
          strokeStyle: 'solid',
          lineJoin: 'round',
        }));
      }
    });
    map.add(overlays);
    if (overlays.length > 1) map.setFitView(overlays, false, [28, 28, 28, 28]);
    else map.setZoomAndCenter(12, coordinateToPosition(locatedCity.location));
  };

  const fetchCityLocation = async () => {
    const location = await mapRequest<CityLocation>('/api/maps/geocode', { city: city.trim() });
    setMapCity(location);
    setMapPlaces([]);
    setSelectedPlace(null);
    setMapRoute(null);
    setPlannedRoutes([]);
    drawMap(location, []);
    return location;
  };

  const locateCity = async () => {
    if (mapBusy) return;
    setLastMapAction('locate');
    setMapBusy(true);
    setMapError('');
    try {
      const location = await fetchCityLocation();
      setExampleNotice(`已定位 ${location.name}；可继续搜索景点并在地图上查看标记。`);
    } catch (reason) {
      setMapError(safeMapError(reason instanceof Error ? reason.message : 'AMAP_REQUEST_FAILED'));
    } finally {
      setMapBusy(false);
    }
  };

  const searchMapPlaces = async (keywordOverride?: string) => {
    const keyword = (keywordOverride ?? placeKeyword).trim();
    if (!keyword || mapBusy) return;
    setLastMapAction('search');
    if (keywordOverride) setPlaceKeyword(keyword);
    setMapBusy(true);
    setMapError('');
    try {
      const location = mapCity ?? await fetchCityLocation();
      const result = await mapRequest<AmapSearchResult>('/api/maps/places/search', {
        city: city.trim(), keywords: keyword,
      });
      setMapPlaces(result.places);
      setSelectedPlace(result.places[0] ?? null);
      setMapRoute(null);
      setPlannedRoutes([]);
      drawMap(location, result.places);
      setExampleNotice(result.places.length
        ? `已找到 ${result.places.length} 个“${keyword}”相关地点，点击列表可查看详情。`
        : `未找到“${keyword}”相关地点，请尝试其他关键词。`);
    } catch (reason) {
      setMapError(safeMapError(reason instanceof Error ? reason.message : 'AMAP_REQUEST_FAILED'));
    } finally {
      setMapBusy(false);
    }
  };

  const selectMapPlace = (place: AmapPlace, preservePlannedRoutes = false) => {
    setSelectedPlace(place);
    const itineraryMatch = visibleDays
      .flatMap((day) => day.items.map((item) => ({ day, item })))
      .find(({ item }) => item.place?.id === place.id);
    if (itineraryMatch) {
      setActiveDay(itineraryMatch.day.day);
      setSelectedItem(itineraryMatch.item.id);
    }
    if (!preservePlannedRoutes) {
      setMapRoute(null);
      setPlannedRoutes([]);
    }
    if (mapCity) drawMap(mapCity, mapPlaces, preservePlannedRoutes ? plannedRoutes : []);
    setExampleNotice(`已选中 ${place.name}，可查看详情或显示从城市定位点出发的${{ driving: '驾车', walking: '步行', transit: '公交' }[travelMode]}路线。`);
  };

  const showMapRoute = async () => {
    if (!selectedPlace || mapBusy) return;
    setLastMapAction('route');
    setMapBusy(true);
    setMapError('');
    try {
      const location = mapCity ?? await fetchCityLocation();
      const route = await mapRequest<AmapRoute>('/api/maps/route', {
        origin: location.location,
        destination: selectedPlace.location,
        travel_mode: travelMode,
        city: city.trim(),
      });
      setMapRoute(route);
      setPlannedRoutes([]);
      drawMap(location, mapPlaces, [route]);
      setExampleNotice(`已显示前往 ${selectedPlace.name} 的${{ driving: '驾车', walking: '步行', transit: '公交' }[travelMode]}路线。`);
    } catch (reason) {
      setMapError(safeMapError(reason instanceof Error ? reason.message : 'AMAP_REQUEST_FAILED'));
    } finally {
      setMapBusy(false);
    }
  };

  const retryMap = () => {
    if (mapBusy) return;
    if (!mapConfig) {
      setMapLoading(true);
      setMapError('');
      setLastMapAction('initialize');
      setMapInitAttempt((current) => current + 1);
      return;
    }
    if (lastMapAction === 'search') {
      void searchMapPlaces();
    } else if (lastMapAction === 'route') {
      void showMapRoute();
    } else {
      void locateCity();
    }
  };

  const applyGeneratedItinerary = (itinerary: GeneratedItinerary, recordUndo = true) => {
    const firstDay = itinerary.days[0];
    const firstPlaces = firstDay?.items.flatMap((item) => item.place ? [item.place] : []) ?? [];
    const firstPlaceIds = new Set(firstDay?.items.map((item) => item.id) ?? []);
    const firstRoutes = itinerary.map.routes.filter((route) => (
      firstPlaceIds.has(route.from_activity_id) && firstPlaceIds.has(route.to_activity_id)
    ));
    if (recordUndo && generatedItinerary) {
      setUndoStack((current) => [...current.slice(-9), { itinerary: generatedItinerary, messages }]);
    }
    setGeneratedItinerary(itinerary);
    setPlanVariants((current) => [
      ...current.filter((candidate) => candidate.plan_style !== itinerary.plan_style),
      itinerary,
    ]);
    setDraftDirty(true);
    setActiveDay(firstDay?.day ?? 1);
    setSelectedItem(firstDay?.items[0]?.id ?? '');
    setMapCity(itinerary.map.city);
    setMapPlaces(firstPlaces);
    setSelectedPlace(firstPlaces[0] ?? null);
    setMapRoute(firstRoutes[0] ?? null);
    setPlannedRoutes(firstRoutes);
    drawMap(itinerary.map.city, firstPlaces, firstRoutes);
  };

  const showItineraryDayOnMap = (itinerary: GeneratedItinerary, dayNumber: number) => {
    const day = itinerary.days.find((item) => item.day === dayNumber) ?? itinerary.days[0];
    if (!day) return;
    const places = day.items.flatMap((item) => item.place ? [item.place] : []);
    const activityIds = new Set(day.items.map((item) => item.id));
    const routes = itinerary.map.routes.filter((route) => (
      activityIds.has(route.from_activity_id) && activityIds.has(route.to_activity_id)
    ));
    setMapCity(itinerary.map.city);
    setMapPlaces(places);
    setSelectedPlace((current) => places.find((place) => place.id === current?.id) ?? places[0] ?? null);
    setMapRoute(routes[0] ?? null);
    setPlannedRoutes(routes);
    drawMap(itinerary.map.city, places, routes);
  };

  useEffect(() => {
    if (generatedItinerary && mapConfig) showItineraryDayOnMap(generatedItinerary, activeDay);
  }, [activeDay, generatedItinerary, mapConfig]);

  const undoDraft = () => {
    const previous = undoStack.at(-1);
    if (!previous) return;
    setUndoStack((current) => current.slice(0, -1));
    applyGeneratedItinerary(previous.itinerary, false);
    setMessages(previous.messages);
    setDraftDirty(true);
    setExampleNotice('已撤销本次尚未保存的行程调整。');
  };

  const updateDraftItinerary = (notice: string, change: (itinerary: GeneratedItinerary) => void) => {
    if (!generatedItinerary) {
      setExampleNotice('请先生成真实行程，再使用快捷编辑；示例卡片仍可点击查看。');
      return;
    }
    const next = JSON.parse(JSON.stringify(generatedItinerary)) as GeneratedItinerary;
    change(next);
    setUndoStack((current) => [...current.slice(-9), { itinerary: generatedItinerary, messages }]);
    setGeneratedItinerary(next);
    setPlanVariants((current) => current.map((candidate) => (
      candidate.plan_style === next.plan_style ? next : candidate
    )));
    setDraftDirty(true);
    setExampleNotice(notice);
  };

  const removeItineraryItem = (itemId: string) => {
    const day = generatedItinerary?.days.find((candidate) => candidate.items.some((item) => item.id === itemId));
    const item = day?.items.find((candidate) => candidate.id === itemId);
    if (!day || !item) return;
    if (day.items.length <= 1) {
      setExampleNotice('每天至少保留一个地点；如需彻底调整，建议使用“替换”并让助手重新规划。');
      return;
    }
    updateDraftItinerary(`已从第 ${day.day} 天移除“${item.title}”；变更尚未保存，可随时撤销。`, (itinerary) => {
      const targetDay = itinerary.days.find((candidate) => candidate.day === day.day);
      if (!targetDay) return;
      targetDay.items = targetDay.items.filter((candidate) => candidate.id !== itemId);
      targetDay.summary = targetDay.items.map((candidate) => candidate.title).join(' · ');
      itinerary.map.routes = itinerary.map.routes.filter((route) => (
        route.from_activity_id !== itemId && route.to_activity_id !== itemId
      ));
    });
    setSelectedItem(day.items.find((candidate) => candidate.id !== itemId)?.id ?? '');
  };

  const moveItineraryItemToNextDay = (itemId: string) => {
    const dayIndex = generatedItinerary?.days.findIndex((candidate) => candidate.items.some((item) => item.id === itemId)) ?? -1;
    const sourceDay = dayIndex >= 0 ? generatedItinerary?.days[dayIndex] : undefined;
    const destinationDay = dayIndex >= 0 ? generatedItinerary?.days[dayIndex + 1] : undefined;
    const item = sourceDay?.items.find((candidate) => candidate.id === itemId);
    if (!sourceDay || !destinationDay || !item) return;
    if (sourceDay.items.length <= 1) {
      setExampleNotice('每天至少保留一个地点；请先添加或替换地点后再移动。');
      return;
    }
    updateDraftItinerary(`已将“${item.title}”移到第 ${destinationDay.day} 天；请确认时间与路线是否仍合适。`, (itinerary) => {
      const source = itinerary.days.find((candidate) => candidate.day === sourceDay.day);
      const destination = itinerary.days.find((candidate) => candidate.day === destinationDay.day);
      if (!source || !destination) return;
      source.items = source.items.filter((candidate) => candidate.id !== itemId);
      destination.items = [...destination.items, item].sort((left, right) => left.time.localeCompare(right.time));
      source.summary = source.items.map((candidate) => candidate.title).join(' · ');
      destination.summary = destination.items.map((candidate) => candidate.title).join(' · ');
    });
    setActiveDay(destinationDay.day);
    setSelectedItem(itemId);
  };

  const prepareItineraryItemReplacement = (item: ExampleDay['items'][number]) => {
    setMessageText(`将第 ${currentDay.day} 天的“${item.title}”替换为`);
    setChatActivity(`已准备替换“${item.title}”：补充想去的地点或主题后发送，助手会重新核对路线。`);
    setExampleNotice(`请在旅行助手中补充“${item.title}”的替代地点或偏好；系统会重新验证路线。`);
    document.getElementById('chat-heading')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  };

  const planItinerary = async (
    values: TripForm, message: string, onDelta: (delta: string) => void, signal?: AbortSignal,
  ): Promise<ItineraryPlanResponse> => {
    const { days: _days, budget, ...trip } = values;
    const response = await fetch('/api/itineraries/plan/stream', {
      method: 'POST', credentials: 'same-origin', signal,
      headers: { 'Content-Type': 'application/json', ...storageHeaders },
      body: JSON.stringify({
      trip: { ...trip, city: trip.city.trim(), budget_fen: Math.round(budget * 100) },
      message,
      current_itinerary: generatedItinerary,
      trip_id: currentTripId,
      persist: false,
      }),
    });
    if (!response.ok) {
      const payload: unknown = await response.json().catch(() => null);
      throw new Error(apiErrorCode(payload));
    }
    const completion: { value: ItineraryPlanResponse | null } = { value: null };
    await consumeSse(response, ({ event, data: payload }) => {
      if (!payload || typeof payload !== 'object') return;
      if (event === 'progress') {
        const progress = payload as { stage?: unknown; text?: unknown };
        const stage = String(progress.stage ?? '');
        if (plannerStages.some((item) => item.id === stage)) setPlannerStage(stage as PlannerStage);
        setPlanProgress(String(progress.text ?? '正在规划…'));
      }
      if (event === 'delta') onDelta(String((payload as { delta?: unknown }).delta ?? ''));
      if (event === 'error') throw new Error(String((payload as { code?: unknown }).code ?? 'ITINERARY_REQUEST_FAILED'));
      if (event === 'complete') completion.value = (payload as { data: ItineraryPlanResponse }).data;
    });
    const result = completion.value;
    if (!result) throw new Error('ITINERARY_REQUEST_FAILED');
    if (result.itinerary) applyGeneratedItinerary(result.itinerary);
    return result;
  };

  const askKimiAssistant = async (
    history: ChatMessage[], input: string, onDelta: (delta: string) => void, signal?: AbortSignal,
    onAgent?: (agent: string) => void,
  ): Promise<AssistantPageAction | null> => {
    const currentCity = String(form.getFieldValue('city') ?? '').trim();
    const response = await fetch('/api/assistant/stream', {
      method: 'POST', credentials: 'same-origin', signal,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        messages: [
          ...history
            .filter((message) => !message.isExample && !message.isStreaming && message.text.trim())
            .map((message) => ({ role: message.role, text: message.text })),
          { role: 'user' as const, text: input },
        ].slice(-10).map((message) => ({ role: message.role, content: message.text })),
        context: {
          city: currentCity || null,
          start_date: form.getFieldValue('start_date') || null,
          end_date: form.getFieldValue('end_date') || null,
          has_draft: Boolean(generatedItinerary && draftDirty),
          has_saved_trip: Boolean(currentTripId || savedTrips.length),
          map_available: Boolean(mapConfig),
        },
      }),
    });
    if (!response.ok) {
      const payload: unknown = await response.json().catch(() => null);
      throw new Error(apiErrorCode(payload));
    }
    let pageAction: AssistantPageAction | null = null;
    await consumeSse(response, ({ event, data: payload }) => {
      if (!payload || typeof payload !== 'object') return;
      if (event === 'delta') onDelta(String((payload as { delta?: unknown }).delta ?? ''));
      if (event === 'agent') onAgent?.(String((payload as { name?: unknown }).name ?? ''));
      if (event === 'tool') onAgent?.(`tool:${String((payload as { name?: unknown }).name ?? '')}`);
      if (event === 'action') pageAction = assistantAction((payload as { action?: unknown }).action);
      if (event === 'error') throw new Error(String((payload as { code?: unknown }).code ?? 'MODEL_REQUEST_FAILED'));
    });
    return pageAction;
  };

  const saveCurrentDraft = async (fromAssistantAction = false) => {
    if (!account || !generatedItinerary || submitting || (chatStreaming && !fromAssistantAction)) return;
    setHistoryLoading(true);
    setHistoryError('');
    try {
      const values = await form.validateFields();
      const { days: _days, budget, ...trip } = values;
      const result = await mapRequest<{ trip_id: string }>('/api/trips/save', {
        trip: { ...trip, city: trip.city.trim(), budget_fen: Math.round(budget * 100) },
        itinerary: generatedItinerary,
        messages: messages.filter((message) => !message.isExample).map((message) => ({ role: message.role, content: message.text })),
        trip_id: currentTripId,
      }, undefined, storageHeaders);
      setCurrentTripId(result.trip_id);
      setSelectedHistoryId(result.trip_id);
      setDraftDirty(false);
      setUndoStack([]);
      setExampleNotice('草稿已手动保存；现在可以分享、导出或继续修改。');
      await loadSavedTrips();
    } catch (reason) {
      setHistoryError(safePlannerError(reason instanceof Error ? reason.message : 'ITINERARY_REQUEST_FAILED'));
    } finally {
      setHistoryLoading(false);
    }
  };

  const loadSavedTrips = useCallback(async () => {
    if (!account) {
      setSavedTrips([]);
      return;
    }
    setHistoryLoading(true);
    setHistoryError('');
    try {
      const result = await mapRequest<{ trips: TripHistoryItem[] }>('/api/trips', undefined, undefined, storageHeaders);
      setSavedTrips(result.trips);
      setSelectedHistoryId((current) => current && result.trips.some((trip) => trip.id === current) ? current : undefined);
    } catch (reason) {
      setHistoryError(safePlannerError(reason instanceof Error ? reason.message : 'ITINERARY_REQUEST_FAILED'));
    } finally {
      setHistoryLoading(false);
    }
  }, [account, storageHeaders]);

  const reopenSavedTrip = async (tripId = selectedHistoryId) => {
    if (!tripId || historyLoading) return;
    if (draftDirty && tripId !== currentTripId && !window.confirm('当前草稿有未保存修改。重新打开其他行程会保留它在当前页面之外，确定继续吗？')) return;
    setHistoryLoading(true);
    setHistoryError('');
    try {
      const saved = await mapRequest<SavedTripDetail>(`/api/trips/${tripId}`, undefined, undefined, storageHeaders);
      const trip = saved.trip;
      const days = Math.round((Date.parse(`${trip.end_date}T00:00:00Z`) - Date.parse(`${trip.start_date}T00:00:00Z`)) / oneDay) + 1;
      form.setFieldsValue({
        city: trip.city,
        start_date: trip.start_date,
        end_date: trip.end_date,
        days: Math.min(7, Math.max(1, days)),
        budget: trip.budget_fen / 100,
        interests: trip.interests,
        daily_start: trip.daily_start,
        daily_end: trip.daily_end,
        travel_mode: trip.travel_mode,
        plan_style: trip.plan_style ?? 'classic',
        constraints: trip.constraints ?? defaultConstraints,
      });
      applyGeneratedItinerary(saved.itinerary, false);
      setCurrentTripId(saved.id);
      setSelectedHistoryId(saved.id);
      setDraftDirty(false);
      setUndoStack([]);
      setMessages(saved.messages.map((message) => ({
        id: message.id,
        role: message.role,
        text: message.content,
        time: '已保存',
      })));
      setExampleNotice(`已重新打开“${saved.title}”，现在可继续修改条件或发送调整需求。`);
    } catch (reason) {
      setHistoryError(safePlannerError(reason instanceof Error ? reason.message : 'ITINERARY_REQUEST_FAILED'));
    } finally {
      setHistoryLoading(false);
    }
  };

  const deleteSavedTrip = async () => {
    if (!selectedHistoryId || historyLoading) return;
    setHistoryLoading(true);
    setHistoryError('');
    try {
      const response = await fetch(`/api/trips/${selectedHistoryId}`, { method: 'DELETE', headers: storageHeaders, credentials: 'same-origin' });
      const payload: unknown = await response.json().catch(() => null);
      if (!response.ok) throw new Error(apiErrorCode(payload));
      setSavedTrips((current) => current.filter((trip) => trip.id !== selectedHistoryId));
      if (currentTripId === selectedHistoryId) {
        setCurrentTripId(null);
        setSelectedHistoryId(undefined);
        setExampleNotice('已删除当前行程；可生成新行程或重新打开其他历史记录。');
      } else {
        setSelectedHistoryId(undefined);
      }
    } catch (reason) {
      setHistoryError(safePlannerError(reason instanceof Error ? reason.message : 'ITINERARY_REQUEST_FAILED'));
    } finally {
      setHistoryLoading(false);
    }
  };

  useEffect(() => {
    void loadSavedTrips();
  }, [loadSavedTrips]);

  const clearResult = () => {
    formVersion.current += 1;
    setSummary(null);
    setError('');
    setGeneratedItinerary(null);
    setPlannedRoutes([]);
    setDraftDirty(false);
    setUndoStack([]);
  };

  const applyQuickStartTemplate = (template: typeof quickStartTemplates[number]) => {
    if (draftDirty && !window.confirm('应用模板会清除当前未保存的行程草稿，确定继续吗？')) return;
    const startDate = String(form.getFieldValue('start_date') ?? minimumDate);
    form.setFieldsValue({
      days: template.days,
      start_date: startDate,
      end_date: shiftDate(startDate, template.days - 1),
      budget: template.budget,
      interests: template.interests,
      travel_mode: template.travel_mode,
      plan_style: template.plan_style,
      constraints: {
        ...defaultConstraints,
        reduced_walking: template.id === 'weekend' || template.id === 'family',
        daily_intensity: template.id === 'culture' ? 'full' : 'relaxed',
      },
    });
    clearResult();
    setExampleNotice(`已应用“${template.label}”模板。确认城市和日期后即可${account ? '生成行程。' : '登录并生成行程。'}`);
  };

  const syncDates = (changed: Partial<TripForm>, values: TripForm) => {
    if (!('plan_style' in changed)) setPlanVariants([]);
    clearResult();
    if (changed.days && Number(changed.days) <= exampleDays.length) {
      setActiveDay(Math.min(activeDay, Number(changed.days)) || 1);
    }
    if (('start_date' in changed || 'days' in changed) && values.start_date && values.days) {
      form.setFieldValue('end_date', shiftDate(values.start_date, values.days - 1));
    } else if ('end_date' in changed && values.start_date && values.end_date) {
      const count = (Date.parse(`${values.end_date}T00:00:00Z`) - Date.parse(`${values.start_date}T00:00:00Z`)) / oneDay + 1;
      if (count >= 1 && count <= 7) form.setFieldValue('days', count);
    }
  };

  const loadExample = useCallback(() => {
    chatController.current?.abort();
    chatController.current = null;
    setChatStreaming(false);
    setChatError('');
    setChatActivity('已切换为本地示例行程。你可以浏览卡片和地图，或重新填写条件生成真实行程。');
    setCurrentTripId(null);
    setSelectedHistoryId(undefined);
    setMapCity(null);
    setMapPlaces([]);
    setSelectedPlace(null);
    setMapRoute(null);
    setMapError('');
    amapInstance.current?.clearMap();
    amapInstance.current?.setZoomAndCenter(4, [104.1954, 35.8617]);
    form.setFieldsValue({
      city: '上海', start_date: minimumDate, end_date: initialEndDate, days: 3, budget: 2800,
      interests: ['历史文化', '当地美食', '城市漫步'], daily_start: '09:00', daily_end: '21:00', travel_mode: 'transit', plan_style: 'classic', constraints: defaultConstraints,
    });
    clearResult();
    setPlanVariants([]);
    setActiveDay(1);
    setSelectedItem('d1-1');
    setMessages(starterMessages);
    setExampleNotice('已重新载入“上海 3 天”本地示例数据；未调用模型、地图或真实路线服务。');
  }, [form, initialEndDate, minimumDate]);

  useEffect(() => {
    type ModelContext = {
      registerTool: (tool: { name: string; description: string; inputSchema: Record<string, unknown>; execute: () => Promise<unknown> }, options?: { signal?: AbortSignal }) => void | Promise<void>;
    };
    const context = (document as Document & { modelContext?: ModelContext }).modelContext;
    if (!context) return undefined;
    const controller = new AbortController();
    void Promise.resolve(context.registerTool({
      name: 'load_example_itinerary',
      description: '载入页面上可见的上海三天本地示例行程。',
      inputSchema: { type: 'object', properties: {}, additionalProperties: false },
      execute: async () => {
        loadExample();
        return { status: 'loaded', city: '上海', days: 3, source: 'local-example' };
      },
    }, { signal: controller.signal })).catch(() => undefined);
    return () => controller.abort();
  }, [loadExample]);

  const submit = async (values: TripForm) => {
    if (submitting) return;
    if (!account) {
      requestLogin('请先登录；登录后才能生成、保存和保护你的行程。');
      return;
    }
    setSubmitting(true);
    setError('');
    setSummary(null);
    setPlanProgress('正在准备行程规划…');
    setPlannerStage('requirements');
    const version = formVersion.current;
    const controller = new AbortController();
    submitController.current = controller;
    // Keep the browser deadline longer than the server-side model deadline so
    // the safe MODEL_TIMEOUT event reaches the page instead of a generic abort.
    const timer = window.setTimeout(() => controller.abort('timeout'), 120_000);
    try {
      const { days: _days, budget, ...input } = values;
      const response = await fetch('/api/trips/validate', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...input, city: input.city.trim(), budget_fen: Math.round(budget * 100) }), signal: controller.signal,
      });
      const result = await response.json();
      if (version !== formVersion.current) return;
      if (!response.ok) {
        const details = result.field_errors?.map((issue: { message: string }) => issue.message).join('；');
        throw new Error(details || '暂时无法检查，请稍后重试。');
      }
      setSummary(result.data);
      setConnection('ready');
      let streamedReply = '';
      const plan = await planItinerary(values, '请根据这些旅行条件生成完整行程。', (delta) => {
        streamedReply += delta;
        // The planner reports real workflow stages first.  Its final safe
        // summary is deliberately rendered one character at a time here so
        // initial generation is visibly streamed just like follow-up chat.
        setPlanProgress(streamedReply);
      }, controller.signal);
      if (version !== formVersion.current) return;
      setExampleNotice(plan.assistant_message);
      setDraftDirty(Boolean(plan.itinerary));
      if (plan.status === 'needs_information') setError(`还需要补充：${plan.missing_fields.join('、')}`);
    } catch (reason) {
      if (version === formVersion.current) {
        const code = controller.signal.reason === 'timeout'
          ? 'MODEL_TIMEOUT'
          : reason instanceof Error && reason.name !== 'AbortError' ? reason.message : 'ITINERARY_REQUEST_FAILED';
        setError(safePlannerError(code));
      }
    } finally {
      clearTimeout(timer);
      setSubmitting(false);
      setPlanProgress('');
      setPlannerStage('idle');
    }
  };

  const executeAssistantAction = async (action: AssistantPageAction) => {
    if (action.name === 'generate_itinerary') {
      if (!account) {
        setChatError('请先登录，再让助手为你生成和保存行程。');
        return;
      }
      setChatActivity('已识别“生成行程”指令，正在核对条件、地点和路线。');
      await submit(await form.validateFields());
      setChatActivity('行程生成流程已完成；请查看每日安排和地图上的路线。');
      return;
    }
    if (action.name === 'save_draft') {
      if (!account || !generatedItinerary) {
        setChatError('请先生成行程并登录，再使用“保存行程”指令。');
        return;
      }
      setChatActivity('正在保存当前草稿。');
      await saveCurrentDraft(true);
      setChatActivity('草稿已保存；现在可从“我的行程”重新打开、分享或导出。');
      return;
    }
    if (action.name === 'undo_draft') {
      if (!undoStack.length) {
        setChatError('当前没有可撤销的未保存修改。');
        return;
      }
      setChatActivity('已撤销上一项未保存修改。');
      undoDraft();
      return;
    }
    if (action.name === 'locate_city') {
      setChatActivity('正在定位当前城市。');
      await locateCity();
      setChatActivity('城市定位已完成；可继续搜索地点或查看路线。');
      return;
    }
    if (action.name === 'search_places') {
      setChatActivity(`正在搜索“${action.keyword}”。`);
      await searchMapPlaces(action.keyword);
      setChatActivity(`已完成“${action.keyword}”搜索；选择地点即可查看详情和路线。`);
      return;
    }
    const tripId = selectedHistoryId ?? savedTrips[0]?.id;
    if (!tripId) {
      setChatError('没有可重新打开的已保存行程。请先保存一份行程。');
      return;
    }
    setChatActivity('正在重新打开最近保存的行程。');
    await reopenSavedTrip(tripId);
    setChatActivity('已重新打开保存的行程；你可以继续调整或分享。');
  };

  const sendMessage = async (inputOverride?: string) => {
    const text = (inputOverride ?? messageText).trim();
    if (!text || chatStreaming) return;
    const time = '刚刚';
    const id = Date.now();
    const assistantId = `assistant-${id}`;
    const history = messages;
    const planningChange = Boolean(account) && isItineraryAdjustment(text);
    const controller = new AbortController();
    chatController.current?.abort();
    chatController.current = controller;

    setMessages((current) => [
      ...current,
      { id: `user-${id}`, role: 'user', text, time },
      { id: assistantId, role: 'assistant', text: '', time, isStreaming: true },
    ]);
    setLastChatInput(text);
    if (!inputOverride) setMessageText('');
    setChatStreaming(true);
    setChatError('');
    setAgentTrail([]);
    setChatActivity(planningChange ? '正在理解你的行程调整，并准备重新核对地点与路线。' : '正在理解你的问题；如检测到页面指令会先说明将要执行的操作。');
    setPlanProgress(planningChange ? '正在理解你的行程调整…' : 'Kimi 正在回复…');
    setPlannerStage(planningChange ? 'requirements' : 'assistant');
    setExampleNotice(planningChange
      ? '正在通过 LangGraph 理解调整需求，并查询高德地点与路线。'
      : 'Kimi 正在根据当前页面状态回答你的问题。');

    const timer = window.setTimeout(() => controller.abort('timeout'), 120_000);
    try {
      if (planningChange) {
        const values = await form.validateFields();
        const plan = await planItinerary(values, text, (delta) => {
          setMessages((current) => current.map((message) => (
            message.id === assistantId ? { ...message, text: `${message.text}${delta}`, isStreaming: true } : message
          )));
        }, controller.signal);
        setMessages((current) => current.map((message) => (
          message.id === assistantId ? { ...message, text: message.text || plan.assistant_message, isStreaming: false } : message
        )));
        setExampleNotice(plan.assistant_message);
        setChatActivity('行程调整已完成；请核对标记出的每日安排、预算和路线。');
      } else {
        const action = await askKimiAssistant(history, text, (delta) => {
          setMessages((current) => current.map((message) => (
            message.id === assistantId ? { ...message, text: `${message.text}${delta}`, isStreaming: true } : message
          )));
        }, controller.signal, (agent) => {
          const label = agent.startsWith('tool:')
            ? supervisorToolLabel(agent.slice('tool:'.length))
            : supervisorAgentLabel(agent);
          setAgentTrail((current) => current.includes(label) ? current : [...current, label]);
          if (agent.startsWith('tool:')) {
            setPlanProgress(`${label} 正在返回可核对的数据…`);
            setChatActivity(`${label} 已接手本次请求，结果将同步到对话或地图。`);
            return;
          }
          setPlanProgress(`${label} 正在处理本次请求…`);
          setChatActivity(`${label} 已由 Supervisor 调度，正在处理你的请求。`);
          if (agent === 'booking_guidance') {
            setPlanProgress('订票指导智能体正在提供安全的官方订票步骤…');
            setChatActivity('正在准备订票指引；本助手不会索取支付信息或代为下单。');
          }
        });
        setMessages((current) => current.map((message) => (
          message.id === assistantId
            ? { ...message, text: message.text || '我已收到你的问题，请告诉我还需要什么帮助。', isStreaming: false }
            : message
        )));
        if (action && chatController.current === controller) {
          await executeAssistantAction(action);
        } else {
          setChatActivity('回复已完成。你可以继续提问，或使用上方快捷指令。');
        }
      }
    } catch (reason) {
      if (chatController.current !== controller) return;
      const code = controller.signal.reason === 'timeout'
        ? 'MODEL_TIMEOUT'
        : reason instanceof Error && reason.name !== 'AbortError' ? reason.message : 'MODEL_REQUEST_FAILED';
      const message = safePlannerError(code);
      setChatError(message);
      setChatActivity('这次请求没有完成。你可以重试刚才的问题，或先使用本地示例继续浏览。');
      setMessages((current) => current.map((item) => (
        item.id === assistantId
          ? { ...item, text: planningChange ? '本次行程调整没有完成。请点击“重试刚才的问题”，或先使用示例行程继续浏览。' : '暂时没有完成这次咨询。请点击“重试刚才的问题”，或先使用示例行程继续浏览。', isStreaming: false, isFailed: true }
          : item
      )));
    } finally {
      clearTimeout(timer);
      if (chatController.current === controller) {
        chatController.current = null;
        setChatStreaming(false);
        setPlanProgress('');
        setPlannerStage('idle');
      }
    }
  };

  const toggleSelectedPlaceLock = () => {
    const item = currentDay.items.find((candidate) => candidate.id === selectedItem);
    const placeId = item?.place?.id;
    if (!item || !placeId) {
      setExampleNotice('请先选择一个由地图工具核实的行程地点，再进行锁定。');
      return;
    }
    const next = lockedPlaceIds.includes(placeId)
      ? lockedPlaceIds.filter((identifier) => identifier !== placeId)
      : [...lockedPlaceIds, placeId];
    form.setFieldValue(['constraints', 'locked_place_ids'], next);
    setDraftDirty(Boolean(generatedItinerary));
    setExampleNotice(lockedPlaceIds.includes(placeId)
      ? `已解除“${item.title}”的锁定。`
      : `已锁定“${item.title}”；后续重新规划会保留该地点。`);
  };

  const sendPlaceFeedback = async (feedback: 'keep' | 'dislike' | 'expensive' | 'far') => {
    const item = currentDay.items.find((candidate) => candidate.id === selectedItem);
    const place = item?.place;
    if (!account || !item || !place?.id) {
      setExampleNotice('请先登录并选择一个由地图工具核实的地点。');
      return;
    }
    try {
      const response = await fetch('/api/preferences/place-feedback', {
        method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', ...storageHeaders },
        body: JSON.stringify({ city: city.trim(), place_id: place.id, place_name: item.title, feedback }),
      });
      if (!response.ok) throw new Error(apiErrorCode(await response.json().catch(() => null)));
      const constraints = form.getFieldValue('constraints') ?? defaultConstraints;
      if (feedback === 'keep') {
        form.setFieldValue(['constraints', 'locked_place_ids'], Array.from(new Set([...constraints.locked_place_ids, place.id])));
      } else {
        form.setFieldValue(['constraints', 'avoid_places'], Array.from(new Set([...constraints.avoid_places, item.title])).slice(0, 6));
      }
      setDraftDirty(Boolean(generatedItinerary));
      setExampleNotice(
        feedback === 'keep' ? `已保留“${item.title}”，后续规划会尽量保留它。`
          : `已记录“${item.title}”${feedback === 'dislike' ? '不喜欢' : feedback === 'expensive' ? '太贵' : '太远'}，下一次规划会排除它。`,
      );
    } catch {
      setExampleNotice('地点反馈暂未保存，请检查网络后重试。');
    }
  };

  return (
    <div className="travel-app">
      <NetworkStatus />
      <header className="topbar">
        <a className="brand" href="/" aria-label="AI旅行助手首页"><span className="brand-mark">T</span><span>AI旅行助手</span></a>
        <nav className="main-nav" aria-label="主导航"><a className="is-active" href="#planner">行程规划</a><a href="#my-trips">我的行程</a></nav>
        <div className="topbar-actions">
          <button className="service-status" type="button" onClick={() => void checkHealth()} disabled={checking} aria-label="重新检查本地服务">
            <span className={`service-dot ${connection}`} />{connection === 'ready' ? '本地服务已连接' : connection === 'error' ? '本地服务未连接' : '正在连接'}
          </button>
          <Button type="text" className="example-button" onClick={loadExample}>加载示例</Button>
          <Button type="text" onClick={() => void loadSavedTrips()} loading={historyLoading} disabled={!account || authLoading}>刷新历史</Button>
          <AuthPanel user={account} openRequest={loginRequest} onAuthenticated={(session) => { setAccount(session); setError(''); void loadSavedTrips(); }} onLogout={() => { void logout(); }} />
        </div>
      </header>

      <main id="planner">
        <section className="planner-hero">
          <div className="hero-copy">
            <p className="kicker">TRIP PLANNER <span>·</span> 由真实地点与路线数据驱动</p>
            <h1>探索属于你的旅行</h1>
            <p>先用一个模板快速开始，确认条件后生成行程；地点、路线和风险提示都可追溯。</p>
            <div className="hero-highlights" aria-label="旅行助手特点">
              <span><b>地点实查</b><small>地图与路线可核对</small></span>
              <span><b>灵活调整</b><small>聊天即可修改安排</small></span>
              <span><b>安心出发</b><small>预算天气提前提醒</small></span>
            </div>
          </div>
          <div className="hero-city-card">
            <img src="/images/shanghai.jpg" alt="上海浦东天际线" width="1200" height="836" />
            <div><span>本周灵感目的地</span><strong>上海</strong><small>从城市漫步到江景夜色</small></div>
          </div>
        </section>

        {connection === 'error' && <Alert className="connection-alert" type="warning" showIcon title="暂时无法连接本地服务" description="示例交互仍可使用；请确认后端服务正在运行后重试。" />}
        <div className="example-notice" role="status"><StarFilled /> <span>{exampleNotice}</span></div>
        <ol className="planning-steps" aria-label="规划步骤">
          <li className="is-current"><span>1</span><div><strong>填写条件</strong><small>城市、日期与预算</small></div></li>
          <li className={submitting ? 'is-current' : ''}><span>2</span><div><strong>生成与核对</strong><small>地点、路线与风险</small></div></li>
          <li className={generatedItinerary ? 'is-current' : ''}><span>3</span><div><strong>调整并保存</strong><small>确认后再分享导出</small></div></li>
        </ol>

        <section className="conditions-panel" aria-labelledby="conditions-heading">
          <div className="panel-title"><span className="step-dot">1</span><div><h2 id="conditions-heading">旅行条件</h2><p>系统会检查信息完整性，再使用高德工具查询地点与路线并生成行程。</p></div></div>
          <div className="quick-start" aria-label="快速开始模板">
            <div><strong>快速开始</strong><span>选择后仍可继续调整全部条件</span></div>
            <div className="quick-start-options">
              {quickStartTemplates.map((template) => <button key={template.id} type="button" onClick={() => applyQuickStartTemplate(template)}>
                <strong>{template.label}</strong><small>{template.detail}</small>
              </button>)}
            </div>
          </div>
          <Form
            form={form}
            layout="vertical"
            requiredMark={false}
            onFinish={submit}
            onValuesChange={syncDates}
            initialValues={{ city: '上海', start_date: minimumDate, end_date: initialEndDate, days: 3, budget: 2800, interests: ['历史文化', '当地美食', '城市漫步'], daily_start: '09:00', daily_end: '21:00', travel_mode: 'transit', plan_style: 'classic', constraints: defaultConstraints }}
          >
            <div className="condition-fields">
              <Form.Item label="目的地" name="city" rules={[{ required: true, whitespace: true, message: '请输入目标城市' }, { min: 2, max: 40, message: '请输入 2—40 个字符的城市名称' }]}>
                <AutoComplete options={['上海', '杭州', '北京', '成都'].map((value) => ({ value }))} filterOption={(input, option) => String(option?.value).includes(input)}>
                  <Input prefix={<EnvironmentOutlined />} placeholder="输入城市" />
                </AutoComplete>
              </Form.Item>
              <Form.Item label="游玩天数" name="days" rules={[{ required: true, message: '请选择天数' }]}>
                <Segmented className="days-segmented" options={[1, 2, 3, 4, 5, 6, 7].map((value) => ({ label: `${value} 天`, value }))} />
              </Form.Item>
              <Form.Item label="预算" name="budget" rules={[{ required: true, message: '请输入预算' }, { type: 'number', min: 0.01, max: 1_000_000, message: '预算须在 0.01—1,000,000 元之间' }]}>
                <InputNumber min={0.01} max={1_000_000} precision={0} prefix="¥" suffix="/ 人" placeholder="2800" />
              </Form.Item>
            </div>
            <div className="condition-bottom">
              <Form.Item label="出发日期" name="start_date" rules={[{ required: true, message: '请选择开始日期' }, { validator: async (_, value) => value && value < minimumDate ? Promise.reject(new Error('出发日期不得早于今天')) : Promise.resolve() }]}>
                <Input type="date" min={minimumDate} />
              </Form.Item>
              <Form.Item label="结束日期" name="end_date" rules={[{ required: true, message: '请选择结束日期' }, { validator: async (_, value) => value && value < minimumDate ? Promise.reject(new Error('结束日期不得早于今天')) : Promise.resolve() }]}>
                <Input type="date" min={minimumDate} />
              </Form.Item>
              <Form.Item className="interest-item" label="旅行兴趣" name="interests"><Checkbox.Group className="interest-group" options={interests} /></Form.Item>
              <Form.Item label="市内出行" name="travel_mode"><Select options={[{ value: 'transit', label: '公交优先' }, { value: 'walking', label: '步行优先' }, { value: 'driving', label: '驾车' }]} /></Form.Item>
              <div className="condition-actions">
                <Button type="primary" htmlType="submit" loading={submitting} onClick={(event) => { if (!account) { event.preventDefault(); requestLogin(); } }}>{account ? '生成行程' : '登录并生成'} <ArrowRightOutlined /></Button>
                {!account && <small>生成、保存和后续调整需要登录；可先加载示例浏览界面。</small>}
              </div>
            </div>
            <TripConstraintsFields />
          </Form>
          {error && <Alert className="submit-error" type="error" showIcon title={error} />}
          {summary && <div className="validation-result"><CheckCircleFilled /> 本地校验通过：{summary.city} · {summary.start_date} 至 {summary.end_date} · ¥{(summary.budget_fen / 100).toLocaleString('zh-CN')} / 人</div>}
          {(submitting || chatStreaming) && planProgress && <section className="planner-progress" role="status" aria-live="polite" aria-label="行程生成进度">
            <div><strong>{plannerStage === 'assistant' ? '旅行助手正在处理你的请求' : '正在生成可核对的行程'}</strong><span>通常需要几十秒；完成后请核对路线、预算与待确认信息。</span></div>
            {plannerStage !== 'assistant' && <ol>{plannerStages.map((stage) => {
              const activeIndex = plannerStages.findIndex((item) => item.id === plannerStage);
              const stageIndex = plannerStages.findIndex((item) => item.id === stage.id);
              const state = activeIndex < 0 ? '' : stageIndex < activeIndex ? 'is-complete' : stageIndex === activeIndex ? 'is-active' : '';
              return <li key={stage.id} className={state}><span>{stageIndex < activeIndex ? '✓' : stageIndex + 1}</span>{stage.label}</li>;
            })}</ol>}
            <p>{planProgress}</p>
          </section>}
        </section>

        <section className="saved-trips-panel" id="my-trips" aria-labelledby="saved-trips-heading">
          <div className="saved-trips-heading"><div><h2 id="saved-trips-heading">我的行程</h2><p>登录后生成的是草稿；点击“保存行程”才会写入账号下的 SQLite。保存后可重新打开、分享和导出。</p></div><Tag color={draftDirty ? 'orange' : currentTripId ? 'green' : 'default'}>{draftDirty ? '有未保存修改' : currentTripId ? '已保存' : '新草稿'}</Tag></div>
          {draftDirty && <div className="save-state-banner" role="status"><strong>这份行程尚未保存</strong><span>离开页面前会提醒你；保存后才可分享或导出。</span></div>}
          <div className="saved-trips-controls">
            <Button type="primary" onClick={() => { void saveCurrentDraft(); }} disabled={!account || !generatedItinerary || !draftDirty || historyLoading} loading={historyLoading}>保存行程</Button>
            <Button onClick={undoDraft} disabled={!undoStack.length || historyLoading || submitting || chatStreaming}>撤销草稿修改</Button>
            <Select className="saved-trip-select" value={selectedHistoryId} onChange={setSelectedHistoryId} placeholder={savedTrips.length ? '选择一份历史行程' : '暂无已保存行程'} options={savedTrips.map((trip) => ({ value: trip.id, label: `${trip.title} · ${trip.message_count} 条聊天` }))} />
            <Button icon={<FolderOpenOutlined />} onClick={() => { void reopenSavedTrip(); }} disabled={!selectedHistoryId || historyLoading} loading={historyLoading}>重新打开</Button>
            <Popconfirm title="删除所选行程？" description="行程和聊天记录将被删除，全部分享链接也会失效。" onConfirm={deleteSavedTrip} okText="删除行程" cancelText="取消" disabled={!selectedHistoryId || historyLoading}>
              <Button danger icon={<DeleteOutlined />} disabled={!selectedHistoryId || historyLoading || submitting || chatStreaming}>删除</Button>
            </Popconfirm>
          </div>
          {historyError && <Alert className="history-error" type="error" showIcon title={historyError} />}
          <Suspense fallback={<p role="status">正在加载分享工具…</p>}>
            <TripSharing key={selectedHistoryId ?? 'none'} tripId={draftDirty ? undefined : selectedHistoryId} title={savedTrips.find((trip) => trip.id === selectedHistoryId)?.title} headers={storageHeaders} disabled={historyLoading || submitting || chatStreaming || !account} />
          </Suspense>
        </section>

        <nav className="workspace-switcher" aria-label="切换行程工作台视图">
          <button type="button" className={mobileWorkspace === 'itinerary' ? 'is-active' : ''} aria-pressed={mobileWorkspace === 'itinerary'} onClick={() => setMobileWorkspace('itinerary')}>行程</button>
          <button type="button" className={mobileWorkspace === 'map' ? 'is-active' : ''} aria-pressed={mobileWorkspace === 'map'} onClick={() => setMobileWorkspace('map')}>地图</button>
          <button type="button" className={mobileWorkspace === 'assistant' ? 'is-active' : ''} aria-pressed={mobileWorkspace === 'assistant'} onClick={() => setMobileWorkspace('assistant')}>助手</button>
        </nav>

        <section className="content-grid" data-mobile-workspace={mobileWorkspace} aria-label="行程工作台">
          <section className="itinerary-panel" aria-labelledby="itinerary-heading">
            <div className="workspace-heading">
              <div><h2 id="itinerary-heading">每日行程 <Tag color={generatedItinerary ? 'green' : 'blue'}>{generatedItinerary ? '高德实查' : '示例数据'}</Tag></h2><p>{city} · {generatedItinerary?.days.length ?? selectedDays} 天 · {generatedItinerary ? '地点与路线由工具查询' : '加载示例或生成真实行程'}</p></div>
              <div className="itinerary-actions">
                <Button size="small" onClick={toggleSelectedPlaceLock} disabled={!currentDay.items.some((item) => item.id === selectedItem && Boolean(item.place?.id))} icon={lockedPlaceIds.includes(currentDay.items.find((item) => item.id === selectedItem)?.place?.id ?? '') ? <UnlockOutlined /> : <LockOutlined />}>
                  {lockedPlaceIds.includes(currentDay.items.find((item) => item.id === selectedItem)?.place?.id ?? '') ? '解除锁定' : '锁定地点'}
                </Button>
              </div>
            </div>
            {currentDay.items.some((item) => item.id === selectedItem && Boolean(item.place?.id)) && <div className="place-feedback" role="group" aria-label="地点反馈">
              <span>当前地点反馈</span>
              <Button size="small" onClick={() => { void sendPlaceFeedback('keep'); }}>保留</Button>
              <Button size="small" onClick={() => { void sendPlaceFeedback('dislike'); }}>不喜欢</Button>
              <Button size="small" onClick={() => { void sendPlaceFeedback('expensive'); }}>太贵</Button>
              <Button size="small" onClick={() => { void sendPlaceFeedback('far'); }}>太远</Button>
            </div>}
            <div className="day-tabs" role="tablist" aria-label="选择行程日期">
              {visibleDays.map((day) => <button key={day.day} type="button" role="tab" aria-selected={currentDay.day === day.day} className={currentDay.day === day.day ? 'is-active' : ''} onClick={() => { setActiveDay(day.day); setSelectedItem(day.items[0]?.id ?? ''); }}>
                <span>第 {day.day} 天</span><strong>{day.date}</strong><small>{day.weekday}</small>
              </button>)}
              {!generatedItinerary && selectedDays > exampleDays.length && <span className="missing-days">第 4—{selectedDays} 天将在生成后展示</span>}
            </div>
            <div className="day-summary"><span className="day-image-icon">⌂</span><div><strong>{currentDay.theme}</strong><span>{currentDay.summary}</span></div><Tag>{currentDay.image}</Tag></div>
            <ItineraryVisual
              city={city}
              day={currentDay}
              enabled={multimodalCapabilities.tripVisual}
              authenticated={Boolean(account)}
            />
            <ItineraryNarrator
              city={city}
              day={currentDay}
              remoteEnabled={multimodalCapabilities.tts}
              authenticated={Boolean(account)}
            />
            {!!generatedItinerary?.warnings.length && <Alert className="submit-error" type="warning" showIcon title="行程已生成，但有待确认的信息" description={generatedItinerary.warnings.join('；')} />}
            {generatedItinerary && <section className="recommendations" aria-label="预算、住宿与美食建议">
              <div className={`budget-card ${generatedItinerary.budget_status}`}><strong>预算估算 ¥{generatedItinerary.estimated_cost_yuan.toLocaleString('zh-CN')}</strong><span>预算 ¥{generatedItinerary.budget_yuan.toLocaleString('zh-CN')} · {generatedItinerary.budget_remaining_yuan >= 0 ? `剩余约 ¥${generatedItinerary.budget_remaining_yuan}` : `超出约 ¥${Math.abs(generatedItinerary.budget_remaining_yuan)}`}</span><small>{generatedItinerary.budget_status === 'needs_confirmation' ? '部分 POI 未提供价格，需确认后再决定。' : generatedItinerary.budget_status === 'within_budget' ? '当前估算在预算内。' : '建议更换住宿、餐饮或减少付费项目。'}</small></div>
              <div className="recommendation-card"><strong>住宿建议</strong><span>{generatedItinerary.lodging_recommendations.map((place) => `${place.name}${place.cost_yuan ? `（约¥${place.cost_yuan}）` : ''}`).join(' · ') || '高德暂未返回合适住宿，请换城市或调整预算后重试。'}</span></div>
              <div className="recommendation-card"><strong>当地特色美食</strong><span>{generatedItinerary.food_recommendations.map((place) => `${place.name}${place.rating ? `（${place.rating}分）` : ''}`).join(' · ') || '高德暂未返回餐饮推荐。'}</span></div>
            </section>}
            {!!generatedItinerary?.collaboration?.length && <section className="collaboration-panel" aria-label="多智能体协作记录">
              <div className="collaboration-heading"><strong>多智能体协作记录</strong><span>展示职责交接，不展示模型内部推理或密钥。</span></div>
              <div className="collaboration-list">
                {generatedItinerary.collaboration.map((handoff) => <article key={handoff.agent} className={`collaboration-item ${handoff.status}`}>
                  <div><b>{collaborationAgentLabel(handoff.agent)}</b><span>{handoff.summary}</span></div>
                  <Tag color={handoff.status === 'complete' ? 'green' : handoff.status === 'fallback' ? 'gold' : 'default'}>{handoff.status === 'complete' ? '已完成' : handoff.status === 'fallback' ? '规则兜底' : '已跳过'}</Tag>
                </article>)}
              </div>
            </section>}
            {generatedItinerary?.weather && <section className="weather-panel" aria-label="所选日期天气与出行提醒">
              <div className="weather-heading"><strong>所选日期天气</strong><span>{generatedItinerary.weather.city} · 高德天气</span></div>
              <div className="weather-days">
                {generatedItinerary.weather.days.map((weather) => <article className={`weather-day ${weather.status}`} key={weather.date}>
                  <strong>{weather.date}</strong>
                  {weather.status === 'unavailable'
                    ? <span>{weather.note || '天气预报暂不可用'}</span>
                    : <><b>{weather.weather || '天气待更新'} · {weatherTemperature(weather)}</b><span>{weather.wind_direction}{weather.wind_power ? `风 ${weather.wind_power}级` : ''}</span><small>{weather.outfit_advice}</small>{weather.rain_alert && <Tag color="blue">有雨，记得带伞</Tag>}</>}
                </article>)}
              </div>
              {generatedItinerary.weather.today_departure_recommendation && <div className="today-time-tip">{generatedItinerary.weather.today_departure_recommendation}</div>}
            </section>}
            {generatedItinerary && <PlanVariantComparison variants={planVariants} activeStyle={generatedItinerary.plan_style} onSelect={(itinerary) => {
              form.setFieldValue('plan_style', itinerary.plan_style);
              applyGeneratedItinerary(itinerary, false);
              setExampleNotice(`正在查看${itinerary.plan_style === 'classic' ? '经典' : itinerary.plan_style === 'budget' ? '省钱' : itinerary.plan_style === 'relaxed' ? '轻松' : itinerary.plan_style === 'family' ? '亲子' : itinerary.plan_style === 'food' ? '美食' : '雨天'}方案。`);
            }} />}
            {generatedItinerary && <PlanningInsights itinerary={generatedItinerary} />}
            <div className="timeline" aria-label={`${currentDay.date}行程`}>
              {currentDay.items.map((item) => <div className="timeline-row" key={item.id}><time>{item.time}</time><span className="timeline-line" /><ItineraryCard
                item={item}
                selected={selectedItem === item.id}
                locked={Boolean(item.place?.id && lockedPlaceIds.includes(item.place.id))}
                change={generatedItinerary?.change_summary?.added_places.includes(item.title) ? 'added' : undefined}
                editable={Boolean(generatedItinerary)}
                canMoveToNextDay={Boolean(generatedItinerary && currentDay.day < generatedItinerary.days.length)}
                onSelect={() => { setSelectedItem(item.id); if (item.place) selectMapPlace(item.place, true); setExampleNotice(item.place ? `已定位“${item.title}”的高德地点信息。` : `已选中“${item.title}”示例卡片。`); }}
                onReplace={() => { prepareItineraryItemReplacement(item); }}
                onRemove={() => { removeItineraryItem(item.id); }}
                onMoveToNextDay={() => { moveItineraryItemToNextDay(item.id); }}
              /></div>)}
            </div>
          </section>

          <aside className="side-workspace">
            <MapPanel
              city={city} travelMode={travelMode} mapAvailable={Boolean(mapConfig)} mapLoading={mapLoading} mapBusy={mapBusy} mapError={mapError}
              mapElement={mapElement} mapCity={mapCity} mapPlaces={mapPlaces} mapRoute={mapRoute} plannedRoutes={plannedRoutes}
              itineraryDays={generatedItinerary?.days ?? []} activeDay={activeDay}
              placeKeyword={placeKeyword} selectedPlace={selectedPlace}
              onLocateCity={() => { void locateCity(); }} onPlaceKeywordChange={setPlaceKeyword}
              onSearchPlaces={() => { void searchMapPlaces(); }} onSelectPlace={selectMapPlace} onShowRoute={() => { void showMapRoute(); }}
              onDaySelect={(day) => { setActiveDay(day); setSelectedItem((generatedItinerary?.days.find((candidate) => candidate.day === day)?.items[0]?.id) ?? ''); }}
              onRetry={retryMap} onLoadExample={loadExample}
            />

            <ChatPanel
              messages={messages} error={chatError} streaming={chatStreaming} activity={chatActivity} agentTrail={agentTrail} messageText={messageText}
              onMessageTextChange={setMessageText} onSend={() => { void sendMessage(); }}
              onRetry={() => { if (lastChatInput) void sendMessage(lastChatInput); }} onLoadExample={loadExample}
            />
          </aside>
        </section>
      </main>
      <footer><span>AI 旅行助手 · 本地开发版</span><span>生成行程的地点与路线以服务端高德工具结果为准</span><a href="https://unsplash.com/photos/a-city-skyline-across-the-water-Puqn_-BZS0E" target="_blank" rel="noreferrer">图片：HAO SUN / Unsplash</a></footer>
    </div>
  );
}
