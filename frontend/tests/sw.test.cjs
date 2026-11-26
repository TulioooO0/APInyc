const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { runInNewContext } = require('node:vm');

const source = readFileSync(join(__dirname, '../sw.js'), 'utf8');
const origin = 'https://apinyc.example';
const resources = {
  '/offline.html': 'text/html',
  '/manifest.webmanifest': 'application/manifest+json',
  '/css/styles.css': 'text/css',
  '/js/app.js': 'text/javascript',
  '/js/map.js': 'application/javascript',
  '/icons/icon-192.png': 'image/png',
  '/icons/icon-512.png': 'image/png'
};

function setup() {
  const handlers = new Map();
  const stores = new Map();
  const calls = [];
  const network = { offline: false, body: 'v1', headers: {}, status: 200 };
  runInNewContext(source, {
    URL, Response,
    self: { location: { origin }, addEventListener: (name, fn) => handlers.set(name, fn) },
    fetch: async (request, options) => {
      const url = typeof request === 'string' ? request : request.url;
      calls.push({ url, ...options });
      if (network.offline) throw new Error('Sin red');
      const path = new URL(url).pathname;
      return new Response(`${network.body} ${path}`, {
        status: network.status,
        headers: { 'content-type': resources[path] ?? 'text/html', ...network.headers }
      });
    },
    caches: {
      async open(name) {
        if (!stores.has(name)) stores.set(name, new Map());
        return { put: async (url, response) => stores.get(name).set(url, response) };
      },
      async keys() { return [...stores.keys()]; },
      async delete(name) { return stores.delete(name); },
      async match(url, { cacheName }) { return stores.get(cacheName)?.get(url)?.clone(); }
    }
  });

  function lifecycle(name) {
    let completion;
    handlers.get(name)({ waitUntil: (promise) => { completion = promise; } });
    return completion;
  }

  function dispatch(path, options = {}) {
    let response;
    const request = {
      url: new URL(path, origin).href, method: 'GET', mode: 'cors', ...options,
      headers: new Headers(options.headers)
    };
    handlers.get('fetch')({ request, respondWith: (promise) => { response = promise; } });
    return response;
  }

  return { stores, network, calls, lifecycle, dispatch };
}

test('instala solo los estáticos permitidos y limpia solo versiones antiguas de APInyc', async () => {
  const { stores, calls, lifecycle } = setup();
  stores.set('apinyc-static-v0', new Map());
  stores.set('otra-app', new Map());
  await lifecycle('install');
  await lifecycle('activate');
  assert.equal(stores.has('apinyc-static-v0'), false);
  assert.equal(stores.has('otra-app'), true);
  const current = [...stores.entries()].find(([name]) => name.startsWith('apinyc-static-'))[1];
  assert.deepEqual([...current.keys()].sort(), Object.keys(resources).map((path) => origin + path).sort());
  assert.ok(calls.every((options) =>
    options.credentials === 'omit' && options.redirect === 'error' && options.cache === 'no-cache'));
});

test('no intercepta API, salud, POST, teselas, externos ni variantes de URLs estáticas', () => {
  const { calls, stores, dispatch } = setup();
  for (const [path, options] of [
    ['/api/query', { method: 'POST' }], ['/api/query', { mode: 'navigate' }],
    ['/api/health'], ['/health'], ['/health/live'], ['/health', { mode: 'navigate' }],
    ['/js/app.js', { method: 'POST' }], ['/', { method: 'POST', mode: 'navigate' }],
    ['/js/app.js', { headers: { Authorization: 'Bearer prueba' } }],
    ['/js/app.js', { headers: { 'X-API-Key': 'prueba' } }],
    ['/js/app.js', { headers: { Range: 'bytes=0-10' } }],
    ['/js/app.js?v=1'], ['/js/unlisted.js'], ['/?foo=bar', { mode: 'navigate' }],
    ['/tiles/0/0/0.png'], ['/resultados.geojson'],
    ['https://cdn.example/js/app.js'],
    ['https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/0/0/0']
  ]) {
    assert.equal(dispatch(path, options), undefined, path);
  }
  assert.equal(calls.length, 0);
  assert.equal(stores.size, 0);
});

test('actualiza JS y CSS en línea y usa el último estático válido si falla la red', async () => {
  const { network, lifecycle, dispatch, stores } = setup();
  await lifecycle('install');
  network.body = 'v2';
  for (const path of ['/js/app.js', '/css/styles.css']) {
    assert.equal(await (await dispatch(path)).text(), `v2 ${path}`);
  }

  for (const headers of [
    { 'content-type': 'application/geo+json' },
    { 'cache-control': 'private' },
    { 'cache-control': 'no-store' }
  ]) {
    network.headers = headers;
    network.body = 'no guardar';
    await dispatch('/js/app.js');
  }

  network.offline = true;
  for (const path of ['/js/app.js', '/css/styles.css']) {
    assert.equal(await (await dispatch(path)).text(), `v2 ${path}`);
  }
  assert.equal([...stores.values()][0].size, Object.keys(resources).length);
});

test('la navegación usa la red sin guardarse y recurre al aviso estático sin conexión', async () => {
  const { network, lifecycle, dispatch, stores } = setup();
  await lifecycle('install');
  assert.equal(await (await dispatch('/', { mode: 'navigate' })).text(), 'v1 /');
  assert.ok(![...stores.values()][0].has(`${origin}/`));
  network.offline = true;
  assert.equal(await (await dispatch('/', { mode: 'navigate' })).text(), 'v1 /offline.html');
});

test('una respuesta incorrecta impide precargar la caché', async () => {
  const { network, lifecycle, stores } = setup();
  network.headers = { 'content-type': 'application/geo+json' };
  await assert.rejects(lifecycle('install'), /Recurso estático no disponible/);
  assert.equal(stores.size, 0);
});
