import time
import logging
from pathlib import Path
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from groq import APITimeoutError, RateLimitError
from app.config import settings
from app.database import (
    open_pool,
    close_pool,
    test_connection,
    inspect_real_schema
)

from app.schemas import (
    HealthResponse,
    DatabaseHealth,
    AIServiceHealth,
    TablesResponse,
    TableInfo,
    ColumnInfo,
    DrawingGeometry,
    QueryRequest,
    QueryResponse
)
from app.services.drawing_query import prepare_drawing_query
from app.services.groq_service import generate_sql, interpret_drawing_question
from app.services.query_protection import QueryGate, QueryProtectionMiddleware, is_query_request
from app.services.query_service import InvalidDrawingGeometry, QueryRejected, execute_readonly_query
from app.services.geojson_service import rows_to_geojson
from app.services.distance_parser import (
    is_buffer_intent,
    inspect_distance,
    parse_clarification_response,
    DistanceStatus
)
from app.services.clarification_store import clarification_store


# Configurar logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("app.main")

# Momento de inicio del proceso
START_TIME = time.time()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Ciclo de vida de FastAPI:
    - Startup: Abre el pool persistente de conexiones PostgreSQL.
    - Shutdown: Cierra ordenadamente el pool de conexiones al detener el servidor.
    """
    logger.info("Iniciando aplicación FastAPI - Fase 2...")
    try:
        open_pool(min_size=1, max_size=10)
        logger.info("Pool persistente de conexiones PostgreSQL inicializado con éxito.")
    except Exception as e:
        logger.error("Error al inicializar el pool (%s).", type(e).__name__)

    yield

    logger.info("Deteniendo aplicación FastAPI...")
    close_pool()
    logger.info("Recursos de base de datos liberados exitosamente.")


app = FastAPI(
    title="NYC PostGIS API (Python + FastAPI)",
    description=(
        "API REST desarrollada en Python con FastAPI para consultar la base de datos "
        "espacial de la ciudad de Nueva York (SRID 26918). "
        "Fase 2: Pool persistente psycopg 3, modelos Pydantic y catálogo espacial."
    ),
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan
)
app.state.query_gate = QueryGate()
app.add_middleware(QueryProtectionMiddleware)

# El sitio público usa un único origen; conservar clientes de desarrollo sin cookies CORS.
if not settings.is_production:
    app.add_middleware(
        CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
    )


# Servir el frontend sin interferir con las rutas de la API.
FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
app.mount("/css", StaticFiles(directory=FRONTEND_DIR / "css"), name="css")
app.mount("/js", StaticFiles(directory=FRONTEND_DIR / "js"), name="js")
app.mount("/icons", StaticFiles(directory=FRONTEND_DIR / "icons"), name="icons")


@app.exception_handler(RequestValidationError)
async def query_validation_error(request: Request, exc: RequestValidationError):
    if is_query_request(request.scope):
        # No devolver el cuerpo de la petición, nombres de propiedades arbitrarios ni contexto interno.
        detail = [
            {"loc": error["loc"][:2], "msg": error["msg"], "type": error["type"]}
            for error in exc.errors()[:10]
        ]
        return JSONResponse(status_code=422, content={"detail": detail})
    return await request_validation_exception_handler(request, exc)


def get_uptime_formatted() -> str:
    elapsed = int(time.time() - START_TIME)
    hours, remainder = divmod(elapsed, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours}h {minutes}m {seconds}s"


@app.get("/", include_in_schema=False)
def root():
    """Mostrar el visor geoespacial de APInyc."""
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/manifest.webmanifest", include_in_schema=False)
def web_manifest():
    return FileResponse(FRONTEND_DIR / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    return FileResponse(
        FRONTEND_DIR / "sw.js",
        media_type="text/javascript",
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/offline.html", include_in_schema=False)
def offline_page():
    return FileResponse(FRONTEND_DIR / "offline.html", media_type="text/html")


@app.get("/health/live", include_in_schema=False)
def liveness():
    return {"status": "OK"}


@app.get(
    "/health",
    response_model=HealthResponse,
    tags=["Salud del Sistema"],
    summary="Diagnóstico de salud del sistema y conectividad PostgreSQL"
)
@app.get(
    "/api/health",
    response_model=HealthResponse,
    tags=["Salud del Sistema"],
    include_in_schema=False
)
def health_check():
    """
    Verifica el estado del servidor FastAPI y la conectividad activa
    con PostgreSQL / PostGIS utilizando el pool persistente.
    """
    db_result = test_connection()
    is_healthy = db_result.get("connected", False)

    return HealthResponse(
        status="OK" if is_healthy else "Degraded",
        service="APInyc Python Backend (FastAPI)",
        timestamp=datetime.now(timezone.utc).isoformat(),
        uptime=get_uptime_formatted(),
        database=DatabaseHealth(
            status="Connected" if is_healthy else "Disconnected",
            driver=db_result.get("driver", "psycopg3"),
            poolAvailable=db_result.get("poolAvailable", False),
            error=None if is_healthy else "Base de datos no disponible."
        ),
        ai_service=AIServiceHealth(
            provider="Groq",
            model=settings.GROQ_MODEL,
            configured=bool(settings.GROQ_API_KEY and settings.GROQ_API_KEY != "tu_api_key_aqui")
        )
    )


@app.get(
    "/api/tables",
    response_model=TablesResponse,
    tags=["Metadatos Espaciales"],
    summary="Catálogo de las 5 tablas espaciales del dataset de NYC"
)
def get_tables():
    """
    Retorna el catálogo real de capas espaciales, tipos de geometría,
    SRID y columnas inspeccionadas directamente desde PostgreSQL/PostGIS.
    """
    try:
        tables_data = inspect_real_schema()
        return TablesResponse(
            success=True,
            database=settings.DB_NAME,
            count=len(tables_data),
            tables=[TableInfo(**t) for t in tables_data]
        )
    except Exception as e:
        logger.error("Error al obtener el catálogo de tablas (%s).", type(e).__name__)
        raise HTTPException(status_code=503, detail="El catálogo espacial no está disponible.") from None

def _execute_query_pipeline(
    sql_question: str,
    user_display_question: str,
    start_time: float,
    *,
    geometry: DrawingGeometry | None = None,
    public_query: bool = False,
) -> tuple[bool, QueryResponse]:
    """
    Pipeline canónico único de ejecución segura para todas las consultas:
    1. Traduce la pregunta a SQL o selecciona una plantilla parametrizada si hay dibujo.
    2. Ejecuta la consulta de solo lectura mediante execute_readonly_query()
       (SET TRANSACTION READ ONLY, statement_timeout, EXPLAIN FORMAT JSON, MAX_ROWS).
    3. Transforma los resultados a GeoJSON FeatureCollection conforme a RFC 7946.
    Retorna una tupla: (exito: bool, response: QueryResponse).
    """
    try:
        if geometry is None:
            generated_sql = generate_sql(sql_question)
            if public_query:
                result = execute_readonly_query(generated_sql, public_query=True)
            else:
                result = execute_readonly_query(generated_sql)
        else:
            intent = interpret_drawing_question(sql_question)
            geojson = geometry.model_dump_json()
            generated_sql, params = prepare_drawing_query(sql_question, intent, geojson)
            result = execute_readonly_query(generated_sql, params, drawing_geojson=geojson)

        # Transformación espacial automática a GeoJSON FeatureCollection conforme a RFC 7946
        geojson_data, is_spatial = rows_to_geojson(
            result["columns"],
            result["rows"]
        )

        elapsed_ms = (time.perf_counter() - start_time) * 1000

        return True, QueryResponse(
            success=True,
            question=user_display_question,
            sql=generated_sql,
            modelUsed=settings.GROQ_MODEL,
            rowCount=result["rowCount"],
            truncated=result["truncated"],
            isSpatial=is_spatial,
            data=result["rows"],
            geojson=geojson_data,
            executionTime=f"{elapsed_ms:.2f} ms",
            error=None,
            needsClarification=False
        )

    except InvalidDrawingGeometry as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    except RateLimitError:
        raise HTTPException(
            status_code=429,
            detail="El servicio de consultas alcanzó temporalmente su cuota.",
            headers={"Retry-After": "60"},
        ) from None

    except APITimeoutError:
        raise HTTPException(status_code=504, detail="Se agotó el tiempo para interpretar la consulta.") from None

    except QueryRejected as exc:
        return False, QueryResponse(
            success=False,
            question=user_display_question,
            modelUsed=settings.GROQ_MODEL,
            error=str(exc),
            executionTime=f"{(time.perf_counter() - start_time) * 1000:.2f} ms",
            needsClarification=False
        )

    except Exception as exc:
        logger.error(
            "Error procesando consulta natural (%s)",
            type(exc).__name__
        )
        return False, QueryResponse(
            success=False,
            question=user_display_question,
            modelUsed=settings.GROQ_MODEL,
            error="No fue posible procesar la consulta.",
            executionTime=f"{(time.perf_counter() - start_time) * 1000:.2f} ms",
            needsClarification=False
        )


@app.post(
    "/api/query",
    response_model=QueryResponse,
    tags=["Consultas con IA"],
    summary="Consultar la base NYC en lenguaje natural",
    openapi_extra={"parameters": [{
        "name": "X-API-Key", "in": "header", "required": False,
        "description": "Requerida para clientes de API; el visor público usa una política SQL más restrictiva.",
        "schema": {"type": "string", "format": "password"}
    }]}
)
def natural_language_query(request: QueryRequest, http_request: Request):
    """
    Traduce una pregunta a SQL mediante Groq y ejecuta la consulta
    con las validaciones y restricciones configuradas.
    Soporta aclaraciones conversacionales para operaciones ST_Buffer sin distancia.
    """
    start = time.perf_counter()
    public_query = getattr(http_request.state, "public_query", False)

    if request.geometry is not None:
        _, response = _execute_query_pipeline(
            request.question, request.question, start, geometry=request.geometry
        )
        return response

    # -------------------------------------------------------------
    # RUTA 1: RESPUESTA A UNA ACLARACIÓN PENDIENTE
    # -------------------------------------------------------------
    if request.clarificationId:
        acquired, state, reason = clarification_store.acquire_for_processing(request.clarificationId)

        if reason == "ALREADY_PROCESSING":
            return QueryResponse(
                success=False,
                question=request.question,
                error="Esta aclaración ya se está procesando en una solicitud simultánea.",
                executionTime=f"{(time.perf_counter() - start) * 1000:.2f} ms"
            )

        if not acquired or not state:
            return QueryResponse(
                success=False,
                question=request.question,
                error="La sesión de aclaración ha expirado o no es válida. Por favor, formula tu consulta nuevamente.",
                executionTime=f"{(time.perf_counter() - start) * 1000:.2f} ms"
            )

        needs_release = True
        try:
            # Validar la respuesta del usuario con distance_parser
            dist_res = parse_clarification_response(request.question)

            if dist_res.status != DistanceStatus.VALID:
                attempts, exhausted = clarification_store.record_failed_attempt(request.clarificationId)
                # record_failed_attempt terminó con éxito y liberó is_processing atómicamente
                needs_release = False

                if exhausted:
                    return QueryResponse(
                        success=False,
                        question=request.question,
                        error="Has superado el límite de intentos (3/3). Por favor, formula nuevamente tu consulta desde el inicio.",
                        executionTime=f"{(time.perf_counter() - start) * 1000:.2f} ms"
                    )

                if dist_res.status == DistanceStatus.OUT_OF_RANGE:
                    prompt_msg = f"{dist_res.error_message} (intento {attempts}/3). Por favor, indica un valor válido:"
                else:
                    prompt_msg = f"No pude entender la distancia (intento {attempts}/3). Por favor, indica una distancia válida en metros o kilómetros (ej: 500 metros, 1 km):"

                return QueryResponse(
                    success=True,
                    question=request.question,
                    needsClarification=True,
                    clarificationPrompt=prompt_msg,
                    clarificationId=request.clarificationId,
                    clarificationType="buffer_distance",
                    executionTime=f"{(time.perf_counter() - start) * 1000:.2f} ms"
                )

            # Distancia válida: enriquecer la consulta original sin alterar groq_service.py
            effective_question = f"{state.original_question} con un buffer de {dist_res.distance_m} metros"

            # Reutilizar exactamente el pipeline seguro canónico
            # H-6: Pasar effective_question como user_display_question para conservar el contexto completo
            success, response = _execute_query_pipeline(
                effective_question, effective_question, start, public_query=public_query
            )

            if success:
                # Eliminar la aclaración únicamente tras éxito confirmado de ejecución
                clarification_store.remove(request.clarificationId)
                needs_release = False
            else:
                # Conservar clarificationId en la respuesta de error para trazabilidad y reintento
                response.clarificationId = request.clarificationId

            return response
        finally:
            # H-4: Garantizar la liberación de procesamiento si no fue resuelto ni registrado como fallo atómico
            if needs_release:
                clarification_store.release_processing(request.clarificationId)

    # -------------------------------------------------------------
    # RUTA 2: CONSULTA INICIAL
    # -------------------------------------------------------------
    if is_buffer_intent(request.question):
        dist_res = inspect_distance(request.question)

        # 2.1 Distancia explícita fuera de rango permitido -> Error de validación inmediato
        if dist_res.status == DistanceStatus.OUT_OF_RANGE:
            return QueryResponse(
                success=False,
                question=request.question,
                error=dist_res.error_message,
                needsClarification=False,
                executionTime=f"{(time.perf_counter() - start) * 1000:.2f} ms"
            )

        # 2.2 Distancia ausente -> Iniciar ciclo de aclaración
        if dist_res.status == DistanceStatus.ABSENT:
            new_id = clarification_store.save(request.question, "buffer_distance")
            return QueryResponse(
                success=True,
                question=request.question,
                needsClarification=True,
                clarificationPrompt="¿De cuántos metros deseas el buffer?",
                clarificationId=new_id,
                clarificationType="buffer_distance",
                executionTime=f"{(time.perf_counter() - start) * 1000:.2f} ms"
            )

        # 2.3 Distancia explícita válida -> Continúa a ejecución directa

    # -------------------------------------------------------------
    # RUTA 3: CONSULTA NORMAL O BUFFER COMPLETO VÁLIDO
    # -------------------------------------------------------------
    _, response = _execute_query_pipeline(request.question, request.question, start, public_query=public_query)
    return response


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=settings.PORT, reload=True, proxy_headers=False)
