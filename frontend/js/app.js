/**
 * APInyc â€” IntegraciÃ³n Frontend / FastAPI
 * Etapa 5.3
 *
 * Conecta el chat con el backend Python y presenta:
 * - SQL generado por Groq.
 * - Resultados tabulares.
 * - InformaciÃ³n de ejecuciÃ³n.
 * - GeoJSON en Leaflet.
 * - Estado real de conexiÃ³n con la API.
 */

const API_BASE_URL = '';
const DEFAULT_INPUT_PLACEHOLDER = 'Escribe una pregunta sobre Nueva York en lenguaje natural...';
const CLARIFICATION_INPUT_PLACEHOLDER = 'Indica la distancia del buffer (ej: 500 metros, 1 km)...';

document.addEventListener('DOMContentLoaded', () => {
  if (typeof navigator !== 'undefined' && 'serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js', { updateViaCache: 'none' }).catch((error) => {
      console.warn('[APInyc] No se pudo registrar el service worker.', error);
    });
  }

  // Respaldo para navegadores en los que el teclado solo reduce el viewport visual.
  const viewport = typeof window !== 'undefined' ? window.visualViewport : null;
  if (viewport) {
    const syncViewportHeight = () => {
      const style = document.documentElement.style;
      if (viewport.scale === 1) {
        style.setProperty('--mobile-viewport-height', `${viewport.height}px`);
      } else {
        style.removeProperty('--mobile-viewport-height');
      }
    };
    viewport.addEventListener('resize', syncViewportHeight);
    syncViewportHeight();
  }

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
  const btnExportGeoJSON = document.getElementById('btnExportGeoJSON');
  const geoJSONExportMode = document.getElementById('geoJSONExportMode');

  const mapLayerCount = document.getElementById('mapLayerCount');

  let isSubmitting = false;
  let pendingClarification = null;

  // --------------------------------------------------
  // 2. InicializaciÃ³n del mapa
  // --------------------------------------------------

  if (typeof initializeMap === 'function') {
    initializeMap('map');
  } else {
    console.warn('[APInyc] No se encontrÃ³ initializeMap().');
  }

  if (mapLayerCount) {
    mapLayerCount.textContent = 'Esri World Street Map';
  }

  // --------------------------------------------------
  // 3. Estado de conexiÃ³n con FastAPI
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

      connectionStatus.title = 'ConexiÃ³n con FastAPI disponible';

    } catch (error) {
      if (statusText) {
        statusText.textContent = 'API: Desconectada';
      }

      if (dot) {
        dot.style.backgroundColor = '#ef4444';
        dot.style.boxShadow = '0 0 6px #ef4444';
      }

      connectionStatus.title = 'No se pudo conectar con FastAPI';

      console.error('[APInyc] Error de conexiÃ³n:', error);
    }
  }

  checkAPIConnection();

  // --------------------------------------------------
  // 4. NavegaciÃ³n mÃ³vil
  // --------------------------------------------------

  if (tabChatBtn && tabMapBtn && mainLayout) {
    tabChatBtn.addEventListener('click', () => {
      tabChatBtn.classList.add('active');
      tabMapBtn.classList.remove('active');
      mainLayout.classList.remove('view-map');
    });

    tabMapBtn.addEventListener('click', () => {
      if (queryInput && document.activeElement === queryInput) queryInput.blur();
      tabMapBtn.classList.add('active');
      tabChatBtn.classList.remove('active');
      mainLayout.classList.add('view-map');

      requestAnimationFrame(() => {
        if (typeof invalidateMapSize === 'function') {
          invalidateMapSize();
        }
      });
    });
  }

  const mapLayersToggle = document.getElementById('mapLayersToggle');
  const mapLayersPanel = document.getElementById('mapLayersPanel');
  if (mapLayersToggle && mapLayersPanel) {
    mapLayersToggle.addEventListener('click', () => {
      const expanded = mapLayersPanel.classList.toggle('is-expanded');
      mapLayersToggle.setAttribute('aria-expanded', String(expanded));
    });
  }

  // --------------------------------------------------
  // 5. Herramientas del mapa
  // --------------------------------------------------

  if (btnDemoData) {
    btnDemoData.addEventListener('click', () => {
      if (typeof loadDemoData === 'function') {
        loadDemoData();
        showToast('GeometrÃ­as de prueba cargadas');
      }
    });
  }

  if (btnFitBounds) {
    btnFitBounds.addEventListener('click', () => {
      if (typeof fitMapBounds === 'function') {
        fitMapBounds();
        showToast('ExtensiÃ³n ajustada al contenido');
      }
    });
  }

  // Limpiar capas de resultados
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

// Exportar dibujos, resultados o ambos a GeoJSON
if (btnExportGeoJSON) {
  btnExportGeoJSON.addEventListener('click', () => {

    if (typeof getExportGeoJSON !== 'function') {
      showToast('No se pudo acceder a las capas');
      return;
    }

    const mode = geoJSONExportMode?.value || 'drawings';
    const geojson = getExportGeoJSON(mode);

    if (geojson.features.length === 0) {
      showToast('No hay geometrÃ­as para exportar en esta modalidad');
      return;
    }

    const contenido = JSON.stringify(geojson, null, 2);

    const blob = new Blob(
      [contenido],
      { type: 'application/geo+json;charset=utf-8' }
    );

    const url = URL.createObjectURL(blob);
    const enlace = document.createElement('a');

    enlace.href = url;
    const names = { drawings: 'dibujos', results: 'resultados', both: 'dibujos_y_resultados' };
    enlace.download = `APInyc_${names[mode]}_${new Date().toISOString().slice(0, 10)}.geojson`;

    document.body.appendChild(enlace);
    enlace.click();
    document.body.removeChild(enlace);

    setTimeout(() => URL.revokeObjectURL(url), 1000);

    showToast(`${geojson.features.length} geometrÃ­as exportadas correctamente`);
  });
}
  // --------------------------------------------------
  // 6. Sugerencias rÃ¡pidas
  // --------------------------------------------------

  if (quickSuggestions && queryInput) {
    quickSuggestions.addEventListener('click', (event) => {
      const chip = event.target.closest('.chip');

      if (!chip) return;

      const queryText = chip.getAttribute('data-query');

      if (queryText) {
        // Si hay una aclaraciÃ³n activa, se cancela limpiamente para dar paso a la nueva consulta
        if (pendingClarification) {
          clearPendingClarification(false);
        }

        queryInput.value = queryText;
        queryInput.focus();
      }
    });
  }

  // --------------------------------------------------
  // 7. GestiÃ³n de Aclaraciones Conversacionales (Fase 2)
  // --------------------------------------------------

  function setPendingClarification(clarificationData, originalQuestion) {
    pendingClarification = {
      id: clarificationData.clarificationId,
      prompt: clarificationData.clarificationPrompt,
      type: clarificationData.clarificationType || 'buffer_distance',
      originalQuestion: originalQuestion || (pendingClarification ? pendingClarification.originalQuestion : '')
    };

    if (queryInput) {
      queryInput.placeholder = CLARIFICATION_INPUT_PLACEHOLDER;
    }

    renderClarificationContextBar();
  }

  function clearPendingClarification(notify = false) {
    pendingClarification = null;

    if (queryInput) {
      queryInput.placeholder = DEFAULT_INPUT_PLACEHOLDER;
    }

    removeClarificationContextBar();

    if (notify) {
      showToast('AclaraciÃ³n cancelada. Puedes formular una nueva consulta.');
    }
  }

  function renderClarificationContextBar() {
    let bar = document.getElementById('clarificationContextBar');
    if (!bar) {
      bar = document.createElement('div');
      bar.id = 'clarificationContextBar';
      bar.className = 'clarification-context-bar';
      if (chatForm && chatForm.parentNode) {
        chatForm.parentNode.insertBefore(bar, chatForm);
      }
    }

    const questionSnippet = pendingClarification && pendingClarification.originalQuestion
      ? ` "${escapeHtml(pendingClarification.originalQuestion.substring(0, 50))}${pendingClarification.originalQuestion.length > 50 ? '...' : ''}"`
      : '';

    bar.innerHTML = `
      <div class="context-bar-content">
        <span class="context-bar-icon">ðŸ“</span>
        <span class="context-bar-text">Esperando distancia para:${questionSnippet}</span>
      </div>
      <button type="button" class="btn-cancel-clarification" id="btnCancelClarification" title="Cancelar aclaraciÃ³n y hacer otra consulta">
        âœ• Cancelar
      </button>
    `;

    const cancelBtn = bar.querySelector('#btnCancelClarification');
    if (cancelBtn) {
      cancelBtn.addEventListener('click', () => {
        clearPendingClarification(true);
        appendSystemNotice('AclaraciÃ³n cancelada por el usuario. Puedes formular una nueva consulta.');
        if (queryInput) queryInput.focus();
      });
    }
  }

  function removeClarificationContextBar() {
    const bar = document.getElementById('clarificationContextBar');
    if (bar) {
      bar.remove();
    }
  }

  function appendSystemNotice(text) {
    const message = document.createElement('div');
    message.className = 'message system-notice-message';
    message.innerHTML = `
      <div class="system-notice-content">
        <span class="notice-icon">â„¹ï¸</span>
        <span>${escapeHtml(text)}</span>
      </div>
    `;
    chatMessages.appendChild(message);
    scrollToBottom();
  }

  function appendClarificationMessage(result) {
    const message = document.createElement('div');
    message.className = 'message assistant-message clarification-message';

    const promptText = result.clarificationPrompt || 'Â¿De cuÃ¡ntos metros deseas el buffer?';
    const originalSnippet = pendingClarification && pendingClarification.originalQuestion
      ? `
        <div class="clarification-original-box">
          <span class="clarification-original-label">Consulta inicial:</span>
          <p class="clarification-original-text">Â«${escapeHtml(pendingClarification.originalQuestion)}Â»</p>
        </div>
      `
      : '';

    message.innerHTML = `
      <div class="message-avatar">
        <span>ðŸ¤–</span>
      </div>

      <div class="message-content">
        <div class="message-header">
          <span class="author-name">Asistente SIG APInyc</span>
          <span class="clarification-badge">ðŸŽ¯ AclaraciÃ³n</span>
          <span class="message-time">${getCurrentTime()}</span>
        </div>

        <div class="message-body">
          <p class="clarification-prompt-text"><strong>${escapeHtml(promptText)}</strong></p>
          ${originalSnippet}

          <div class="clarification-quick-options">
            <span class="quick-options-title">Distancias sugeridas:</span>
            <div class="quick-options-chips">
              <button type="button" class="clarification-chip" data-distance="100 metros">100 m</button>
              <button type="button" class="clarification-chip" data-distance="300 metros">300 m</button>
              <button type="button" class="clarification-chip" data-distance="500 metros">500 m</button>
              <button type="button" class="clarification-chip" data-distance="1 km">1 km</button>
              <button type="button" class="clarification-chip" data-distance="2 km">2 km</button>
            </div>
          </div>

          <div class="clarification-actions-row">
            <span class="clarification-hint">Escribe la distancia en el chat o pulsa una sugerencia.</span>
            <button type="button" class="btn-text-cancel" id="btnClarificationDismiss">
              Cancelar
            </button>
          </div>
        </div>
      </div>
    `;

    chatMessages.appendChild(message);

    // Sugerencias rÃ¡pidas de distancia
    const chips = message.querySelectorAll('.clarification-chip');
    chips.forEach(chip => {
      chip.addEventListener('click', () => {
        const distance = chip.getAttribute('data-distance');
        if (distance && queryInput) {
          queryInput.value = distance;
          if (typeof chatForm.requestSubmit === 'function') {
            chatForm.requestSubmit();
          } else {
            chatForm.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
          }
        }
      });
    });

    // BotÃ³n cancelar dentro de la tarjeta
    const dismissBtn = message.querySelector('#btnClarificationDismiss');
    if (dismissBtn) {
      dismissBtn.addEventListener('click', () => {
        clearPendingClarification(true);
        appendSystemNotice('AclaraciÃ³n cancelada. Puedes formular una nueva consulta.');
        if (queryInput) queryInput.focus();
      });
    }

    scrollToBottom();
  }

  // --------------------------------------------------
  // 8. EnvÃ­o de preguntas a FastAPI (Soporta Aclaraciones)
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

      // Construir payload: si hay aclaraciÃ³n pendiente, incluir clarificationId
      const requestPayload = { question: question };
      const activeClarificationId = pendingClarification ? pendingClarification.id : null;
      if (activeClarificationId) {
        requestPayload.clarificationId = activeClarificationId;
      }

      try {
        if (!activeClarificationId && typeof getSelectedDrawingGeometry === 'function') {
          const geometry = getSelectedDrawingGeometry();
          if (geometry) requestPayload.geometry = geometry;
        }
        const response = await fetch(`${API_BASE_URL}/api/query`, {
          method: 'POST',
          credentials: 'omit',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(requestPayload)
        });

        if (response.status === 429) {
          queryInput.value = question;
        }
        const result = await response.json();

        loadingMessage.remove();

        if (!response.ok) {
          const detail = requestPayload.geometry && Array.isArray(result.detail)
            ? result.detail.map(item => item.msg).join(' ')
            : result.detail;
          throw new Error(
            detail || result.error || `Error HTTP ${response.status}`
          );
        }

        // CASO 1: El backend solicita una aclaraciÃ³n o repregunta por intento fallido
        if (result.needsClarification) {
          setPendingClarification(result, activeClarificationId ? null : question);
          appendClarificationMessage(result);
          return;
        }

        // CASO 2: Error funcional retornado por el backend
        if (!result.success) {
          const errText = result.error || 'La consulta no pudo ejecutarse.';

          // Si el error indica que se agotaron los intentos o expirÃ³ la sesiÃ³n,
          // limpiar el estado para permitir consultas nuevas
          if (activeClarificationId) {
            if (
              errText.includes('límite de intentos') ||
              errText.includes('expirado') ||
              errText.includes('no es válida')
            ) {
              clearPendingClarification(false);
            }
          }

          throw new Error(errText);
        }

        // CASO 3: Ã‰xito total de la consulta
        // Si venÃ­a de una aclaraciÃ³n, se limpia el estado en memoria
        if (activeClarificationId) {
          clearPendingClarification(false);
        }

        appendAssistantResponse(result);

        // Si la respuesta contiene informaciÃ³n espacial,
        // se dibuja el GeoJSON real en Leaflet.
        if (
          result.isSpatial &&
          result.geojson &&
          typeof addGeoJSON === 'function'
        ) {
          const layerTitle = result.question || question;
          addGeoJSON(result.geojson, layerTitle);

          const featureCount = Array.isArray(result.geojson.features)
            ? result.geojson.features.length
            : 0;

          if (featureCount > 0) {
            showToast(`${featureCount} elementos espaciales cargados`);
          } else {
            showToast('La consulta no devolviÃ³ geometrÃ­as');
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
  // 9. Mensaje del usuario
  // --------------------------------------------------

  function appendUserMessage(text) {
    const message = document.createElement('div');

    message.className = 'message user-message';

    message.innerHTML = `
      <div class="message-avatar">
        <span>ðŸ‘¤</span>
      </div>

      <div class="message-content">
        <div class="message-header">
          <span class="author-name">TÃº</span>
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
  // 10. Indicador de procesamiento
  // --------------------------------------------------

  function appendLoadingMessage() {
    const message = document.createElement('div');

    message.className = 'message assistant-message';

    message.innerHTML = `
      <div class="message-avatar">
        <span>ðŸ¤–</span>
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
  // 11. PresentaciÃ³n de resultados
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
          <span>Resultado geogrÃ¡fico procesado por PostGIS</span>
        </div>
      `
      : '';

    message.innerHTML = `
      <div class="message-avatar">
        <span>ðŸ¤–</span>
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
            ? '<p>Se alcanzÃ³ el lÃ­mite de registros mostrados.</p>'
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
  // 12. ConstrucciÃ³n de tabla HTML
  // --------------------------------------------------

  function renderResultsTable(data, columns) {
    if (!data.length) {
      return `
        <div class="table-responsive">
          <p>La consulta no devolviÃ³ registros.</p>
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
  // 13. Formato de valores de las celdas
  // --------------------------------------------------

  function formatCellValue(value) {
    if (value === null || value === undefined) {
      return 'â€”';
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
  // 14. Errores de consulta
  // --------------------------------------------------

  function appendAssistantError(errorText) {
    const message = document.createElement('div');

    message.className = 'message assistant-message';

    message.innerHTML = `
      <div class="message-avatar">
        <span>ðŸ¤–</span>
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
  // 15. Copiar SQL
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
      throw new Error('El navegador no permitiÃ³ copiar el texto.');
    }
  }

  // --------------------------------------------------
  // 16. Funciones auxiliares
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
