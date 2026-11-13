

/**
 * APInyc - Motor Cartografico Leaflet.js (Fase 5.4)
 *
 * Funcionalidades:
 * 1. Inicializacion del visor Leaflet.
 * 2. Renderizacion de GeoJSON.
 * 3. Simbologia por tipo geometrico.
 * 4. Popups protegidos contra XSS.
 * 5. Acumulacion de consultas espaciales.
 * 6. Administracion individual de capas.
 * 7. Mostrar, ocultar y eliminar capas.
 * 8. Ajuste automatico de extension.
 * 9. Datos de demostracion.
 * 10. Dibujo de puntos, lineas y poligonos.
 * 11. Edicion y eliminacion de dibujos.
 * 12. Dibujos temporales independientes de PostgreSQL.
 */

// ============================================================================
// ESTADO INTERNO
// ============================================================================

let mapInstance = null;
let currentGeoJSONLayer = null;

// Capas procedentes de consultas.
let spatialLayers = [];
let nextSpatialLayerId = 1;

// Dibujos manuales: independientes de las consultas.
let drawnItems = null;
let drawingControl = null;
let drawingsVisible = true;

// Centro inicial de Nueva York.
const NYC_CENTER = [40.7128, -74.0060];
const NYC_ZOOM = 12;

// Mapa base Esri.
const TILE_URL =
  'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}';

const TILE_ATTRIBUTION = 'Tiles &copy; Esri';

// ============================================================================
// SIMBOLOGIA
// ============================================================================

const STYLES = {
  point: {
    radius: 7,
    fillColor: '#0ea5e9',
    color: '#0369a1',
    weight: 2,
    opacity: 1,
    fillOpacity: 0.85
  },

  multiPoint: {
    radius: 6,
    fillColor: '#8b5cf6',
    color: '#6d28d9',
    weight: 2,
    opacity: 1,
    fillOpacity: 0.85
  },

  line: {
    color: '#f59e0b',
    weight: 4,
    opacity: 0.9,
    lineCap: 'round',
    lineJoin: 'round'
  },

  polygon: {
    color: '#10b981',
    weight: 2,
    opacity: 0.9,
    fillColor: '#10b981',
    fillOpacity: 0.25
  },

  drawing: {
    color: '#e879f9',
    weight: 3,
    opacity: 1,
    fillColor: '#c026d3',
    fillOpacity: 0.25
  }
};

// ============================================================================
// SEGURIDAD Y POPUPS
// ============================================================================

function escapeHTML(str) {
  if (str === null || str === undefined) return '';

  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

function createPopupContent(properties) {
  if (!properties || typeof properties !== 'object') {
    return '<div class="apinyc-popup-empty">Sin atributos disponibles</div>';
  }

  const title =
    properties.name ||
    properties.id ||
    properties.gid ||
    'Entidad Espacial';

  let rowsHtml = '';

  for (const [key, val] of Object.entries(properties)) {
    const normalizedKey = key.toLowerCase();

    if (
      normalizedKey === 'geom' ||
      normalizedKey === 'geometry' ||
      normalizedKey === 'coordinates'
    ) {
      continue;
    }

    rowsHtml += `
      <tr>
        <th class="popup-th">${escapeHTML(key)}:</th>
        <td class="popup-td">${escapeHTML(val)}</td>
      </tr>
    `;
  }

  return `
    <div class="apinyc-popup-card">
      <div class="popup-title">${escapeHTML(title)}</div>
      <table class="popup-table">
        <tbody>
          ${rowsHtml || '<tr><td colspan="2">Sin campos descriptivos</td></tr>'}
        </tbody>
      </table>
    </div>
  `;
}

// ============================================================================
// INICIALIZACION DEL MAPA
// ============================================================================

function initializeMap(containerId = 'map') {
  if (mapInstance) return mapInstance;

  if (typeof L === 'undefined') {
    console.error('[APInyc] Leaflet no esta cargado.');
    return null;
  }

  const container = document.getElementById(containerId);

  if (!container) {
    console.error(`[APInyc] No se encontro #${containerId}`);
    return null;
  }

  container.innerHTML = '';

  mapInstance = L.map(containerId, {
    center: NYC_CENTER,
    zoom: NYC_ZOOM,
    zoomControl: true,
    attributionControl: true
  });

  L.tileLayer(TILE_URL, {
    maxZoom: 19,
    attribution: TILE_ATTRIBUTION
  }).addTo(mapInstance);

  // Grupo exclusivo para resultados de consultas.
  currentGeoJSONLayer = L.featureGroup().addTo(mapInstance);

  // Grupo exclusivo para dibujos manuales.
  drawnItems = new L.FeatureGroup().addTo(mapInstance);

  // Inicializar herramientas si Leaflet.Draw esta disponible.
  initializeDrawingTools();

  updateLayerCounter();

  console.log('[APInyc] Mapa inicializado correctamente.');

  return mapInstance;
}

function getMapInstance() {
  return mapInstance;
}

function invalidateMapSize() {
  if (mapInstance) {
    mapInstance.invalidateSize();
  }
}

// ============================================================================
// HERRAMIENTAS DE DIBUJO - LEAFLET.DRAW
// ============================================================================

function initializeDrawingTools() {
  if (!mapInstance || !drawnItems) return;

  if (typeof L.Control.Draw === 'undefined') {
    console.error(
      '[APInyc] Leaflet.Draw no esta disponible. Verifica su CDN.'
    );
    return;
  }

  drawingControl = new L.Control.Draw({
    position: 'topleft',

    draw: {
      marker: {
        repeatMode: false
      },

      polyline: {
        shapeOptions: STYLES.drawing,
        repeatMode: false
      },

      polygon: {
        allowIntersection: false,
        showArea: true,
        shapeOptions: STYLES.drawing,
        repeatMode: false
      },

      rectangle: false,
      circle: false,
      circlemarker: false
    },

    edit: {
      featureGroup: drawnItems,
      edit: true,
      remove: true
    }
  });

  mapInstance.addControl(drawingControl);

  // Cuando se termina un dibujo.
  mapInstance.on(L.Draw.Event.CREATED, function (event) {
    const layer = event.layer;

    const type = event.layerType;

    layer._apinycDrawingType = type;

    if (type === 'marker') {
      layer.bindPopup(
        '<strong>Dibujo manual</strong><br>Punto'
      );
    } else if (type === 'polyline') {
      layer.bindPopup(
        '<strong>Dibujo manual</strong><br>Línea'
      );
    } else if (type === 'polygon') {
      layer.bindPopup(
        '<strong>Dibujo manual</strong><br>Polígono'
      );
    }

    drawnItems.addLayer(layer);

    updateLayerCounter();

    console.log('[APInyc] Dibujo creado:', type);
  });

  // Cuando se editan geometrías.
  mapInstance.on(L.Draw.Event.EDITED, function () {
    updateLayerCounter();
    console.log('[APInyc] Dibujos editados.');
  });

  // Cuando se eliminan geometrías desde Leaflet.Draw.
  mapInstance.on(L.Draw.Event.DELETED, function () {
    updateLayerCounter();
    console.log('[APInyc] Dibujos eliminados.');
  });

  console.log('[APInyc] Herramientas de dibujo activadas.');
}

/**
 * Cuenta los dibujos manuales.
 */
function getDrawingCount() {
  return drawnItems ? drawnItems.getLayers().length : 0;
}

/**
 * Elimina todos los dibujos manuales.
 * No afecta a las consultas espaciales.
 */
function clearDrawings() {
  if (!drawnItems) return;

  drawnItems.clearLayers();

  updateLayerCounter();

  console.log('[APInyc] Todos los dibujos manuales eliminados.');
}

/**
 * Controla la visibilidad del grupo de dibujos.
 */
function toggleDrawingsVisibility() {
  if (!mapInstance || !drawnItems) return;

  if (drawingsVisible) {
    mapInstance.removeLayer(drawnItems);
    drawingsVisible = false;
  } else {
    mapInstance.addLayer(drawnItems);
    drawingsVisible = true;
  }

  updateLayerCounter();
}

/**
 * Exporta los dibujos manuales como GeoJSON.
 * La exportacion es local: no guarda nada en PostgreSQL.
 */
function getDrawingsGeoJSON() {
  if (!drawnItems) {
    return {
      type: 'FeatureCollection',
      features: []
    };
  }

  return drawnItems.toGeoJSON();
}

// ============================================================================
// GESTION DE CAPAS
// ============================================================================

function getTotalFeatureCount() {
  return spatialLayers.reduce(
    (total, item) => total + item.featureCount,
    0
  );
}

function getVisibleFeatureCount() {
  return spatialLayers.reduce(
    (total, item) => total + (item.visible ? item.featureCount : 0),
    0
  );
}

function renderLayerManager() {
  const list = document.getElementById('mapLayersList');
  const totalBadge = document.getElementById('mapLayersTotal');

  if (!list) return;

  list.innerHTML = '';

  const drawingCount = getDrawingCount();
  const totalLayers = spatialLayers.length + (drawingCount > 0 ? 1 : 0);

  if (totalBadge) {
    totalBadge.textContent = totalLayers;
  }

  // Capas procedentes de consultas.
  spatialLayers.forEach((item) => {
    const row = document.createElement('div');
    row.className = 'map-layer-item';

    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.checked = item.visible;
    checkbox.title = 'Mostrar u ocultar capa';

    checkbox.addEventListener('change', () => {
      toggleSpatialLayer(item.id);
    });

    const info = document.createElement('div');
    info.className = 'map-layer-info';

    const name = document.createElement('span');
    name.className = 'map-layer-name';
    name.textContent = item.name;
    name.title = item.name;

    const count = document.createElement('span');
    count.className = 'map-layer-count';
    count.textContent = `${item.featureCount} entidades`;

    info.appendChild(name);
    info.appendChild(count);

    const deleteButton = document.createElement('button');
    deleteButton.className = 'map-layer-delete';
    deleteButton.type = 'button';
    deleteButton.textContent = '×';
    deleteButton.title = 'Eliminar esta capa';

    deleteButton.addEventListener('click', () => {
      removeSpatialLayer(item.id);
    });

    row.appendChild(checkbox);
    row.appendChild(info);
    row.appendChild(deleteButton);

    list.appendChild(row);
  });

  // Grupo independiente de dibujos manuales.
  if (drawingCount > 0) {
    const row = document.createElement('div');
    row.className = 'map-layer-item';

    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.checked = drawingsVisible;
    checkbox.title = 'Mostrar u ocultar dibujos';

    checkbox.addEventListener('change', () => {
      toggleDrawingsVisibility();
    });

    const info = document.createElement('div');
    info.className = 'map-layer-info';

    const name = document.createElement('span');
    name.className = 'map-layer-name';
    name.textContent = 'Dibujos manuales';

    const count = document.createElement('span');
    count.className = 'map-layer-count';
    count.textContent = `${drawingCount} entidades`;

    info.appendChild(name);
    info.appendChild(count);

    const deleteButton = document.createElement('button');
    deleteButton.className = 'map-layer-delete';
    deleteButton.type = 'button';
    deleteButton.textContent = '×';
    deleteButton.title = 'Eliminar todos los dibujos';

    deleteButton.addEventListener('click', () => {
      clearDrawings();
    });

    row.appendChild(checkbox);
    row.appendChild(info);
    row.appendChild(deleteButton);

    list.appendChild(row);
  }

  if (totalLayers === 0) {
    const empty = document.createElement('div');
    empty.className = 'map-layers-empty';
    empty.textContent = 'No hay capas espaciales cargadas';

    list.appendChild(empty);
  }
}

function updateLayerCounter() {
  const badge = document.getElementById('mapLayerCount');

  renderLayerManager();

  if (!badge) return;

  const queryCount = getVisibleFeatureCount();
  const drawingCount = getDrawingCount();

  if (spatialLayers.length === 0 && drawingCount === 0) {
    badge.textContent = 'Esri World Street Map (Limpio)';
    return;
  }

  badge.textContent =
    `${queryCount} resultados / ${drawingCount} dibujos`;
}

function toggleSpatialLayer(id) {
  const item = spatialLayers.find(layer => layer.id === id);

  if (!item || !currentGeoJSONLayer) return;

  if (item.visible) {
    currentGeoJSONLayer.removeLayer(item.layer);
    item.visible = false;
  } else {
    currentGeoJSONLayer.addLayer(item.layer);
    item.visible = true;
  }

  updateLayerCounter();
  fitMapBounds();

  console.log(
    '[APInyc] Visibilidad modificada:',
    item.name,
    item.visible
  );
}

function removeSpatialLayer(id) {
  const index = spatialLayers.findIndex(layer => layer.id === id);

  if (index === -1) return;

  const item = spatialLayers[index];

  if (currentGeoJSONLayer) {
    currentGeoJSONLayer.removeLayer(item.layer);
  }

  spatialLayers.splice(index, 1);

  updateLayerCounter();
  fitMapBounds();

  console.log('[APInyc] Capa eliminada:', item.name);
}

/**
 * Limpia solamente las capas procedentes de consultas.
 * Los dibujos manuales permanecen intactos.
 */
function clearMap() {
  if (currentGeoJSONLayer) {
    currentGeoJSONLayer.clearLayers();
  }

  spatialLayers = [];

  updateLayerCounter();

  if (mapInstance) {
    mapInstance.setView(NYC_CENTER, NYC_ZOOM);
  }

  console.log(
    '[APInyc] Consultas limpiadas. Los dibujos manuales se conservaron.'
  );
}

function fitMapBounds() {
  if (!mapInstance) return;

  const visibleLayers = [];

  if (
    currentGeoJSONLayer &&
    currentGeoJSONLayer.getLayers().length > 0
  ) {
    visibleLayers.push(currentGeoJSONLayer);
  }

  if (
    drawingsVisible &&
    drawnItems &&
    drawnItems.getLayers().length > 0
  ) {
    visibleLayers.push(drawnItems);
  }

  if (visibleLayers.length > 0) {
    const combinedGroup = L.featureGroup(visibleLayers);
    const bounds = combinedGroup.getBounds();

    if (bounds.isValid()) {
      mapInstance.fitBounds(bounds, {
        padding: [45, 45],
        maxZoom: 16
      });

      return;
    }
  }

  mapInstance.setView(NYC_CENTER, NYC_ZOOM);
}

// ============================================================================
// RENDERIZACION GEOJSON
// ============================================================================

function addGeoJSON(geojson, layerName = 'Consulta espacial') {
  if (!mapInstance || !currentGeoJSONLayer) {
    initializeMap();
  }

  if (!mapInstance || !currentGeoJSONLayer) {
    console.error('[APInyc] No se pudo inicializar el mapa.');
    return null;
  }

  if (!geojson || typeof geojson !== 'object') {
    console.warn('[APInyc] GeoJSON invalido o nulo.');
    return null;
  }

  const geojsonLayer = L.geoJSON(geojson, {

    pointToLayer: function (feature, latlng) {
      const style =
        feature.geometry &&
        feature.geometry.type === 'MultiPoint'
          ? STYLES.multiPoint
          : STYLES.point;

      return L.circleMarker(latlng, style);
    },

    style: function (feature) {
      if (!feature || !feature.geometry) return {};

      const type = feature.geometry.type;

      if (
        type === 'LineString' ||
        type === 'MultiLineString'
      ) {
        return STYLES.line;
      }

      if (
        type === 'Polygon' ||
        type === 'MultiPolygon'
      ) {
        return STYLES.polygon;
      }

      return {};
    },

    onEachFeature: function (feature, layer) {
      layer.bindPopup(
        createPopupContent(feature.properties),
        {
          maxWidth: 320,
          className: 'apinyc-leaflet-popup'
        }
      );

      layer.on('mouseover', function () {
        if (layer.setStyle) {
          layer.setStyle({
            weight: 4,
            fillOpacity: 0.45
          });
        }
      });

      layer.on('mouseout', function () {
        if (geojsonLayer.resetStyle) {
          geojsonLayer.resetStyle(layer);
        }
      });
    }
  });

  const layerId = nextSpatialLayerId++;

  const featureCount = Array.isArray(geojson.features)
    ? geojson.features.length
    : geojsonLayer.getLayers().length;

  spatialLayers.push({
    id: layerId,
    name: String(layerName || 'Consulta espacial').slice(0, 100),
    layer: geojsonLayer,
    featureCount: featureCount,
    visible: true
  });

  currentGeoJSONLayer.addLayer(geojsonLayer);

  updateLayerCounter();
  fitMapBounds();

  console.log(
    '[APInyc] Nueva capa agregada:',
    layerName,
    'Entidades:',
    featureCount
  );

  return geojsonLayer;
}

// ============================================================================
// DATOS DE DEMOSTRACION
// ============================================================================

const DEMO_GEOJSON_DATA = {
  type: 'FeatureCollection',
  features: [

    {
      type: 'Feature',
      id: 1,
      geometry: {
        type: 'Point',
        coordinates: [-73.991069, 40.730054]
      },
      properties: {
        name: 'Astor Place (Demo)',
        borough: 'Manhattan',
        routes: '6',
        layer_type: 'nyc_subway_stations',
        tipo_geom: 'Point'
      }
    },

    {
      type: 'Feature',
      id: 2,
      geometry: {
        type: 'MultiPoint',
        coordinates: [
          [-73.9873, 40.7558],
          [-73.9863, 40.7552],
          [-73.9881, 40.7565]
        ]
      },
      properties: {
        name: 'Accesos Times Square (Demo)',
        borough: 'Manhattan',
        entradas_activas: 3,
        tipo_geom: 'MultiPoint'
      }
    },

    {
      type: 'Feature',
      id: 3,
      geometry: {
        type: 'LineString',
        coordinates: [
          [-73.9880, 40.7484],
          [-73.9870, 40.7505],
          [-73.9855, 40.7525]
        ]
      },
      properties: {
        name: 'Broadway Ave (Demo)',
        borough: 'Manhattan',
        oneway: 'YES',
        layer_type: 'nyc_streets',
        tipo_geom: 'LineString'
      }
    },

    {
      type: 'Feature',
      id: 4,
      geometry: {
        type: 'MultiLineString',
        coordinates: [
          [
            [-74.0025, 40.7397],
            [-73.9962, 40.7373]
          ],
          [
            [-73.9962, 40.7373],
            [-73.9899, 40.7348]
          ]
        ]
      },
      properties: {
        name: 'Linea L - Tramo Manhattan (Demo)',
        borough: 'Manhattan',
        routes: 'L',
        tipo_geom: 'MultiLineString'
      }
    },

    {
      type: 'Feature',
      id: 5,
      geometry: {
        type: 'MultiPolygon',
        coordinates: [
          [
            [
              [-74.0040, 40.7220],
              [-73.9960, 40.7250],
              [-73.9930, 40.7210],
              [-74.0010, 40.7180],
              [-74.0040, 40.7220]
            ]
          ]
        ]
      },
      properties: {
        name: 'SoHo (Demo)',
        boroname: 'Manhattan',
        layer_type: 'nyc_neighborhoods',
        tipo_geom: 'MultiPolygon'
      }
    },

    {
      type: 'Feature',
      id: 6,
      geometry: {
        type: 'GeometryCollection',
        geometries: [
          {
            type: 'Point',
            coordinates: [-73.9772, 40.7527]
          },
          {
            type: 'LineString',
            coordinates: [
              [-73.9785, 40.7520],
              [-73.9760, 40.7535]
            ]
          },
          {
            type: 'Polygon',
            coordinates: [
              [
                [-73.9780, 40.7522],
                [-73.9765, 40.7530],
                [-73.9770, 40.7538],
                [-73.9785, 40.7530],
                [-73.9780, 40.7522]
              ]
            ]
          }
        ]
      },
      properties: {
        name: 'Grand Central Terminal Complex (Demo)',
        borough: 'Manhattan',
        descripcion: 'Punto central + pasaje + perimetro',
        tipo_geom: 'GeometryCollection'
      }
    }
  ]
};

function loadDemoData() {
  clearMap();

  return addGeoJSON(
    DEMO_GEOJSON_DATA,
    'Datos de demostracion'
  );
}
