"""
Módulo de Detección e Interpretación de Distancias para APInyc (Fase 1)

Responsabilidades:
1. Detectar intenciones de buffer / área de influencia sin interferir con consultas
   de proximidad (ST_DWithin) ni búsquedas generales.
2. Desambiguar "metro" como unidad de medida vs. sistema de transporte (H-1: "línea 1 del metro").
3. Diferenciar la distancia del buffer frente a distancias de filtros espaciales secundarios
   (H-2: "buffer en estaciones a menos de 200 metros de Central Park").
4. Soportar números cardinales escritos en letras en español (H-3: "cien metros", "tres kilómetros").
5. Priorizar expresiones compuestas ("diez mil", "cinco mil", "dos mil") sobre palabras simples
   ("mil") para evitar truncamientos erróneos a 1000 metros.
6. Extraer y normalizar expresiones métricas al sistema nativo EPSG:26918 (metros).
7. Diferenciar estrictamente tres estados:
   - Distancia ausente (ABSENT).
   - Distancia explícita válida (VALID, entre 1 metro y 50.000 metros).
   - Distancia explícita fuera de rango (OUT_OF_RANGE).
"""

import re
from enum import Enum
from dataclasses import dataclass
from typing import Optional, Tuple


class DistanceStatus(Enum):
    ABSENT = "ABSENT"                 # No se especifica ninguna distancia para el buffer
    VALID = "VALID"                   # Distancia válida dentro de los límites
    OUT_OF_RANGE = "OUT_OF_RANGE"     # Distancia detectada pero fuera de límites permitidos


@dataclass
class DistanceExtractionResult:
    status: DistanceStatus
    distance_m: Optional[float] = None
    raw_value: Optional[float] = None
    raw_unit: Optional[str] = None
    error_message: Optional[str] = None


# Límites operacionales seguros para PostGIS en NYC (SRID 26918, metros)
MIN_DISTANCE_METERS: float = 1.0
MAX_DISTANCE_METERS: float = 50000.0  # 50 kilómetros cubre ampliamente el área metropolitana de NYC

# Patrón de palabras clave que denotan inequívocamente una operación ST_Buffer
BUFFER_INTENT_PATTERN = re.compile(
    r"\b(buffer|área\s+de\s+influencia|area\s+de\s+influencia|zona\s+de\s+influencia|"
    r"zona\s+de\s+cobertura|área\s+de\s+cobertura|area\s+de\s+cobertura|radio\s+de\s+influencia)\b",
    re.IGNORECASE
)

# Patrones del sistema de metro/subway que colisionan con la unidad métrica (H-1)
# Expresiones como "línea 1 del metro", "ruta 7 metro", "estación 2 del metro"
SUBWAY_TRANSIT_PATTERN = re.compile(
    r"\b(?:l[íi]nea|ruta|estaci[óo]n|tren|parada)\s+(?:\d+|un|uno|dos|tres|cuatro|cinco|seis|siete|[a-z0-9]+)\s*(?:del\s+)?metro\b",
    re.IGNORECASE
)
SUBWAY_SYSTEM_REFERENCE = re.compile(
    r"\b(?:del|al|el)\s+metro\b",
    re.IGNORECASE
)

# Diccionario de números cardinales frecuentes en español (H-3)
SPANISH_NUMBER_WORDS = {
    "medio": 0.5,
    "un": 1.0,
    "uno": 1.0,
    "una": 1.0,
    "dos": 2.0,
    "tres": 3.0,
    "cuatro": 4.0,
    "cinco": 5.0,
    "seis": 6.0,
    "siete": 7.0,
    "ocho": 8.0,
    "nueve": 9.0,
    "diez": 10.0,
    "quince": 15.0,
    "veinte": 20.0,
    "veinticinco": 25.0,
    "treinta": 30.0,
    "cincuenta": 50.0,
    "cien": 100.0,
    "ciento": 100.0,
    "doscientos": 200.0,
    "doscientas": 200.0,
    "trescientos": 300.0,
    "trescientas": 300.0,
    "cuatrocientos": 400.0,
    "cuatrocientas": 400.0,
    "quinientos": 500.0,
    "quinientas": 500.0,
    "seiscientos": 600.0,
    "setecientos": 700.0,
    "ochocientos": 800.0,
    "novecientos": 900.0,
    "mil": 1000.0,
    "dos mil": 2000.0,
    "tres mil": 3000.0,
    "cuatro mil": 4000.0,
    "cinco mil": 5000.0,
    "seis mil": 6000.0,
    "siete mil": 7000.0,
    "ocho mil": 8000.0,
    "nueve mil": 9000.0,
    "diez mil": 10000.0,
    "veinte mil": 20000.0,
    "treinta mil": 30000.0,
    "cincuenta mil": 50000.0,
}

# Lista de tuplas ordenadas por longitud de palabra descendente
# para garantizar que expresiones compuestas ("diez mil", "cinco mil", "dos mil")
# se evalúen SIEMPRE antes que palabras individuales ("mil", "dos")
SORTED_SPANISH_NUMBER_WORDS = sorted(
    SPANISH_NUMBER_WORDS.items(),
    key=lambda item: len(item[0]),
    reverse=True
)

# Regex para unidades métricas admitidas
METRIC_UNITS_REGEX = r"(?P<unit>kil[oó]metros?|km|metros?|mts?|m)\b"

# Distancia explícitamente vinculada al buffer (H-2)
# Ejemplos: "buffer de 500 metros", "área de influencia con un radio de 1 km", "radio de 300 m"
BUFFER_BOUND_DISTANCE_PATTERN = re.compile(
    r"\b(?:buffer|área\s+de\s+influencia|area\s+de\s+influencia|zona\s+de\s+influencia|"
    r"zona\s+de\s+cobertura|área\s+de\s+cobertura|area\s+de\s+cobertura)\s+"
    r"(?:de|con|en)?\s*(?:un\s+)?(?:radio\s+de\s+|distancia\s+de\s+|tamaño\s+de\s+)?"
    r"(?P<val>[+-]?\d+(?:[.,]\d+)?|[a-záéíóú\s]+?)\s*" + METRIC_UNITS_REGEX,
    re.IGNORECASE
)

RADIO_BOUND_DISTANCE_PATTERN = re.compile(
    r"\b(?:con\s+(?:un\s+)?radio\s+de|radio\s+de|con\s+(?:una\s+)?distancia\s+de|con\s+(?:un\s+)?tamaño\s+de)\s+"
    r"(?P<val>[+-]?\d+(?:[.,]\d+)?|[a-záéíóú\s]+?)\s*" + METRIC_UNITS_REGEX,
    re.IGNORECASE
)

# Filtro de proximidad secundario (H-2: "estaciones a menos de 200 metros de Central Park")
PROXIMITY_FILTER_PATTERN = re.compile(
    r"\b(?:a\s+menos\s+de|a\s+m[áa]s\s+de|dentro\s+de|a\s+cerca\s+de|a)\s+"
    r"[+-]?\d+(?:[.,]\d+)?\s*(?:kil[oó]metros?|km|metros?|mts?|m)\s+de\b",
    re.IGNORECASE
)

# Patrón genérico para número con unidad métrica
GENERAL_DISTANCE_WITH_UNIT = re.compile(
    r"(?P<val>[+-]?\d+(?:[.,]\d+)?)\s*" + METRIC_UNITS_REGEX,
    re.IGNORECASE
)


def is_buffer_intent(text: str) -> bool:
    """
    Determina si el texto expresa la intención de generar un buffer o área de influencia.
    No coincide con consultas simples de proximidad ("cerca de", "a menos de").
    """
    if not text or not isinstance(text, str):
        return False
    return bool(BUFFER_INTENT_PATTERN.search(text))


def _normalize_unit_to_meters(value: float, unit: str) -> float:
    """Convierte un valor numérico con su unidad métrica a metros."""
    unit_lower = unit.lower().strip()
    if unit_lower in ("km", "kilómetro", "kilometro", "kilómetros", "kilometros"):
        return value * 1000.0
    return value


def _evaluate_range(meters: float, raw_val: float, raw_unit: str) -> DistanceExtractionResult:
    """Evalúa si los metros calculados se encuentran dentro del rango permitido."""
    if MIN_DISTANCE_METERS <= meters <= MAX_DISTANCE_METERS:
        return DistanceExtractionResult(
            status=DistanceStatus.VALID,
            distance_m=round(meters, 2),
            raw_value=raw_val,
            raw_unit=raw_unit
        )

    # Fuera de rango
    unit_repr = raw_unit if raw_unit else "metros"
    err = (
        f"La distancia del buffer ({raw_val} {unit_repr}) está fuera del rango permitido "
        f"(entre {int(MIN_DISTANCE_METERS)} metro y {int(MAX_DISTANCE_METERS // 1000)} kilómetros)."
    )
    return DistanceExtractionResult(
        status=DistanceStatus.OUT_OF_RANGE,
        distance_m=round(meters, 2),
        raw_value=raw_val,
        raw_unit=raw_unit,
        error_message=err
    )


def _parse_numeric_or_word_value(val_str: str) -> Optional[float]:
    """Interpreta un string como número directo o palabra numérica en español."""
    cleaned = val_str.strip().lower()
    if cleaned in SPANISH_NUMBER_WORDS:
        return SPANISH_NUMBER_WORDS[cleaned]

    try:
        return float(cleaned.replace(",", "."))
    except ValueError:
        return None


def inspect_distance(text: str) -> DistanceExtractionResult:
    """
    Inspecciona si una consulta general contiene una distancia explícita para el buffer.
    
    Aplica desambiguaciones:
    - H-1: Ignora menciones al sistema de metro ("línea 1 del metro", "ruta 7 metro").
    - H-2: Ignora distancias de filtros secundarios ("a menos de 200 metros de Central Park").
    - H-3: Soporta números cardinales en letras ("cien metros", "tres kilómetros").
    - Prioridad: Expresiones compuestas ("dos mil", "cinco mil", "diez mil") se evalúan antes que "mil".
    
    Diferencia tres situaciones:
    1. Distancia ausente (DistanceStatus.ABSENT).
    2. Distancia explícita válida (DistanceStatus.VALID).
    3. Distancia explícita fuera de rango (DistanceStatus.OUT_OF_RANGE).
    """
    if not text or not isinstance(text, str):
        return DistanceExtractionResult(status=DistanceStatus.ABSENT)

    # 1. Desambiguación H-1: Remover referencias al sistema de metro para no confundirlas con metros
    text_sanitized = SUBWAY_TRANSIT_PATTERN.sub(" [SUBWAY_LINE] ", text)
    text_sanitized = SUBWAY_SYSTEM_REFERENCE.sub(" [SUBWAY_SYS] ", text_sanitized)

    # 2. Desambiguación H-2: Verificar primero si la distancia está directamente ligada al buffer o radio
    match_bound = BUFFER_BOUND_DISTANCE_PATTERN.search(text_sanitized)
    if not match_bound:
        match_bound = RADIO_BOUND_DISTANCE_PATTERN.search(text_sanitized)

    if match_bound:
        val_str = match_bound.group("val").strip()
        unit_str = match_bound.group("unit").strip()
        val_num = _parse_numeric_or_word_value(val_str)
        if val_num is not None:
            meters = _normalize_unit_to_meters(val_num, unit_str)
            return _evaluate_range(meters, val_num, unit_str)

    # 3. Comprobar si existe un filtro de proximidad en el texto (H-2)
    # Si existe "a menos de 200 metros de Central Park" y NO había distancia ligada al buffer,
    # significa que la distancia presente pertenece al filtro, NO al buffer.
    if PROXIMITY_FILTER_PATTERN.search(text_sanitized):
        # La distancia pertenece al filtro espacial, no al buffer
        return DistanceExtractionResult(status=DistanceStatus.ABSENT)

    # 4. Búsqueda de expresiones con palabras numéricas en español (H-3)
    # Evaluadas en orden de mayor a menor longitud para priorizar términos compuestos
    for word, num in SORTED_SPANISH_NUMBER_WORDS:
        pattern = re.compile(
            rf"\b{re.escape(word)}\s+{METRIC_UNITS_REGEX}",
            re.IGNORECASE
        )
        match_word = pattern.search(text_sanitized)
        if match_word:
            unit_str = match_word.group("unit")
            meters = _normalize_unit_to_meters(num, unit_str)
            return _evaluate_range(meters, num, unit_str)

    # 5. Búsqueda genérica de número con unidad métrica
    match_gen = GENERAL_DISTANCE_WITH_UNIT.search(text_sanitized)
    if match_gen:
        val_str = match_gen.group("val").replace(",", ".")
        unit_str = match_gen.group("unit")
        try:
            val_num = float(val_str)
            meters = _normalize_unit_to_meters(val_num, unit_str)
            return _evaluate_range(meters, val_num, unit_str)
        except ValueError:
            pass

    return DistanceExtractionResult(status=DistanceStatus.ABSENT)


def parse_clarification_response(text: str) -> DistanceExtractionResult:
    """
    Interpreta y valida la respuesta del usuario en el Turno 2 (respuesta directa al prompt).
    En este contexto, el usuario responde directamente la distancia solicitada.
    
    Acepta:
    - Expresiones compuestas y simples con unidades: "dos mil metros", "cinco mil metros", "500 metros", "1.5 km".
    - Números directos sin unidad (interpretados en metros): "500", "1000", "2000".
    - Palabras numéricas aisladas (simples y compuestas): "dos mil", "cinco mil", "diez mil", "quinientos", "cien".
    
    Retorna DistanceExtractionResult con estado VALID, OUT_OF_RANGE o ABSENT.
    """
    if not text or not isinstance(text, str):
        return DistanceExtractionResult(
            status=DistanceStatus.ABSENT,
            error_message="No se recibió ninguna respuesta."
        )

    cleaned = text.strip()
    if not cleaned:
        return DistanceExtractionResult(
            status=DistanceStatus.ABSENT,
            error_message="La respuesta está vacía."
        )

    # 1. Desambiguación H-1 en respuestas directas: Si el usuario responde "línea 1 metro", descartar
    if SUBWAY_TRANSIT_PATTERN.search(cleaned):
        return DistanceExtractionResult(
            status=DistanceStatus.ABSENT,
            error_message="La respuesta menciona una línea o estación de metro en lugar de una distancia válida."
        )

    # 2. Intentar extraer distancia con unidad o forma textual (utiliza SORTED_SPANISH_NUMBER_WORDS)
    res = inspect_distance(cleaned)
    if res.status != DistanceStatus.ABSENT:
        return res

    # 3. Verificar si es un número aislado directo (se asume en metros)
    bare_number_match = re.match(r"^[+-]?\d+(?:[.,]\d+)?$", cleaned)
    if bare_number_match:
        try:
            num = float(cleaned.replace(",", "."))
            return _evaluate_range(num, num, "metros")
        except ValueError:
            pass

    # 4. Verificar si es una palabra numérica aislada (simple o compuesta: "dos mil", "quinientos" -> metros)
    cleaned_lower = cleaned.lower()
    if cleaned_lower in SPANISH_NUMBER_WORDS:
        num = SPANISH_NUMBER_WORDS[cleaned_lower]
        return _evaluate_range(num, num, "metros")

    # 5. No fue posible interpretar un valor numérico o distancia
    return DistanceExtractionResult(
        status=DistanceStatus.ABSENT,
        error_message="No fue posible interpretar una distancia válida en la respuesta."
    )
