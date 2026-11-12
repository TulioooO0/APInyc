
import logging
from typing import Any

from psycopg import Error as PsycopgError

from app.config import settings
from app.database import get_db_connection

logger = logging.getLogger("app.services.query")

MAX_ROWS = 500
DEFAULT_TIMEOUT_MS = 10000


def execute_readonly_query(sql: str) -> dict[str, Any]:
    """
    Ejecuta una consulta previamente validada dentro de una
    transacción de solo lectura y con límites de tiempo y resultados.
    """

    from app.services.sql_validator import validate_readonly_sql

    # 1. Validación preliminar de seguridad.
    is_valid, reason = validate_readonly_sql(sql)

    if not is_valid:
        raise ValueError(f"Consulta rechazada: {reason}")

    # 2. Obtener el tiempo máximo de ejecución.
    timeout_ms = getattr(
        settings, "DB_QUERY_TIMEOUT", DEFAULT_TIMEOUT_MS
    )

    if not isinstance(timeout_ms, int) or not 100 <= timeout_ms <= 60000:
        timeout_ms = DEFAULT_TIMEOUT_MS

    # 3. Conexión y transacción de solo lectura.
    with get_db_connection() as conn:

        with conn.transaction():

            with conn.cursor() as cur:

                # Protección adicional a nivel de transacción.
                cur.execute("SET TRANSACTION READ ONLY")

                # Aplicar límite de tiempo a esta transacción.
                cur.execute(
                    "SELECT set_config('statement_timeout', %s, true)",
                    (str(timeout_ms),),
                )

                # 4. Validación de sintaxis, tablas, columnas y funciones
                # mediante el planificador de PostgreSQL.
                try:
                    cur.execute("EXPLAIN (FORMAT JSON) " + sql)
                    cur.fetchone()

                except PsycopgError as exc:
                    logger.warning(
                        "PostgreSQL rechazó la consulta durante EXPLAIN: %s",
                        exc,
                    )

                    raise ValueError(
                        "PostgreSQL no pudo validar la consulta. "
                        "Revisa la sintaxis, las tablas, las columnas "
                        "o las funciones utilizadas."
                    ) from exc

                # 5. Ejecutar la consulta original.
                cur.execute(sql)

                if cur.description is None:
                    raise ValueError(
                        "La consulta no devolvió un conjunto de resultados."
                    )

                columns = [
                    column.name for column in cur.description
                ]

                # 6. Obtener máximo 501 filas para detectar truncamiento.
                fetched = cur.fetchmany(MAX_ROWS + 1)

                truncated = len(fetched) > MAX_ROWS
                rows = fetched[:MAX_ROWS]

                # 7. Preparar los resultados.
                return {
                    "columns": columns,
                    "rows": [
                        {column: value for column, value in row.items()}
                        if isinstance(row, dict)
                        else dict(zip(columns, row))
                        for row in rows
                    ],
                    "rowCount": len(rows),
                    "truncated": truncated,
                }
