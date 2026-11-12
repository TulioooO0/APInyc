import pytest

from app.services.sql_validator import validate_readonly_sql


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM public.nyc_subway_stations;",
        "SELECT COUNT(*) FROM public.nyc_homicides;",
        "SELECT name FROM public.nyc_neighborhoods WHERE boroname = 'Manhattan';",
        """
        SELECT ST_AsText(geom)
        FROM public.nyc_subway_stations
        LIMIT 5;
        """,
    ],
)
def test_accepts_valid_select(sql):
    is_valid, message = validate_readonly_sql(sql)

    assert is_valid is True, message


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM public.nyc_homicides;",
        "UPDATE public.nyc_homicides SET year = 2026;",
        "DROP TABLE public.nyc_homicides;",
        "INSERT INTO public.nyc_homicides (year) VALUES (2026);",
        "SELECT * FROM public.nyc_homicides; DROP TABLE public.nyc_homicides;",
        "SELECT * INTO public.copia FROM public.nyc_homicides;",
        "SELECT pg_read_file('/etc/passwd');",
        "WITH datos AS (SELECT * FROM public.nyc_homicides) SELECT * FROM datos;",
        "",
    ],
)
def test_rejects_unsafe_sql(sql):
    is_valid, message = validate_readonly_sql(sql)

    assert is_valid is False, f"La consulta debió rechazarse: {sql}"


def test_rejects_sql_longer_than_limit():
    sql = "SELECT 1 " + (" " * 10000)

    is_valid, message = validate_readonly_sql(sql)

    assert is_valid is False