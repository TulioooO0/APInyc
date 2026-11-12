"""
Módulo Oficial de Validación SQL para APInyc

Responsabilidad exclusiva:
1. Validar consultas SQL de solo lectura (únicamente SELECT).
2. Rechazar inyecciones de comandos múltiples encadenados con punto y coma (;).
3. Rechazar mutaciones DML (INSERT, UPDATE, DELETE, MERGE, etc.).
4. Rechazar comandos DDL (CREATE, ALTER, DROP, TRUNCATE, etc.) y administrativos.
5. Bloquear funciones peligrosas del sistema (PG_SLEEP, PG_READ_FILE, DBLINK, etc.).
6. Rechazar comentarios dentro de la consulta para evitar ambigüedades.
7. Rechazar consultas CTE (WITH) en esta etapa para estricto control.
8. Limpiar respuestas de IA (etiquetas <think>, bloques Markdown, texto previo).

LIMITACIONES Y RECOMENDACIÓN DE SEGURIDAD EN POSTGRESQL:
El análisis estático léxico y sintáctico mitiga la gran mayoría de intentos de inyección y
mutación accidental. Sin embargo, no sustituye el principio de mínimo privilegio en el motor de base de datos.
RECOMENDACIÓN CRÍTICA PARA PRODUCCIÓN:
El usuario de PostgreSQL utilizado por la API (DB_USER) debe ser un rol de SOLO LECTURA:
    CREATE ROLE api_readonly WITH LOGIN PASSWORD '...';
    GRANT CONNECT ON DATABASE nyc TO api_readonly;
    GRANT USAGE ON SCHEMA public TO api_readonly;
    GRANT SELECT ON ALL TABLES IN SCHEMA public TO api_readonly;
    ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO api_readonly;
    ALTER ROLE api_readonly SET default_transaction_read_only = on;
"""

import re
import sqlparse
from sqlparse import tokens as T

FORBIDDEN_KEYWORDS = {
    "INSERT", "UPDATE", "DELETE", "MERGE",
    "CREATE", "ALTER", "DROP", "TRUNCATE",
    "GRANT", "REVOKE", "CALL", "DO",
    "COPY", "VACUUM", "ANALYZE", "REFRESH",
    "REINDEX", "CLUSTER", "COMMENT",
    "SET", "RESET", "DISCARD", "PREPARE",
    "EXECUTE", "DEALLOCATE", "LISTEN", "NOTIFY",
    "UNLISTEN", "LOAD", "INTO", "LOCK"
}

FORBIDDEN_FUNCTIONS = {
    "PG_SLEEP",
    "PG_READ_FILE",
    "PG_READ_BINARY_FILE",
    "PG_LS_DIR",
    "DBLINK",
    "DBLINK_EXEC",
    "LO_IMPORT",
    "LO_EXPORT",
    "PG_TERMINATE_BACKEND",
    "PG_CANCEL_BACKEND",
    "PG_RELOAD_CONF",
    "PG_ROTATE_LOGFILE",
    "PG_ADVISORY_LOCK",
    "PG_TRY_ADVISORY_LOCK",
    "PG_NOTIFY",
    "SET_CONFIG"
}


def clean_raw_sql(raw_text: str) -> str:
    """
    Limpia la respuesta de modelos de lenguaje (Groq / DeepSeek / etc.):
    - Remueve bloques de razonamiento <think>...</think> o <thought>...</thought> (incluso si quedaron sin cerrar).
    - Remueve delimitadores de código markdown (```sql ... ``` o ``` ... ```).
    - Extrae el inicio a partir del primer SELECT si el modelo incluyó texto conversacional previo.
    - Remueve el punto y coma final sin alterar la estructura interna de la consulta ni sus casteos.
    """
    if not raw_text or not isinstance(raw_text, str):
        return ""

    cleaned = raw_text.strip()

    # 1. Eliminar etiquetas de razonamiento <think>...</think> o <thought>...</thought>
    cleaned = re.sub(r"<(think|thought)>[\s\S]*?</\1>", "", cleaned, flags=re.I).strip()
    cleaned = re.sub(r"<(think|thought)>[\s\S]*", "", cleaned, flags=re.I).strip()

    # 2. Eliminar delimitadores de bloques de código markdown
    cleaned = re.sub(r"^```(?:sql)?\s*", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\s*```$", "", cleaned, flags=re.I).strip()

    # Si aún quedan bloques internos de código markdown
    match_code = re.search(r"```(?:sql)?([\s\S]*?)```", cleaned, re.I)
    if match_code and match_code.group(1):
        cleaned = match_code.group(1).strip()

    # 3. Extraer a partir del primer SELECT si hay texto conversacional previo
    select_match = re.search(r"\bSELECT\b", cleaned, re.I)
    if select_match and select_match.start() > 0:
        cleaned = cleaned[select_match.start():].strip()

    # 4. Remover punto y coma final
    cleaned = re.sub(r";+\s*$", "", cleaned).strip()

    return cleaned


def validate_readonly_sql(sql: str) -> tuple[bool, str]:
    """
    Validación de consultas SQL de solo lectura.
    Conserva intacto el SQL original sin re-formatearlo para respetar
    los casteos (::json, ::geometry) y operadores espaciales de PostGIS.
    """
    if not isinstance(sql, str) or not sql.strip():
        return False, "La consulta está vacía."

    if len(sql) > 10000:
        return False, "La consulta supera la longitud permitida."

    # Detección preventiva explícita de pg_sleep
    if re.search(r"\bpg_sleep\b", sql, re.IGNORECASE):
        return False, "Función no permitida: PG_SLEEP."

    try:
        statements = [
            stmt
            for stmt in sqlparse.parse(sql)
            if str(stmt).strip().strip(";").strip()
        ]
    except Exception:
        return False, "No fue posible analizar la consulta SQL."

    if len(statements) != 1:
        return False, "Solo se permite una sentencia SQL."

    statement = statements[0]

    if statement.get_type().upper() != "SELECT":
        return False, "Solo se permiten consultas SELECT de lectura."

    tokens = list(statement.flatten())

    # Rechazar comentarios para reducir ambigüedades en la validación
    if any(token.ttype in T.Comment for token in tokens):
        return False, "No se permiten comentarios dentro de la consulta."

    # No permitir CTEs (WITH) en esta etapa
    if any(
        token.ttype in T.Keyword.CTE
        and token.normalized.upper() == "WITH"
        for token in tokens
    ):
        return False, "Las consultas WITH no están permitidas."

    for token in tokens:
        if token.is_whitespace:
            continue

        normalized = token.normalized.upper()

        if (
            token.ttype in T.Keyword
            and normalized in FORBIDDEN_KEYWORDS
        ):
            return False, f"Instrucción o palabra no permitida: {normalized}."

        if normalized in FORBIDDEN_FUNCTIONS:
            return False, f"Función no permitida: {normalized}."

    return True, "Consulta aceptada para validaciones adicionales."
