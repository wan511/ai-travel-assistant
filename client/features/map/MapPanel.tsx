import type { RefObject } from 'react';
import { Button, Input, Tag } from 'antd';
import { ArrowRightOutlined, EnvironmentOutlined, RightOutlined } from '@ant-design/icons';
import type { AmapPlace, AmapRoute, CityLocation, ExampleDay, ItineraryRoute, TripForm } from '../../types';

type TravelMode = TripForm['travel_mode'];

const travelModeLabels: Record<TravelMode, string> = {
  driving: '驾车', walking: '步行', transit: '公交',
};

function formatDistance(distanceMeters: number) {
  return distanceMeters >= 1000 ? `${(distanceMeters / 1000).toFixed(1)} 公里` : `${distanceMeters} 米`;
}

function formatDuration(durationSeconds: number) {
  const minutes = Math.max(1, Math.round(durationSeconds / 60));
  return minutes >= 60 ? `${Math.floor(minutes / 60)} 小时 ${minutes % 60} 分钟` : `${minutes} 分钟`;
}

function amapNavigationUrl(origin: CityLocation, destination: AmapPlace) {
  const from = `${origin.location.longitude},${origin.location.latitude},${origin.name}`;
  const to = `${destination.location.longitude},${destination.location.latitude},${destination.name}`;
  return `https://uri.amap.com/navigation?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}&mode=car&coordinate=gaode&callnative=1`;
}

export default function MapPanel({
  city,
  travelMode,
  mapAvailable,
  mapLoading,
  mapBusy,
  mapError,
  mapElement,
  mapCity,
  mapPlaces,
  mapRoute,
  plannedRoutes,
  itineraryDays,
  activeDay,
  placeKeyword,
  selectedPlace,
  onLocateCity,
  onPlaceKeywordChange,
  onSearchPlaces,
  onSelectPlace,
  onShowRoute,
  onDaySelect,
  onRetry,
  onLoadExample,
}: {
  city: string;
  travelMode: TravelMode;
  mapAvailable: boolean;
  mapLoading: boolean;
  mapBusy: boolean;
  mapError: string;
  mapElement: RefObject<HTMLDivElement | null>;
  mapCity: CityLocation | null;
  mapPlaces: AmapPlace[];
  mapRoute: AmapRoute | null;
  plannedRoutes: ItineraryRoute[];
  itineraryDays: ExampleDay[];
  activeDay: number;
  placeKeyword: string;
  selectedPlace: AmapPlace | null;
  onLocateCity: () => void;
  onPlaceKeywordChange: (value: string) => void;
  onSearchPlaces: () => void;
  onSelectPlace: (place: AmapPlace) => void;
  onShowRoute: () => void;
  onDaySelect: (day: number) => void;
  onRetry: () => void;
  onLoadExample: () => void;
}) {
  const travelModeLabel = travelModeLabels[travelMode];
  return <section className="map-panel" aria-labelledby="map-heading">
    <div className="workspace-heading"><div><h2 id="map-heading">路线地图 <Tag color={mapAvailable ? 'green' : 'default'}>{mapLoading ? '正在加载' : mapAvailable ? '高德地图' : '未配置'}</Tag></h2><p>生成行程后会展示工具查询的地点标记与每日{travelModeLabel}路线</p></div></div>
    <div className="map-controls">
      <Button icon={<EnvironmentOutlined />} onClick={onLocateCity} disabled={!mapAvailable || mapBusy} loading={mapBusy}>定位城市</Button>
      <Input value={placeKeyword} maxLength={80} onChange={(event) => onPlaceKeywordChange(event.target.value)} onPressEnter={onSearchPlaces} disabled={!mapAvailable || mapBusy} placeholder="搜索景点、博物馆或餐厅" aria-label="输入地点搜索关键词" />
      <Button type="primary" onClick={onSearchPlaces} disabled={!mapAvailable || mapBusy || !placeKeyword.trim()} loading={mapBusy}>搜索</Button>
    </div>
    {itineraryDays.length > 0 && <div className="map-day-routes" role="tablist" aria-label="按天查看地图路线">
      <div><strong>每日路线</strong><span>切换后显示当天所有地点与相邻转场路线</span></div>
      <div className="map-day-route-tabs">
        {itineraryDays.map((day) => <button key={day.day} type="button" role="tab" aria-selected={activeDay === day.day} className={activeDay === day.day ? 'is-active' : ''} onClick={() => onDaySelect(day.day)}>
          <b>第 {day.day} 天</b><small>{day.date}</small>
        </button>)}
      </div>
    </div>}
    <div className="amap-canvas" ref={mapElement} aria-label="高德路线地图">
      {mapLoading && <div className="map-message"><EnvironmentOutlined /><strong>正在加载地图</strong><span>正在准备地图组件。</span></div>}
      {!mapLoading && mapError && <div className="map-message is-error" role="status">
        <EnvironmentOutlined />
        <strong>{mapAvailable ? '路线数据暂不可用' : '地图暂不可用'}</strong>
        <span>{mapError}</span>
        <small>{mapAvailable ? '底图仍可浏览；请重试数据请求，或先使用示例继续规划。' : '请检查网络或配置后重试；也可以先使用示例行程。'}</small>
        <div className="map-recovery-actions"><Button size="small" type="primary" onClick={onRetry} loading={mapBusy}>立即重试</Button><Button size="small" onClick={onLoadExample}>使用示例</Button></div>
      </div>}
      {!mapLoading && !mapError && !mapCity && <div className="map-message"><EnvironmentOutlined /><strong>从城市定位开始</strong><span>定位后可搜索地点，结果会显示为地图标记。</span></div>}
    </div>
    <div className="map-footer"><span><EnvironmentOutlined /> {mapCity ? `${mapCity.name}${mapCity.district ? ` · ${mapCity.district}` : ''}` : `当前城市：${city}`}</span><span>{mapPlaces.length ? `${itineraryDays.length ? `第 ${activeDay} 天 · ` : ''}${mapPlaces.length} 个地点标记${plannedRoutes.length ? ` · ${plannedRoutes.length} 段路线` : ''}` : '尚未搜索地点'}</span></div>
    {mapPlaces.length > 0 && <div className="place-results" aria-label="地图搜索结果">
      {mapPlaces.map((place) => <button key={place.id || `${place.name}-${place.location.longitude}-${place.location.latitude}`} type="button" className={selectedPlace?.id === place.id ? 'is-selected' : ''} onClick={() => onSelectPlace(place)}>
        <span><strong>{place.name}</strong><small>{place.type || '地点'} · {place.district || place.city}</small></span><RightOutlined />
      </button>)}
    </div>}
    {selectedPlace && <article className="place-detail" aria-label={`${selectedPlace.name}详情`}>
      <div><h3>{selectedPlace.name}</h3><Tag>{selectedPlace.type || '地点'}</Tag></div>
      <p>{selectedPlace.address || `${selectedPlace.district || selectedPlace.city}附近`}</p>
      {(selectedPlace.business_hours || selectedPlace.tel) && <small>{[selectedPlace.business_hours, selectedPlace.tel].filter(Boolean).join(' · ')}</small>}
      <Button type="primary" onClick={onShowRoute} loading={mapBusy} disabled={!mapAvailable || mapBusy}>显示{travelModeLabel}路线 <ArrowRightOutlined /></Button>
      {mapCity && <Button href={amapNavigationUrl(mapCity, selectedPlace)} target="_blank" rel="noreferrer">在高德地图中导航</Button>}
    </article>}
    {mapRoute && <div className="route-summary"><strong>{mapRoute.travel_mode_label || travelModeLabel}约 {formatDuration(mapRoute.duration_s)} · {formatDistance(mapRoute.distance_m)}</strong><span>{mapRoute.steps[0]?.instruction || '路线已显示在地图上'}</span></div>}
  </section>;
}
