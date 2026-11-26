import logging
import re
from functools import lru_cache

from groq import APITimeoutError, Groq, RateLimitError

from app.config import settings
from app.database import inspect_real_schema, get_db_connection
from app.services.drawing_query import DrawingIntent
from app.services.query_service import QueryRejected
from app.services.sql_validator import validate_readonly_sql, clean_raw_sql

logger = logging.getLogger("app.services.groq")


# ---------------------------------------------------------------------------
# Gazetteer de landmarks de NYC
# ---------------------------------------------------------------------------
# Puntos de referencia WGS84 (EPSG:4326) verificados mediante Wikipedia,
# OpenStreetMap, NOAA y latlong.net. No son geometrias oficiales ni limites
# administrativos; son coordenadas representativas para consultas de
# proximidad (ST_DWithin, ST_Distance).
# Orden de cada tupla: (longitud, latitud) para ST_MakePoint(lon, lat).
# No inventar coordenadas para lugares que no esten en este diccionario.
# ---------------------------------------------------------------------------

NYC_LANDMARKS = {
    "Central Park":           (-73.9653, 40.7822),
    "Times Square":           (-73.9851, 40.7589),
    "Wall Street":            (-74.0088, 40.7060),
    "Grand Central Terminal": (-73.9773, 40.7527),
    "Penn Station":           (-73.9936, 40.7506),
    "World Trade Center":     (-74.0134, 40.7127),
    "Brooklyn Bridge":        (-73.9970, 40.7061),
    "Statue of Liberty":      (-74.0445, 40.6892),
}

# Radio de busqueda predeterminado (en metros) cuando el usuario dice
# "cerca" sin especificar una distancia. No se presenta como una
# distancia solicitada por el usuario; es un valor de referencia
# razonable para contexto urbano (~5 manzanas en Manhattan).
DEFAULT_SEARCH_RADIUS_M = 500


@lru_cache(maxsize=1)
def _get_schema_values():
    """
    Obtiene y cachea los valores reales de distritos y vecindarios
    disponibles en nyc_neighborhoods.

    La cache es permanente por proceso (lru_cache maxsize=1):
    - Se calcula una sola vez en la primera llamada a generate_sql().
    - Las llamadas siguientes devuelven el valor cacheado sin tocar la BD.
    - Si la primera llamada falla (BD no disponible), no se cachea la
      excepcion y el siguiente intento vuelve a consultar.
    - Los valores (nombres de vecindarios, distritos) no cambian durante
      una sesion tipica, por lo que la cache permanente es segura.
    """
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT DISTINCT boroname "
                "FROM nyc_neighborhoods "
                "WHERE boroname IS NOT NULL "
                "ORDER BY boroname"
            )
            boroughs = tuple(r["boroname"] for r in cur.fetchall())

            cur.execute(
                "SELECT DISTINCT name "
                "FROM nyc_neighborhoods "
                "WHERE name IS NOT NULL "
                "ORDER BY name"
            )
            neighborhoods = tuple(r["name"] for r in cur.fetchall())

    return boroughs, neighborhoods


def _build_schema_context() -> str:
    """Construye el contexto SQL a partir del esquema real de PostGIS."""
    catalog = inspect_real_schema()
    sections = [
        "Base de datos PostgreSQL/PostGIS: nyc.",
        "Las tablas pertenecen al esquema public.",
        "Sistema de referencia espacial nativo: SRID 26918 (distancias en metros).",
        "Tablas y columnas disponibles:"
    ]

    for table in catalog:
        sections.append(f"\nTabla: public.{table['tableName']}")
        sections.append(
            f"Geometría: {table['geometryColumn']}, "
            f"tipo {table.get('geometryType')}, "
            f"SRID {table.get('srid')}"
        )

        for column in table["columns"]:
            sections.append(
                f"  - {column['name']}: {column['dataType']}"
            )

    # Valores reales de distritos y vecindarios (cacheados).
    boroughs, neighborhoods = _get_schema_values()
    sections.append(
        f"\nDistritos (boroname) disponibles: {', '.join(boroughs)}"
    )
    sections.append(
        f"Vecindarios (name) disponibles ({len(neighborhoods)}): "
        f"{', '.join(neighborhoods)}"
    )

    # Gazetteer de landmarks conocidos.
    sections.append(
        "\nReferencias geograficas conocidas "
        "(puntos de referencia WGS84, no geometrias oficiales):"
    )
    for name, (lon, lat) in NYC_LANDMARKS.items():
        sections.append(f"  - {name}: lon={lon}, lat={lat}")
    sections.append(
        f"  (Radio de busqueda predeterminado cuando se usa \"cerca\" "
        f"sin distancia explicita: {DEFAULT_SEARCH_RADIUS_M} metros.)"
    )

    sections.append(
        "\nReglas de interpretación del esquema:"
        "\n- nyc_subway_stations usa la columna borough."
        "\n- nyc_homicides usa la columna boroname."
        "\n- nyc_neighborhoods usa la columna boroname."
        "\n- nyc_census_blocks usa la columna boroname."
        "\n- nyc_streets NO tiene columna de distrito (requiere ST_Intersects o ST_Contains con nyc_neighborhoods si se filtra por barrio). "
        "Usa EXISTS (no JOIN) para evitar duplicados que obligarían a usar DISTINCT sobre la columna json."
        "\n- Las columnas geom contienen geometrías PostGIS."
    )

    return "\n".join(sections)


def _clean_sql(response_text: str) -> str:
    """Función de compatibilidad que delega en clean_raw_sql."""
    return clean_raw_sql(response_text)


def interpret_drawing_question(question: str) -> DrawingIntent:
    """Interpreta solo el texto; el dibujo nunca se envía a Groq."""
    if not settings.GROQ_API_KEY:
        raise RuntimeError("Groq no está configurado.")

    client = Groq(api_key=settings.GROQ_API_KEY, timeout=settings.GROQ_TIMEOUT_SECONDS, max_retries=0)
    response = client.chat.completions.create(
        model=settings.GROQ_MODEL,
        messages=[
            {
                "role": "system",
                "content": (
                    "Traduce una pregunta acerca de un dibujo seleccionado a un objeto JSON. "
                    "Nunca generes SQL. layer debe ser una de: stations (estaciones de metro), "
                    "streets (calles), neighborhoods (barrios), census_blocks (manzanas censales), "
                    "homicides (homicidios). operation debe ser intersects (intersección con "
                    "el dibujo) o within_distance (proximidad al dibujo). mode debe ser list o count. "
                    "Para within_distance, distance_m debe ser la distancia indicada explícitamente "
                    "por el usuario, convertida a metros; no inventes valores. Para intersects usa "
                    "distance_m: null. Si falta información o se pide otra operación, incluidos "
                    "buffers, contención estricta, filtros adicionales o múltiples capas, responde {}."
                ),
            },
            {"role": "user", "content": question},
        ],
        response_format={"type": "json_object"},
        temperature=0,
        max_tokens=1200,
    )

    content = response.choices[0].message.content if response.choices else None
    try:
        return DrawingIntent.model_validate_json(content or "{}")
    except ValueError:
        raise QueryRejected(
            "Con dibujos, pide listar o contar una capa que intersecte el dibujo "
            "o esté a una distancia explícita en metros o kilómetros."
        ) from None


def generate_sql(question: str) -> str:
    """
    Convierte una pregunta en español a SQL de lectura.

    Devuelve SQL validado preliminarmente. No ejecuta la consulta.
    """
    if not isinstance(question, str) or not question.strip():
        raise QueryRejected("Debes proporcionar una pregunta.")

    if len(question) > 1000:
        raise QueryRejected("La pregunta supera los 1000 caracteres.")

    if not settings.GROQ_API_KEY:
        raise RuntimeError(
            "Groq no está configurado. Revisa GROQ_API_KEY en el archivo .env."
        )

    try:
        schema_context = _build_schema_context()

        client = Groq(api_key=settings.GROQ_API_KEY, timeout=settings.GROQ_TIMEOUT_SECONDS, max_retries=0)

        response = client.chat.completions.create(
            model=settings.GROQ_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Eres un generador de consultas PostgreSQL/PostGIS. "
                        "Tu tarea es traducir preguntas en español a una "
                        "única consulta SQL de solo lectura. "
                        "Devuelve únicamente SQL, sin explicaciones ni Markdown. "
                        "Usa exclusivamente las cinco tablas y columnas "
                        "incluidas en el esquema proporcionado. "
                        "No inventes nombres de tablas ni columnas. "
                        "No generes INSERT, UPDATE, DELETE, MERGE, DDL, "
                        "llamadas a procedimientos ni sentencias múltiples. "
                        "No uses SELECT INTO ni consultas WITH. "
                        "No uses SELECT DISTINCT, GROUP BY ni UNION (sin ALL) "
                        "en consultas que incluyan ST_AsGeoJSON(...)::json AS geom: "
                        "el tipo json de PostgreSQL no admite operador de igualdad "
                        "y la consulta fallará. "
                        "\nREGLAS ESPACIALES Y DE VISUALIZACIÓN:"
                        "\n1. Si la pregunta solicita listar, mostrar, visualizar, mapear o ubicar elementos "
                        "geográficos (estaciones de metro, barrios, calles, homicidios, manzanas), "
                        "incluye SIEMPRE la geometría transformada a WGS84 (EPSG 4326) en formato GeoJSON mediante: "
                        "   ST_AsGeoJSON(ST_Transform(geom, 4326))::json AS geom "
                        "   junto con las columnas identificativas y descriptivas (ej: gid, name, borough/boroname). "
                        "\n2. Si la pregunta solicita ÚNICAMENTE conteos, totales, cálculos agregados, estadísticas o resúmenes "
                        "(ej: '¿Cuántas estaciones hay en Manhattan?', 'promedio de...', 'total de homicidios por distrito'), "
                        "genera una consulta puramente tabular con funciones agregadas (COUNT, SUM, AVG) SIN incluir la geometría. "
                        "\n3. Para filtros y relaciones espaciales utiliza funciones PostGIS "
                        "(ST_Contains, ST_Intersects, ST_DWithin) respetando el SRID 26918 nativo para distancias en metros. "
                        "Cuando filtres una tabla por distrito o barrio mediante una relación espacial con otra tabla "
                        "(ej. nyc_streets con nyc_neighborhoods), usa EXISTS con subconsulta correlacionada "
                        "en vez de JOIN para evitar filas duplicadas sin necesidad de DISTINCT: "
                        "WHERE EXISTS (SELECT 1 FROM nyc_neighborhoods n "
                        "WHERE ST_Intersects(s.geom, n.geom) AND n.boroname = 'Manhattan'). "
                        "\n4. Si la pregunta no puede responderse con el esquema "
                        "ni con las referencias geográficas conocidas, "
                        "devuelve SELECT 1 WHERE FALSE."
                        "\n5. Si la pregunta menciona un lugar de la lista de referencias "
                        "geográficas conocidas, usa sus coordenadas WGS84 con "
                        "ST_SetSRID(ST_MakePoint(lon, lat), 4326) seguido de "
                        "ST_Transform(..., 26918) para construir la geometría de referencia. "
                        "Distingue el tipo de consulta espacial: "
                        "si la pregunta dice «cerca de» o «dentro de X metros», "
                        "usa ST_DWithin con el radio correspondiente "
                        "(el del usuario si lo especifica, o "
                        f"{DEFAULT_SEARCH_RADIUS_M} metros por defecto si dice solo «cerca»). "
                        "Si la pregunta dice «más cercano», «más próximas» o "
                        "«las N más cercanas», usa ST_Distance para ordenar "
                        "ascendentemente por distancia y aplica LIMIT N, "
                        "sin imponer automáticamente el radio de "
                        f"{DEFAULT_SEARCH_RADIUS_M} metros. "
                        "No inventes coordenadas para lugares que no estén en la lista. "
                        "Si la pregunta menciona un vecindario o distrito de la lista de "
                        "valores disponibles, úsalo directamente en el WHERE."
                        "\n6. Si la pregunta solicita un buffer, área de influencia, zona de "
                        "cobertura, zona de influencia o radio alrededor de un elemento "
                        "(estación, calle, barrio u otra geometría), utiliza ST_Buffer. "
                        "Aplica ST_Buffer SIEMPRE sobre geometrías en EPSG:26918, donde las "
                        "distancias se expresan en metros. El orden obligatorio para devolver "
                        "GeoJSON es: ST_AsGeoJSON(ST_Transform(ST_Buffer(geom, distancia), 4326))::json "
                        "AS geom. Nunca apliques ST_Buffer sobre geometrías ya transformadas a "
                        "EPSG:4326. Para coordenadas del gazetteer en EPSG:4326, transforma "
                        "primero el punto a EPSG:26918 con ST_Transform, aplica ST_Buffer en "
                        "metros y transforma el resultado nuevamente a EPSG:4326. Respeta "
                        "exactamente la distancia indicada por el usuario (ej: 500 metros, "
                        "1 kilómetro = 1000). No apliques DEFAULT_SEARCH_RADIUS_M a operaciones "
                        "de ST_Buffer ni inventes distancias. Si el usuario no especifica la "
                        "distancia del buffer, devuelve SELECT 1 WHERE FALSE como salida segura "
                        "provisional. No inventes distancias ni afirmes que la aplicación ha "
                        "solicitado una aclaración."
                        "\n\nEsquema real:\n"
                        + schema_context
                    )
                },
                {
                    "role": "user",
                    "content": question.strip()
                }
            ],
            temperature=0,
            max_tokens=1200
        )

        if not response.choices:
            raise RuntimeError("Groq no devolvió una respuesta.")

        content = response.choices[0].message.content

        if not content:
            raise RuntimeError("Groq devolvió una respuesta vacía.")

        # Limpiar etiquetas <think> y delimitadores Markdown con clean_raw_sql
        sql = clean_raw_sql(content)

        is_valid, reason = validate_readonly_sql(sql)

        if not is_valid:
            logger.warning("Groq generó SQL rechazado por el validador.")
            raise QueryRejected(
                f"La consulta generada no superó la validación: {reason}"
            )

        return sql

    except (QueryRejected, RuntimeError, RateLimitError, APITimeoutError):
        raise
    except Exception as exc:
        # No registrar la clave API ni el contenido de credenciales.
        logger.error(
            "Error al generar SQL con Groq (%s).",
            type(exc).__name__
        )
        raise RuntimeError(
            "No fue posible generar SQL con Groq. "
            "Verifica la conexión, la configuración y la disponibilidad del modelo."
        ) from None
