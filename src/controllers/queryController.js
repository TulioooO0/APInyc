const { Pool } = require('pg');
const { translateToSQL } = require('../services/groqService');
require('dotenv').config();

const pool = new Pool({
    host: process.env.DB_HOST || 'localhost',
    port: parseInt(process.env.DB_PORT, 10) || 5432,
    database: process.env.DB_NAME || 'nyc',
    user: process.env.DB_USER || 'postgres',
    password: process.env.DB_PASSWORD,
    statement_timeout: parseInt(process.env.DB_QUERY_TIMEOUT, 10) || 10000
});

// Consulta individual
async function processQuery(req, res) {
    const { question } = req.body;

    try {
        console.log(`[API] Pregunta recibida: "${question}"`);

        const translation = await translateToSQL(question);
        const sqlQuery = typeof translation === 'object' && translation !== null ? translation.sql : translation;
        const modelUsed = (typeof translation === 'object' && translation.model) ? translation.model : (process.env.GROQ_MODEL || 'llama-3.3-70b-versatile');

        console.log(`[Groq] SQL a ejecutar en PostgreSQL:\n${sqlQuery}`);

        const dbResult = await pool.query(sqlQuery);

        return res.status(200).json({
            success: true,
            question: question,
            sql: sqlQuery,
            modelUsed: modelUsed,
            rowCount: dbResult.rowCount,
            data: dbResult.rows
        });
    } catch (error) {
        console.error('[ErrorController]', error.message);
        return res.status(500).json({
            success: false,
            error: error.message
        });
    }
}

// Consulta por lotes (Batch)
async function handleBatchQuery(req, res) {
    const { questions } = req.body;
    const results = [];

    try {
        for (const question of questions) {
            try {
                const translation = await translateToSQL(question);
                const sqlQuery = typeof translation === 'object' && translation !== null ? translation.sql : translation;
                const dbResult = await pool.query(sqlQuery);
                results.push({
                    question,
                    success: true,
                    sql: sqlQuery,
                    rowCount: dbResult.rowCount,
                    data: dbResult.rows
                });
            } catch (err) {
                results.push({
                    question,
                    success: false,
                    error: err.message
                });
            }
        }

        return res.status(200).json({
            success: true,
            total: questions.length,
            results
        });
    } catch (error) {
        return res.status(500).json({ success: false, error: error.message });
    }
}

// Obtener tablas espaciales disponibles
async function getTables(req, res) {
    try {
        const query = `
            SELECT f_table_name AS table_name, f_geometry_column AS geom_column, srid, type 
            FROM geometry_columns 
            WHERE f_table_schema = 'public';
        `;
        const dbResult = await pool.query(query);
        return res.status(200).json({ success: true, tables: dbResult.rows });
    } catch (error) {
        return res.status(500).json({ success: false, error: error.message });
    }
}

// Verificación de estado de salud del servidor y la BD
async function healthCheck(req, res) {
    try {
        await pool.query('SELECT 1');
        return res.status(200).json({
            status: 'OK',
            database: 'Connected',
            groq: {
                model: process.env.GROQ_MODEL || 'llama-3.3-70b-versatile',
                configured: Boolean(process.env.GROQ_API_KEY && process.env.GROQ_API_KEY !== 'tu_api_key_aqui')
            },
            timestamp: new Date().toISOString()
        });
    } catch (error) {
        return res.status(500).json({
            status: 'ERROR',
            database: 'Disconnected',
            error: error.message
        });
    }
}

module.exports = {
    processQuery,
    handleBatchQuery,
    getTables,
    healthCheck,
    pool
};