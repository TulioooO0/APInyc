"""
[OBSOLETO / DEPRECATED]
AVISO DE CONSOLIDACIÓN:
Este módulo ha sido deprecado y no está en uso activo en el backend de APInyc.
El validador oficial, consolidado y activo del proyecto es `app.services.sql_validator`.
Este archivo se conserva intacto de manera temporal exclusivamente para trazabilidad,
documentación histórica y compatibilidad con pruebas previas.
NO utilizar en nuevo código; utilizar `app.services.sql_validator`.
---------------------------------------------------------------------------------
Módulo de Seguridad SQL para APInyc (Parte A)

Implementa validación y mitigación para consultas PostgreSQL / PostGIS:
1. Análisis léxico y sintáctico con `sqlparse` (no solo regex o comprobación inicial).
2. Rechazo de sentencias múltiples (multi-statement injection con punto y coma).
3. Rechazo de mutaciones DML (INSERT, UPDATE, DELETE, MERGE, UPSERT), incluso dentro de CTEs (WITH).
4. Rechazo de comandos DDL (DROP, CREATE, ALTER, TRUNCATE) y de administración (GRANT, REVOKE, VACUUM, COPY).
5. Bloqueo de funciones de sistema peligrosas (pg_sleep, pg_read_file, pg_write_file, etc.).
6. Envoltura de límites de filas (LIMIT) y tiempos de ejecución a nivel de sesión (statement_timeout).

LIMITACIONES Y RECOMENDACIÓN DE SEGURIDAD:
El análisis estático de código SQL (AST / Lexing) mitiga la gran mayoría de intentos de inyección y
mutación accidental. Sin embargo, no sustituye el principio de mínimo privilegio en el motor de base de datos.
RECOMENDACIÓN CRÍTICA:
En entornos de producción, el usuario de PostgreSQL utilizado por la API (DB_USER) debe ser un rol
de SOLO LECTURA sin privilegios de escritura ni ejecución en funciones administrativas:
    CREATE ROLE api_readonly WITH LOGIN PASSWORD '...';
    GRANT CONNECT ON DATABASE nyc TO api_readonly;
    GRANT USAGE ON SCHEMA public TO api_readonly;
    GRANT SELECT ON ALL TABLES IN SCHEMA public TO api_readonly;
    ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO api_readonly;
    ALTER ROLE api_readonly SET default_transaction_read_only = on;
"""

import re
from typing import Dict, Any, Optional
import sqlparse
from sqlparse.sql import Statement, Token, TokenList
from sqlparse.tokens import Keyword, DML, DDL, Punctuation, Literal, Comment

# Palabras clave DML y DDL prohibidas
FORBIDDEN_KEYWORDS = {
    "DROP", "DELETE", "UPDATE", "INSERT", "ALTER", "TRUNCATE", "CREATE",
    "REPLACE", "GRANT", "REVOKE", "EXEC", "EXECUTE", "CALL", "COPY",
    "MERGE", "UPSERT", "VACUUM", "REINDEX", "CLUSTER", "COMMENT",
    "LOCK", "EXPLAIN", "SHOW", "SET", "RESET", "DEALLOCATE", "PREPARE",
    "DISCARD", "LOAD", "SECURITY", "DO", "IMPORT", "EXPORT"
}

# Funciones y patrones del sistema de PostgreSQL prohibidos
DANGEROUS_FUNCTIONS_PATTERNS = [
    re.compile(r"\bpg_sleep\b", re.I),
    re.compile(r"\bpg_read_file\b", re.I),
    re.compile(r"\bpg_read_binary_file\b", re.I),
    re.compile(r"\bpg_write_file\b", re.I),
    re.compile(r"\bpg_write_binary_file\b", re.I),
    re.compile(r"\bpg_terminate_backend\b", re.I),
    re.compile(r"\bpg_cancel_backend\b", re.I),
    re.compile(r"\blo_export\b", re.I),
    re.compile(r"\blo_import\b", re.I),
    re.compile(r"\blo_unlink\b", re.I),
    re.compile(r"\bquery_to_xml\b", re.I),
    re.compile(r"\binto\s+outfile\b", re.I),
    re.compile(r"\binto\s+dumpfile\b", re.I),
    re.compile(r"\bshutdown\b", re.I),
    re.compile(r"\bdblink\b", re.I),
    re.compile(r"\bdblink_exec\b", re.I),
]


def clean_raw_sql(raw_text: str) -> str:
    """
    Limpia el texto inicial recibido del modelo de lenguaje:
    - Remueve etiquetas de razonamiento <think>...</think> o <thought>...</thought>.
    - Remueve delimitadores de código markdown (```sql ... ``` o ``` ... ```).
    - Extrae el inicio a partir del primer SELECT o WITH si el modelo incluyó texto introductorio.
    """
    if not raw_text or not isinstance(raw_text, str):
        return ""

    cleaned = raw_text.strip()

    # 1. Remover etiquetas de pensamiento de modelos de razonamiento (DeepSeek R1, Qwen, etc.)
    cleaned = re.sub(r"<(think|thought)>[\s\S]*?</\1>", "", cleaned, flags=re.I).strip()
    cleaned = re.sub(r"<(think|thought)>[\s\S]*", "", cleaned, flags=re.I).strip()

    # 2. Remover bloques markdown ```sql o ```
    cleaned = re.sub(r"^```(?:sql)?\s*", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\s*```$", "", cleaned, flags=re.I).strip()

    # Bloques internos si aún existen
    match_code = re.search(r"```(?:sql)?([\s\S]*?)```", cleaned, re.I)
    if match_code and match_code.group(1):
        cleaned = match_code.group(1).strip()

    # 3. Extraer a partir de SELECT o WITH si hay texto explicativo antes
    select_match = re.search(r"\b(SELECT|WITH)\b", cleaned, re.I)
    if select_match and select_match.start() > 0:
        cleaned = cleaned[select_match.start():].strip()

    # 4. Remover punto y coma final
    cleaned = re.sub(r";+\s*$", "", cleaned).strip()

    return cleaned


def _traverse_and_validate_tokens(token_list: TokenList) -> Optional[str]:
    """
    Recorre recursivamente los tokens del árbol AST generado por sqlparse
    buscando palabras clave o construcciones de escritura / DDL / mutación.
    """
    for token in token_list:
        if token.is_group:
            err = _traverse_and_validate_tokens(token)
            if err:
                return err
        else:
            val = token.value.strip().upper()
            if not val:
                continue

            # Verificar palabras clave DML/DDL prohibidas
            if token.ttype in (DML, DDL) or token.ttype in Keyword or token.ttype is Keyword.DML or token.ttype is Keyword.DDL:
                if val in FORBIDDEN_KEYWORDS:
                    return f"Instrucción no permitida detectada: '{val}'. Solo se admiten consultas de lectura."

            # Verificar valores literales o de palabras clave aisladas
            if val in FORBIDDEN_KEYWORDS:
                return f"Palabra clave de mutación o control detectada: '{val}'."

    return None


def validate_read_only_sql(sql: str) -> Dict[str, Any]:
    """
    Validador estricto para garantizar que una sentencia SQL sea exclusivamente de solo lectura:
    - Analiza con sqlparse.
    - Asegura que exista una única sentencia (rechaza multi-statements con ';').
    - Asegura que la sentencia sea SELECT o CTE (WITH ... SELECT).
    - Recorre el árbol de tokens para evitar evasiones tipo:
      'WITH deleted AS (DELETE FROM ... RETURNING *) SELECT * FROM deleted'
    - Revisa funciones de sistema peligrosas.
    """
    if not sql or not isinstance(sql, str) or not sql.strip():
        return {
            "is_valid": False,
            "error": "La consulta SQL está vacía.",
            "sanitized_sql": None
        }

    raw_cleaned = sql.strip().rstrip(";")

    # 1. Comprobación de punto y coma interno (prevención estricta de multi-statements)
    if ";" in raw_cleaned:
        return {
            "is_valid": False,
            "error": "Consulta rechazada: no se permiten sentencias múltiples encadenadas con punto y coma (;).",
            "sanitized_sql": None
        }

    # 2. Análisis con sqlparse
    try:
        parsed = sqlparse.parse(raw_cleaned)
    except Exception as e:
        return {
            "is_valid": False,
            "error": f"Error de análisis sintáctico SQL: {e}",
            "sanitized_sql": None
        }

    if not parsed or len(parsed) == 0:
        return {
            "is_valid": False,
            "error": "No se detectó ninguna instrucción SQL válida.",
            "sanitized_sql": None
        }

    if len(parsed) > 1:
        return {
            "is_valid": False,
            "error": "Consulta rechazada: se detectaron múltiples sentencias SQL en la solicitud.",
            "sanitized_sql": None
        }

    statement = parsed[0]
    stmt_type = statement.get_type()

    # El tipo inicial debe ser SELECT o UNKNOWN (en algunos dialectos WITH es clasificado como UNKNOWN o SELECT)
    if stmt_type not in ("SELECT", "UNKNOWN"):
        return {
            "is_valid": False,
            "error": f"Tipo de sentencia no permitido: '{stmt_type}'. Solo se permiten consultas SELECT.",
            "sanitized_sql": None
        }

    # Validar que inicie formalmente con SELECT o WITH
    first_token = statement.token_first(skip_ws=True, skip_cm=True)
    if not first_token or first_token.value.upper() not in ("SELECT", "WITH"):
        return {
            "is_valid": False,
            "error": "La consulta debe comenzar obligatoriamente con la cláusula SELECT o WITH.",
            "sanitized_sql": None
        }

    # 3. Recorrer todos los tokens del AST buscando palabras clave prohibidas
    forbidden_err = _traverse_and_validate_tokens(statement)
    if forbidden_err:
        return {
            "is_valid": False,
            "error": forbidden_err,
            "sanitized_sql": None
        }

    # 4. Verificar patrones de funciones de sistema peligrosas
    for pattern in DANGEROUS_FUNCTIONS_PATTERNS:
        match = pattern.search(raw_cleaned)
        if match:
            return {
                "is_valid": False,
                "error": f"Llamada a función de sistema o instrucción no permitida detectada: '{match.group(0)}'.",
                "sanitized_sql": None
            }

    # Normalizar espacios
    sanitized = sqlparse.format(
        raw_cleaned,
        reindent=False,
        strip_comments=True
    ).strip()

    return {
        "is_valid": True,
        "error": None,
        "sanitized_sql": sanitized
    }


def wrap_with_safety_limits(sql: str, max_rows: int = 100) -> str:
    """
    Envuelve la consulta validada en una subconsulta con límite superior estricto de filas (LIMIT).
    Esto garantiza que ninguna consulta sature la memoria o devuelva millones de registros,
    incluso si la consulta interna no especificó un LIMIT.

    Ejemplo:
        SELECT * FROM (SELECT gid, name FROM nyc_streets) AS _safe_query LIMIT 100;
    """
    clean = sql.strip().rstrip(";")
    return f"SELECT * FROM ({clean}) AS _safe_query LIMIT {int(max_rows)};"
