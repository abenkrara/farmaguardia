const CACHE_NAME = 'farmaguardia-v7';
const STATIC_ASSETS = [
  '/',
  '/index.html',
  '/manifest.json',
  '/icon-192.png',
  '/icon-512.png'
];

self.addEventListener('install', (event) => {
  event.waitUntil(Promise.all([
    caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_ASSETS)),
    self.skipWaiting()
  ]));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  if (event.request.method !== 'GET') return;
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;

  const isNetworkFirst = [
    '/',
    '/index.html',
    '/data/guardias.json'
  ].includes(url.pathname);
  if (isNetworkFirst) {
    event.respondWith((async () => {
      let response;
      try {
        response = await fetch(event.request);
      } catch (networkError) {
        const cached = await caches.match(event.request, { ignoreSearch: true });
        if (cached) return cached;
        throw networkError;
      }

      if (response.ok) {
        const cache = await caches.open(CACHE_NAME);
        await cache.put(event.request, response.clone());
      }
      return response;
    })());
    return;
  }

  const isCacheFirst = [
    '/manifest.json',
    '/icon-192.png',
    '/icon-512.png'
  ].includes(url.pathname);
  if (!isCacheFirst) return;

  event.respondWith((async () => {
    const cached = await caches.match(event.request, { ignoreSearch: true });
    if (cached) return cached;

    const response = await fetch(event.request);
    if (response.ok) {
      const cache = await caches.open(CACHE_NAME);
      await cache.put(event.request, response.clone());
    }
    return response;
  })());
});
