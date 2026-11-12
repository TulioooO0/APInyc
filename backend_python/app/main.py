import time
import logging
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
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
    QueryRequest,
    QueryResponse
)
from app.services.groq_service import generate_sql
from app.services.query_service import execute_readonly_query
from app.services.geojson_service import rows_to_geojson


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
        logger.error(f"Error al inicializar pool de conexiones durante startup: {e}")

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

# Configuración de CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_uptime_formatted() -> str:
    elapsed = int(time.time() - START_TIME)
    hours, remainder = divmod(elapsed, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours}h {minutes}m {seconds}s"


@app.get("/", tags=["General"])
def root():
    """Ruta raíz de bienvenida e información del servicio."""
    return {
        "message": "Bienvenido a la API de Consultas PostGIS en Lenguaje Natural (Backend Python)",
        "framework": "FastAPI",
        "version": "1.0.0",
        "docs": "/docs",
        "health": "/health",
        "tables": "/api/tables",
        "phase": "Fase 2: Modelos Pydantic, Pool psycopg3 y catálogo de capas espaciales"
    }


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
            host=db_result.get("host"),
            port=db_result.get("port"),
            database=db_result.get("database"),
            driver=db_result.get("driver", "psycopg3"),
            poolAvailable=db_result.get("poolAvailable", False),
            error=db_result.get("error")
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
        logger.error(f"Error al obtener catálogo de tablas: {e}")
        raise HTTPException(status_code=500, detail=f"Error al consultar metadatos espaciales: {e}")

@app.post(
    "/api/query",
    response_model=QueryResponse,
    tags=["Consultas con IA"],
    summary="Consultar la base NYC en lenguaje natural"
)
def natural_language_query(request: QueryRequest):
    """
    Traduce una pregunta a SQL mediante Groq y ejecuta la consulta
    con las validaciones y restricciones configuradas.
    """
    start = time.perf_counter()
    generated_sql = None

    try:
        generated_sql = generate_sql(request.question)
        result = execute_readonly_query(generated_sql)

        # Transformación espacial automática a GeoJSON FeatureCollection conforme a RFC 7946
        geojson_data, is_spatial = rows_to_geojson(
            result["columns"],
            result["rows"]
        )

        elapsed_ms = (time.perf_counter() - start) * 1000

        return QueryResponse(
            success=True,
            question=request.question,
            sql=generated_sql,
            modelUsed=settings.GROQ_MODEL,
            rowCount=result["rowCount"],
            isSpatial=is_spatial,
            data=result["rows"],
            geojson=geojson_data,
            executionTime=f"{elapsed_ms:.2f} ms",
            error=None
        )

    except ValueError as exc:
        logger.warning("Consulta rechazada: %s", str(exc))
        return QueryResponse(
            success=False,
            question=request.question,
            sql=generated_sql,
            modelUsed=settings.GROQ_MODEL,
            error=str(exc),
            executionTime=f"{(time.perf_counter() - start) * 1000:.2f} ms"
        )

    except Exception as exc:
        logger.error(
            "Error procesando consulta natural (%s)",
            type(exc).__name__
        )
        return QueryResponse(
            success=False,
            question=request.question,
            sql=generated_sql,
            modelUsed=settings.GROQ_MODEL,
            error=(
                "No fue posible procesar la consulta. "
                "Revisa los registros del backend para conocer la causa."
            ),
            executionTime=f"{(time.perf_counter() - start) * 1000:.2f} ms"
        )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=settings.PORT, reload=True)
