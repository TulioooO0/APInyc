
/**
 * APInyc - Motor Cartografico Leaflet.js (Fase 5.3)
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
 */

// ============================================================================
// ESTADO INTERNO
// ============================================================================

let mapInstance = null;
let currentGeoJSONLayer = null;

// Registro independiente de las consultas espaciales.
let spatialLayers = [];
let nextSpatialLayerId = 1;

// Centro inicial de Nueva York (WGS84 EPSG:4326)
const NYC_CENTER = [40.7128, -74.0060];
const NYC_ZOOM = 12;

// Mapa base: Esri World Street Map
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
  }
};

// ============================================================================
// SEGURIDAD Y POPUPS
// ============================================================================

/**
 * Escapa cadenas para prevenir vulnerabilidades XSS.
 */
function escapeHTML(str) {
  if (str === null || str === undefined) return '';

  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

/**
 * Genera el contenido HTML seguro de los popups.
 */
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

/**
 * Inicializa Leaflet en el contenedor especificado.
 */
function initializeMap(containerId = 'map') {
  if (mapInstance) {
    return mapInstance;
  }

  if (typeof L === 'undefined') {
    console.error('[APInyc Leaflet] Leaflet no esta cargado.');
    return null;
  }

  const container = document.getElementById(containerId);

  if (!container) {
    console.error(
      `[APInyc Leaflet] No se encontro el contenedor #${containerId}`
    );
    return null;
  }

  // Limpiar el placeholder anterior.
  container.innerHTML = '';

  // Crear instancia del mapa.
  mapInstance = L.map(containerId, {
    center: NYC_CENTER,
    zoom: NYC_ZOOM,
    zoomControl: true,
    attributionControl: true
  });

  // Agregar mapa base Esri.
  L.tileLayer(TILE_URL, {
    maxZoom: 19,
    attribution: TILE_ATTRIBUTION
  }).addTo(mapInstance);

  // Grupo principal para acumular resultados espaciales.
  currentGeoJSONLayer = L.featureGroup().addTo(mapInstance);

  console.log(
    '[APInyc Leaflet] Mapa inicializado correctamente en Nueva York.'
  );

  updateLayerCounter();

  return mapInstance;
}

/**
 * Devuelve la instancia activa del mapa.
 */
function getMapInstance() {
  return mapInstance;
}

/**
 * Actualiza el tamano del mapa.
 */
function invalidateMapSize() {
  if (mapInstance) {
    mapInstance.invalidateSize();
  }
}

// ============================================================================
// GESTION DE CAPAS
// ============================================================================

/**
 * Calcula el total de entidades espaciales registradas.
 */
function getTotalFeatureCount() {
  return spatialLayers.reduce(
    (total, item) => total + item.featureCount,
    0
  );
}

/**
 * Calcula las entidades de las capas visibles.
 */
function getVisibleFeatureCount() {
  return spatialLayers.reduce(
    (total, item) => total + (item.visible ? item.featureCount : 0),
    0
  );
}

/**
 * Construye el administrador visual de capas.
 */
function renderLayerManager() {
  const list = document.getElementById('mapLayersList');
  const totalBadge = document.getElementById('mapLayersTotal');

  if (!list) return;

  list.innerHTML = '';

  if (totalBadge) {
    totalBadge.textContent = spatialLayers.length;
  }

  if (spatialLayers.length === 0) {
    const empty = document.createElement('div');
    empty.className = 'map-layers-empty';
    empty.textContent = 'No hay capas espaciales cargadas';

    list.appendChild(empty);
    return;
  }

  spatialLayers.forEach((item) => {
    const row = document.createElement('div');
    row.className = 'map-layer-item';

    // Casilla de visibilidad.
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.checked = item.visible;
    checkbox.title = 'Mostrar u ocultar capa';

    checkbox.addEventListener('change', () => {
      toggleSpatialLayer(item.id);
    });

    // Informacion de la capa.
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

    // Boton de eliminacion.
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
}

/**
 * Actualiza el contador superior del mapa y el panel.
 */
function updateLayerCounter() {
  const badge = document.getElementById('mapLayerCount');

  renderLayerManager();

  if (!badge) return;

  if (spatialLayers.length === 0) {
    badge.textContent = 'Esri World Street Map (Limpio)';
    return;
  }

  badge.textContent =
    `${getVisibleFeatureCount()} visibles / ` +
    `${getTotalFeatureCount()} entidades (${spatialLayers.length} capas)`;
}

/**
 * Muestra u oculta una capa individual.
 */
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
    '[APInyc Leaflet] Visibilidad modificada:',
    item.name,
    item.visible
  );
}

/**
 * Elimina una capa individual.
 */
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

  console.log('[APInyc Leaflet] Capa eliminada:', item.name);
}

/**
 * Limpia todas las capas de resultados espaciales.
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

  console.log('[APInyc Leaflet] Todas las capas eliminadas.');
}

/**
 * Ajusta la extension del mapa solamente a las capas visibles.
 */
function fitMapBounds() {
  if (!mapInstance) return;

  if (
    currentGeoJSONLayer &&
    currentGeoJSONLayer.getLayers().length > 0
  ) {
    const bounds = currentGeoJSONLayer.getBounds();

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

/**
 * Agrega una FeatureCollection GeoJSON al mapa.
 *
 * Cada consulta se registra como una capa independiente.
 * Las consultas anteriores permanecen disponibles.
 *
 * @param {Object} geojson - FeatureCollection GeoJSON.
 * @param {string} layerName - Nombre descriptivo de la capa.
 */
function addGeoJSON(geojson, layerName = 'Consulta espacial') {
  if (!mapInstance || !currentGeoJSONLayer) {
    initializeMap();
  }

  if (!mapInstance || !currentGeoJSONLayer) {
    console.error('[APInyc Leaflet] No se pudo inicializar el mapa.');
    return null;
  }

  if (!geojson || typeof geojson !== 'object') {
    console.warn('[APInyc Leaflet] GeoJSON invalido o nulo.');
    return null;
  }

  // Crear nueva capa GeoJSON.
  const geojsonLayer = L.geoJSON(geojson, {

    // 1. Manejo de puntos y multipuntos.
    pointToLayer: function (feature, latlng) {
      const isMulti =
        feature.geometry &&
        feature.geometry.type === 'MultiPoint';

      const style = isMulti
        ? STYLES.multiPoint
        : STYLES.point;

      return L.circleMarker(latlng, style);
    },

    // 2. Simbologia segun tipo geometrico.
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

    // 3. Popups y eventos interactivos.
    onEachFeature: function (feature, layer) {
      const popupHtml = createPopupContent(feature.properties);

      layer.bindPopup(popupHtml, {
        maxWidth: 320,
        className: 'apinyc-leaflet-popup'
      });

      // Efecto visual al pasar el cursor.
      layer.on('mouseover', function () {
        if (layer.setStyle) {
          layer.setStyle({
            weight: 4,
            fillOpacity: 0.45
          });
        }
      });

      layer.on('mouseout', function () {
        if (
          geojsonLayer.resetStyle &&
          typeof geojsonLayer.resetStyle === 'function'
        ) {
          geojsonLayer.resetStyle(layer);
        }
      });
    }
  });

  // Registrar la nueva capa.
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

  // Agregar al grupo principal.
  currentGeoJSONLayer.addLayer(geojsonLayer);

  // Actualizar administrador y contador.
  updateLayerCounter();

  // Encuadrar los resultados visibles.
  fitMapBounds();

  console.log(
    '[APInyc Leaflet] Nueva capa agregada.',
    'Nombre:',
    layerName,
    'Entidades:',
    featureCount,
    'Total acumulado:',
    getTotalFeatureCount()
  );

  return geojsonLayer;
}

// ============================================================================
// DATOS DE DEMOSTRACION (FASE 5.2)
// ============================================================================

const DEMO_GEOJSON_DATA = {
  type: "FeatureCollection",
  features: [

    // 1. Point: Estacion de metro.
    {
      type: "Feature",
      id: 1,
      geometry: {
        type: "Point",
        coordinates: [-73.991069, 40.730054]
      },
      properties: {
        name: "Astor Place (Demo)",
        borough: "Manhattan",
        routes: "6",
        layer_type: "nyc_subway_stations",
        tipo_geom: "Point"
      }
    },

    // 2. MultiPoint: Accesos a nodo de transporte.
    {
      type: "Feature",
      id: 2,
      geometry: {
        type: "MultiPoint",
        coordinates: [
          [-73.9873, 40.7558],
          [-73.9863, 40.7552],
          [-73.9881, 40.7565]
        ]
      },
      properties: {
        name: "Accesos Times Square (Demo)",
        borough: "Manhattan",
        entradas_activas: 3,
        tipo_geom: "MultiPoint"
      }
    },

    // 3. LineString: Segmento de calle.
    {
      type: "Feature",
      id: 3,
      geometry: {
        type: "LineString",
        coordinates: [
          [-73.9880, 40.7484],
          [-73.9870, 40.7505],
          [-73.9855, 40.7525]
        ]
      },
      properties: {
        name: "Broadway Ave (Demo)",
        borough: "Manhattan",
        oneway: "YES",
        layer_type: "nyc_streets",
        tipo_geom: "LineString"
      }
    },

    // 4. MultiLineString: Tramo de linea ferrea.
    {
      type: "Feature",
      id: 4,
      geometry: {
        type: "MultiLineString",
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
        name: "Linea L - Tramo Manhattan (Demo)",
        borough: "Manhattan",
        routes: "L",
        tipo_geom: "MultiLineString"
      }
    },

    // 5. MultiPolygon: Limite de barrio.
    {
      type: "Feature",
      id: 5,
      geometry: {
        type: "MultiPolygon",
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
        name: "SoHo (Demo)",
        boroname: "Manhattan",
        layer_type: "nyc_neighborhoods",
        tipo_geom: "MultiPolygon"
      }
    },

    // 6. GeometryCollection: Complejo arquitectonico.
    {
      type: "Feature",
      id: 6,
      geometry: {
        type: "GeometryCollection",
        geometries: [
          {
            type: "Point",
            coordinates: [-73.9772, 40.7527]
          },
          {
            type: "LineString",
            coordinates: [
              [-73.9785, 40.7520],
              [-73.9760, 40.7535]
            ]
          },
          {
            type: "Polygon",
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
        name: "Grand Central Terminal Complex (Demo)",
        borough: "Manhattan",
        descripcion: "Punto central + pasaje + perimetro",
        tipo_geom: "GeometryCollection"
      }
    }
  ]
};

/**
 * Carga los datos de demostracion.
 *
 * Primero limpia las consultas anteriores.
 */
function loadDemoData() {
  clearMap();

  return addGeoJSON(
    DEMO_GEOJSON_DATA,
    'Datos de demostracion'
  );
}
