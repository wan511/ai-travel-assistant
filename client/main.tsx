import React, { lazy, Suspense } from 'react';
import ReactDOM from 'react-dom/client';
import { ConfigProvider } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import './styles.css';
import './sharing.css';

const App = lazy(() => import('./App'));
const SharedTripPage = lazy(() => import('./SharedTripPage'));
const sharePath = window.location.pathname.startsWith('/share/');
const shareToken = window.location.pathname.slice('/share/'.length);

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ConfigProvider locale={zhCN} theme={{ token: {
      colorPrimary: '#315fdb', colorInfo: '#315fdb', colorText: '#17243d', colorBorder: '#dbe3f0',
      borderRadius: 12, fontSize: 16, controlHeight: 42,
      fontFamily: '"Segoe UI", "Microsoft YaHei", sans-serif',
    } }}>
      <Suspense fallback={<main className="travel-app"><p role="status">正在加载旅行助手…</p></main>}>
        {sharePath ? <SharedTripPage token={shareToken} /> : <App />}
      </Suspense>
    </ConfigProvider>
  </React.StrictMode>,
);

if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    if (import.meta.env.DEV) {
      // A service worker must never cache Vite's source modules: stale module
      // transforms can load a second React singleton and blank the dev page.
      void navigator.serviceWorker.getRegistrations().then((registrations) => Promise.all(
        registrations.map((registration) => registration.unregister()),
      ));
      void caches.keys().then((keys) => Promise.all(
        keys.filter((key) => key.startsWith('city-travel-static-')).map((key) => caches.delete(key)),
      ));
      return;
    }
    void navigator.serviceWorker.register('/sw.js').catch(() => undefined);
  });
}
