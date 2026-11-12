const { sequelize } = require('../config/database');

const SubwayStation = require('./SubwayStation')(sequelize);
const Neighborhood = require('./Neighborhood')(sequelize);
const Street = require('./Street')(sequelize);
const CensusBlock = require('./CensusBlock')(sequelize);
const Homicide = require('./Homicide')(sequelize);

/**
 * Metadatos descriptivos de las 5 tablas espaciales del dataset de NYC.
 * Utilizado por el endpoint GET /api/tables y como contexto para Gemini.
 */
const tablesMetadata = [
  {
    tableName: 'nyc_subway_stations',
    description: 'Estaciones de metro de la ciudad de Nueva York con líneas y rutas',
    geometryType: 'Point',
    srid: 26918,
    columns: [
      { name: 'gid', type: 'integer', description: 'Identificador único' },
      { name: 'name', type: 'varchar', description: 'Nombre de la estación' },
      { name: 'borough', type: 'varchar', description: 'Distrito / Municipio (e.g., Manhattan, Brooklyn)' },
      { name: 'routes', type: 'varchar', description: 'Líneas de metro que pasan por la estación (e.g., N,Q,R)' },
      { name: 'geom', type: 'geometry(Point, 26918)', description: 'Geometría del punto de la estación' }
    ]
  },
  {
    tableName: 'nyc_neighborhoods',
    description: 'Barrios oficiales y vecindarios de la ciudad de Nueva York',
    geometryType: 'MultiPolygon',
    srid: 26918,
    columns: [
      { name: 'gid', type: 'integer', description: 'Identificador único' },
      { name: 'name', type: 'varchar', description: 'Nombre del barrio' },
      { name: 'boroname', type: 'varchar', description: 'Nombre del distrito (e.g., Queens, Staten Island)' },
      { name: 'geom', type: 'geometry(MultiPolygon, 26918)', description: 'Polígonos delimitadores del barrio' }
    ]
  },
  {
    tableName: 'nyc_streets',
    description: 'Ejes viales, calles y avenidas de la ciudad de Nueva York',
    geometryType: 'MultiLineString',
    srid: 26918,
    columns: [
      { name: 'gid', type: 'integer', description: 'Identificador único' },
      { name: 'name', type: 'varchar', description: 'Nombre de la calle o avenida' },
      { name: 'type', type: 'varchar', description: 'Tipo de vía (e.g., residential, primary, secondary)' },
      { name: 'geom', type: 'geometry(MultiLineString, 26918)', description: 'Líneas que representan el trazo vial' }
    ]
  },
  {
    tableName: 'nyc_census_blocks',
    description: 'Bloques censales con datos poblacionales de Nueva York',
    geometryType: 'MultiPolygon',
    srid: 26918,
    columns: [
      { name: 'gid', type: 'integer', description: 'Identificador único' },
      { name: 'blkid', type: 'varchar', description: 'Identificador del bloque censal' },
      { name: 'popn_total', type: 'double precision', description: 'Población total del bloque' },
      { name: 'boroname', type: 'varchar', description: 'Nombre del distrito' },
      { name: 'geom', type: 'geometry(MultiPolygon, 26918)', description: 'Polígono del bloque censal' }
    ]
  },
  {
    tableName: 'nyc_homicides',
    description: 'Registros de incidentes de homicidios en Nueva York',
    geometryType: 'Point',
    srid: 26918,
    columns: [
      { name: 'gid', type: 'integer', description: 'Identificador único' },
      { name: 'incident_d', type: 'date', description: 'Fecha del incidente' },
      { name: 'borough', type: 'varchar', description: 'Distrito donde ocurrió el hecho' },
      { name: 'weapon', type: 'varchar', description: 'Tipo de arma utilizada' },
      { name: 'geom', type: 'geometry(Point, 26918)', description: 'Punto de localización geográfica del incidente' }
    ]
  }
];

function getTablesMetadata() {
  return tablesMetadata;
}

module.exports = {
  sequelize,
  SubwayStation,
  Neighborhood,
  Street,
  CensusBlock,
  Homicide,
  getTablesMetadata
};
