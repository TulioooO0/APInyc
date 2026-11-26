const CACHE_PREFIX = 'apinyc-static-';
// Cambiar la versión al modificar la lista o la política de caché.
const CACHE_NAME = `${CACHE_PREFIX}v1`;
const OFFLINE_PAGE = '/offline.html';
const STATIC_FILES = new Map([
  [OFFLINE_PAGE, /^text\/html$/i],
  ['/manifest.webmanifest', /^application\/manifest\+json$/i],
  ['/css/styles.css', /^text\/css$/i],
  ['/js/app.js', /^(?:text|application)\/javascript$/i],
  ['/js/map.js', /^(?:text|application)\/javascript$/i],
  ['/icons/icon-192.png', /^image\/png$/i],
  ['/icons/icon-512.png', /^image\/png$/i]
]);

function fetchStatic(url) {
  return fetch(url, { cache: 'no-cache', credentials: 'omit', redirect: 'error' });
}

function isCacheable(response, expectedType) {
  const type = response.headers.get('content-type')?.split(';')[0].trim() ?? '';
  const policy = response.headers.get('cache-control') ?? '';
  return response.status === 200 && expectedType.test(type)
    && !/\b(?:private|no-store)\b/i.test(policy);
}

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const resources = await Promise.all(Array.from(STATIC_FILES, async ([path, type]) => {
      const url = new URL(path, self.location.origin).href;
      const response = await fetchStatic(url);
      if (!isCacheable(response, type)) throw new Error(`Recurso estático no disponible: ${path}`);
      return [url, response];
    }));
    const cache = await caches.open(CACHE_NAME);
    await Promise.all(resources.map(([url, response]) => cache.put(url, response)));
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((key) => key.startsWith(CACHE_PREFIX) && key !== CACHE_NAME)
      .map((key) => caches.delete(key)));
  })());
});

async function serveStatic(url, type) {
  try {
    // Revalidar en línea; usar Cache Storage solo si falla la red.
    const response = await fetchStatic(url);
    if (isCacheable(response, type)) {
      try {
        const cache = await caches.open(CACHE_NAME);
        await cache.put(url, response.clone());
      } catch {
        // Un problema de cuota no debe impedir entregar el recurso de red.
      }
    }
    return response;
  } catch (error) {
    const cached = await caches.match(url, { cacheName: CACHE_NAME });
    if (cached) return cached;
    throw error;
  }
}

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET' || request.headers.has('Authorization')
    || request.headers.has('X-API-Key') || request.headers.has('Range')) return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin || url.href !== `${url.origin}${url.pathname}`) return;

  if (request.mode === 'navigate' && url.pathname === '/') {
    event.respondWith(fetch(request, { cache: 'no-cache' }).catch(async () =>
      (await caches.match(new URL(OFFLINE_PAGE, url.origin).href, { cacheName: CACHE_NAME }))
        ?? Response.error()
    ));
    return;
  }

  const type = STATIC_FILES.get(url.pathname);
  if (type) event.respondWith(serveStatic(url.href, type));
});
