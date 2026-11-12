const express = require('express');
const cors = require('cors');
const path = require('path');
const YAML = require('yamljs');
const swaggerUi = require('swagger-ui-express');
require('dotenv').config();

const { sequelize, testConnection } = require('./config/database');
const queryRoutes = require('./routes/queryRoutes');
const { healthCheck } = require('./controllers/queryController');

const app = express();
const PORT = parseInt(process.env.PORT, 10) || 3000;

// ============================================================================
// Middlewares Globales
// ============================================================================
app.use(cors());
app.use(express.json({ limit: '1mb' }));
app.use(express.urlencoded({ extended: true }));

// Middleware simple de logging de peticiones
app.use((req, res, next) => {
  const start = Date.now();
  res.on('finish', () => {
    const duration = Date.now() - start;
    if (process.env.NODE_ENV !== 'test') {
      console.log(`[HTTP] ${req.method} ${req.originalUrl} -> ${res.statusCode} (${duration}ms)`);
    }
  });
  next();
});

// ============================================================================
// Documentación Swagger OpenAPI 3.0
// ============================================================================
try {
  const swaggerDocument = YAML.load(path.join(__dirname, '../swagger.yaml'));
  app.use('/api/docs', swaggerUi.serve, swaggerUi.setup(swaggerDocument, {
    customSiteTitle: 'NYC PostGIS API Docs',
    customCss: '.swagger-ui .topbar { display: none }'
  }));

  // Redirección conveniente de /docs a /api/docs
  app.get('/docs', (req, res) => res.redirect('/api/docs'));
} catch (error) {
  console.warn(`[Swagger Warning] No se pudo cargar swagger.yaml: ${error.message}`);
}

// ============================================================================
// Rutas de la Aplicación
// ============================================================================

// Endpoint de salud en la raíz
app.get('/health', healthCheck);

// Rutas principales de la API (/api/query, /api/query/batch, /api/tables, /api/health)
app.use('/api', queryRoutes);

// Ruta base informativa
app.get('/', (req, res) => {
  res.status(200).json({
    message: 'Bienvenido a la API de Consultas PostGIS en Lenguaje Natural (NYC Dataset)',
    version: '1.0.0',
    documentation: '/api/docs',
    health: '/health',
    endpoints: {
      query: 'POST /api/query',
      batch: 'POST /api/query/batch',
      tables: 'GET /api/tables'
    }
  });
});

// ============================================================================
// Manejo de Errores 404 y 500
// ============================================================================

// Manejador de rutas no encontradas (404)
app.use((req, res) => {
  res.status(404).json({
    success: false,
    error: 'Ruta no encontrada',
    path: req.originalUrl,
    available_docs: '/api/docs'
  });
});

// Manejador global de errores internos (500)
app.use((err, req, res, next) => {
  console.error('[Error no controlado]', err);
  res.status(500).json({
    success: false,
    error: 'Error interno del servidor',
    message: process.env.NODE_ENV === 'production' ? 'Ocurrió un error inesperado.' : err.message
  });
});

// ============================================================================
// Inicialización del Servidor y Graceful Shutdown
// ============================================================================

let server = null;

async function startServer() {
  // Probar conexión a PostgreSQL / PostGIS
  console.log('[Init] Verificando conexión a PostgreSQL / PostGIS...');
  const dbConnected = await testConnection();

  if (!dbConnected) {
    console.warn('[Init Warning] La base de datos no está disponible actualmente. El servidor iniciará de todos modos para permitir healthchecks y documentación.');
  }

  server = app.listen(PORT, '0.0.0.0', () => {
    console.log('===============================================================');
    console.log(`  APInyc PostGIS Gemini escuchando en el puerto ${PORT}`);
    console.log(`  Entorno: ${process.env.NODE_ENV || 'development'}`);
    console.log(`  Documentación Swagger: http://localhost:${PORT}/api/docs`);
    console.log(`  Endpoint de Salud:     http://localhost:${PORT}/health`);
    console.log(`  Endpoint Principal:    http://localhost:${PORT}/api/query`);
    console.log('===============================================================');
  });
}

/**
 * Cierre seguro del servidor ante señales de terminación del sistema (VM o Docker)
 * @param {string} signal
 */
async function gracefulShutdown(signal) {
  console.log(`\n[Shutdown] Recibida señal ${signal}. Cerrando servidor de forma segura...`);

  if (server) {
    server.close(async () => {
      console.log('[Shutdown] Conexiones HTTP entrantes detenidas.');
      try {
        await sequelize.close();
        console.log('[Shutdown] Conexiones de base de datos cerradas.');
      } catch (err) {
        console.error('[Shutdown Error] Error al cerrar Sequelize:', err.message);
      }
      console.log('[Shutdown] Proceso finalizado correctamente.');
      process.exit(0);
    });

    // Forzar salida si tarda más de 10 segundos
    setTimeout(() => {
      console.error('[Shutdown Timeout] Forzando salida tras 10 segundos.');
      process.exit(1);
    }, 10000);
  } else {
    process.exit(0);
  }
}

process.on('SIGINT', () => gracefulShutdown('SIGINT'));
process.on('SIGTERM', () => gracefulShutdown('SIGTERM'));

// Iniciar servidor
if (process.env.NODE_ENV !== 'test') {
  startServer();
}

module.exports = { app, startServer };
