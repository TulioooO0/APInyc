from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field, field_validator


class QueryRequest(BaseModel):
    """Solicitud de consulta en lenguaje natural enviada por el usuario o app móvil."""
    question: str = Field(
        ...,
        description="Pregunta en lenguaje natural en español o inglés.",
        examples=["¿Cuántas estaciones de metro hay en Manhattan?"]
    )
    clarificationId: Optional[str] = Field(
        None,
        description="Identificador de la aclaración pendiente que se está respondiendo."
    )

    @field_validator("question")
    @classmethod
    def validate_question(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 3:
            raise ValueError("La pregunta debe contener al menos 3 caracteres significativos.")
        if len(cleaned) > 1000:
            raise ValueError("La pregunta no puede superar los 1000 caracteres.")
        return cleaned


class QueryResponse(BaseModel):
    """Respuesta estandarizada de consulta para el chatbot y la app móvil."""
    success: bool = Field(True, description="Indica si la consulta fue exitosa.")
    question: str = Field(..., description="Pregunta original formulada por el usuario.")
    sql: Optional[str] = Field(None, description="Sentencia SQL PostGIS generada.")
    modelUsed: Optional[str] = Field(None, description="Modelo de IA utilizado para la traducción.")
    rowCount: int = Field(0, description="Cantidad de filas devueltas por PostgreSQL.")
    isSpatial: bool = Field(False, description="Indica si la respuesta contiene geometrías espaciales GeoJSON.")
    data: List[Dict[str, Any]] = Field(default_factory=list, description="Resultados tabulares originales.")
    geojson: Optional[Dict[str, Any]] = Field(None, description="FeatureCollection GeoJSON conforme a RFC 7946 si hay geometría.")
    executionTime: Optional[str] = Field(None, description="Tiempo de ejecución de la consulta (ej. '15ms').")
    error: Optional[str] = Field(None, description="Mensaje de error si la consulta falló.")
    needsClarification: bool = Field(
        False,
        description="Indica si la solicitud requiere aclaración adicional del usuario."
    )
    clarificationPrompt: Optional[str] = Field(
        None,
        description="Mensaje de aclaración dirigido al usuario."
    )
    clarificationId: Optional[str] = Field(
        None,
        description="Identificador único para correlacionar la aclaración."
    )
    clarificationType: Optional[str] = Field(
        None,
        description="Tipo de aclaración (ej: 'buffer_distance')."
    )


class BatchQueryRequest(BaseModel):
    """Solicitud para procesar múltiples preguntas en lote."""
    questions: List[str] = Field(
        ...,
        description="Lista de preguntas a procesar secuencialmente (máximo 20).",
        min_length=1,
        max_length=20
    )


class BatchQueryItem(BaseModel):
    """Resultado individual dentro de un lote de preguntas."""
    question: str
    success: bool
    sql: Optional[str] = None
    rowCount: int = 0
    isSpatial: bool = False
    data: List[Dict[str, Any]] = Field(default_factory=list)
    geojson: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


class BatchQueryResponse(BaseModel):
    """Respuesta consolidada de un lote de preguntas."""
    success: bool = True
    total: int
    successful: int
    failed: int
    results: List[BatchQueryItem]


class ColumnInfo(BaseModel):
    """Información de una columna en una tabla PostGIS."""
    name: str
    dataType: str
    nullable: bool


class TableInfo(BaseModel):
    """Metadatos de una tabla espacial en el dataset de NYC."""
    tableName: str
    geometryColumn: Optional[str] = None
    geometryType: Optional[str] = None
    srid: Optional[int] = None
    columns: List[ColumnInfo] = Field(default_factory=list)


class TablesResponse(BaseModel):
    """Respuesta del endpoint /api/tables con el catálogo de capas espaciales."""
    success: bool = True
    database: str
    count: int
    tables: List[TableInfo]


class DatabaseHealth(BaseModel):
    """Estado de conectividad y del pool de conexiones PostgreSQL."""
    status: str
    host: Optional[str] = None
    port: Optional[int] = None
    database: Optional[str] = None
    driver: str = "psycopg3"
    poolAvailable: bool = False
    error: Optional[str] = None


class AIServiceHealth(BaseModel):
    """Estado del proveedor de IA configurado."""
    provider: str
    model: str
    configured: bool


class HealthResponse(BaseModel):
    """Respuesta del diagnóstico de salud del backend."""
    status: str
    service: str
    timestamp: str
    uptime: str
    database: DatabaseHealth
    ai_service: AIServiceHealth
