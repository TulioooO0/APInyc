import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.services.distance_parser import (
    DistanceStatus,
    MAX_DISTANCE_METERS,
    METRIC_UNITS_REGEX,
    MIN_DISTANCE_METERS,
    SORTED_SPANISH_NUMBER_WORDS,
    SUBWAY_TRANSIT_PATTERN,
    parse_clarification_response,
)
from app.services.query_service import DRAWING_26918_SQL, MAX_ROWS, QueryRejected


Layer = Literal["stations", "streets", "neighborhoods", "census_blocks", "homicides"]
LAYERS = {
    "stations": ("public.nyc_subway_stations", "t.gid, t.name"),
    "streets": ("public.nyc_streets", "t.gid, t.name"),
    "neighborhoods": ("public.nyc_neighborhoods", "t.gid, t.name"),
    "census_blocks": ("public.nyc_census_blocks", "t.gid, t.blkid"),
    "homicides": ("public.nyc_homicides", "t.gid"),
}
WORDS = "|".join(re.escape(word) for word, _ in SORTED_SPANISH_NUMBER_WORDS)
DISTANCE_VALUE = rf"(?:[+-]?\d+(?:[.,]\d+)?|{WORDS})"
EXPLICIT_DISTANCE = re.compile(
    rf"(?<![\w.,+-]){DISTANCE_VALUE}\s*{METRIC_UNITS_REGEX}",
    re.IGNORECASE,
)
DISTANCE_ALTERNATIVE = re.compile(
    rf"(?<!\w){DISTANCE_VALUE}\s*(?:[-–—/]|\b[oay]\b)\s*$", re.IGNORECASE
)


class DrawingIntent(BaseModel):
    """Opciones cerradas; nunca se acepta SQL ni identificadores de la respuesta de Groq."""

    model_config = ConfigDict(extra="forbid", strict=True)
    layer: Layer
    operation: Literal["intersects", "within_distance"]
    mode: Literal["list", "count"]
    distance_m: float | None = Field(default=None, ge=MIN_DISTANCE_METERS, le=MAX_DISTANCE_METERS)


def prepare_drawing_query(question: str, intent: DrawingIntent, geojson: str) -> tuple[str, tuple]:
    table, columns = LAYERS[intent.layer]
    params: tuple = (geojson,)
    if intent.operation == "within_distance":
        question = SUBWAY_TRANSIT_PATTERN.sub(" ", question)
        matches = list(EXPLICIT_DISTANCE.finditer(question))
        error = "Indica una sola distancia explícita entre 1 m y 50 km."
        if len(matches) != 1 or DISTANCE_ALTERNATIVE.search(question[:matches[0].start()]):
            raise QueryRejected(error)
        distance = parse_clarification_response(matches[0].group())
        if distance.status != DistanceStatus.VALID or distance.distance_m != intent.distance_m:
            raise QueryRejected(error)
        predicate = "ST_DWithin(t.geom, drawing.geom, %s::double precision)"
        params += (distance.distance_m,)
    else:
        if intent.distance_m is not None:
            raise QueryRejected("La operación de intersección no admite una distancia.")
        predicate = "ST_Intersects(t.geom, drawing.geom)"

    source = (
        f"FROM {table} AS t CROSS JOIN "
        f"(SELECT {DRAWING_26918_SQL} AS geom) AS drawing WHERE {predicate}"
    )
    if intent.mode == "count":
        return f"SELECT COUNT(*) AS total {source}", params

    sql = (
        f"SELECT {columns}, ST_AsGeoJSON(ST_Transform(t.geom, 4326))::json AS geom "
        f"{source} ORDER BY t.gid LIMIT %s"
    )
    return sql, params + (MAX_ROWS + 1,)
