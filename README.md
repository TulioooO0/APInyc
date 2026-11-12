# API PostGIS en Lenguaje Natural con Gemini API (NYC Dataset)

Sistema backend desarrollado en **Node.js**, **Express**, **Sequelize** y **PostGIS**, que permite consultar una base de datos geoespacial de la ciudad de Nueva York utilizando preguntas en lenguaje natural (español e inglés), traducidas en tiempo real por el modelo **`gemini-2.0-flash-exp`** de Google Gemini.

Diseñado con arquitectura contenerizada en **Docker** para ejecutarse de forma ágil y confiable en máquinas virtuales (Linux/Windows) y proveer datos espaciales y GeoJSON a aplicaciones móviles.

---

## Tabla de Contenidos
1. [Arquitectura del Sistema](#arquitectura-del-sistema)
2. [Esquema de Tablas y PostGIS](#esquema-de-tablas-y-postgis)
3. [Requisitos Previos](#requisitos-previos)
4. [Instalación y Despliegue en la Máquina Virtual](#instalación-y-despliegue-en-la-máquina-virtual)
   - [Opción A: Despliegue con Docker Compose (Recomendado)](#opción-a-despliegue-con-docker-compose-recomendado)
   - [Opción B: Despliegue con Node.js Nativo](#opción-b-despliegue-con-nodejs-nativo)
5. [Variables de Entorno (.env)](#variables-de-entorno-env)
6. [Funcionamiento del Motor de Traducción](#funcionamiento-del-motor-de-traducción)
   - [System Prompt Especializado](#system-prompt-especializado)
   - [Limpieza y Sanitización](#limpieza-y-sanitización)
   - [Filtro de Seguridad SQL (Solo Lectura)](#filtro-de-seguridad-sql-solo-lectura)
7. [Documentación de Endpoints y Ejemplos con `curl`](#documentación-de-endpoints-y-ejemplos-con-curl)
   - [1. GET /health](#1-get-health)
   - [2. GET /api/tables](#2-get-apitables)
   - [3. POST /api/query](#3-post-apiquery)
   - [4. POST /api/query/batch](#4-post-apiquerybatch)
   - [5. GET /api/docs (Swagger UI)](#5-get-apidocs-swagger-ui)
8. [Guía de Integración para Aplicaciones Móviles](#guía-de-integración-para-aplicaciones-móviles)
   - [Flujo de Comunicación](#flujo-de-comunicación)
   - [Ejemplo en Flutter (Dart)](#ejemplo-en-flutter-dart)
   - [Ejemplo en React Native (TypeScript)](#ejemplo-en-react-native-typescript)
   - [Renderizado de Geometrías y Mapas](#renderizado-de-geometrías-y-mapas)
9. [Solución de Problemas Frecuentes (Troubleshooting)](#solución-de-problemas-frecuentes-troubleshooting)

---

## Arquitectura del Sistema

```
  ┌─────────────────────────────────────────────────────────┐
  │                 App Móvil (Flutter / React Native)       │
  └────────────────────────────┬────────────────────────────┘
                               │ HTTP POST /api/query { question }
                               ▼
  ┌─────────────────────────────────────────────────────────┐
  │               Servidor Express (Puerto 3000)            │
  │  - Rate Limiter (100 req/min)                           │
  │  - Middleware de Validación y Sanitización              │
  │  - Swagger OpenAPI 3.0 (/api/docs)                      │
  └──────────────┬───────────────────────────┬──────────────┘
                 │ 1. Prompt especializado   │ 3. Ejecución segura
                 │    + Esquema PostGIS      │    (Timeout 30s)
                 ▼                           ▼
  ┌──────────────────────────────┐   ┌──────────────────────────────┐
  │      Google Gemini API       │   │   PostgreSQL 16 + PostGIS    │
  │    (gemini-2.0-flash-exp)    │   │      Base de datos: nyc      │
  │  Traducción a SQL Espacial   │   │         SRID: 26918          │
  └──────────────┬───────────────┘   └──────────────┬───────────────┘
                 │ 2. SQL generado                  │ 4. Filas / GeoJSON
                 ▼                                  ▼
  ┌─────────────────────────────────────────────────────────┐
  │      Filtro de Seguridad (Lectura estricta / Anti-DDL)   │
  └─────────────────────────────────────────────────────────┘
```

---

## Esquema de Tablas y PostGIS

La base de datos `nyc` cuenta con 5 capas espaciales oficiales proyectadas en **SRID 26918** (*NAD83 / UTM zone 18N*). Las unidades de medida y distancias están en **METROS**:

| Tabla | Geometría | SRID | Columnas Relevantes | Descripción |
| :--- | :--- | :---: | :--- | :--- |
| **`nyc_subway_stations`** | `Point` | 26918 | `gid`, `name`, `borough`, `routes`, `geom` | Estaciones del metro de NYC y líneas que las atraviesan. |
| **`nyc_neighborhoods`** | `MultiPolygon` | 26918 | `gid`, `name`, `boroname`, `geom` | Límites poligonales de los barrios oficiales de la ciudad. |
| **`nyc_streets`** | `MultiLineString` | 26918 | `gid`, `name`, `type`, `geom` | Ejes viales, avenidas y calles de Nueva York. |
| **`nyc_census_blocks`** | `MultiPolygon` | 26918 | `gid`, `blkid`, `popn_total`, `boroname`, `geom` | Bloques censales con conteo de población total. |
| **`nyc_homicides`** | `Point` | 26918 | `gid`, `incident_d`, `borough`, `weapon`, `geom` | Registros históricos de homicidios geolocalizados y tipo de arma. |

---

## Requisitos Previos

1. **Docker y Docker Compose**:
   - Docker Engine v24+
   - Docker Compose v2+
2. **Si ejecutas sin Docker (Node local)**:
   - Node.js v18.0.0 o superior
   - Gestor de paquetes `npm` v9+
   - Acceso de red a una base de datos PostgreSQL 16 con extensión PostGIS habilitada
3. **Google Gemini API Key**:
   - Obtén una clave gratuita o comercial en [Google AI Studio](https://aistudio.google.com/).

---

## Instalación y Despliegue en la Máquina Virtual

### Opción A: Despliegue con Docker Compose (Recomendado)

Esta opción levanta automáticamente el servicio de la API y el contenedor con PostgreSQL 16 + PostGIS.

1. **Clonar o transferir el proyecto a la Máquina Virtual**:
   ```bash
   git clone <URL_DEL_REPOSITORIO> apinyc
   cd apinyc
   ```

2. **Configurar el archivo de entorno**:
   ```bash
   cp .env.example .env
   nano .env # o editar con tu editor favorito
   ```
   *Agrega tu `GEMINI_API_KEY` en el archivo `.env`.*

3. **Iniciar los servicios mediante el script de arranque**:
   ```bash
   chmod +x start.sh
   ./start.sh
   ```
   *En Windows puedes hacer doble clic o ejecutar `start.bat`.*

   O directamente con Docker Compose:
   ```bash
   docker compose up --build -d
   ```

4. **Verificar el estado de los contenedores**:
   ```bash
   docker compose ps
   docker compose logs -f api
   ```

5. **Cargar los datos de NYC (si el contenedor PostGIS es nuevo)**:
   Si necesitas cargar el dump de datos de NYC en el contenedor PostgreSQL:
   ```bash
   docker compose exec -T postgres psql -U postgres -d nyc < /ruta/al/dump_nyc.sql
   ```

---

### Opción B: Despliegue con Node.js Nativo

Si tu máquina virtual ya cuenta con PostgreSQL 16 ejecutándose en el sistema operativo anfitrión:

1. Modifica `.env` para apuntar a tu base de datos local:
   ```env
   DB_HOST=localhost # o 127.0.0.1
   DB_PORT=5432
   DB_NAME=nyc
   DB_USER=postgres
   DB_PASSWORD=tu_password_local
   GEMINI_API_KEY=AIzaSy...
   ```

2. Instala las dependencias:
   ```bash
   npm install
   ```

3. Inicia el servidor:
   ```bash
   npm start
   # O en modo desarrollo con recarga automática:
   npm run dev
   ```

---

## Variables de Entorno (.env)

| Variable | Valor por Defecto | Descripción |
| :--- | :--- | :--- |
| `DB_HOST` | `postgres` | Host de la base de datos (nombre del contenedor o IP) |
| `DB_PORT` | `5432` | Puerto de PostgreSQL |
| `DB_NAME` | `nyc` | Nombre de la base de datos espacial |
| `DB_USER` | `postgres` | Usuario de la base de datos |
| `DB_PASSWORD` | `postgres` | Contraseña de la base de datos |
| `GEMINI_API_KEY` | *(requerido)* | Llave de acceso a Google Gemini API |
| `GEMINI_MODEL` | `gemini-2.0-flash-exp` | Modelo de Gemini utilizado para la traducción |
| `PORT` | `3000` | Puerto HTTP expuesto por la API |
| `NODE_ENV` | `production` | Modo de ejecución (`production` o `development`) |
| `DB_QUERY_TIMEOUT` | `30000` | Timeout de ejecución SQL en milisegundos (30s) |
| `RATE_LIMIT_WINDOW_MS` | `60000` | Ventana de tiempo para rate limiting (1 minuto) |
| `RATE_LIMIT_MAX_REQUESTS` | `100` | Número máximo de peticiones por ventana |

---

## Funcionamiento del Motor de Traducción

El servicio `geminiService.js` implementa un flujo de tres fases para transformar lenguaje natural en resultados espaciales seguros:

### 1. System Prompt Especializado
El modelo recibe las instrucciones del esquema de datos, nombres exactos de columnas, el sistema de proyección (`SRID 26918`), unidades en metros y la equivalencia de funciones PostGIS:
- **Radio de búsqueda**: `ST_DWithin(a.geom, b.geom, metros)`
- **Contención**: `ST_Contains(poligono.geom, punto.geom)` o `ST_Within(punto.geom, poligono.geom)`
- **Intersección**: `ST_Intersects(a.geom, b.geom)`
- **Superficie y longitud**: `ST_Area()`, `ST_Length()`
- **Salida GeoJSON**: `ST_AsGeoJSON(geom) AS geojson`

### 2. Limpieza y Sanitización (`cleanSQL`)
- Elimina cualquier bloque markdown delimitador (` ```sql ... ``` `).
- Remueve texto explicativo introductorio y extrae directamente la sentencia `SELECT` o `WITH`.
- Quita puntos y comas finales para evitar composiciones de múltiples comandos.

### 3. Filtro de Seguridad SQL (`validateSQL`)
Para proteger la base de datos contra inyección SQL y consultas destructivas:
- **Solo lectura**: Exige que la consulta comience estrictamente con `SELECT` o `WITH`.
- **Anti-inyección multilínea**: Prohíbe el caracter `;` dentro del cuerpo de la consulta.
- **Lista negra de palabras clave**: Rechaza cualquier comando como `DROP`, `DELETE`, `UPDATE`, `INSERT`, `ALTER`, `TRUNCATE`, `CREATE`, `GRANT`, `REVOKE`, `EXEC`, `COPY`, `PG_SLEEP`, etc., respondiendo con código HTTP `403 Forbidden`.

---

## Documentación de Endpoints y Ejemplos con `curl`

### 1. GET /health
Diagnóstico del servidor y verificación activa de conectividad con PostgreSQL.

```bash
curl -X GET http://localhost:3000/health
```

**Respuesta (200 OK):**
```json
{
  "status": "ok",
  "service": "APInyc PostGIS Gemini",
  "timestamp": "2026-09-03T23:45:00.123Z",
  "uptime": "1h 24m 10s",
  "database": {
    "status": "connected",
    "dialect": "postgres",
    "database": "nyc",
    "host": "postgres",
    "port": 5432,
    "error": null
  },
  "gemini": {
    "model": "gemini-2.0-flash-exp",
    "configured": true
  }
}
```

---

### 2. GET /api/tables
Devuelve la lista descriptiva de las 5 tablas espaciales disponibles.

```bash
curl -X GET http://localhost:3000/api/tables
```

---

### 3. POST /api/query
Endpoint principal de consulta en lenguaje natural.

#### Ejemplo 1: Conteo de estaciones por distrito (Español)
```bash
curl -X POST http://localhost:3000/api/query \
  -H "Content-Type: application/json" \
  -d '{"question": "¿Cuántas estaciones de metro hay en Manhattan?"}'
```

**Respuesta:**
```json
{
  "success": true,
  "question": "¿Cuántas estaciones de metro hay en Manhattan?",
  "sql_generated": "SELECT COUNT(*) AS count FROM nyc_subway_stations WHERE borough = 'Manhattan'",
  "results": [
    {
      "count": 491
    }
  ],
  "execution_time": "14ms",
  "row_count": 1,
  "model": "gemini-2.0-flash-exp"
}
```

#### Ejemplo 2: Consulta espacial con radio de distancia (ST_DWithin)
```bash
curl -X POST http://localhost:3000/api/query \
  -H "Content-Type: application/json" \
  -d '{"question": "¿Cuántos homicidios ocurrieron a menos de 500 metros de la estación Times Sq - 42nd St?"}'
```

#### Ejemplo 3: Consulta en Inglés (Top 5 barrios por población)
```bash
curl -X POST http://localhost:3000/api/query \
  -H "Content-Type: application/json" \
  -d '{"question": "What are the 5 neighborhoods with the highest total population?"}'
```

#### Ejemplo 4: Intento de consulta destructiva (Bloqueo de seguridad)
```bash
curl -X POST http://localhost:3000/api/query \
  -H "Content-Type: application/json" \
  -d '{"question": "Elimina todas las estaciones de Brooklyn"}'
```

**Respuesta (403 Forbidden):**
```json
{
  "success": false,
  "question": "Elimina todas las estaciones de Brooklyn",
  "error": "Consulta rechazada por seguridad: Operación SQL no permitida detectada (DELETE). Solo se permiten consultas de lectura.",
  "execution_time": "3ms",
  "row_count": 0
}
```

---

### 4. POST /api/query/batch
Permite enviar múltiples preguntas en un solo viaje HTTP.

```bash
curl -X POST http://localhost:3000/api/query/batch \
  -H "Content-Type: application/json" \
  -d '{
    "questions": [
      "¿Cuántas estaciones de metro hay en Brooklyn?",
      "¿Cuál es el tipo de arma más común en los homicidios de Queens?",
      "¿Cuántos barrios hay en Staten Island?"
    ]
  }'
```

---

### 5. GET /api/docs (Swagger UI)
Abre en tu navegador `http://<IP_DE_LA_VM>:3000/api/docs` para interactuar con la consola de Swagger, probar los endpoints y visualizar los esquemas OpenAPI 3.0.

---

## Guía de Integración para Aplicaciones Móviles

La API está diseñada para ser consumida directamente por aplicaciones móviles desarrolladas en **Flutter**, **React Native**, **Kotlin (Android)** o **Swift (iOS)**.

### Flujo de Comunicación
1. El usuario introduce una pregunta en lenguaje natural mediante un campo de texto o reconocimiento de voz en el dispositivo.
2. La app móvil realiza una petición `POST` al endpoint `/api/query`.
3. La API responde con los datos tabulares o geometrías GeoJSON.
4. La app móvil presenta la respuesta textual o dibuja las geometrías en un mapa interactivo (Google Maps, Mapbox o MapLibre).

---

### Ejemplo en Flutter (Dart)

```dart
import 'dart:convert';
import 'package:http/http.dart' as http;

class SpatialApiService {
  // Reemplaza con la IP pública o local de tu Máquina Virtual
  static const String baseUrl = 'http://192.168.1.100:3000/api';

  Future<Map<String, dynamic>> askQuestion(String question) async {
    final uri = Uri.parse('$baseUrl/query');
    final response = await http.post(
      uri,
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'question': question}),
    );

    if (response.statusCode == 200) {
      return jsonDecode(response.body);
    } else {
      final errorBody = jsonDecode(response.body);
      throw Exception(errorBody['error'] ?? 'Error en la consulta');
    }
  }
}

// Uso en un Widget:
void executeQuery() async {
  final api = SpatialApiService();
  try {
    final data = await api.askQuestion('¿Cuántas estaciones hay en Manhattan?');
    print('SQL ejecutado: ${data['sql_generated']}');
    print('Resultados: ${data['results']}');
    print('Tiempo: ${data['execution_time']}');
  } catch (e) {
    print('Error: $e');
  }
}
```

---

### Ejemplo en React Native (TypeScript)

```typescript
interface QueryResponse {
  success: boolean;
  question: string;
  sql_generated: string;
  results: any[];
  execution_time: string;
  row_count: number;
}

export const querySpatialData = async (question: string): Promise<QueryResponse> => {
  const API_URL = 'http://192.168.1.100:3000/api/query';

  const response = await fetch(API_URL, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ question }),
  });

  const data = await response.json();

  if (!response.ok) {
    throw new Error(data.error || 'Ocurrió un error en la solicitud');
  }

  return data;
};
```

---

### Renderizado de Geometrías y Mapas
Cuando la pregunta involucra ubicaciones físicas (por ejemplo: *"Dame las estaciones cerca de Central Park con sus geometrías"*), Gemini genera `ST_AsGeoJSON(geom) AS geojson`.

En la app móvil, el campo `geojson` se recibe como un objeto GeoJSON nativo listo para ser agregado a una capa de mapa:
- **Mapbox / MapLibre**: `map.addSource('stations', { type: 'geojson', data: featureCollection })`
- **Google Maps**: Agregar Marcadores (`LatLng`) para puntos o `Polygon` / `Polyline` para barrios y calles.

---

## Solución de Problemas Frecuentes (Troubleshooting)

### 1. Error de conexión con PostgreSQL (`ECONNREFUSED` o `database: disconnected`)
- **En Docker**: Verifica que el contenedor `postgres` esté saludable con `docker compose ps`. Comprueba que `DB_HOST=postgres` en `.env`.
- **Con PostgreSQL en el Host**: Si la API corre en Docker pero PostgreSQL corre directamente en la VM, cambia en `.env`:
  ```env
  DB_HOST=host.docker.internal
  ```
  O agrega `network_mode: "host"` en `docker-compose.yml`.

### 2. Error con la API Key de Gemini (`API_KEY_INVALID` o `403`)
- Verifica que `GEMINI_API_KEY` esté configurada en `.env` y no contenga el texto por defecto `tu_api_key_aqui`.
- Asegúrate de haber obtenido la llave en [Google AI Studio](https://aistudio.google.com/).

### 3. La VM se ejecuta sin acceso a internet
- La API de Gemini requiere conexión saliente HTTPS (puerto 443) hacia los servidores de Google (`generativelanguage.googleapis.com`). Asegúrate de que la VM tenga salida a internet o configure un proxy HTTP.

### 4. Consultas espaciales lentas o timeout tras 30 segundos
- Asegúrate de que las tablas en PostGIS tengan índices espaciales creados:
  ```sql
  CREATE INDEX IF NOT EXISTS nyc_subway_stations_geom_idx ON nyc_subway_stations USING GIST (geom);
  CREATE INDEX IF NOT EXISTS nyc_neighborhoods_geom_idx ON nyc_neighborhoods USING GIST (geom);
  CREATE INDEX IF NOT EXISTS nyc_streets_geom_idx ON nyc_streets USING GIST (geom);
  CREATE INDEX IF NOT EXISTS nyc_census_blocks_geom_idx ON nyc_census_blocks USING GIST (geom);
  CREATE INDEX IF NOT EXISTS nyc_homicides_geom_idx ON nyc_homicides USING GIST (geom);
  ```

---

## Licencia
Este proyecto está bajo la Licencia MIT.
