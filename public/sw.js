const CACHE_NAME = 'city-travel-static-v2';
const APP_SHELL = ['/', '/manifest.webmanifest', '/images/shanghai.jpg'];

function isDevelopmentModule(url) {
  return url.pathname.startsWith('/@vite/')
    || url.pathname.startsWith('/client/')
    || url.pathname.startsWith('/node_modules/')
    || url.pathname.startsWith('/src/');
}

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE_NAME).then((cache) => cache.addAll(APP_SHELL)));
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(caches.keys().then((keys) => Promise.all(
    keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key)),
  )));
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin) return;
  // Vite source modules are mutable and can never be safely served from this
  // cache. Let the browser fetch them normally during local development.
  if (isDevelopmentModule(url)) return;
  // Saved trips and account APIs may contain private data. They deliberately
  // remain network-only until the user explicitly opts into an encrypted
  // offline store, rather than silently persisting them in Cache Storage.
  if (url.pathname.startsWith('/api/')) return;
  if (request.mode === 'navigate') {
    event.respondWith(fetch(request).then((response) => {
      const copy = response.clone();
      void caches.open(CACHE_NAME).then((cache) => cache.put('/', copy));
      return response;
    }).catch(() => caches.match('/')));
    return;
  }
  event.respondWith(caches.match(request).then((cached) => cached || fetch(request).then((response) => {
    const copy = response.clone();
    void caches.open(CACHE_NAME).then((cache) => cache.put(request, copy));
    return response;
  })));
});
