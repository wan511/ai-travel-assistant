export interface HealthResponse {
  status: 'ok';
  version: string;
  capabilities: {
    trip_validation: boolean;
    itinerary_generation: boolean;
    chat: boolean;
    maps: boolean;
    saved_trips: boolean;
    minimax_tts?: boolean;
    minimax_trip_visual?: boolean;
  };
}

export interface TripForm {
  city: string;
  start_date: string;
  end_date: string;
  days: number;
  budget: number;
  interests: string[];
  daily_start: string;
  daily_end: string;
  travel_mode: 'driving' | 'walking' | 'transit';
  plan_style: 'classic' | 'budget' | 'relaxed' | 'family' | 'food' | 'rainy';
  constraints: TripConstraints;
}

export interface TripConstraints {
  origin: string;
  accommodation: string;
  return_transport: string;
  adults: number;
  seniors: number;
  children: number;
  accessible: boolean;
  reduced_walking: boolean;
  lunch_break: boolean;
  must_visit: string[];
  avoid_places: string[];
  daily_intensity: 'relaxed' | 'standard' | 'full';
  dietary_requirements: string[];
  rainy_day_backup: boolean;
  locked_place_ids: string[];
}

export interface TripSummary {
  city: string;
  start_date: string;
  end_date: string;
  days: number;
  budget_fen: number;
  interests: string[];
  daily_start: string;
  daily_end: string;
  budget_scope: string;
  assumptions: string[];
}

export type ItineraryType = '游览' | '餐饮' | '交通' | '休息';

export interface ItineraryItem {
  id: string;
  time: string;
  title: string;
  type: ItineraryType;
  duration: string;
  note: string;
  transport?: string;
  cost?: string;
  estimated_cost_yuan?: number;
  opening_conflict?: boolean;
  opening_note?: string | null;
  place?: AmapPlace;
}

export interface ExampleDay {
  day: number;
  date: string;
  weekday: string;
  theme: string;
  summary: string;
  image: string;
  items: ItineraryItem[];
}

export interface ChatMessage {
  id: string;
  role: 'assistant' | 'user';
  text: string;
  time: string;
  isExample?: boolean;
  isStreaming?: boolean;
  isFailed?: boolean;
}

export type AssistantPageAction =
  | { name: 'generate_itinerary' }
  | { name: 'save_draft' }
  | { name: 'undo_draft' }
  | { name: 'locate_city' }
  | { name: 'reopen_saved_trip' }
  | { name: 'search_places'; keyword: string };

export interface Coordinate {
  longitude: number;
  latitude: number;
}

export interface MapClientConfig {
  enabled: boolean;
  js_api_key: string;
  security_js_code: string;
}

export interface CityLocation {
  name: string;
  province: string;
  city: string;
  district: string;
  adcode?: string;
  location: Coordinate;
}

export interface AmapPlace {
  id: string;
  name: string;
  type: string;
  address: string;
  province: string;
  city: string;
  district: string;
  tel: string;
  location: Coordinate;
  photo_url: string;
  business_hours: string;
  rating?: number | null;
  cost_yuan?: number | null;
}

export interface AmapSearchResult {
  keyword: string;
  city: string;
  total: number;
  places: AmapPlace[];
}

export interface AmapRoute {
  distance_m: number;
  duration_s: number;
  tolls_yuan: number;
  traffic_lights: number;
  polyline: string;
  steps: Array<{ instruction: string; road: string; distance_m: number; duration_s: number }>;
  travel_mode?: 'driving' | 'walking' | 'transit';
  travel_mode_label?: string;
}

export interface ItineraryRoute extends AmapRoute {
  from_activity_id: string;
  to_activity_id: string;
  travel_mode: 'driving' | 'walking' | 'transit';
  travel_mode_label: string;
}

export interface AgentHandoff {
  agent: 'coordinator' | 'requirements' | 'places_routes' | 'scheduler' | 'budget_risk' | 'reviewer';
  status: 'complete' | 'fallback' | 'skipped';
  summary: string;
}

export interface GeneratedItinerary {
  city: string;
  start_date: string;
  end_date: string;
  days: ExampleDay[];
  map: {
    city: CityLocation;
    places: AmapPlace[];
    routes: ItineraryRoute[];
  };
  source: 'amap-tools';
  warnings: string[];
  travel_mode: 'driving' | 'walking' | 'transit';
  plan_style: 'classic' | 'budget' | 'relaxed' | 'family' | 'food' | 'rainy';
  estimated_cost_yuan: number;
  budget_yuan: number;
  budget_remaining_yuan: number;
  budget_status: 'within_budget' | 'over_budget' | 'needs_confirmation';
  lodging_recommendations: AmapPlace[];
  food_recommendations: AmapPlace[];
  budget_assumptions: string[];
  weather: WeatherReport | null;
  collaboration: AgentHandoff[];
  explanations: PlanningExplanation[];
  change_summary: ItineraryChangeSummary | null;
  data_sources: DataSourceStatus[];
  pre_trip_checks: PreTripCheck[];
}

export interface PlanningExplanation {
  factor: 'constraints' | 'route' | 'opening_hours' | 'budget' | 'weather' | 'preference' | 'data';
  effect: string;
}

export interface ItineraryChangeSummary {
  added_places: string[];
  removed_places: string[];
  walking_distance_change_m: number | null;
  estimated_cost_change_yuan: number | null;
  affected_locked_places: string[];
  notes: string[];
}

export interface DataSourceStatus {
  name: string;
  retrieved_at: string;
  status: 'verified' | 'partial' | 'unavailable';
  note: string;
}

export interface PreTripCheck {
  category: 'reservation' | 'tickets' | 'documents' | 'transport' | 'weather' | 'opening_hours' | 'payment';
  status: 'todo' | 'attention' | 'checked';
  text: string;
}

export interface WeatherDay {
  date: string;
  status: 'forecast' | 'live' | 'unavailable';
  weather: string;
  temperature_c?: number | null;
  temperature_low_c?: number | null;
  temperature_high_c?: number | null;
  wind_direction: string;
  wind_power: string;
  rain_alert: boolean;
  outfit_advice: string;
  note?: string | null;
}

export interface WeatherReport {
  city: string;
  report_time: string;
  days: WeatherDay[];
  source: 'amap-web-service';
  today_departure_recommendation?: string | null;
}

export interface ItineraryPlanResponse {
  status: 'complete' | 'needs_information';
  assistant_message: string;
  missing_fields: string[];
  itinerary: GeneratedItinerary | null;
  trip_id: string | null;
}

export interface AuthSession {
  email: string;
  authenticated: true;
}

export interface SavedChatMessage {
  id: string;
  role: 'assistant' | 'user';
  content: string;
  created_at: string;
}

export interface TripHistoryItem {
  id: string;
  title: string;
  city: string;
  start_date: string;
  end_date: string;
  updated_at: string;
  message_count: number;
}

export interface SavedTripDetail {
  id: string;
  title: string;
  trip: Omit<TripForm, 'days' | 'budget'> & { budget_fen: number };
  itinerary: GeneratedItinerary;
  created_at: string;
  updated_at: string;
  messages: SavedChatMessage[];
}

export interface UserPreferences {
  default_city: string;
  interests: string[];
  walking_preference: 'standard' | 'low';
  updated_at: string | null;
}

export interface PlaceFeedback {
  city: string;
  place_id: string;
  place_name: string;
  feedback: 'keep' | 'dislike' | 'expensive' | 'far';
  updated_at: string;
}

export interface TripShare {
  token: string;
  path: string;
  created_at: string;
  source_updated_at: string;
  expires_at: string;
}

export interface SharedTrip {
  title: string;
  created_at: string;
  source_updated_at: string;
  expires_at: string;
  itinerary: Omit<GeneratedItinerary, 'map'> & { routes: ItineraryRoute[] };
}
