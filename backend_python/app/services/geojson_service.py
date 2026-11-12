"""
Módulo de Transformación Espacial GeoJSON para APInyc (Fase 4)

Implementa la detección y conversión automática de resultados tabulares
PostGIS a estructuras GeoJSON FeatureCollection conformes con RFC 7946,
listas para ser consumidas directamente por visores web (Leaflet, Mapbox, etc.)
o aplicaciones móviles.

Características:
1. Detecta geometrías en formato dict (deserializadas por psycopg) o str (json.loads).
2. Soporta los 7 tipos estándar de geometrías GeoJSON:
   Point, MultiPoint, LineString, MultiLineString, Polygon, MultiPolygon, GeometryCollection.
3. No asume un nombre fijo de columna (detecta 'geom', 'geometry' o cualquier columna válida).
4. No transforma objetos JSON arbitrarios que no sean geometrías GeoJSON válidas.
5. Construye FeatureCollection con properties separadas y id extraído solo de 'gid' o 'id' real.
6. Permite "geometry": null si una fila contiene geometría nula.
7. No altera ni muta la lista original de filas (rows).
"""

import json
from typing import List, Dict, Any, Optional, Tuple

VALID_GEOMETRY_TYPES = {
    "Point",
    "MultiPoint",
    "LineString",
    "MultiLineString",
    "Polygon",
    "MultiPolygon",
    "GeometryCollection"
}

# Nombres heurísticos preferenciales para columnas de geometría
GEOMETRY_COLUMN_CANDIDATES = (
    "geom",
    "geometry",
    "geojson",
    "st_asgeojson"
)


def is_geojson_geometry(val: Any) -> Tuple[bool, Optional[Dict[str, Any]]]:
    """
    Verifica si un valor es una geometría GeoJSON válida según RFC 7946.
    Acepta tanto diccionarios Python como cadenas JSON deserializables.

    Retorna:
        (True, dict_geometria) si es válida.
        (False, None) si no corresponde a una geometría GeoJSON.
    """
    if val is None:
        return False, None

    data = val

    # Si viene como cadena de texto, intentar parsear como JSON
    if isinstance(val, str):
        trimmed = val.strip()
        if trimmed.startswith("{") and trimmed.endswith("}"):
            try:
                data = json.loads(trimmed)
            except (json.JSONDecodeError, ValueError):
                return False, None
        else:
            return False, None

    # Verificar que sea un diccionario
    if not isinstance(data, dict):
        return False, None

    geom_type = data.get("type")
    if not isinstance(geom_type, str) or geom_type not in VALID_GEOMETRY_TYPES:
        return False, None

    # Regla para GeometryCollection: debe contener una lista 'geometries'
    if geom_type == "GeometryCollection":
        geometries = data.get("geometries")
        if isinstance(geometries, list):
            return True, data
        return False, None

    # Regla para tipos estándar: deben contener una lista 'coordinates'
    coordinates = data.get("coordinates")
    if isinstance(coordinates, list):
        return True, data

    return False, None


def detect_geometry_column(columns: List[str], rows: List[Dict[str, Any]]) -> Optional[str]:
    """
    Identifica de forma segura cuál columna contiene geometrías GeoJSON en el conjunto de resultados.
    Prioriza columnas candidatas típicas (geom, geometry, geojson), y luego inspecciona las demás.
    """
    if not rows or not columns:
        return None

    col_map = {col.lower(): col for col in columns}

    # 1. Comprobar primero columnas con nombres heurísticos típicos
    for candidate in GEOMETRY_COLUMN_CANDIDATES:
        if candidate in col_map:
            col_name = col_map[candidate]
            has_valid_geom = False
            all_null = True

            for row in rows[:50]:
                val = row.get(col_name)
                if val is not None:
                    all_null = False
                    valid, _ = is_geojson_geometry(val)
                    if valid:
                        has_valid_geom = True
                        break

            # Si encontramos al menos una geometría válida O si todas son null en una columna
            # explícitamente nombrada 'geom'/'geometry', se considera la columna geométrica
            if has_valid_geom or all_null:
                return col_name

    # 2. Inspección general de todas las demás columnas (por si tiene otro nombre arbitrario)
    for col in columns:
        if col.lower() in GEOMETRY_COLUMN_CANDIDATES:
            continue
        for row in rows[:50]:
            val = row.get(col)
            if val is not None:
                valid, _ = is_geojson_geometry(val)
                if valid:
                    return col

    return None


def rows_to_geojson(
    columns: List[str],
    rows: List[Dict[str, Any]]
) -> Tuple[Optional[Dict[str, Any]], bool]:
    """
    Transforma filas tabulares de PostgreSQL a un GeoJSON FeatureCollection (RFC 7946).

    Retorna:
        (feature_collection_dict, True) si se detectó y construyó geometría espacial.
        (None, False) si la consulta no contiene columnas geométricas o no tiene filas.
    """
    if not rows or not columns:
        return None, False

    geom_col = detect_geometry_column(columns, rows)
    if not geom_col:
        return None, False

    features = []

    for row in rows:
        raw_geom = row.get(geom_col)

        if raw_geom is None:
            geom_obj = None
        else:
            valid, parsed = is_geojson_geometry(raw_geom)
            geom_obj = parsed if valid else None

        # Excluir exclusivamente la columna geométrica de properties
        properties = {k: v for k, v in row.items() if k != geom_col}

        feature: Dict[str, Any] = {
            "type": "Feature",
            "geometry": geom_obj,
            "properties": properties
        }

        # Extraer identificador real no nulo ('gid' o 'id') sin inventar nada
        real_id = None
        if "gid" in row and row["gid"] is not None:
            real_id = row["gid"]
        elif "id" in row and row["id"] is not None:
            real_id = row["id"]

        if real_id is not None:
            feature["id"] = real_id

        features.append(feature)

    feature_collection = {
        "type": "FeatureCollection",
        "features": features
    }

    return feature_collection, True
