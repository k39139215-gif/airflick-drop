const CACHE_NAME = 'airflick-shell-v11';
const SHELL_CACHE_PREFIX = 'airflick-shell-';

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE_NAME);
    try {
      const response = await fetch(new Request(self.registration.scope, { cache: 'reload' }));
      if (response.ok && response.type !== 'opaque') {
        await cache.put(self.registration.scope, response.clone());
      }
    } catch (_error) {
      // Installation can still complete if the page was opened from a saved
      // response while the receiver is temporarily unavailable.
    }
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys
      .filter((key) => key.startsWith(SHELL_CACHE_PREFIX) && key !== CACHE_NAME)
      .map((key) => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  const url = new URL(request.url);
  const isAppNavigation = request.method === 'GET' &&
    request.mode === 'navigate' &&
    url.origin === self.location.origin &&
    url.pathname === new URL(self.registration.scope).pathname;

  if (!isAppNavigation) {
    // API, upload, and static-asset requests always go straight to the current
    // receiver. In particular, never cache a transfer request or response.
    event.respondWith(fetch(request));
    return;
  }

  event.respondWith((async () => {
    const cache = await caches.open(CACHE_NAME);
    try {
      const response = await fetch(request);
      if (response.ok && response.type !== 'opaque') {
        await cache.put(self.registration.scope, response.clone());
      }
      return response;
    } catch (_error) {
      const cached = await cache.match(self.registration.scope);
      return cached || Response.error();
    }
  })());
});