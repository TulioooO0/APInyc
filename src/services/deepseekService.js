const OpenAI = require('openai');
require('dotenv').config();

const DEEPSEEK_BASE_URL = 'https://api.deepseek.com/v1';

/**
 * Palabras clave prohibidas para garantizar seguridad (solo lectura)
 */
const FORBIDDEN_SQL_KEYWORDS = [
  /\bDROP\b/i,
  /\bDELETE\b/i,
  /\bUPDATE\b/i,
  /\bINSERT\b/i,
  /\bALTER\b/i,
  /\bTRUNCATE\b/i,
  /\bCREATE\b/i,
  /\bREPLACE\b/i,
  /\bGRANT\b/i,
  /\bREVOKE\b/i,
  /\bEXEC\b/i,
  /\bEXECUTE\b/i,
  /\bCALL\b/i,
  /\bCOPY\b/i,
  /\bINTO\s+OUTFILE\b/i,
  /\bPG_SLEEP\b/i,
  /\bSHUTDOWN\b/i
];

/**
 * Limpia el texto recibido de DeepSeek eliminando bloques markdown y caracteres extra
 * @param {string} rawText
 * @returns {string}
 */
function cleanSQL(rawText) {
  if (!rawText || typeof rawText !== 'string') {
    return '';
  }

  let cleaned = rawText.trim();

  // Remover bloques de código markdown ```sql ... ``` o ``` ... ```
  cleaned = cleaned.replace(/^```(?:sql)?\s*/i, '');
  cleaned = cleaned.replace(/\s*```$/i, '');
  cleaned = cleaned.trim();

  // Si aún quedaron bloques de código internos
  const matchCodeBlock = cleaned.match(/```(?:sql)?([\s\S]*?)```/i);
  if (matchCodeBlock && matchCodeBlock[1]) {
    cleaned = matchCodeBlock[1].trim();
  }

  // Si DeepSeek incluyó texto antes de la sentencia SELECT o WITH, extraer a partir del inicio de la query
  const selectIndex = cleaned.search(/\b(SELECT|WITH)\b/i);
  if (selectIndex > 0) {
    cleaned = cleaned.substring(selectIndex).trim();
  }

  // Remover punto y coma final para evitar conflictos
  cleaned = cleaned.replace(/;+\s*$/, '').trim();

  return cleaned;
}

/**
 * Valida que la sentencia SQL sea segura y de solo lectura
 * @param {string} sql
 * @returns {{ isValid: boolean, error?: string }}
 */
function validateSQL(sql) {
  if (!sql || typeof sql !== 'string' || sql.trim().length === 0) {
    return { isValid: false, error: 'La consulta SQL generada está vacía.' };
  }

  const trimmed = sql.trim();

  // Debe comenzar estrictamente con SELECT o WITH
  if (!/^SELECT\b/i.test(trimmed) && !/^WITH\b/i.test(trimmed)) {
    return {
      isValid: false,
      error: 'La consulta generada no es una sentencia SELECT o CTE permitida.'
    };
  }

  // Prevenir inyecciones con múltiples consultas separadas por ';'
  if (trimmed.includes(';')) {
    return {
      isValid: false,
      error: 'No se permiten consultas múltiples encadenadas con punto y coma (;).'
    };
  }

  // Verificar palabras clave prohibidas
  for (const regex of FORBIDDEN_SQL_KEYWORDS) {
    if (regex.test(trimmed)) {
      return {
        isValid: false,
        error: `Operación SQL no permitida detectada (${regex.source.replace(/\\b/g, '')}). Solo se permiten consultas de lectura.`
      };
    }
  }

  return { isValid: true };
}

/**
 * Crea e inicializa el cliente OpenAI configurado para DeepSeek
 * @returns {OpenAI}
 */
function getDeepSeekClient() {
  const apiKey = process.env.DEEPSEEK_API_KEY;
  if (!apiKey || apiKey === 'tu_api_key_aqui') {
    throw new Error('DEEPSEEK_API_KEY no está configurada o contiene el valor por defecto en el archivo .env.');
  }

  return new OpenAI({
    apiKey: apiKey,
    baseURL: DEEPSEEK_BASE_URL,
    timeout: 30000 // Timeout de 30 segundos
  });
}

/**
 * Traduce una pregunta en lenguaje natural a SQL PostGIS usando DeepSeek
 * @param {string} question Pregunta en lenguaje natural
 * @returns {Promise<string>} SQL generado
 */
async function translateToSQL(question) {
  if (!question || typeof question !== 'string' || question.trim().length === 0) {
    throw new Error('La pregunta no puede estar vacía.');
  }

  const client = getDeepSeekClient();
  const modelName = process.env.DEEPSEEK_MODEL || 'deepseek-v4-flash';

  const prompt = `Eres un experto en SQL con PostGIS. Convierte esta pregunta en SQL.

TABLAS:
- nyc_subway_stations (gid, name, borough, routes, geom:Point)
- nyc_neighborhoods (gid, name, boroname, geom:MultiPolygon)
- nyc_homicides (gid, incident_d, borough, weapon, geom:Point)

SRID 26918. Usa ST_AsGeoJSON(geom) para geometrías.

Pregunta: ${question.trim()}
SQL:`;

  try {
    const response = await client.chat.completions.create({
      model: modelName,
      messages: [
        {
          role: 'system',
          content: 'Eres un experto en SQL con PostGIS. Devuelve ÚNICAMENTE la sentencia SQL ejecutable (SELECT o WITH), sin markdown, explicaciones ni texto conversacional adicional.'
        },
        {
          role: 'user',
          content: prompt
        }
      ],
      temperature: 0.1,
      max_tokens: 1024
    });

    const choice = response.choices && response.choices[0];
    const rawText = choice && choice.message ? choice.message.content : '';

    const sqlCleaned = cleanSQL(rawText);

    if (!sqlCleaned) {
      throw new Error('DeepSeek no generó ninguna consulta SQL para la pregunta proporcionada.');
    }

    // Validación de seguridad
    const validation = validateSQL(sqlCleaned);
    if (!validation.isValid) {
      throw new Error(`Consulta rechazada por seguridad: ${validation.error}`);
    }

    return sqlCleaned;
  } catch (error) {
    // Manejo de errores específicos de API Key, timeout y conexión
    if (error.status === 401 || (error.message && error.message.includes('401'))) {
      throw new Error('Error de autenticación con DeepSeek: DEEPSEEK_API_KEY no es válida.');
    }
    if (error.code === 'ETIMEDOUT' || error.name === 'APIConnectionTimeoutError' || (error.message && error.message.includes('timeout'))) {
      throw new Error('Timeout de 30 segundos excedido al consultar DeepSeek API.');
    }
    if (error.status === 429) {
      throw new Error('Se ha superado el límite de cuota o tasa de peticiones en DeepSeek API.');
    }
    if (error.code === 'ENOTFOUND' || error.code === 'ECONNREFUSED') {
      throw new Error(`No se pudo conectar con el endpoint de DeepSeek (${DEEPSEEK_BASE_URL}). Revisa tu conexión a internet o configuración de red.`);
    }

    throw error;
  }
}

module.exports = {
  translateToSQL,
  cleanSQL,
  validateSQL,
  DEEPSEEK_BASE_URL
};
