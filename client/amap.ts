import type { Coordinate, MapClientConfig } from './types';

type Overlay = object;

export interface AmapMap {
  add(overlays: Overlay | Overlay[]): void;
  clearMap(): void;
  destroy(): void;
  setFitView(overlays?: Overlay[], immediately?: boolean, avoid?: number[]): void;
  setZoomAndCenter(zoom: number, center: [number, number]): void;
}

export interface AmapApi {
  Map: new (container: HTMLElement, options: Record<string, unknown>) => AmapMap;
  Marker: new (options: Record<string, unknown>) => Overlay;
  Polyline: new (options: Record<string, unknown>) => Overlay;
}

declare global {
  interface Window {
    AMap?: AmapApi;
    _AMapSecurityConfig?: { securityJsCode: string };
  }
}

let loading: Promise<AmapApi> | null = null;

export function loadAmap(config: MapClientConfig): Promise<AmapApi> {
  if (window.AMap) return Promise.resolve(window.AMap);
  if (loading) return loading;

  window._AMapSecurityConfig = { securityJsCode: config.security_js_code };
  loading = new Promise<AmapApi>((resolve, reject) => {
    const script = document.createElement('script');
    script.src = `https://webapi.amap.com/maps?v=2.0&key=${encodeURIComponent(config.js_api_key)}`;
    script.async = true;
    script.onload = () => window.AMap ? resolve(window.AMap) : reject(new Error('AMAP_UNAVAILABLE'));
    script.onerror = () => reject(new Error('AMAP_UNAVAILABLE'));
    document.head.append(script);
  }).catch((reason: unknown) => {
    // A failed script request must not poison future retries. This commonly
    // happens after a temporary network change or when a captive portal closes.
    loading = null;
    throw reason;
  });
  return loading;
}

export function coordinateToPosition({ longitude, latitude }: Coordinate): [number, number] {
  return [longitude, latitude];
}

export function polylineToPath(polyline: string): Array<[number, number]> {
  return polyline.split(';').flatMap((item) => {
    const [longitude, latitude] = item.split(',').map(Number);
    return Number.isFinite(longitude) && Number.isFinite(latitude) ? [[longitude, latitude] as [number, number]] : [];
  });
}
