const { Sequelize } = require('sequelize');
require('dotenv').config();

const dbHost = process.env.DB_HOST || 'localhost';
const dbPort = parseInt(process.env.DB_PORT, 10) || 5432;
const dbName = process.env.DB_NAME || 'nyc';
const dbUser = process.env.DB_USER || 'postgres';
const dbPassword = process.env.DB_PASSWORD || 'postgres';
const queryTimeout = parseInt(process.env.DB_QUERY_TIMEOUT, 10) || 30000;

const sequelize = new Sequelize(dbName, dbUser, dbPassword, {
  host: dbHost,
  port: dbPort,
  dialect: 'postgres',
  logging: process.env.NODE_ENV === 'development' ? (msg) => console.log(`[SQL] ${msg}`) : false,
  pool: {
    max: 10,
    min: 0,
    acquire: 30000,
    idle: 10000
  },
  dialectOptions: {
    statement_timeout: queryTimeout // Timeout de 30 segundos a nivel de sesión PostgreSQL
  }
});

/**
 * Verifica la conectividad con la base de datos PostgreSQL / PostGIS
 * @returns {Promise<boolean>}
 */
async function testConnection() {
  try {
    await sequelize.authenticate();
    console.log(`[Database] Conectado exitosamente a PostgreSQL: ${dbName}@${dbHost}:${dbPort}`);
    return true;
  } catch (error) {
    console.error(`[Database Error] No se pudo conectar a la base de datos: ${error.message}`);
    return false;
  }
}

module.exports = {
  sequelize,
  testConnection
};
