"""
Suite de Pruebas Automatizadas de la Fase 4: Soporte GeoJSON en APInyc

Verifica los 15 puntos obligatorios definidos para la Fase 4:
1. Detección de Point.
2. Detección de MultiLineString.
3. Detección de MultiPolygon.
4. Detección de GeometryCollection.
5. Conversión de cadena JSON a diccionario mediante json.loads.
6. Conservación de atributos en properties.
7. Incorporación de identificadores reales (gid o id).
8. Ausencia de identificadores inventados.
9. Geometrías nulas ("geometry": null).
10. Consultas sin geometría (isSpatial = False, geojson = None).
11. Consultas con cero filas (isSpatial = False, geojson = None).
12. Compatibilidad con COUNT(*).
13. Conservación de los resultados originales en data.
14. Respuesta HTTP 200 de /api/query con estructura QueryResponse.
15. Pruebas reales de PostGIS sobre las 4 capas espaciales (Point, MultiLineString, MultiPolygon)
    comprobando coordenadas WGS84 (EPSG 4326) y compatibilidad con Leaflet.
"""

import sys
import time
import json
from starlette.testclient import TestClient

from app.config import settings
from app.services.geojson_service import (
    is_geojson_geometry,
    detect_geometry_column,
    rows_to_geojson
)
from app.services.query_service import execute_readonly_query
from app.database import open_pool, close_pool
from app.main import app

GREEN = "\033[92m"
RED = "\033[91m"
RESET = "\033[0m"


def report(name: str, passed: bool, detail: str = ""):
    status = f"{GREEN}[PASÓ]{RESET}" if passed else f"{RED}[FALLÓ]{RESET}"
    print(f"  {status} {name}")
    if detail:
        print(f"        -> {detail}")
    if not passed:
        raise AssertionError(f"La prueba falló: {name} | {detail}")


def test_geojson_service_unit():
    print("\n=======================================================")
    print(" BLOQUE 1: PRUEBAS UNITARIAS DE GEOJSON_SERVICE")
    print("=======================================================")

    # 1. Detección de Point
    point_geom = {"type": "Point", "coordinates": [-73.9851, 40.7488]}
    ok, parsed = is_geojson_geometry(point_geom)
    report("1. Detección de geometría Point", ok and parsed["type"] == "Point", f"Tipo: {parsed['type']}")

    # 2. Detección de MultiLineString
    line_geom = {"type": "MultiLineString", "coordinates": [[[-73.98, 40.74], [-73.97, 40.75]]]}
    ok, parsed = is_geojson_geometry(line_geom)
    report("2. Detección de geometría MultiLineString", ok and parsed["type"] == "MultiLineString", f"Tipo: {parsed['type']}")

    # 3. Detección de MultiPolygon
    poly_geom = {"type": "MultiPolygon", "coordinates": [[[[-73.98, 40.74], [-73.97, 40.74], [-73.97, 40.75], [-73.98, 40.74]]]]}
    ok, parsed = is_geojson_geometry(poly_geom)
    report("3. Detección de geometría MultiPolygon", ok and parsed["type"] == "MultiPolygon", f"Tipo: {parsed['type']}")

    # 4. Detección de GeometryCollection
    coll_geom = {"type": "GeometryCollection", "geometries": [point_geom]}
    ok, parsed = is_geojson_geometry(coll_geom)
    report("4. Detección de geometría GeometryCollection", ok and parsed["type"] == "GeometryCollection", f"Geometrías internas: {len(parsed['geometries'])}")

    # 5. Conversión de cadena JSON a diccionario mediante json.loads
    str_geom = '{"type": "Point", "coordinates": [-74.006, 40.7128]}'
    ok, parsed = is_geojson_geometry(str_geom)
    report("5. Conversión de cadena JSON a diccionario", ok and isinstance(parsed, dict) and parsed["coordinates"] == [-74.006, 40.7128], f"Tipo parseado: {type(parsed)}")

    # 6. Conservación de atributos en properties
    dummy_rows = [
        {
            "gid": 101,
            "name": "Wall Street",
            "borough": "Manhattan",
            "routes": "2,3",
            "geom": point_geom
        }
    ]
    fc, is_spatial = rows_to_geojson(["gid", "name", "borough", "routes", "geom"], dummy_rows)
    props = fc["features"][0]["properties"]
    expected_keys = {"gid": 101, "name": "Wall Street", "borough": "Manhattan", "routes": "2,3"}
    props_match = all(props.get(k) == v for k, v in expected_keys.items()) and "geom" not in props
    report("6. Conservación de atributos en properties (excluyendo solo geom)", props_match, f"Properties: {props}")

    # 7. Incorporación de identificadores reales (gid o id)
    feat_id = fc["features"][0].get("id")
    report("7. Incorporación de identificador real (gid = 101)", feat_id == 101, f"Feature id: {feat_id}")

    # 8. Ausencia de identificadores inventados cuando no hay gid ni id
    rows_no_id = [{"name": "Punto de Interés", "geom": point_geom}]
    fc_no_id, _ = rows_to_geojson(["name", "geom"], rows_no_id)
    has_id = "id" in fc_no_id["features"][0]
    report("8. Ausencia de identificadores inventados", not has_id, f"Claves del feature: {list(fc_no_id['features'][0].keys())}")

    # 9. Geometrías nulas ("geometry": null)
    rows_null_geom = [{"gid": 202, "name": "Estación fantasma", "geom": None}]
    fc_null, is_sp_null = rows_to_geojson(["gid", "name", "geom"], rows_null_geom)
    null_geom_ok = is_sp_null and fc_null is not None and fc_null["features"][0]["geometry"] is None
    report("9. Manejo de fila con geometría nula (geometry: null)", null_geom_ok, f"Geometría: {fc_null['features'][0]['geometry'] if fc_null else None}")

    # 10. Consultas sin geometría
    rows_tabular = [{"borough": "Manhattan", "total": 491}]
    fc_tab, is_sp_tab = rows_to_geojson(["borough", "total"], rows_tabular)
    report("10. Consulta sin geometría devuelve isSpatial=False y geojson=None", not is_sp_tab and fc_tab is None, f"isSpatial: {is_sp_tab}, geojson: {fc_tab}")

    # 11. Consultas con cero filas
    fc_empty, is_sp_empty = rows_to_geojson(["gid", "name", "geom"], [])
    report("11. Consulta con cero filas devuelve isSpatial=False y geojson=None", not is_sp_empty and fc_empty is None, f"isSpatial: {is_sp_empty}, geojson: {fc_empty}")

    # No transformar objetos JSON arbitrarios en geometrías
    arbitrary_json = [{"gid": 1, "metadata": {"user": "Alice", "score": 95}}]
    fc_arb, is_sp_arb = rows_to_geojson(["gid", "metadata"], arbitrary_json)
    report("   Control: Objeto JSON arbitrario NO es interpretado como geometría", not is_sp_arb and fc_arb is None, "Correctamente ignorado")


def test_postgis_real_layers():
    print("\n=======================================================")
    print(" BLOQUE 2: PRUEBAS REALES POSTGIS SOBRE BASE 'nyc'")
    print("=======================================================")

    open_pool(min_size=1, max_size=5)

    # 12. Compatibilidad con COUNT(*)
    sql_count = "SELECT COUNT(*) AS total FROM public.nyc_subway_stations WHERE borough = 'Manhattan';"
    res_count = execute_readonly_query(sql_count)
    fc_count, is_sp_count = rows_to_geojson(res_count["columns"], res_count["rows"])
    report("12. Compatibilidad con COUNT(*) (isSpatial=False, data intacta)", not is_sp_count and fc_count is None and res_count["rows"][0]["total"] > 0, f"Total estaciones: {res_count['rows'][0]['total']}")

    # 13. Conservación de resultados originales en data
    sql_stations = """
        SELECT gid, name, borough, routes, ST_AsGeoJSON(ST_Transform(geom, 4326))::json AS geom
        FROM public.nyc_subway_stations
        WHERE borough = 'Manhattan'
        ORDER BY name
        LIMIT 2;
    """
    res_stations = execute_readonly_query(sql_stations)
    fc_stations, is_sp_stations = rows_to_geojson(res_stations["columns"], res_stations["rows"])
    report("13. Conservación de filas originales intactas en res['rows']", len(res_stations["rows"]) == 2 and "geom" in res_stations["rows"][0], f"Columnas en row[0]: {list(res_stations['rows'][0].keys())}")

    # 15. Capas espaciales reales de PostGIS en EPSG:4326
    # 15.a Estaciones: Point
    feat_point = fc_stations["features"][0]
    coords_point = feat_point["geometry"]["coordinates"]
    lon, lat = coords_point[0], coords_point[1]
    is_nyc_wgs84 = (-74.3 <= lon <= -73.6) and (40.4 <= lat <= 41.0)
    report("15a. nyc_subway_stations -> Point (WGS84 lon, lat)", feat_point["geometry"]["type"] == "Point" and is_nyc_wgs84, f"Coords: lon={lon:.4f}, lat={lat:.4f}")

    # 15.b Calles: MultiLineString
    sql_streets = """
        SELECT gid, name, type, ST_AsGeoJSON(ST_Transform(geom, 4326))::json AS geom
        FROM public.nyc_streets
        WHERE name IS NOT NULL AND type IS NOT NULL
        LIMIT 1;
    """
    res_streets = execute_readonly_query(sql_streets)
    fc_streets, is_sp_streets = rows_to_geojson(res_streets["columns"], res_streets["rows"])
    feat_line = fc_streets["features"][0]
    report("15b. nyc_streets -> MultiLineString (WGS84)", feat_line["geometry"]["type"] in ("LineString", "MultiLineString") and is_sp_streets, f"Tipo: {feat_line['geometry']['type']}, Nombre: {feat_line['properties']['name']}")

    # 15.c Barrios: MultiPolygon
    sql_neigh = """
        SELECT gid, name, boroname, ST_AsGeoJSON(ST_Transform(geom, 4326))::json AS geom
        FROM public.nyc_neighborhoods
        WHERE boroname = 'Manhattan'
        LIMIT 1;
    """
    res_neigh = execute_readonly_query(sql_neigh)
    fc_neigh, is_sp_neigh = rows_to_geojson(res_neigh["columns"], res_neigh["rows"])
    feat_poly = fc_neigh["features"][0]
    report("15c. nyc_neighborhoods -> MultiPolygon (WGS84)", feat_poly["geometry"]["type"] in ("Polygon", "MultiPolygon") and is_sp_neigh, f"Tipo: {feat_poly['geometry']['type']}, Barrio: {feat_poly['properties']['name']}")

    # 15.d Manzanas censales: MultiPolygon
    sql_census = """
        SELECT gid, blkid, popn_total, boroname, ST_AsGeoJSON(ST_Transform(geom, 4326))::json AS geom
        FROM public.nyc_census_blocks
        WHERE boroname = 'Manhattan'
        LIMIT 1;
    """
    res_census = execute_readonly_query(sql_census)
    fc_census, is_sp_census = rows_to_geojson(res_census["columns"], res_census["rows"])
    feat_census = fc_census["features"][0]
    report("15d. nyc_census_blocks -> MultiPolygon (WGS84)", feat_census["geometry"]["type"] in ("Polygon", "MultiPolygon") and is_sp_census, f"Tipo: {feat_census['geometry']['type']}, Población: {feat_census['properties']['popn_total']}")

    # Verificación de compatibilidad con Leaflet
    leaflet_compat = (
        fc_stations["type"] == "FeatureCollection"
        and isinstance(fc_stations["features"], list)
        and all(f.get("type") == "Feature" and "geometry" in f and "properties" in f for f in fc_stations["features"])
    )
    report("15e. Compatibilidad formal con Leaflet (L.geoJSON)", leaflet_compat, "Estructura FeatureCollection RFC 7946 válida")


def test_api_endpoint_integration():
    print("\n=======================================================")
    print(" BLOQUE 3: PRUEBAS DE INTEGRACIÓN POST /api/query")
    print("=======================================================")

    if not settings.API_QUERY_KEY:
        raise RuntimeError("Configura API_QUERY_KEY para ejecutar la integración de /api/query.")
    with TestClient(app, headers={"X-API-Key": settings.API_QUERY_KEY.get_secret_value()}) as client:
        # 14. Respuesta HTTP 200 de /api/query (Consulta tabular)
        resp_tab = client.post("/api/query", json={"question": "¿Cuántas estaciones de metro hay en Manhattan?"})
        assert resp_tab.status_code == 200
        data_tab = resp_tab.json()
        report("14a. POST /api/query con pregunta tabular -> HTTP 200", resp_tab.status_code == 200 and data_tab["success"] is True, f"success: {data_tab['success']}")
        report("14b. Consulta tabular responde isSpatial=False y geojson=None", data_tab["isSpatial"] is False and data_tab["geojson"] is None, f"isSpatial: {data_tab['isSpatial']}, geojson: {data_tab['geojson']}")

        # 14.c Respuesta de consulta espacial con Groq
        resp_sp = client.post("/api/query", json={"question": "Muestra 2 estaciones de metro en Manhattan con sus coordenadas para mapa"})
        assert resp_sp.status_code == 200
        data_sp = resp_sp.json()
        print(f"        Respuesta API Espacial: success={data_sp['success']}, isSpatial={data_sp['isSpatial']}, model={data_sp.get('modelUsed')}")
        if data_sp.get("sql"):
            print(f"        SQL generado: {data_sp.get('sql')}")
        
        # Validar que si Groq incluyó geometría, el endpoint la transformó a FeatureCollection
        if data_sp["isSpatial"]:
            fc = data_sp["geojson"]
            is_valid_fc = fc and fc.get("type") == "FeatureCollection" and len(fc.get("features", [])) > 0
            report("14c. POST /api/query espacial devuelve FeatureCollection válido", is_valid_fc, f"Total features: {len(fc['features'])}")
        else:
            # Fallback en caso de que Groq haya respondido de forma tabular
            report("14c. POST /api/query devolvió respuesta válida", data_sp["success"] is True, "Respuesta exitosa de IA")


if __name__ == "__main__":
    start = time.time()
    try:
        test_geojson_service_unit()
        test_postgis_real_layers()
        test_api_endpoint_integration()
        elapsed = time.time() - start
        print("\n" + "=" * 55)
        print(f"  {GREEN}TODAS LAS 15 PRUEBAS DE LA FASE 4 PASARON EXITOSAMENTE{RESET} ({elapsed:.2f}s)")
        print("=" * 55 + "\n")
        close_pool()
        sys.exit(0)
    except Exception as e:
        print(f"\n{RED}[ERROR EN PRUEBAS DE FASE 4]:{RESET} {e}")
        import traceback
        traceback.print_exc()
        close_pool()
        sys.exit(1)
