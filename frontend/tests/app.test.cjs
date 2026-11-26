const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { runInNewContext } = require('node:vm');

const appPath = join(__dirname, '../js/app.js');
const appSource = readFileSync(appPath, 'utf8');

for (const hasExportButton of [true, false]) {
  test(`inicializa el chat ${hasExportButton ? 'con' : 'sin'} botón de exportación y sin un global implícito`, () => {
    const handlers = new Map();
    const element = (id) => ({
      addEventListener: (event, handler) => handlers.set(`${id}:${event}`, handler)
    });
    const elements = {
      chatForm: element('chatForm'),
      chatMessages: {},
      queryInput: {}
    };
    if (hasExportButton) elements.btnExportGeoJSON = element('btnExportGeoJSON');

    runInNewContext(appSource, {
      console: { warn() {} },
      document: {
        addEventListener: (event, handler) => handlers.set(event, handler),
        getElementById: (id) => elements[id] ?? null,
        querySelector: () => null
      }
    }, { filename: appPath });

    handlers.get('DOMContentLoaded')();

    assert.equal(typeof handlers.get('chatForm:submit'), 'function');
    assert.equal(handlers.has('btnExportGeoJSON:click'), hasExportButton);
  });
}

test('envía el dibujo seleccionado y añade la respuesta espacial como capa nueva', async () => {
  const drawing = { type: 'Point', coordinates: [-73.99, 40.73] };
  const result = { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: drawing }] };
  const handlers = new Map();
  const requests = [];
  const layers = [];
  const queryInput = { focus() {} };
  const elements = {
    chatForm: { addEventListener: (event, handler) => handlers.set(event, handler) },
    chatMessages: { appendChild() {} },
    queryInput
  };
  let selected = drawing;

  runInNewContext(appSource, {
    console: { warn() {}, error: assert.fail },
    document: {
      addEventListener: (event, handler) => handlers.set(event, handler),
      getElementById: (id) => elements[id] ?? null,
      createElement: () => ({ remove() {}, querySelector: () => null }),
      querySelector: () => null
    },
    fetch: async (url, options) => {
      assert.equal(url, '/api/query');
      assert.equal(options.credentials, 'omit');
      assert.deepEqual(Object.keys(options.headers), ['Content-Type']);
      requests.push(JSON.parse(options.body));
      return {
        ok: true,
        json: async () => ({ success: true, isSpatial: Boolean(selected), geojson: result })
      };
    },
    getSelectedDrawingGeometry: () => selected,
    addGeoJSON: (...args) => layers.push(args),
    window: { showToast() {} }
  }, { filename: appPath });

  handlers.get('DOMContentLoaded')();
  queryInput.value = 'Muestra qué intersecta el dibujo';
  await handlers.get('submit')({ preventDefault() {} });
  selected = null;
  queryInput.value = 'Cuenta las estaciones';
  await handlers.get('submit')({ preventDefault() {} });

  assert.deepEqual(requests, [
    { question: 'Muestra qué intersecta el dibujo', geometry: drawing },
    { question: 'Cuenta las estaciones' }
  ]);
  assert.deepEqual(layers, [[result, 'Muestra qué intersecta el dibujo']]);
});

test('el botón descarga la modalidad elegida y no descarga colecciones vacías', () => {
  const handlers = new Map();
  const mode = { value: 'both' };
  const modesUsed = [];
  let download;
  let blob;
  const elements = {
    btnExportGeoJSON: { addEventListener: (event, handler) => handlers.set(event, handler) },
    geoJSONExportMode: mode
  };

  runInNewContext(appSource, {
    console: { warn() {} },
    document: {
      addEventListener: (event, handler) => handlers.set(event, handler),
      getElementById: (id) => elements[id] ?? null,
      querySelector: () => null,
      createElement: () => ({ click() { download = this.download; } }),
      body: { appendChild() {}, removeChild() {} }
    },
    Blob,
    URL: { createObjectURL(value) { blob = value; return 'blob:test'; } },
    setTimeout() {},
    getExportGeoJSON: (value) => {
      modesUsed.push(value);
      return { type: 'FeatureCollection', features: value === 'both' ? [{}] : [] };
    },
    window: { showToast() {} }
  }, { filename: appPath });

  handlers.get('DOMContentLoaded')();
  handlers.get('click')();
  assert.match(download, /^APInyc_dibujos_y_resultados_.*\.geojson$/);
  assert.match(blob.type, /^application\/geo\+json/);
  download = undefined;
  mode.value = 'results';
  handlers.get('click')();
  assert.equal(download, undefined);
  assert.deepEqual(modesUsed, ['both', 'results']);
});

test('el visor no incluye formulario de ingreso ni credenciales de API', () => {
  const html = readFileSync(join(__dirname, '../index.html'), 'utf8');
  assert.doesNotMatch(html, /browserLoginForm|BROWSER_ACCESS_CODE/);
  assert.doesNotMatch(appSource, /sessionStorage|\/api\/auth\/|X-API-Key|GROQ_API_KEY|DB_PASSWORD/);
});
