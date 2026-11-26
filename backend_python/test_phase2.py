import sys
from starlette.testclient import TestClient
from pydantic import ValidationError
from app.main import app
from app.schemas import (
    QueryRequest,
    QueryResponse,
    BatchQueryRequest,
    HealthResponse,
    TablesResponse
)
from app.database import (
    open_pool,
    close_pool,
    test_connection,
    inspect_real_schema,
    get_pool
)


def test_pydantic_schemas():
    print("--- 1. Probando Modelos Pydantic ---")
    
    # 1.1 QueryRequest válido
    req = QueryRequest(question="¿Cuántas estaciones hay en Manhattan?")
    assert req.question == "¿Cuántas estaciones hay en Manhattan?"
    print("  [OK] QueryRequest válido aceptado.")

    # 1.2 QueryRequest inválido (menos de 3 caracteres)
    try:
        QueryRequest(question="  hi ")
        assert False, "Debió fallar por longitud < 3"
    except ValidationError:
        print("  [OK] QueryRequest rechazó pregunta demasiado corta (< 3 caracteres).")

    # 1.3 BatchQueryRequest
    batch = BatchQueryRequest(questions=["Pregunta 1", "Pregunta 2"])
    assert len(batch.questions) == 2
    print("  [OK] BatchQueryRequest aceptó lista de preguntas.")

    # 1.4 QueryResponse estructura
    resp = QueryResponse(
        success=True,
        question="Test",
        sql="SELECT 1;",
        modelUsed="test-model",
        rowCount=1,
        data=[{"count": 5}]
    )
    assert resp.rowCount == 1
    assert resp.data[0]["count"] == 5
    print("  [OK] QueryResponse validado correctamente.")


def test_database_pool():
    print("\n--- 2. Probando Pool Persistente (psycopg 3) ---")
    
    # Abrir pool
    pool = open_pool(min_size=1, max_size=5)
    assert pool is not None and not pool.closed
    print(f"  [OK] Pool persistente abierto (min={pool.min_size}, max={pool.max_size}).")

    # Prueba de conexión mediante el pool
    health = test_connection()
    assert health["connected"] is True
    assert health["poolAvailable"] is True
    print(f"  [OK] test_connection(): Conectado a {health['database']} en {health['host']}:{health['port']}.")

    # Inspeccionar esquema real
    catalog = inspect_real_schema()
    assert len(catalog) == 5, f"Se esperaban 5 tablas, se encontraron {len(catalog)}"
    table_names = [t["tableName"] for t in catalog]
    print(f"  [OK] Catálogo real inspeccionado (5 tablas): {table_names}")
    for t in catalog:
        assert t["srid"] == 26918, f"SRID incorrecto en {t['tableName']}: {t['srid']}"
        assert len(t["columns"]) > 0, f"Tabla sin columnas: {t['tableName']}"
        print(f"    - {t['tableName']}: geom={t['geometryColumn']} ({t['geometryType']}, SRID {t['srid']}), {len(t['columns'])} columnas.")


def test_fastapi_endpoints():
    print("\n--- 3. Probando Endpoints con FastAPI TestClient (Lifespan activo) ---")
    
    with TestClient(app) as client:
        # 3.1 Ruta raíz
        r_root = client.get("/")
        assert r_root.status_code == 200
        assert r_root.headers["content-type"].startswith("text/html")
        print("  [OK] GET / -> HTTP 200 (visor HTML).")

        # 3.2 Endpoint /health
        r_health = client.get("/health")
        assert r_health.status_code == 200
        health_data = r_health.json()
        assert health_data["status"] == "OK"
        assert health_data["database"]["status"] == "Connected"
        assert health_data["database"]["poolAvailable"] is True
        print(f"  [OK] GET /health -> HTTP 200 (DB: {health_data['database']['status']}, Pool: {health_data['database']['poolAvailable']})")

        # 3.3 Endpoint /api/tables
        r_tables = client.get("/api/tables")
        assert r_tables.status_code == 200
        tables_data = r_tables.json()
        assert tables_data["success"] is True
        assert tables_data["count"] == 5
        print(f"  [OK] GET /api/tables -> HTTP 200 (Total tablas catalogadas: {tables_data['count']})")


if __name__ == "__main__":
    try:
        test_pydantic_schemas()
        test_database_pool()
        test_fastapi_endpoints()
        print("\n=======================================================")
        print("  TODAS LAS PRUEBAS DE LA FASE 2 PASARON EXITOSAMENTE  ")
        print("=======================================================")
        sys.exit(0)
    except Exception as e:
        print(f"\n[ERROR EN PRUEBAS]: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
