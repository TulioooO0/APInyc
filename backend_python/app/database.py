import os
import logging
import socket
from contextlib import contextmanager
from typing import Dict, Any, List, Optional
import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from app.config import settings

logger = logging.getLogger("app.database")

# Instancia global del pool de conexiones persistente
_pool: Optional[ConnectionPool] = None


def get_conninfo() -> str:
    """Genera la cadena de conexión para PostgreSQL/PostGIS."""
    return psycopg.conninfo.make_conninfo(
        host=settings.DB_HOST,
        port=settings.DB_PORT,
        dbname=settings.DB_NAME,
        user=settings.DB_USER,
        password=settings.DB_PASSWORD,
        connect_timeout=5,
        sslmode=os.getenv("DB_SSLMODE", "prefer")
    )

def open_pool(min_size: int = 1, max_size: int = 10) -> ConnectionPool:
    """
    Inicializa y abre el pool persistente de conexiones PostgreSQL (psycopg 3).
    Se invoca durante el startup de la aplicación FastAPI.
    """
    global _pool
    if _pool is not None and not _pool.closed:
        return _pool

    conninfo = get_conninfo()
    logger.info(
        f"Abriendo pool de conexiones PostgreSQL: {settings.DB_USER}@{settings.DB_HOST}:{settings.DB_PORT}/{settings.DB_NAME} (min={min_size}, max={max_size})"
    )
    _pool = ConnectionPool(
        conninfo=conninfo,
        min_size=min_size,
        max_size=max_size,
        kwargs={"row_factory": dict_row},
        open=False
    )
    _pool.open()
    return _pool


def close_pool() -> None:
    """
    Cierra ordenadamente el pool de conexiones PostgreSQL.
    Se invoca durante el shutdown de la aplicación FastAPI.
    """
    global _pool
    if _pool is not None and not _pool.closed:
        logger.info("Cerrando pool de conexiones PostgreSQL...")
        _pool.close()
        _pool = None
        logger.info("Pool de conexiones cerrado correctamente.")


def get_pool() -> Optional[ConnectionPool]:
    """Retorna la instancia activa del pool de conexiones."""
    global _pool
    return _pool


@contextmanager
def get_db_connection():
    """
    Context manager para obtener una conexión del pool y retornarla al finalizar.
    Uso:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(...)
    """
    global _pool
    if _pool is None or _pool.closed:
        # Si el pool no fue abierto previamente, abrirlo temporalmente
        open_pool()

    with _pool.connection() as conn:
        yield conn


def check_db_socket() -> bool:
    """Verifica si el puerto de PostgreSQL está abierto y accesible a nivel de red."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(2.0)
    try:
        s.connect((settings.DB_HOST, settings.DB_PORT))
        return True
    except Exception:
        return False
    finally:
        s.close()


def test_connection() -> Dict[str, Any]:
    """
    Verifica la conexión a PostgreSQL utilizando el pool persistente.
    Ejecuta SELECT 1 para garantizar que el servidor acepte comandos.
    """
    global _pool
    pool_available = _pool is not None and not _pool.closed

    try:
        if pool_available:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1 AS health;")
                    cur.fetchone()
        else:
            # Conexión directa de prueba si el pool no está inicializado
            conninfo = get_conninfo()
            with psycopg.connect(conninfo) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1 AS health;")
                    cur.fetchone()

        return {
            "connected": True,
            "driver": "psycopg3",
            "poolAvailable": pool_available,
            "host": settings.DB_HOST,
            "port": settings.DB_PORT,
            "database": settings.DB_NAME,
            "error": None
        }
    except Exception as e:
        is_socket_open = check_db_socket()
        return {
            "connected": False,
            "driver": "psycopg3",
            "poolAvailable": pool_available,
            "host": settings.DB_HOST,
            "port": settings.DB_PORT,
            "database": settings.DB_NAME,
            "error": f"{e} (Puerto accesible: {is_socket_open})"
        }


def inspect_real_schema() -> List[Dict[str, Any]]:
    """
    Inspecciona y retorna el catálogo real de capas espaciales y columnas
    directamente desde PostgreSQL (geometry_columns e information_schema).
    """
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            # 1. Metadatos espaciales registrados en PostGIS
            cur.execute("""
                SELECT f_table_name, f_geometry_column, srid, type
                FROM geometry_columns
                WHERE f_table_schema = 'public'
                ORDER BY f_table_name;
            """)
            geom_records = {row["f_table_name"]: row for row in cur.fetchall()}

            # 2. Tablas del dataset
            target_tables = [
                "nyc_census_blocks",
                "nyc_homicides",
                "nyc_neighborhoods",
                "nyc_streets",
                "nyc_subway_stations"
            ]

            catalog = []
            for tbl in target_tables:
                cur.execute("""
                    SELECT column_name, data_type, is_nullable
                    FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = %s
                    ORDER BY ordinal_position;
                """, (tbl,))
                cols = cur.fetchall()

                geom_info = geom_records.get(tbl, {})

                catalog.append({
                    "tableName": tbl,
                    "geometryColumn": geom_info.get("f_geometry_column", "geom"),
                    "geometryType": geom_info.get("type"),
                    "srid": geom_info.get("srid", 26918),
                    "columns": [
                        {
                            "name": c["column_name"],
                            "dataType": c["data_type"],
                            "nullable": c["is_nullable"] == "YES"
                        }
                        for c in cols
                    ]
                })

            return catalog
