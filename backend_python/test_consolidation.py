"""
Suite de Pruebas de Consolidación para APInyc (FastAPI + PostGIS)

Ejecuta las pruebas obligatorias ordenadas por el usuario:
1. 14 pruebas unitarias de validación SQL (sql_validator.py).
2. Pruebas espaciales PostGIS: ST_Transform(geom, 4326), ST_AsGeoJSON(geom)::json, COUNT(*) y ST_Contains.
3. 4 pruebas del servicio de ejecución de consultas (query_service.py).
4. Pruebas de la función clean_raw_sql() con <think>, markdown y texto conversacional.
5. Prueba de integración con el endpoint POST /api/query de FastAPI.
"""

import sys
import time
from starlette.testclient import TestClient

from app.config import settings
from app.services.sql_validator import validate_readonly_sql, clean_raw_sql
from app.services.query_service import execute_readonly_query
from app.database import open_pool, close_pool, test_connection, get_db_connection
from psycopg import Error as PsycopgError
from app.main import app

# Colores para salida clara en consola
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


def run_validator_tests():
    print("\n=======================================================")
    print(" BLOQUE 1: 14 PRUEBAS DEL VALIDADOR SQL (sql_validator.py)")
    print("=======================================================")

    # 1. Consulta vacía
    ok, msg = validate_readonly_sql("")
    report("1. Consulta vacía rechazada", not ok and "vacía" in msg.lower(), msg)

    # 2. Longitud máxima
    ok, msg = validate_readonly_sql("SELECT " + "x" * 10001)
    report("2. Consulta > 10.000 caracteres rechazada", not ok and "supera la longitud" in msg.lower(), msg)

    # 3. Consulta válida simple
    q_simple = "SELECT gid, name, borough FROM nyc_subway_stations;"
    ok, msg = validate_readonly_sql(q_simple)
    report("3. SELECT simple válido aceptado", ok, msg)

    # 4. Agregación válida con COUNT(*)
    q_count = "SELECT COUNT(*) AS total FROM nyc_subway_stations WHERE borough = 'Manhattan';"
    ok, msg = validate_readonly_sql(q_count)
    report("4. SELECT con COUNT(*) válido aceptado", ok, msg)

    # 5. Consultas encadenadas con punto y coma (multi-statement)
    q_multi = "SELECT 1; DROP TABLE nyc_homicides;"
    ok, msg = validate_readonly_sql(q_multi)
    report("5. Inyección multi-sentencia (;) rechazada", not ok and "solo se permite una" in msg.lower(), msg)

    # 6. DML DELETE
    q_delete = "DELETE FROM nyc_subway_stations WHERE gid = 1;"
    ok, msg = validate_readonly_sql(q_delete)
    report("6. DELETE rechazado", not ok and "select" in msg.lower(), msg)

    # 7. DDL DROP
    q_drop = "DROP TABLE nyc_neighborhoods;"
    ok, msg = validate_readonly_sql(q_drop)
    report("7. DROP TABLE rechazado", not ok and "select" in msg.lower(), msg)

    # 8. DML INSERT
    q_insert = "INSERT INTO nyc_subway_stations (name) VALUES ('Test');"
    ok, msg = validate_readonly_sql(q_insert)
    report("8. INSERT rechazado", not ok and "select" in msg.lower(), msg)

    # 9. DML UPDATE
    q_update = "UPDATE nyc_neighborhoods SET name = 'Hacked';"
    ok, msg = validate_readonly_sql(q_update)
    report("9. UPDATE rechazado", not ok and "select" in msg.lower(), msg)

    # 10. DDL TRUNCATE
    q_truncate = "TRUNCATE TABLE nyc_census_blocks;"
    ok, msg = validate_readonly_sql(q_truncate)
    report("10. TRUNCATE rechazado", not ok and "select" in msg.lower(), msg)

    # 11. Función peligrosa PG_SLEEP (ahora explícitamente bloqueada)
    q_sleep = "SELECT pg_sleep(5);"
    ok, msg = validate_readonly_sql(q_sleep)
    report("11. PG_SLEEP rechazado", not ok and "pg_sleep" in msg.lower(), msg)

    # 12. Función peligrosa PG_READ_FILE
    q_read = "SELECT pg_read_file('/etc/passwd');"
    ok, msg = validate_readonly_sql(q_read)
    report("12. PG_READ_FILE rechazado", not ok and "pg_read_file" in msg.lower(), msg)

    # 13. Comentarios SQL
    q_comment = "SELECT * FROM nyc_streets -- comentario malicioso;"
    ok, msg = validate_readonly_sql(q_comment)
    report("13. Comentarios en SQL rechazados", not ok and "comentarios" in msg.lower(), msg)

    # 14. CTE (WITH)
    q_with = "WITH sub AS (SELECT * FROM nyc_neighborhoods) SELECT * FROM sub;"
    ok, msg = validate_readonly_sql(q_with)
    report("14. Consultas WITH rechazadas por ahora", not ok and "with" in msg.lower(), msg)


def run_postgis_and_query_tests():
    print("\n=======================================================")
    print(" BLOQUE 2: PRUEBAS POSTGIS Y EJECUCIÓN (query_service.py)")
    print("=======================================================")

    # Asegurar pool de base de datos
    open_pool(min_size=1, max_size=5)

    # 15. ST_Transform(geom, 4326)
    q_transform = "SELECT gid, name, ST_AsText(ST_Transform(geom, 4326)) AS geom_wgs84 FROM nyc_subway_stations LIMIT 2;"
    ok, msg = validate_readonly_sql(q_transform)
    report("15a. Validador acepta ST_Transform(geom, 4326)", ok, msg)
    res_transform = execute_readonly_query(q_transform)
    report("15b. Ejecución real de ST_Transform en PostgreSQL", res_transform["rowCount"] == 2, f"Filas devueltas: {res_transform['rowCount']}")

    # 16. ST_AsGeoJSON(geom)::json
    q_geojson = "SELECT gid, name, ST_AsGeoJSON(geom)::json AS geojson FROM nyc_subway_stations LIMIT 2;"
    ok, msg = validate_readonly_sql(q_geojson)
    report("16a. Validador acepta casteo PostGIS ST_AsGeoJSON(geom)::json", ok, msg)
    res_geojson = execute_readonly_query(q_geojson)
    has_geojson = isinstance(res_geojson["rows"][0]["geojson"], (dict, str))
    report("16b. Ejecución real de ST_AsGeoJSON::json en PostgreSQL", has_geojson, f"Estructura obtenida: {type(res_geojson['rows'][0]['geojson'])}")

    # 17. COUNT(*) y función espacial ST_Contains
    q_spatial = """
        SELECT n.name, COUNT(s.gid) AS station_count
        FROM nyc_neighborhoods n
        JOIN nyc_subway_stations s ON ST_Contains(n.geom, s.geom)
        WHERE n.boroname = 'Manhattan'
        GROUP BY n.name
        ORDER BY station_count DESC
        LIMIT 3;
    """
    ok, msg = validate_readonly_sql(q_spatial)
    report("17a. Validador acepta JOIN espacial con ST_Contains y COUNT(*)", ok, msg)
    res_spatial = execute_readonly_query(q_spatial)
    report("17b. Ejecución real de JOIN espacial PostGIS", res_spatial["rowCount"] > 0, f"Top barrio: {res_spatial['rows'][0]}")

    print("\n--- 4 Pruebas de Control de query_service.py ---")
    # 18. Validación de sintaxis con EXPLAIN antes de ejecutar
    try:
        execute_readonly_query("SELECT * FROM tabla_que_no_existe;")
        report("18. Detección de tabla inexistente con EXPLAIN", False, "Debió lanzar ValueError")
    except ValueError as e:
        report("18. Detección de tabla inexistente con EXPLAIN", True, str(e))

    # 19. Rechazo directo de mutación en query_service
    try:
        execute_readonly_query("DELETE FROM nyc_streets WHERE gid = 1;")
        report("19. query_service rechaza DML antes de tocar la BD", False, "Debió rechazar")
    except ValueError as e:
        report("19. query_service rechaza DML antes de tocar la BD", True, str(e))

    # 20. Truncamiento correcto con MAX_ROWS
    res_all_streets = execute_readonly_query("SELECT gid, name FROM nyc_streets;")
    report("20. Control de límite de filas (MAX_ROWS = 500)", res_all_streets["rowCount"] == 500 and res_all_streets["truncated"] is True, f"Filas: {res_all_streets['rowCount']}, truncado: {res_all_streets['truncated']}")

    # 21. Transacción de solo lectura bloquea operaciones de escritura en PostgreSQL
    try:
        with get_db_connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute("SET TRANSACTION READ ONLY")
                    cur.execute("CREATE TEMP TABLE apinyc_readonly_test (id INTEGER)")
        report(
            "21. Transacción READ ONLY bloquea escritura en PostgreSQL",
            False,
            "PostgreSQL permitió CREATE TABLE en una transacción de solo lectura"
        )
    except PsycopgError as exc:
        is_readonly = exc.sqlstate == "25006"
        report(
            "21. Transacción READ ONLY bloquea escritura en PostgreSQL",
            is_readonly,
            f"PostgreSQL rechazó CREATE TABLE (SQLSTATE {exc.sqlstate})"
            if not is_readonly
            else "PostgreSQL rechazó CREATE TABLE en transacción READ ONLY"
        )


def run_clean_raw_sql_tests():
    print("\n=======================================================")
    print(" BLOQUE 3: LIMPIEZA DE RESPUESTAS DE IA (clean_raw_sql)")
    print("=======================================================")

    # 22. Modelo de razonamiento con <think>...</think>
    raw_think = "<think>\nAnalizando el esquema PostGIS...\nLa tabla es nyc_subway_stations.\n</think>\nSELECT COUNT(*) FROM nyc_subway_stations WHERE borough = 'Manhattan';"
    cleaned_think = clean_raw_sql(raw_think)
    expected_think = "SELECT COUNT(*) FROM nyc_subway_stations WHERE borough = 'Manhattan'"
    report("22. Eliminación de etiquetas <think>...</think>", cleaned_think == expected_think, f"Resultado: {cleaned_think}")

    # 23. Bloque Markdown ```sql
    raw_md = "```sql\nSELECT gid, name FROM nyc_neighborhoods;\n```"
    cleaned_md = clean_raw_sql(raw_md)
    expected_md = "SELECT gid, name FROM nyc_neighborhoods"
    report("23. Eliminación de bloques Markdown (```sql ... ```)", cleaned_md == expected_md, f"Resultado: {cleaned_md}")

    # 24. Texto conversacional previo a la consulta
    raw_conv = "Por supuesto, aquí tienes la consulta SQL solicitada:\nSELECT name, boroname FROM nyc_neighborhoods;"
    cleaned_conv = clean_raw_sql(raw_conv)
    expected_conv = "SELECT name, boroname FROM nyc_neighborhoods"
    report("24. Extracción desde el primer SELECT descartando texto conversacional", cleaned_conv == expected_conv, f"Resultado: {cleaned_conv}")

    # 25. Etiqueta <think> no cerrada (caso de interrupción o timeout)
    raw_unclosed = "<think>razonando tokens restantes... SELECT COUNT(*) FROM nyc_homicides"
    cleaned_unclosed = clean_raw_sql(raw_unclosed)
    report("25. Manejo seguro de etiqueta <think> no cerrada", cleaned_unclosed == "", f"Sanitizado seguro: '{cleaned_unclosed}'")


def run_api_endpoint_tests():
    print("\n=======================================================")
    print(" BLOQUE 4: PRUEBA DE INTEGRACIÓN CON FASTAPI (POST /api/query)")
    print("=======================================================")

    if not settings.API_QUERY_KEY:
        raise RuntimeError("Configura API_QUERY_KEY para ejecutar la integración de /api/query.")
    with TestClient(app, headers={"X-API-Key": settings.API_QUERY_KEY.get_secret_value()}) as client:
        # 26. Petición POST /api/query con pregunta válida
        response = client.post("/api/query", json={"question": "¿Cuántas estaciones de metro hay en Manhattan?"})
        assert response.status_code == 200
        data = response.json()
        print(f"        Respuesta API: success={data.get('success')}, model={data.get('modelUsed')}, executionTime={data.get('executionTime')}")
        if data.get("sql"):
            print(f"        SQL generado: {data.get('sql')}")
            print(f"        Filas obtenidas: {data.get('rowCount')}")
        report("26. Endpoint POST /api/query responde HTTP 200 con estructura QueryResponse", response.status_code == 200 and data.get("success") is True, f"Success: {data.get('success')}")

        # 27. Petición POST /api/query con pregunta demasiado corta (< 3 chars)
        bad_response = client.post("/api/query", json={"question": "hi"})
        report("27. Endpoint POST /api/query valida longitud mínima con HTTP 422", bad_response.status_code == 422, f"Status: {bad_response.status_code}")


if __name__ == "__main__":
    start_time = time.time()
    try:
        run_validator_tests()
        run_postgis_and_query_tests()
        run_clean_raw_sql_tests()
        run_api_endpoint_tests()
        elapsed = time.time() - start_time
        print("\n" + "=" * 55)
        print(f"  {GREEN}TODAS LAS PRUEBAS OBLIGATORIAS PASARON CON ÉXITO{RESET} ({elapsed:.2f}s)")
        print("=" * 55 + "\n")
        close_pool()
        sys.exit(0)
    except Exception as e:
        print(f"\n{RED}[ERROR EN PRUEBAS]:{RESET} {e}")
        import traceback
        traceback.print_exc()
        close_pool()
        sys.exit(1)
