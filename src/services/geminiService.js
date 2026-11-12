const { GoogleGenerativeAI } = require('@google/generative-ai');
require('dotenv').config();

/**
 * System Prompt especializado en PostgreSQL 16 + PostGIS para NYC (SRID 26918)
 */
const POSTGIS_SYSTEM_INSTRUCTION = `
Eres un experto analista de bases de datos geoespaciales especializado en PostgreSQL 16 y PostGIS.
Tu único objetivo es traducir preguntas en lenguaje natural (español o inglés) a consultas SQL válidas, eficientes y seguras.

ESQUEMA DE TABLAS DISPONIBLES EN LA BASE DE DATOS "nyc" (SRID: 26918 - Unidades en METROS):
1. nyc_subway_stations:
   - gid: integer (PK)
   - name: varchar (nombre de la estación, e.g., 'Times Sq - 42nd St')
   - borough: varchar (distrito: 'Manhattan', 'Brooklyn', 'Queens', 'The Bronx', 'Staten Island')
   - routes: varchar (líneas de metro)
   - geom: geometry(Point, 26918)

2. nyc_neighborhoods:
   - gid: integer (PK)
   - name: varchar (nombre del barrio)
   - boroname: varchar (distrito)
   - geom: geometry(MultiPolygon, 26918)

3. nyc_streets:
   - gid: integer (PK)
   - name: varchar (nombre de la calle)
   - type: varchar (tipo de vía)
   - geom: geometry(MultiLineString, 26918)

4. nyc_census_blocks:
   - gid: integer (PK)
   - blkid: varchar (código de bloque censal)
   - popn_total: double precision (población total)
   - boroname: varchar (distrito)
   - geom: geometry(MultiPolygon, 26918)

5. nyc_homicides:
   - gid: integer (PK)
   - incident_d: date (fecha del incidente)
   - borough: varchar (distrito)
   - weapon: varchar (arma)
   - geom: geometry(Point, 26918)

REGLAS ESPACIALES Y DE POSTGIS:
- SRID 26918 (NAD83 / UTM zone 18N). Distancias en METROS.
- ST_DWithin(a.geom, b.geom, distancia_metros) para búsquedas de proximidad.
- ST_Distance(a.geom, b.geom) para calcular distancias.
- ST_Contains(poligono.geom, punto.geom) o ST_Within(punto.geom, poligono.geom) para contención.
- ST_Intersects(a.geom, b.geom) para intersecciones.
- Si incluyes geometrías en el SELECT, usa ST_AsGeoJSON(geom) AS geojson.
- Usa ILIKE con comodines % para comparaciones de texto de nombres (e.g., name ILIKE '%Brooklyn%').

REGLAS DE SEGURIDAD:
- Genera ÚNICAMENTE consultas SELECT o WITH.
- NUNCA uses INSERT, UPDATE, DELETE, DROP, ALTER, TRUNCATE, CREATE.
- Responde SOLO con la consulta SQL, sin explicaciones adicionales.
`;

const FORBIDDEN_SQL_KEYWORDS = [
    /\bDROP\b/i, /\bDELETE\b/i, /\bUPDATE\b/i, /\bINSERT\b/i,
    /\bALTER\b/i, /\bTRUNCATE\b/i, /\bCREATE\b/i, /\bREPLACE\b/i,
    /\bGRANT\b/i, /\bREVOKE\b/i, /\bEXEC\b/i, /\bEXECUTE\b/i,
    /\bCALL\b/i, /\bCOPY\b/i, /\bINTO\s+OUTFILE\b/i, /\bPG_SLEEP\b/i,
    /\bSHUTDOWN\b/i
];

function cleanSQL(rawText) {
    if (!rawText || typeof rawText !== 'string') return '';

    let cleaned = rawText.trim();
    cleaned = cleaned.replace(/^```(?:sql)?\s*/i, '');
    cleaned = cleaned.replace(/\s*```$/i, '');
    cleaned = cleaned.trim();

    const matchCodeBlock = cleaned.match(/```(?:sql)?([\s\S]*?)```/i);
    if (matchCodeBlock && matchCodeBlock[1]) {
        cleaned = matchCodeBlock[1].trim();
    }

    const selectIndex = cleaned.search(/\b(SELECT|WITH)\b/i);
    if (selectIndex > 0) {
        cleaned = cleaned.substring(selectIndex).trim();
    }

    cleaned = cleaned.replace(/;+\s*$/, '').trim();
    return cleaned;
}

function validateSQL(sql) {
    if (!sql || typeof sql !== 'string' || sql.trim().length === 0) {
        return { isValid: false, error: 'La consulta SQL generada está vacía.' };
    }

    const trimmed = sql.trim();

    if (!/^SELECT\b/i.test(trimmed) && !/^WITH\b/i.test(trimmed)) {
        return { isValid: false, error: 'La consulta no es una sentencia SELECT o CTE permitida.' };
    }

    if (trimmed.includes(';')) {
        return { isValid: false, error: 'No se permiten consultas múltiples encadenadas.' };
    }

    for (const regex of FORBIDDEN_SQL_KEYWORDS) {
        if (regex.test(trimmed)) {
            return { isValid: false, error: 'Operación SQL no permitida detectada. Solo se permiten consultas de lectura.' };
        }
    }

    return { isValid: true };
}

/**
 * Traduce lenguaje natural a SQL PostGIS usando Gemini
 */
async function translateToSQL(question) {
    if (!question || typeof question !== 'string' || question.trim().length === 0) {
        throw new Error('La pregunta no puede estar vacía.');
    }

    const apiKey = process.env.GEMINI_API_KEY;
    if (!apiKey) {
        throw new Error('GEMINI_API_KEY no está configurada en el archivo .env.');
    }

    const currentModelName = process.env.GEMINI_MODEL || 'gemini-1.5-flash';

    try {
        const genAI = new GoogleGenerativeAI(apiKey);
        const model = genAI.getGenerativeModel({
            model: currentModelName,
            generationConfig: {
                temperature: 0.1,
                maxOutputTokens: 2048
            },
            systemInstruction: POSTGIS_SYSTEM_INSTRUCTION
        });

        const userPrompt = `Pregunta del usuario: "${question.trim()}"\nGenera la consulta SQL PostGIS correspondiente:`;

        const result = await model.generateContent(userPrompt);
        const response = await result.response;
        const rawText = response.text();

        const sqlCleaned = cleanSQL(rawText);

        if (!sqlCleaned) {
            throw new Error('Gemini no generó ninguna consulta SQL.');
        }

        const validation = validateSQL(sqlCleaned);
        if (!validation.isValid) {
            throw new Error(`Consulta rechazada por seguridad: ${validation.error}`);
        }

        return {
            sql: sqlCleaned,
            model: currentModelName
        };
    } catch (error) {
        if (error.message.includes('API_KEY_INVALID') || error.status === 400) {
            throw new Error(`Error de autenticación con la API Key de Gemini: ${error.message}`);
        }
        if (error.status === 429) {
            throw new Error('Se ha superado el límite de peticiones gratuitas de Gemini API.');
        }
        throw error;
    }
}

module.exports = {
    translateToSQL,
    cleanSQL,
    validateSQL,
    POSTGIS_SYSTEM_INSTRUCTION
};