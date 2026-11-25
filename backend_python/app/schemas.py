import json
from typing import List, Dict, Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator


MAX_DRAWING_VERTICES = 1000
MAX_DRAWING_BYTES = 32 * 1024


class DrawingGeometry(BaseModel):
    """Geometría GeoJSON 2D en WGS84, sin propiedades ni CRS personalizado."""

    model_config = ConfigDict(extra="forbid")
    type: Literal["Point", "LineString", "Polygon"]
    coordinates: list[Any]

    @model_validator(mode="after")
    def validate_coordinates(self):
        vertices = 0

        def position(value):
            nonlocal vertices
            vertices += 1
            if vertices > MAX_DRAWING_VERTICES:
                raise ValueError(f"El dibujo supera los {MAX_DRAWING_VERTICES} vértices permitidos.")
            if not isinstance(value, list) or len(value) != 2:
                raise ValueError("Cada posición debe contener [longitud, latitud].")
            lon, lat = value
            if (type(lon) not in (int, float) or type(lat) not in (int, float)
                    or not (-180 <= lon <= 180 and -90 <= lat <= 90)):
                raise ValueError("Las coordenadas deben ser números finitos en el rango WGS84.")

        if self.type == "Point":
            position(self.coordinates)
        elif self.type == "LineString":
            if len(self.coordinates) < 2:
                raise ValueError("La línea debe tener al menos dos posiciones.")
            for value in self.coordinates:
                position(value)
        else:
            if not self.coordinates:
                raise ValueError("El polígono debe tener al menos un anillo.")
            for ring in self.coordinates:
                if not isinstance(ring, list) or len(ring) < 4:
                    raise ValueError("Cada anillo debe tener al menos cuatro posiciones.")
                for value in ring:
                    position(value)
                if ring[0] != ring[-1]:
                    raise ValueError("Cada anillo del polígono debe estar cerrado.")

        if len(json.dumps(self.model_dump(), separators=(",", ":")).encode("utf-8")) > MAX_DRAWING_BYTES:
            raise ValueError("El dibujo supera el tamaño GeoJSON permitido.")
        return self


class QueryRequest(BaseModel):
    """Solicitud de consulta en lenguaje natural enviada por el usuario o app móvil."""

    # Pydantic valida este campo antes que question para que esté disponible en info.data.
    clarificationId: Optional[str] = Field(
        None,
        description="Identificador de la aclaración pendiente que se está respondiendo."
    )
    question: str = Field(
        ...,
        description="Pregunta en lenguaje natural en español o inglés.",
        examples=["¿Cuántas estaciones de metro hay en Manhattan?"]
    )
    geometry: Optional[DrawingGeometry] = Field(
        None, description="Dibujo opcional: geometría GeoJSON 2D en EPSG:4326."
    )

    @field_validator("question")
    @classmethod
    def validate_question(cls, v: str, info: ValidationInfo) -> str:
        cleaned = v.strip()
        is_numeric_clarification = info.data.get("clarificationId") and cleaned.isdecimal()
        if len(cleaned) < 3 and not is_numeric_clarification:
            raise ValueError("La pregunta debe contener al menos 3 caracteres significativos.")
        if len(cleaned) > 1000:
            raise ValueError("La pregunta no puede superar los 1000 caracteres.")
        return cleaned

    @field_validator("geometry")
    @classmethod
    def validate_drawing_context(cls, geometry: Optional[DrawingGeometry], info: ValidationInfo):
        if geometry is not None and info.data.get("clarificationId"):
            raise ValueError("No se puede adjuntar un dibujo a una aclaración pendiente.")
        return geometry


class QueryResponse(BaseModel):
    """Respuesta estandarizada de consulta para el chatbot y la app móvil."""
    success: bool = Field(True, description="Indica si la consulta fue exitosa.")
    question: str = Field(..., description="Pregunta original formulada por el usuario.")
    sql: Optional[str] = Field(None, description="Sentencia SQL PostGIS generada.")
    modelUsed: Optional[str] = Field(None, description="Modelo de IA utilizado para la traducción.")
    rowCount: int = Field(0, description="Cantidad de filas devueltas por PostgreSQL.")
    truncated: bool = Field(False, description="Indica si se omitieron filas por el límite de resultados.")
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
