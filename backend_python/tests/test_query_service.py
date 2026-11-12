
import pytest

from app.services.query_service import execute_readonly_query


def test_executes_valid_select():
    """Comprueba que una consulta válida se planifica y ejecuta."""

    sql = """
        SELECT COUNT(*) AS total
        FROM public.nyc_subway_stations;
    """

    result = execute_readonly_query(sql)

    assert "total" in result["columns"]
    assert result["rowCount"] == 1
    assert result["rows"][0]["total"] == 491
    assert result["truncated"] is False


def test_rejects_nonexistent_column():
    """Comprueba que EXPLAIN detecta columnas inexistentes."""

    sql = """
        SELECT columna_inexistente
        FROM public.nyc_subway_stations;
    """

    with pytest.raises(
        ValueError,
        match="PostgreSQL no pudo validar la consulta"
    ):
        execute_readonly_query(sql)


def test_rejects_nonexistent_table():
    """Comprueba que EXPLAIN detecta tablas inexistentes."""

    sql = """
        SELECT *
        FROM public.tabla_inexistente;
    """

    with pytest.raises(
        ValueError,
        match="PostgreSQL no pudo validar la consulta"
    ):
        execute_readonly_query(sql)


def test_rejects_dangerous_sql():
    """Comprueba que el validador bloquea instrucciones de escritura."""

    sql = "DELETE FROM public.nyc_homicides;"

    with pytest.raises(ValueError, match="Consulta rechazada"):
        execute_readonly_query(sql)
