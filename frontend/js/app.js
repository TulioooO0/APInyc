/**
 * APInyc — Integración Frontend / FastAPI
 * Etapa 5.3
 *
 * Conecta el chat con el backend Python y presenta:
 * - SQL generado por Groq.
 * - Resultados tabulares.
 * - Información de ejecución.
 * - GeoJSON en Leaflet.
 * - Estado real de conexión con la API.
 */

const API_BASE_URL = 'http://127.0.0.1:3000';

document.addEventListener('DOMContentLoaded', () => {
  // --------------------------------------------------
  // 1. Referencias HTML
  // --------------------------------------------------

  const mainLayout = document.querySelector('.main-layout');
  const connectionStatus = document.getElementById('connectionStatus');

  const tabChatBtn = document.getElementById('tabChatBtn');
  const tabMapBtn = document.getElementById('tabMapBtn');

  const chatMessages = document.getElementById('chatMessages');
  const chatForm = document.getElementById('chatForm');
  const queryInput = document.getElementById('queryInput');
  const btnSend = document.getElementById('btnSend');

  const quickSuggestions = document.getElementById('quickSuggestions');

  const btnFitBounds = document.getElementById('btnFitBounds');
  const btnClearMap = document.getElementById('btnClearMap');
  const btnDemoData = document.getElementById('btnDemoData');

  const mapLayerCount = document.getElementById('mapLayerCount');

  let isSubmitting = false;

  // --------------------------------------------------
  // 2. Inicialización del mapa
  // --------------------------------------------------

  if (typeof initializeMap === 'function') {
    initializeMap('map');
  } else {
    console.warn('[APInyc] No se encontró initializeMap().');
  }

  if (mapLayerCount) {
    mapLayerCount.textContent = 'Esri World Street Map';
  }

  // --------------------------------------------------
  // 3. Estado de conexión con FastAPI
  // --------------------------------------------------

  async function checkAPIConnection() {
    if (!connectionStatus) return;

    const dot = connectionStatus.querySelector('.status-dot');
    const statusText = connectionStatus.querySelector('.status-text');

    if (statusText) {
      statusText.textContent = 'Conectando con API...';
    }

    if (dot) {
      dot.style.backgroundColor = '#f59e0b';
      dot.style.boxShadow = '0 0 6px #f59e0b';
    }

    try {
      const response = await fetch(`${API_BASE_URL}/health`, {
        method: 'GET'
      });

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      if (statusText) {
        statusText.textContent = 'API: Conectada';
      }

      if (dot) {
        dot.style.backgroundColor = '#22c55e';
        dot.style.boxShadow = '0 0 6px #22c55e';
      }

      connectionStatus.title = 'Conexión con FastAPI disponible';

    } catch (error) {
      if (statusText) {
        statusText.textContent = 'API: Desconectada';
      }

      if (dot) {
        dot.style.backgroundColor = '#ef4444';
        dot.style.boxShadow = '0 0 6px #ef4444';
      }

      connectionStatus.title = 'No se pudo conectar con FastAPI';

      console.error('[APInyc] Error de conexión:', error);
    }
  }

  checkAPIConnection();

  // --------------------------------------------------
  // 4. Navegación móvil
  // --------------------------------------------------

  if (tabChatBtn && tabMapBtn && mainLayout) {
    tabChatBtn.addEventListener('click', () => {
      tabChatBtn.classList.add('active');
      tabMapBtn.classList.remove('active');
      mainLayout.classList.remove('view-map');
    });

    tabMapBtn.addEventListener('click', () => {
      tabMapBtn.classList.add('active');
      tabChatBtn.classList.remove('active');
      mainLayout.classList.add('view-map');

      setTimeout(() => {
        if (typeof invalidateMapSize === 'function') {
          invalidateMapSize();
        }
      }, 150);
    });
  }

  // --------------------------------------------------
  // 5. Herramientas del mapa
  // --------------------------------------------------

  if (btnDemoData) {
    btnDemoData.addEventListener('click', () => {
      if (typeof loadDemoData === 'function') {
        loadDemoData();
        showToast('Geometrías de prueba cargadas');
      }
    });
  }

  if (btnFitBounds) {
    btnFitBounds.addEventListener('click', () => {
      if (typeof fitMapBounds === 'function') {
        fitMapBounds();
        showToast('Extensión ajustada al contenido');
      }
    });
  }

  if (btnClearMap) {
    btnClearMap.addEventListener('click', () => {
      if (typeof clearMap === 'function') {
        clearMap();

        if (mapLayerCount) {
          mapLayerCount.textContent = 'Esri World Street Map';
        }

        showToast('Capas de resultados eliminadas');
      }
    });
  }

  // --------------------------------------------------
  // 6. Sugerencias rápidas
  // --------------------------------------------------

  if (quickSuggestions && queryInput) {
    quickSuggestions.addEventListener('click', (event) => {
      const chip = event.target.closest('.chip');

      if (!chip) return;

      const queryText = chip.getAttribute('data-query');

      if (queryText) {
        queryInput.value = queryText;
        queryInput.focus();
      }
    });
  }

  // --------------------------------------------------
  // 7. Envío de preguntas a FastAPI
  // --------------------------------------------------

  if (chatForm && queryInput && chatMessages) {
    chatForm.addEventListener('submit', async (event) => {
      event.preventDefault();

      const question = queryInput.value.trim();

      if (!question || isSubmitting) return;

      isSubmitting = true;

      appendUserMessage(question);
      queryInput.value = '';

      if (btnSend) btnSend.disabled = true;
      queryInput.disabled = true;

      const loadingMessage = appendLoadingMessage();

      try {
        const response = await fetch(`${API_BASE_URL}/api/query`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json'
          },
          body: JSON.stringify({
            question: question
          })
        });

        const result = await response.json();

        if (!response.ok) {
          throw new Error(
            result.detail || result.error || `Error HTTP ${response.status}`
          );
        }

        if (!result.success) {
          throw new Error(result.error || 'La consulta no pudo ejecutarse.');
        }

        loadingMessage.remove();

        appendAssistantResponse(result);

        // Si la respuesta contiene información espacial,
        // se dibuja el GeoJSON real en Leaflet.
        if (
          result.isSpatial &&
          result.geojson &&
          typeof addGeoJSON === 'function'
        ) {
          addGeoJSON(result.geojson, question);

          const featureCount = Array.isArray(result.geojson.features)
            ? result.geojson.features.length
            : 0;

          if (featureCount > 0) {
            showToast(`${featureCount} elementos espaciales cargados`);
          } else {
            showToast('La consulta no devolvió geometrías');
          }
        }

      } catch (error) {
        loadingMessage.remove();

        console.error('[APInyc] Error en la consulta:', error);

        appendAssistantError(error.message);

      } finally {
        isSubmitting = false;

        if (btnSend) btnSend.disabled = false;
        queryInput.disabled = false;
        queryInput.focus();
      }
    });
  }

  // --------------------------------------------------
  // 8. Mensaje del usuario
  // --------------------------------------------------

  function appendUserMessage(text) {
    const message = document.createElement('div');

    message.className = 'message user-message';

    message.innerHTML = `
      <div class="message-avatar">
        <span>👤</span>
      </div>

      <div class="message-content">
        <div class="message-header">
          <span class="author-name">Tú</span>
          <span class="message-time">${getCurrentTime()}</span>
        </div>

        <div class="message-body">
          <p>${escapeHtml(text)}</p>
        </div>
      </div>
    `;

    chatMessages.appendChild(message);
    scrollToBottom();
  }

  // --------------------------------------------------
  // 9. Indicador de procesamiento
  // --------------------------------------------------

  function appendLoadingMessage() {
    const message = document.createElement('div');

    message.className = 'message assistant-message';

    message.innerHTML = `
      <div class="message-avatar">
        <span>🤖</span>
      </div>

      <div class="message-content">
        <div class="message-header">
          <span class="author-name">Asistente SIG APInyc</span>
          <span class="message-time">${getCurrentTime()}</span>
        </div>

        <div class="message-body">
          <p>Analizando la pregunta y generando la consulta SQL...</p>
        </div>
      </div>
    `;

    chatMessages.appendChild(message);
    scrollToBottom();

    return message;
  }

  // --------------------------------------------------
  // 10. Presentación de resultados
  // --------------------------------------------------

  function appendAssistantResponse(result) {
    const message = document.createElement('div');

    message.className = 'message assistant-message';

    const sql = typeof result.sql === 'string'
      ? result.sql
      : '';

    const data = Array.isArray(result.data)
      ? result.data
      : [];

    const columns = data.length > 0 && data[0] && typeof data[0] === 'object'
      ? Object.keys(data[0])
      : [];

    const tableHTML = renderResultsTable(data, columns);

    const spatialHTML = result.isSpatial
      ? `
        <div class="spatial-status-box">
          <span class="geo-badge">Consulta espacial</span>
          <span>Resultado geográfico procesado por PostGIS</span>
        </div>
      `
      : '';

    message.innerHTML = `
      <div class="message-avatar">
        <span>🤖</span>
      </div>

      <div class="message-content">
        <div class="message-header">
          <span class="author-name">Asistente SIG APInyc</span>
          <span class="message-time">${getCurrentTime()}</span>
        </div>

        <div class="message-body">

          <p>Consulta ejecutada correctamente.</p>

          <div class="result-card sql-card">
            <div class="card-header">
              <span class="card-label">SQL PostGIS generado</span>
              <button type="button" class="copy-sql-btn">
                Copiar SQL
              </button>
            </div>

            <pre class="sql-code"><code>${escapeHtml(sql || 'SQL no disponible')}</code></pre>
          </div>

          <div class="result-card">
            <div class="card-header">
              <span class="card-label">Resultados de la consulta</span>
              <span class="card-tag">${Number(result.rowCount) || 0} registros</span>
            </div>

            ${tableHTML}
          </div>

          <div class="spatial-status-box">
            <span>Modelo: ${escapeHtml(result.modelUsed || 'No especificado')}</span>
            <span>Tiempo: ${escapeHtml(result.executionTime || 'No disponible')}</span>
          </div>

          ${spatialHTML}

          ${result.truncated
            ? '<p>Se alcanzó el límite de registros mostrados.</p>'
            : ''}

        </div>
      </div>
    `;

    chatMessages.appendChild(message);

    const copyButton = message.querySelector('.copy-sql-btn');

    if (copyButton) {
      copyButton.addEventListener('click', async () => {
        if (!sql) return;

        try {
          await copyToClipboard(sql);
          showToast('SQL copiado al portapapeles');
        } catch (error) {
          console.error('[APInyc] Error al copiar SQL:', error);
          showToast('No fue posible copiar el SQL');
        }
      });
    }

    scrollToBottom();
  }

  // --------------------------------------------------
  // 11. Construcción de tabla HTML
  // --------------------------------------------------

  function renderResultsTable(data, columns) {
    if (!data.length) {
      return `
        <div class="table-responsive">
          <p>La consulta no devolvió registros.</p>
        </div>
      `;
    }

    if (!columns.length) {
      return `
        <div class="table-responsive">
          <p>No hay columnas disponibles para mostrar.</p>
        </div>
      `;
    }

    const headers = columns.map(column => `
      <th>${escapeHtml(column)}</th>
    `).join('');

    const rows = data.map(row => {
      const cells = columns.map(column => {
        return `<td>${escapeHtml(formatCellValue(row[column]))}</td>`;
      }).join('');

      return `<tr>${cells}</tr>`;
    }).join('');

    return `
      <div class="table-responsive">
        <table class="data-table">
          <thead>
            <tr>${headers}</tr>
          </thead>
          <tbody>
            ${rows}
          </tbody>
        </table>
      </div>
    `;
  }

  // --------------------------------------------------
  // 12. Formato de valores de las celdas
  // --------------------------------------------------

  function formatCellValue(value) {
    if (value === null || value === undefined) {
      return '—';
    }

    if (typeof value === 'object') {
      try {
        return JSON.stringify(value);
      } catch {
        return '[Objeto]';
      }
    }

    return String(value);
  }

  // --------------------------------------------------
  // 13. Errores de consulta
  // --------------------------------------------------

  function appendAssistantError(errorText) {
    const message = document.createElement('div');

    message.className = 'message assistant-message';

    message.innerHTML = `
      <div class="message-avatar">
        <span>🤖</span>
      </div>

      <div class="message-content">
        <div class="message-header">
          <span class="author-name">Asistente SIG APInyc</span>
          <span class="message-time">${getCurrentTime()}</span>
        </div>

        <div class="message-body">
          <p>No fue posible completar la consulta.</p>
          <p>${escapeHtml(errorText || 'Error desconocido')}</p>
        </div>
      </div>
    `;

    chatMessages.appendChild(message);
    scrollToBottom();
  }

  // --------------------------------------------------
  // 14. Copiar SQL
  // --------------------------------------------------

  async function copyToClipboard(text) {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return;
    }

    const textarea = document.createElement('textarea');

    textarea.value = text;
    textarea.style.position = 'fixed';
    textarea.style.opacity = '0';

    document.body.appendChild(textarea);

    textarea.select();

    const copied = document.execCommand('copy');

    textarea.remove();

    if (!copied) {
      throw new Error('El navegador no permitió copiar el texto.');
    }
  }

  // --------------------------------------------------
  // 15. Funciones auxiliares
  // --------------------------------------------------

  function escapeHtml(value) {
    const div = document.createElement('div');
    div.textContent = String(value);
    return div.innerHTML;
  }

  function getCurrentTime() {
    return new Date().toLocaleTimeString('es-CO', {
      hour: '2-digit',
      minute: '2-digit'
    });
  }

  function scrollToBottom() {
    chatMessages.scrollTop = chatMessages.scrollHeight;
  }

  function showToast(message) {
    if (typeof window.showToast === 'function') {
      window.showToast(message);
      return;
    }

    let toast = document.getElementById('appToast');

    if (!toast) {
      toast = document.createElement('div');
      toast.id = 'appToast';
      toast.className = 'toast';
      document.body.appendChild(toast);
    }

    toast.textContent = message;
    toast.classList.add('show');

    setTimeout(() => {
      toast.classList.remove('show');
    }, 2500);
  }

});