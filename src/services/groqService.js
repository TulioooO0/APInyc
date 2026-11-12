const OpenAI = require('openai');
require('dotenv').config();

// Configuración de Groq
// Obtén tu API Key gratis en: https://console.groq.com/keys
const GROQ_BASE_URL = 'https://api.groq.com/openai/v1';
const DEFAULT_MODEL = 'openai/gpt-oss-120b';

function getGroqClient() {
  const apiKey = process.env.GROQ_API_KEY;
  if (!apiKey || apiKey === 'tu_api_key_aqui') {
    throw new Error('GROQ_API_KEY no está configurada en el archivo .env. Obtén tu clave gratis en https://console.groq.com/keys');
  }
  return new OpenAI({
    apiKey: apiKey,
    baseURL: GROQ_BASE_URL,
    timeout: 30000 // 30 segundos
  });
}

/**
 * Limpia el texto eliminando etiquetas <think>, bloques de markdown y comentarios
 * @param {string} rawText
 * @returns {string}
 */
function cleanSQL(rawText) {
  if (!rawText || typeof rawText !== 'string') return '';

  let cleaned = rawText.trim();

  // 1. Eliminar etiquetas de razonamiento <think>...</think> o <thought>...</thought>
  cleaned = cleaned.replace(/<(think|thought)>[\s\S]*?<\/\1>/gi, '').trim();
  cleaned = cleaned.replace(/<(think|thought)>[\s\S]*/gi, '').trim();

  // 2. Eliminar bloques markdown ```sql ... ```
  cleaned = cleaned.replace(/^```(?:sql)?\s*/i, '');
  cleaned = cleaned.replace(/\s*```$/i, '');
  cleaned = cleaned.trim();

  const matchCodeBlock = cleaned.match(/```(?:sql)?([\s\S]*?)```/i);
  if (matchCodeBlock && matchCodeBlock[1]) {
    cleaned = matchCodeBlock[1].trim();
  }

  // 3. Extraer a partir de SELECT o WITH si el modelo agregó texto explicativo antes
  const selectIndex = cleaned.search(/\b(SELECT|WITH)\b/i);
  if (selectIndex > 0) {
    cleaned = cleaned.substring(selectIndex).trim();
  }

  // 4. Remover punto y coma final
  cleaned = cleaned.replace(/;+\s*$/, '').trim();

  return cleaned;
}

/**
 * Traduce una pregunta en lenguaje natural a SQL usando Groq
 */
async function translateToSQL(question) {
  if (!question || typeof question !== 'string' || question.trim().length === 0) {
    throw new Error('La pregunta no puede estar vacía.');
  }

  const client = getGroqClient();
  const modelName = process.env.GROQ_MODEL || DEFAULT_MODEL;

  console.log('[Groq] Procesando pregunta:', question);

  const prompt = `Eres un experto en SQL con PostGIS. Convierte esta pregunta en SQL.

TABLAS:
- nyc_subway_stations (gid, name, borough, routes, geom:Point, SRID 26918)
- nyc_neighborhoods (gid, name, boroname, geom:MultiPolygon, SRID 26918)
- nyc_homicides (gid, incident_d, borough, weapon, geom:Point, SRID 26918)

REGLAS:
- SRID 26918, distancias en METROS
- Usa ST_AsGeoJSON(geom) para geometrías
- Solo SELECT, sin explicaciones
- Limita a 100 resultados

Pregunta: ${question.trim()}

SQL:`;

  try {
    const response = await client.chat.completions.create({
      model: modelName,
      messages: [
        {
          role: 'system',
          content: 'Eres un experto en SQL con PostGIS. Devuelve ÚNICAMENTE la sentencia SQL ejecutable (SELECT o WITH), sin etiquetas como <think>, sin markdown, explicaciones ni texto adicional.'
        },
        {
          role: 'user',
          content: prompt
        }
      ],
      temperature: 0.1,
      max_tokens: 500
    });

    const rawText = response.choices && response.choices[0] && response.choices[0].message
      ? response.choices[0].message.content
      : '';

    const sql = cleanSQL(rawText);

    if (!sql || (!sql.toUpperCase().startsWith('SELECT') && !sql.toUpperCase().startsWith('WITH'))) {
      throw new Error(`El modelo no generó una consulta SQL ejecutable. Respuesta: ${rawText.substring(0, 100)}`);
    }

    console.log('[Groq] SQL generado:', sql);
    return { sql, model: modelName };

  } catch (error) {
    console.error('[Groq] Error:', error.message);
    if (error.status === 401) {
      throw new Error('Error de autenticación con Groq: GROQ_API_KEY no es válida. Obtén tu clave en https://console.groq.com/keys');
    }
    throw new Error(`Error con Groq: ${error.message}`);
  }
}

module.exports = { translateToSQL, cleanSQL };
