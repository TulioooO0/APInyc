"""
Suite de Pruebas Unitarias Aisladas para Aclaraciones Conversacionales en APInyc (Fase 1)

IMPORTANTE:
- Todas las pruebas de integración utilizan MOCKS (unittest.mock.patch).
- Cero llamadas a la API de Groq (no se consumen tokens ni cuotas).
- Cero conexiones a la base de datos PostgreSQL (no se toca la BD).
- Cobertura exhaustiva de distance_parser, clarification_store y el endpoint /api/query.
- Incorpora las validaciones de los hallazgos H-1 a H-7 de la auditoría complementaria.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import pytest

from app.services.distance_parser import (
    is_buffer_intent,
    inspect_distance,
    parse_clarification_response,
    DistanceStatus,
    MIN_DISTANCE_METERS,
    MAX_DISTANCE_METERS
)
from app.services.clarification_store import (
    ClarificationStore,
    clarification_store
)
from app.services.query_service import QueryRejected


# ===========================================================================
# BLOQUE 1: PRUEBAS DE DISTANCE_PARSER (INCLUYE H-1, H-2, H-3)
# ===========================================================================

def test_distance_parser_intent_detection():
    """Verifica que se detecten intenciones de buffer y se ignoren consultas normales."""
    # Intenciones de buffer
    assert is_buffer_intent("Genera un área de influencia alrededor de Central Park") is True
    assert is_buffer_intent("crea un buffer de 500 metros sobre la línea L") is True
    assert is_buffer_intent("Mostrar la zona de cobertura de las estaciones") is True
    assert is_buffer_intent("zona de influencia de 1 km") is True
    assert is_buffer_intent("área de cobertura alrededor de Times Square") is True

    # Consultas normales que NO deben activar intención de buffer
    assert is_buffer_intent("¿Cuántas estaciones de metro hay en Manhattan?") is False
    assert is_buffer_intent("Estaciones de metro cerca de Central Park") is False
    assert is_buffer_intent("Homicidios a menos de 500 metros de Wall Street") is False
    assert is_buffer_intent("Calles más cercanas a Times Square") is False
    assert is_buffer_intent("") is False
    assert is_buffer_intent(None) is False


def test_distance_parser_h1_subway_disambiguation():
    """
    H-1: Verifica que menciones al sistema de metro o líneas de transporte
    (ej: 'línea 1 del metro', 'ruta 7', 'estación 2 del metro')
    NO se confundan con distancias métricas de 1 o 2 metros.
    """
    # Expresiones de metro sin distancia de buffer -> Distancia debe ser ABSENT
    res1 = inspect_distance("buffer en la línea 1 del metro")
    assert res1.status == DistanceStatus.ABSENT

    res2 = inspect_distance("área de influencia de la estación 2 del metro")
    assert res2.status == DistanceStatus.ABSENT

    res3 = inspect_distance("buffer alrededor de la ruta 7 del metro")
    assert res3.status == DistanceStatus.ABSENT

    res4 = inspect_distance("zona de cobertura para la línea 6 metro")
    assert res4.status == DistanceStatus.ABSENT

    # En el Turno 2, si el usuario responde "línea 1 metro", debe rechazarse como ABSENT
    res_turn2 = parse_clarification_response("línea 1 metro")
    assert res_turn2.status == DistanceStatus.ABSENT


def test_distance_parser_h2_proximity_filter_isolation():
    """
    H-2: Verifica que distancias pertenecientes a filtros espaciales secundarios
    (ej: 'a menos de 200 metros de Central Park') no se adopten automáticamente
    como radio del buffer cuando el buffer no tiene distancia explícita.
    """
    # Filtro secundario presente, pero sin distancia propia de buffer -> ABSENT
    q_filter_only = "Genera un buffer alrededor de las estaciones que estén a menos de 200 metros de Central Park"
    res_filter_only = inspect_distance(q_filter_only)
    assert res_filter_only.status == DistanceStatus.ABSENT

    q_filter_dentro = "Área de influencia en paradas dentro de 500 metros de Times Square"
    res_filter_dentro = inspect_distance(q_filter_dentro)
    assert res_filter_dentro.status == DistanceStatus.ABSENT

    # Cuando sí se especifica explícitamente la distancia del buffer Y un filtro secundario
    q_both = "Genera un buffer de 50 metros alrededor de las estaciones a menos de 200 metros de Central Park"
    res_both = inspect_distance(q_both)
    assert res_both.status == DistanceStatus.VALID
    assert res_both.distance_m == 50.0  # El buffer es de 50m, no de 200m


def test_distance_parser_h3_spanish_word_numbers():
    """
    H-3: Verifica el soporte para números cardinales en letras en español
    ('cien metros', 'quinientos metros', 'tres kilómetros', etc.).
    Verifica especialmente que expresiones compuestas ('dos mil metros',
    'cinco mil metros', 'diez mil metros') se interpreten por su valor completo
    (2000, 5000, 10000 m) y NO parcialmente como 1000 m.
    """
    # En consulta inicial: expresiones simples
    res_cien = inspect_distance("buffer de cien metros en Central Park")
    assert res_cien.status == DistanceStatus.VALID
    assert res_cien.distance_m == 100.0

    res_quinientos = inspect_distance("área de influencia de quinientos metros en SoHo")
    assert res_quinientos.status == DistanceStatus.VALID
    assert res_quinientos.distance_m == 500.0

    res_tres_km = inspect_distance("buffer de tres kilómetros alrededor de Midtown")
    assert res_tres_km.status == DistanceStatus.VALID
    assert res_tres_km.distance_m == 3000.0

    res_mil_m = inspect_distance("zona de influencia de mil metros en Queens")
    assert res_mil_m.status == DistanceStatus.VALID
    assert res_mil_m.distance_m == 1000.0

    # En consulta inicial: expresiones compuestas con 'mil' (prioridad frente a 'mil')
    res_dos_mil = inspect_distance("buffer de dos mil metros alrededor de SoHo")
    assert res_dos_mil.status == DistanceStatus.VALID
    assert res_dos_mil.distance_m == 2000.0
    assert res_dos_mil.distance_m != 1000.0

    res_cinco_mil = inspect_distance("área de influencia de cinco mil metros en Brooklyn")
    assert res_cinco_mil.status == DistanceStatus.VALID
    assert res_cinco_mil.distance_m != 500.0
    assert res_cinco_mil.distance_m == 5000.0
    assert res_cinco_mil.distance_m != 1000.0

    res_diez_mil = inspect_distance("zona de cobertura de diez mil metros en Manhattan")
    assert res_diez_mil.status == DistanceStatus.VALID
    assert res_diez_mil.distance_m == 10000.0
    assert res_diez_mil.distance_m != 1000.0

    # En respuesta de Turno 2 (aclaración): con unidades y aisladas
    res_t2_cien = parse_clarification_response("cien metros")
    assert res_t2_cien.status == DistanceStatus.VALID
    assert res_t2_cien.distance_m == 100.0

    res_t2_quinientos = parse_clarification_response("quinientos")
    assert res_t2_quinientos.status == DistanceStatus.VALID
    assert res_t2_quinientos.distance_m == 500.0

    res_t2_dos_km = parse_clarification_response("dos kilómetros")
    assert res_t2_dos_km.status == DistanceStatus.VALID
    assert res_t2_dos_km.distance_m == 2000.0

    # Turno 2: compuestas con 'mil' con unidad y sin unidad
    res_t2_dos_mil_m = parse_clarification_response("dos mil metros")
    assert res_t2_dos_mil_m.status == DistanceStatus.VALID
    assert res_t2_dos_mil_m.distance_m == 2000.0
    assert res_t2_dos_mil_m.distance_m != 1000.0

    res_t2_dos_mil_bare = parse_clarification_response("dos mil")
    assert res_t2_dos_mil_bare.status == DistanceStatus.VALID
    assert res_t2_dos_mil_bare.distance_m == 2000.0

    res_t2_cinco_mil_m = parse_clarification_response("cinco mil metros")
    assert res_t2_cinco_mil_m.status == DistanceStatus.VALID
    assert res_t2_cinco_mil_m.distance_m == 5000.0
    assert res_t2_cinco_mil_m.distance_m != 1000.0

    res_t2_cinco_mil_bare = parse_clarification_response("cinco mil")
    assert res_t2_cinco_mil_bare.status == DistanceStatus.VALID
    assert res_t2_cinco_mil_bare.distance_m == 5000.0

    res_t2_diez_mil_m = parse_clarification_response("diez mil metros")
    assert res_t2_diez_mil_m.status == DistanceStatus.VALID
    assert res_t2_diez_mil_m.distance_m == 10000.0
    assert res_t2_diez_mil_m.distance_m != 1000.0

    res_t2_diez_mil_bare = parse_clarification_response("diez mil")
    assert res_t2_diez_mil_bare.status == DistanceStatus.VALID
    assert res_t2_diez_mil_bare.distance_m == 10000.0


def test_distance_parser_inspect_distance_categories():
    """Comprueba la diferenciación estricta de los 3 estados: ABSENT, VALID, OUT_OF_RANGE."""
    # 1. Distancia ausente
    res_absent = inspect_distance("Genera un área de influencia alrededor de Central Park")
    assert res_absent.status == DistanceStatus.ABSENT
    assert res_absent.distance_m is None

    # 2. Distancia explícita válida
    res_valid_m = inspect_distance("buffer de 500 metros en Central Park")
    assert res_valid_m.status == DistanceStatus.VALID
    assert res_valid_m.distance_m == 500.0

    res_valid_km = inspect_distance("área de influencia de 1.5 km alrededor de SoHo")
    assert res_valid_km.status == DistanceStatus.VALID
    assert res_valid_km.distance_m == 1500.0

    res_valid_textual = inspect_distance("buffer de medio kilómetro en Midtown")
    assert res_valid_textual.status == DistanceStatus.VALID
    assert res_valid_textual.distance_m == 500.0

    # 3. Distancia explícita fuera de rango
    res_zero = inspect_distance("buffer de 0 metros")
    assert res_zero.status == DistanceStatus.OUT_OF_RANGE
    assert "fuera del rango permitido" in res_zero.error_message

    res_negative = inspect_distance("buffer de -50 metros")
    assert res_negative.status == DistanceStatus.OUT_OF_RANGE
    assert "fuera del rango permitido" in res_negative.error_message

    res_huge = inspect_distance("buffer de 100000 km")
    assert res_huge.status == DistanceStatus.OUT_OF_RANGE
    assert "fuera del rango permitido" in res_huge.error_message


def test_distance_parser_parse_clarification_response():
    """Verifica la interpretación de respuestas en el Turno 2 (números, unidades, o texto inválido)."""
    # Números puros (se asumen en metros)
    res_bare = parse_clarification_response("500")
    assert res_bare.status == DistanceStatus.VALID
    assert res_bare.distance_m == 500.0

    # Expresiones con unidades
    res_units = parse_clarification_response("2.5 km")
    assert res_units.status == DistanceStatus.VALID
    assert res_units.distance_m == 2500.0

    res_mts = parse_clarification_response("800 mts")
    assert res_mts.status == DistanceStatus.VALID
    assert res_mts.distance_m == 800.0

    # Fuera de rango
    res_out = parse_clarification_response("0")
    assert res_out.status == DistanceStatus.OUT_OF_RANGE

    res_huge = parse_clarification_response("60000")
    assert res_huge.status == DistanceStatus.OUT_OF_RANGE

    # Texto no interpretable (ABSENT)
    res_invalid_1 = parse_clarification_response("mucho")
    assert res_invalid_1.status == DistanceStatus.ABSENT

    res_invalid_2 = parse_clarification_response("no sé")
    assert res_invalid_2.status == DistanceStatus.ABSENT

    res_invalid_3 = parse_clarification_response("")
    assert res_invalid_3.status == DistanceStatus.ABSENT


# ===========================================================================
# BLOQUE 2: PRUEBAS DE CLARIFICATION_STORE (INCLUYE H-5 MULTIHILO)
# ===========================================================================

def test_clarification_store_lifecycle():
    """Verifica guardado, recuperación, TTL y eliminación confirmada."""
    store = ClarificationStore(ttl_seconds=300, max_attempts=3)

    cid = store.save("Área alrededor de SoHo", "buffer_distance")
    assert cid is not None

    state = store.get(cid)
    assert state is not None
    assert state.original_question == "Área alrededor de SoHo"
    assert state.attempts == 0
    assert state.is_processing is False

    # Eliminación confirmada
    removed = store.remove(cid)
    assert removed is True
    assert store.get(cid) is None


def test_clarification_store_h5_real_multithreaded_concurrency():
    """
    H-5: Prueba de concurrencia multihilo REAL utilizando ThreadPoolExecutor.
    10 hilos intentan adquirir el mismo clarificationId exactamente al mismo tiempo.
    Verifica que exactamente 1 hilo lo adquiera con éxito y los otros 9 sean bloqueados.
    """
    store = ClarificationStore(ttl_seconds=300, max_attempts=3)
    cid = store.save("Consulta con concurrencia real")

    results = []

    def try_acquire():
        ok, state, reason = store.acquire_for_processing(cid)
        return ok, reason

    # Ejecutar 10 hilos en paralelo
    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = [executor.submit(try_acquire) for _ in range(10)]
        for f in futures:
            results.append(f.result())

    successes = [r for r in results if r[0] is True]
    failures = [r for r in results if r[0] is False]

    # Exactamente un hilo debe haber adquirido el recurso
    assert len(successes) == 1
    assert successes[0][1] == "OK"

    # Los otros 9 hilos deben haber sido rechazados con ALREADY_PROCESSING
    assert len(failures) == 9
    assert all(r[1] == "ALREADY_PROCESSING" for r in failures)


def test_clarification_store_atomic_failed_attempts():
    """Verifica que record_failed_attempt incremente intentos atómicamente y expire al 3er fallo."""
    store = ClarificationStore(ttl_seconds=300, max_attempts=3)
    cid = store.save("Pregunta para fallar intentos")

    # Adquirir para simular procesamiento
    store.acquire_for_processing(cid)

    # Intento 1
    attempts, exhausted = store.record_failed_attempt(cid)
    assert attempts == 1
    assert exhausted is False
    assert store.get(cid).is_processing is False

    # Intento 2
    store.acquire_for_processing(cid)
    attempts, exhausted = store.record_failed_attempt(cid)
    assert attempts == 2
    assert exhausted is False

    # Intento 3: debe expirar y eliminarse automáticamente
    store.acquire_for_processing(cid)
    attempts, exhausted = store.record_failed_attempt(cid)
    assert attempts == 3
    assert exhausted is True

    # El registro ya no existe en el almacén
    assert store.get(cid) is None


def test_clarification_store_ttl_expiration():
    """Verifica que entradas con tiempo vencido sean descartadas limpiamente."""
    store = ClarificationStore(ttl_seconds=10, max_attempts=3)
    cid = store.save("Pregunta efímera")

    # Simular avance del tiempo (+15 segundos)
    with patch("time.time", return_value=time.time() + 15):
        assert store.get(cid) is None
        ok, state, reason = store.acquire_for_processing(cid)
        assert ok is False
        assert reason == "NOT_FOUND_OR_EXPIRED"


# ===========================================================================
# BLOQUE 3: PRUEBAS DEL ENDPOINT /api/query CON MOCKS PUROS (INCLUYE H-4, H-6, H-7)
# ===========================================================================

def test_api_query_incomplete_buffer_triggers_clarification(query_client):
    """
    Turno 1: Pregunta de buffer sin distancia.
    Verifica que devuelve needsClarification=True y un clarificationId sin llamar a Groq ni BD.
    """
    clarification_store.clear_all()
    client = query_client

    with patch("app.main.generate_sql") as mock_groq, \
         patch("app.main.execute_readonly_query") as mock_db:

        response = client.post(
            "/api/query",
            json={"question": "Genera un área de influencia alrededor de Central Park"}
        )

        assert response.status_code == 200
        data = response.json()

        assert data["success"] is True
        assert data["needsClarification"] is True
        assert data["clarificationPrompt"] == "¿De cuántos metros deseas el buffer?"
        assert data["clarificationType"] == "buffer_distance"
        assert data["clarificationId"] is not None
        assert data["sql"] is None
        assert data["rowCount"] == 0

        # Cero llamadas a servicios externos
        mock_groq.assert_not_called()
        mock_db.assert_not_called()


def test_api_query_h1_subway_line_triggers_clarification(query_client):
    """
    H-1 en API: 'buffer en la línea 1 del metro' NO debe asumir 1 metro como distancia,
    debe pedir aclaración.
    """
    clarification_store.clear_all()
    client = query_client

    with patch("app.main.generate_sql") as mock_groq, \
         patch("app.main.execute_readonly_query") as mock_db:

        response = client.post(
            "/api/query",
            json={"question": "Genera un buffer en la línea 1 del metro"}
        )

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["needsClarification"] is True
        assert data["clarificationPrompt"] == "¿De cuántos metros deseas el buffer?"

        mock_groq.assert_not_called()
        mock_db.assert_not_called()


def test_api_query_h2_proximity_filter_triggers_clarification(query_client):
    """
    H-2 en API: 'buffer alrededor de las estaciones a menos de 200 metros de Central Park'
    debe reconocer que 200m es un filtro de selección y solicitar la distancia del buffer.
    """
    clarification_store.clear_all()
    client = query_client

    with patch("app.main.generate_sql") as mock_groq, \
         patch("app.main.execute_readonly_query") as mock_db:

        response = client.post(
            "/api/query",
            json={"question": "Genera un buffer alrededor de las estaciones a menos de 200 metros de Central Park"}
        )

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["needsClarification"] is True
        assert data["clarificationPrompt"] == "¿De cuántos metros deseas el buffer?"

        mock_groq.assert_not_called()
        mock_db.assert_not_called()


def test_api_query_initial_buffer_out_of_range_error(query_client):
    """
    Pregunta inicial de buffer con distancia explícita fuera de rango.
    Debe retornar error de validación inmediato sin solicitar aclaración ni llamar a Groq/BD.
    """
    client = query_client

    with patch("app.main.generate_sql") as mock_groq, \
         patch("app.main.execute_readonly_query") as mock_db:

        response = client.post(
            "/api/query",
            json={"question": "Genera un buffer de 100000 km alrededor de SoHo"}
        )

        assert response.status_code == 200
        data = response.json()

        assert data["success"] is False
        assert data["needsClarification"] is False
        assert "fuera del rango permitido" in data["error"]

        mock_groq.assert_not_called()
        mock_db.assert_not_called()


def test_api_query_clarification_retry_and_exhaustion_flow(query_client):
    """
    Flujo de intentos inválidos en Turno 2:
    - Intento 1 inválido ("mucho") -> repregunta con intento 1/3 y conserva clarificationId.
    - Intento 2 fuera de rango ("0 metros") -> repregunta con intento 2/3 y conserva clarificationId.
    - Intento 3 inválido ("no sé") -> límite superado y sesión eliminada.
    """
    clarification_store.clear_all()
    client = query_client

    # 1. Crear sesión de aclaración
    cid = clarification_store.save("Genera un buffer alrededor de Wall Street")

    # 2. Intento 1: respuesta incomprensible
    resp1 = client.post("/api/query", json={"question": "mucho", "clarificationId": cid})
    assert resp1.status_code == 200
    d1 = resp1.json()
    assert d1["success"] is True
    assert d1["needsClarification"] is True
    assert "intento 1/3" in d1["clarificationPrompt"]
    assert d1["clarificationId"] == cid

    # 3. Intento 2: valor fuera de rango
    resp2 = client.post("/api/query", json={"question": "0 metros", "clarificationId": cid})
    assert resp2.status_code == 200
    d2 = resp2.json()
    assert d2["success"] is True
    assert d2["needsClarification"] is True
    assert "intento 2/3" in d2["clarificationPrompt"]
    assert d2["clarificationId"] == cid

    # 4. Intento 3: tercer fallo -> expulsión y expiración
    resp3 = client.post("/api/query", json={"question": "no sé", "clarificationId": cid})
    assert resp3.status_code == 200
    d3 = resp3.json()
    assert d3["success"] is False
    assert d3["needsClarification"] is False
    assert "Has superado el límite de intentos (3/3)" in d3["error"]

    # Confirmar que la sesión fue eliminada del almacén
    assert clarification_store.get(cid) is None


def test_api_query_h4_preserves_session_on_execution_failure(query_client):
    """
    H-4: Si Groq o PostgreSQL fallan al resolver la aclaración, el bloque try...finally
    garantiza que la sesión se libere (is_processing=False) y NO se elimine del store,
    permitiendo al usuario reintentar.
    """
    clarification_store.clear_all()
    client = query_client

    cid = clarification_store.save("Área de influencia en Brooklyn Bridge")

    # Simular fallo en generate_sql (Groq no disponible)
    with patch("app.main.generate_sql", side_effect=QueryRejected("Fallo simulado en validador")):
        resp = client.post("/api/query", json={"question": "500 metros", "clarificationId": cid})
        assert resp.status_code == 200
        data = resp.json()

        assert data["success"] is False
        assert "Fallo simulado" in data["error"]

        # La sesión NO debe haberse eliminado del store
        state = clarification_store.get(cid)
        assert state is not None
        assert state.is_processing is False  # Cerrojo liberado gracias a try...finally


def test_api_query_h6_and_h7_successful_resolution(query_client):
    """
    H-6 y H-7:
    - H-6: Verifica que response.question en Turno 2 devuelva la consulta enriquecida completa.
    - H-7: Utiliza un barrio real del dataset ('SoHo'), columnas reales (gid, name, boroname, geom)
      y coordenadas WGS84 representativas de NYC.
    """
    clarification_store.clear_all()
    client = query_client

    cid = clarification_store.save("Genera un área de influencia alrededor del barrio SoHo")

    # H-7: SQL y resultado acordes al esquema real de NYC (SRID 26918 a 4326 con columnas reales)
    mock_sql = (
        "SELECT gid, name, boroname, "
        "ST_AsGeoJSON(ST_Transform(ST_Buffer(geom, 500), 4326))::json AS geom "
        "FROM nyc_neighborhoods WHERE name = 'SoHo'"
    )
    mock_db_result = {
        "columns": ["gid", "name", "boroname", "geom"],
        "rows": [{
            "gid": 105,
            "name": "SoHo",
            "boroname": "Manhattan",
            "geom": {
                "type": "Polygon",
                "coordinates": [[
                    [-74.004, 40.722],
                    [-73.996, 40.722],
                    [-73.996, 40.728],
                    [-74.004, 40.728],
                    [-74.004, 40.722]
                ]]
            }
        }],
        "rowCount": 1,
        "truncated": False
    }

    with patch("app.main.generate_sql", return_value=mock_sql) as mock_groq, \
         patch("app.main.execute_readonly_query", return_value=mock_db_result) as mock_db:

        resp = client.post("/api/query", json={"question": "500 metros", "clarificationId": cid})
        assert resp.status_code == 200
        data = resp.json()

        assert data["success"] is True
        assert data["needsClarification"] is False
        assert data["sql"] == mock_sql
        assert data["isSpatial"] is True
        assert data["geojson"] is not None
        assert data["geojson"]["type"] == "FeatureCollection"
        assert data["rowCount"] == 1

        # H-6: Verificar que la pregunta en la respuesta conserve la consulta geoespacial completa
        assert "Genera un área de influencia alrededor del barrio SoHo con un buffer de 500.0 metros" in data["question"]

        # Confirmar que la sesión FUE ELIMINADA del store tras el éxito
        assert clarification_store.get(cid) is None


@pytest.mark.parametrize("distance", ["5", "50"])
def test_api_query_accepts_short_numeric_clarification(distance, query_client):
    client = query_client
    question = "Genera un buffer alrededor de SoHo"
    mock_sql = "SELECT 1 AS total"
    mock_db_result = {
        "columns": ["total"],
        "rows": [{"total": 1}],
        "rowCount": 1,
        "truncated": False
    }

    with patch("app.main.generate_sql", return_value=mock_sql) as mock_groq, \
         patch("app.main.execute_readonly_query", return_value=mock_db_result) as mock_db:
        assert client.post("/api/query", json={"question": distance}).status_code == 422
        initial = client.post("/api/query", json={"question": question})
        assert initial.json()["needsClarification"] is True
        cid = initial.json()["clarificationId"]

        response = client.post(
            "/api/query", json={"question": distance, "clarificationId": cid}
        )

        assert response.status_code == 200
        assert response.json()["success"] is True
        assert response.json()["needsClarification"] is False
        mock_groq.assert_called_once_with(f"{question} con un buffer de {distance}.0 metros")
        mock_db.assert_called_once_with(mock_sql)
        assert clarification_store.get(cid) is None


def test_api_query_concurrent_request_rejected(query_client):
    """Verifica que una segunda petición simultánea con el mismo clarificationId sea rechazada."""
    clarification_store.clear_all()
    client = query_client

    cid = clarification_store.save("Consulta simultánea")

    # Marcar manualmente como en procesamiento
    clarification_store.acquire_for_processing(cid)

    resp = client.post("/api/query", json={"question": "500 metros", "clarificationId": cid})
    assert resp.status_code == 200
    data = resp.json()

    assert data["success"] is False
    assert "ya se está procesando en una solicitud simultánea" in data["error"]


@pytest.mark.parametrize("truncated", [False, True])
def test_api_query_normal_query_regression(truncated, query_client):
    """
    Verifica que consultas normales que no involucran buffers continúen
    ejecutándose directamente sin solicitar aclaraciones.
    """
    client = query_client

    mock_sql = "SELECT COUNT(*) AS total FROM nyc_subway_stations WHERE borough = 'Manhattan'"
    mock_db_result = {
        "columns": ["total"],
        "rows": [{"total": 491}],
        "rowCount": 1,
        "truncated": truncated
    }

    with patch("app.main.generate_sql", return_value=mock_sql) as mock_groq, \
         patch("app.main.execute_readonly_query", return_value=mock_db_result) as mock_db:

        resp = client.post(
            "/api/query",
            json={"question": "¿Cuántas estaciones de metro hay en Manhattan?"}
        )

        assert resp.status_code == 200
        data = resp.json()

        assert data["success"] is True
        assert data["needsClarification"] is False
        assert data["rowCount"] == 1
        assert data["truncated"] is truncated
        assert data["sql"] == mock_sql

        mock_groq.assert_called_once_with("¿Cuántas estaciones de metro hay en Manhattan?")
        mock_db.assert_called_once_with(mock_sql)


def test_api_query_buffer_with_explicit_valid_distance_regression(query_client):
    """
    Verifica que un buffer que ya incluye una distancia explícita válida
    continúe directamente a ejecución sin solicitar aclaración.
    """
    client = query_client

    mock_sql = "SELECT ST_AsGeoJSON(ST_Transform(ST_Buffer(geom, 300), 4326))::json AS geom FROM nyc_neighborhoods WHERE name = 'SoHo'"
    mock_db_result = {
        "columns": ["geom"],
        "rows": [{"geom": {"type": "Polygon", "coordinates": [[[-74.004, 40.722], [-73.996, 40.722], [-73.996, 40.728], [-74.004, 40.722]]]}}],
        "rowCount": 1,
        "truncated": False
    }

    with patch("app.main.generate_sql", return_value=mock_sql) as mock_groq, \
         patch("app.main.execute_readonly_query", return_value=mock_db_result) as mock_db:

        resp = client.post(
            "/api/query",
            json={"question": "Genera un buffer de 300 metros alrededor de SoHo"}
        )

        assert resp.status_code == 200
        data = resp.json()

        assert data["success"] is True
        assert data["needsClarification"] is False
        assert data["sql"] == mock_sql

        mock_groq.assert_called_once()
        mock_db.assert_called_once_with(mock_sql)
