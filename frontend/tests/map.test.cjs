const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');

const mapPath = join(__dirname, '../js/map.js');
const source = readFileSync(mapPath, 'utf8');
const point = { type: 'Point', coordinates: [-73.99, 40.73] };
const line = { type: 'LineString', coordinates: [[-73.99, 40.73], [-73.98, 40.74]] };
const polygon = { type: 'Polygon', coordinates: [[[-73.99, 40.73], [-73.98, 40.74], [-73.97, 40.73], [-73.99, 40.73]]] };
const feature = (id, geometry) => ({ type: 'Feature', id, geometry, properties: {} });
const collection = (...features) => ({ type: 'FeatureCollection', features });

function createMap() {
  const selectEvents = new Map();
  const renameEvents = new Map();
  const mapEvents = new Map();
  const select = {
    value: '', options: [{ value: '' }],
    appendChild(option) { this.options.push(option); },
    addEventListener: (event, handler) => selectEvents.set(event, handler)
  };
  const rename = {
    disabled: true,
    addEventListener: (event, handler) => renameEvents.set(event, handler)
  };
  const drawings = new Map();
  const chartLayers = new Set();
  const highlights = new Set();
  const centers = [];
  const prompts = [];
  let enteredName = null;
  const map = {
    on: (event, handler) => mapEvents.set(event, handler),
    addControl() {},
    addLayer: (layer) => highlights.add(layer),
    removeLayer: (layer) => highlights.delete(layer),
    setView() {},
    panTo: (center) => centers.push(center),
    fitBounds: (bounds) => centers.push(bounds)
  };
  const drawEvents = Object.fromEntries(
    ['CREATED', 'EDITED', 'DELETED', 'EDITSTART', 'EDITSTOP', 'DELETESTART', 'DELETESTOP']
      .map(event => [event, event])
  );
  const context = createContext({
    console: { log() {} },
    document: {
      getElementById: (id) => ({ drawingSelection: select, btnRenameDrawing: rename }[id] ?? null),
      createElement: () => ({})
    },
    window: {
      prompt: (_, currentName) => {
        prompts.push(currentName);
        return enteredName;
      }
    },
    L: {
      Control: { Draw: class {} },
      Draw: { Event: drawEvents },
      geoJSON: (geojson, options) => ({
        geojson, options,
        addTo(map) { map.addLayer(this); return this; }
      }),
      featureGroup: () => ({ getBounds: () => ({ isValid: () => false }) })
    },
    map,
    drawingGroup: {
      getLayers: () => [...drawings.values()],
      addLayer: (layer) => drawings.set(layer.id, layer),
      clearLayers: () => drawings.clear()
    },
    resultGroup: {
      getLayers: () => [...chartLayers],
      addLayer: (layer) => chartLayers.add(layer),
      removeLayer: (layer) => chartLayers.delete(layer),
      clearLayers: () => chartLayers.clear()
    }
  });
  runInContext(source, context, { filename: mapPath });
  runInContext('drawnItems = drawingGroup; currentGeoJSONLayer = resultGroup; mapInstance = map;', context);
  context.initializeDrawingTools();
  context.initializeDrawingSelection();
  return {
    context, select, rename, drawings, chartLayers, highlights, centers, prompts,
    drawEvent: (name, event) => mapEvents.get(name)(event),
    choose: (id) => { select.value = id; selectEvents.get('change')(); },
    enterName: (name) => { enteredName = name; renameEvents.get('click')(); }
  };
}

function drawing(id, type, geometry) {
  const layer = {
    id, geometry,
    toGeoJSON() { return feature(id, this.geometry); },
    bindPopup(content) { this.popup = { getContent: () => content }; },
    getPopup() { return this.popup; }
  };
  if (type === 'marker') layer.getLatLng = () => ({ lat: layer.geometry.coordinates[1], lng: layer.geometry.coordinates[0] });
  else layer.getBounds = () => ({ geometry: layer.geometry, isValid: () => true });
  return layer;
}

test('selecciona cada tipo por nombre, lo resalta y centra la vista sin editar su geometría', () => {
  const { context, select, rename, drawEvent, choose, highlights, centers } = createMap();
  for (const [id, type, geometry] of [[21, 'marker', point], [22, 'polyline', line], [23, 'polygon', polygon]]) {
    drawEvent('CREATED', { layer: drawing(id, type, geometry), layerType: type });
  }
  assert.deepEqual(select.options.slice(1).map(option => option.textContent), ['Punto 1', 'Línea 1', 'Polígono 1']);
  assert.equal(context.getSelectedDrawingGeometry(), null);
  assert.equal(rename.disabled, true);
  for (const [id, geometry] of [[1, point], [2, line], [3, polygon]]) {
    choose(`drawing-${id}`);
    assert.deepEqual(context.getSelectedDrawingGeometry(), geometry);
    assert.equal(highlights.size, 1);
    assert.equal([...highlights][0].options.interactive, false);
    assert.deepEqual([...highlights][0].geojson.geometry, geometry);
    assert.equal(rename.disabled, false);
  }
  assert.deepEqual(centers[0], { lat: 40.73, lng: -73.99 });
  assert.deepEqual(centers.slice(1).map(bounds => bounds.geometry), [line, polygon]);
  choose('');
  assert.equal(highlights.size, 0);
  assert.equal(context.getSelectedDrawingGeometry(), null);
});

test('renombra y conserva la identidad al editar y eliminar dibujos', () => {
  const { context, select, rename, drawings, drawEvent, choose, enterName, prompts, highlights } = createMap();
  const first = drawing(20, 'marker', point);
  const second = drawing(21, 'marker', point);
  drawEvent('CREATED', { layer: first, layerType: 'marker' });
  drawEvent('CREATED', { layer: second, layerType: 'marker' });
  choose('drawing-2');
  enterName('  <Parada oeste>  ');
  enterName('   ');
  enterName(null);
  assert.deepEqual(prompts, ['Punto 2', '<Parada oeste>', '<Parada oeste>']);
  assert.equal(select.value, 'drawing-2');
  assert.equal(second.getPopup().getContent().textContent, '<Parada oeste>');
  assert.equal(select.options[2].textContent, '<Parada oeste>');

  drawEvent('EDITSTART');
  assert.equal(highlights.size, 0);
  second.geometry = { type: 'Point', coordinates: [-73.98, 40.74] };
  drawEvent('EDITED');
  drawEvent('EDITSTOP');
  assert.deepEqual(context.getSelectedDrawingGeometry(), second.geometry);
  assert.deepEqual([...highlights][0].geojson.geometry, second.geometry);
  verifyProperties(context.getDrawingsGeoJSON().features[1], 'drawing-2', '<Parada oeste>', 'Point');

  drawEvent('DELETESTART');
  drawings.delete(first.id);
  drawEvent('DELETED');
  drawEvent('DELETESTOP');
  assert.equal(select.value, 'drawing-2');
  assert.deepEqual(select.options.map(option => option.value), ['', 'drawing-2']);
  assert.equal(highlights.size, 1);

  drawings.delete(second.id);
  drawEvent('DELETED');
  assert.equal(select.value, '');
  assert.equal(rename.disabled, true);
  assert.equal(highlights.size, 0);
  drawEvent('CREATED', { layer: drawing(22, 'marker', point), layerType: 'marker' });
  assert.equal(select.options[1].value, 'drawing-3');
  assert.equal(select.options[1].textContent, 'Punto 3');
});

function verifyProperties(item, drawingId, name, geometryType) {
  assert.equal(item.properties.drawing_id, drawingId);
  assert.equal(item.properties.name, name);
  assert.equal(item.properties.geometry_type, geometryType);
}

test('exporta dibujos, resultados y ambos sin demo ni capas eliminadas', () => {
  const { context, drawEvent, chartLayers } = createMap();
  const ids = (mode) => Array.from(context.getExportGeoJSON(mode).features, item => item.id);
  assert.deepEqual(ids('both'), []);
  drawEvent('CREATED', { layer: drawing(100, 'marker', point), layerType: 'marker' });
  drawEvent('CREATED', { layer: drawing(101, 'polyline', line), layerType: 'polyline' });
  drawEvent('CREATED', { layer: drawing(102, 'polygon', polygon), layerType: 'polygon' });
  context.loadDemoData();
  context.addGeoJSON(collection(feature(200, line)), 'Primera consulta');
  context.addGeoJSON(collection(feature(300, polygon)), 'Segunda consulta');
  assert.equal(chartLayers.size, 3);
  assert.deepEqual(ids('drawings'), [100, 101, 102]);
  assert.deepEqual(ids('results'), [200, 300]);
  assert.deepEqual(ids('both'), [100, 101, 102, 200, 300]);
  const both = context.getExportGeoJSON('both');
  assert.equal(both.type, 'FeatureCollection');
  verifyProperties(both.features[0], 'drawing-1', 'Punto 1', 'Point');
  verifyProperties(both.features[1], 'drawing-2', 'Línea 1', 'LineString');
  verifyProperties(both.features[2], 'drawing-3', 'Polígono 1', 'Polygon');
  assert.deepEqual(both.features[3].properties, {});
  context.toggleSpatialLayer(2);
  assert.deepEqual(ids('results'), [200, 300]);
  context.removeSpatialLayer(2);
  assert.deepEqual(ids('both'), [100, 101, 102, 300]);
  context.clearMap();
  assert.deepEqual(ids('both'), [100, 101, 102]);
  context.clearDrawings();
  assert.deepEqual(ids('both'), []);
});
