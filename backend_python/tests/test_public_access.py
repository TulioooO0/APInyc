from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.datastructures import Headers

from app.config import Settings, settings
from app.main import app
from app.services.drawing_query import DrawingIntent
from app.services.public_sql import validate_public_select
from app.services.query_protection import QueryGate, public_client_bucket


ORIGIN = "https://apinyc.example.test"
HEADERS = {"Origin": ORIGIN}
PAYLOAD = {"question": "Cuenta las estaciones de metro"}
SQL = "SELECT COUNT(*) AS total FROM public.nyc_subway_stations"
RESULT = {"columns": ["total"], "rows": [{"total": 491}], "rowCount": 1, "truncated": False}


@pytest.fixture
def public_web(query_security, monkeypatch):
    monkeypatch.setattr(settings, "NODE_ENV", "production")
    monkeypatch.setattr(settings, "RENDER_EXTERNAL_URL", ORIGIN)
    monkeypatch.setattr(settings, "APP_PUBLIC_ORIGIN", "")
    monkeypatch.setattr(settings, "API_TRUSTED_PROXY_CIDRS", "10.0.0.0/24")
    return TestClient(app, base_url=ORIGIN, client=("10.0.0.10", 12345)), query_security


def test_public_and_key_api_use_separate_sql_policies(public_web):
    client, key_headers = public_web
    with patch("app.main.generate_sql", return_value=SQL), \
         patch("app.main.execute_readonly_query", return_value=RESULT) as db:
        public = client.post("/api/query", json=PAYLOAD, headers=HEADERS)
        api = client.post("/api/query", json=PAYLOAD, headers=key_headers)
    assert public.status_code == api.status_code == 200
    assert public.json()["data"] == api.json()["data"] == RESULT["rows"]
    assert db.call_args_list[0].args == (SQL,)
    assert db.call_args_list[0].kwargs == {"public_query": True}
    assert db.call_args_list[1].kwargs == {}
    assert "Set-Cookie" not in public.headers


def test_public_query_needs_no_configured_api_key(public_web, monkeypatch):
    client, _ = public_web
    monkeypatch.setattr(settings, "API_QUERY_KEY", None)
    geometry = {"type": "Point", "coordinates": [-73.99, 40.73]}
    intent = DrawingIntent(layer="stations", operation="intersects", mode="list")
    result = {
        "columns": ["gid", "geom"], "rows": [{"gid": 1, "geom": geometry}],
        "rowCount": 1, "truncated": False,
    }
    with patch("app.main.interpret_drawing_question", return_value=intent), \
         patch("app.main.execute_readonly_query", return_value=result):
        response = client.post("/api/query", json={**PAYLOAD, "geometry": geometry}, headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["geojson"]["features"][0]["geometry"] == geometry


def test_public_clarifications_keep_restricted_sql(public_web):
    client, _ = public_web
    initial = client.post("/api/query", json={"question": "Haz un buffer alrededor de SoHo"}, headers=HEADERS)
    cid = initial.json()["clarificationId"]
    with patch("app.main.generate_sql", return_value=SQL), \
         patch("app.main.execute_readonly_query", return_value=RESULT) as db:
        answer = client.post("/api/query", json={"question": "50", "clarificationId": cid}, headers=HEADERS)
    assert answer.json()["success"] is True
    db.assert_called_once_with(SQL, public_query=True)


@pytest.mark.parametrize("headers, status", [
    ({}, 401),
    ({"Origin": "https://other.example.test"}, 403),
    ({"Origin": "null"}, 403),
    ({**HEADERS, "X-API-Key": "invalid"}, 401),
    ({**HEADERS, "Content-Type": "text/plain"}, 415),
])
def test_rejected_requests_never_call_groq(public_web, headers, status):
    client, _ = public_web
    with patch("app.main.generate_sql") as groq:
        response = client.post("/api/query", json=PAYLOAD, headers=headers)
    assert response.status_code == status
    groq.assert_not_called()


@pytest.mark.parametrize("window, field", [
    (60, "API_PUBLIC_REQUESTS_PER_IP_PER_MINUTE"),
    (86400, "API_PUBLIC_REQUESTS_PER_IP_PER_DAY"),
])
def test_visitor_quota_uses_verified_ip_and_does_not_charge_other_visitors(public_web, monkeypatch, window, field):
    client, key_headers = public_web
    monkeypatch.setattr(settings, field, 1)
    clock = [100.0]
    app.state.query_gate = QueryGate(clock=lambda: clock[0])
    first = {**HEADERS, "X-Forwarded-For": "192.0.2.10, 10.0.0.20"}
    second = {**HEADERS, "X-Forwarded-For": "192.0.2.20, 10.0.0.20"}
    with patch("app.main.generate_sql", return_value=SQL) as groq, \
         patch("app.main.execute_readonly_query", return_value=RESULT):
        assert client.post("/api/query", json=PAYLOAD, headers=first).status_code == 200
        first["X-Forwarded-For"] = "198.51.100.1, 192.0.2.10, 10.0.0.20"
        refused = client.post("/api/query", json=PAYLOAD, headers=first)
        assert refused.status_code == 429
        assert refused.headers["Retry-After"] == str(window)
        assert client.post("/api/query", json=PAYLOAD, headers=second).status_code == 200
        assert client.post("/api/query", json=PAYLOAD, headers=key_headers).status_code == 200
        assert groq.call_count == 3
        clock[0] += window
        assert client.post("/api/query", json=PAYLOAD, headers=first).status_code == 200


def test_render_without_verified_proxy_still_enforces_global_quota(public_web, monkeypatch):
    client, _ = public_web
    monkeypatch.setattr(settings, "API_TRUSTED_PROXY_CIDRS", "")
    monkeypatch.setattr(settings, "API_QUERY_REQUESTS_PER_MINUTE", 1)
    with patch("app.main.generate_sql", return_value=SQL) as groq, \
         patch("app.main.execute_readonly_query", return_value=RESULT):
        assert client.post("/api/query", json=PAYLOAD, headers=HEADERS).status_code == 200
        assert client.post(
            "/api/query", json=PAYLOAD, headers={**HEADERS, "X-Forwarded-For": "192.0.2.90"},
        ).status_code == 429
        groq.assert_called_once()


def test_direct_peers_ignore_spoofed_forwarding_headers(monkeypatch):
    monkeypatch.setattr(settings, "RENDER_EXTERNAL_URL", "")
    monkeypatch.setattr(settings, "API_TRUSTED_PROXY_CIDRS", "10.0.0.0/24")
    self_claimed = Headers({"X-Forwarded-For": "203.0.113.7", "X-Real-IP": "198.51.100.10"})
    assert public_client_bucket({"client": ("192.0.2.10", 1000)}, self_claimed) == "192.0.2.10"
    assert public_client_bucket({"client": ("2001:db8::1", 1000)}, self_claimed) == "2001:db8::/64"
    assert public_client_bucket({"client": ("2001:db8::2", 1000)}, self_claimed) == "2001:db8::/64"
    proxy = {"client": ("10.0.0.10", 1000)}
    assert public_client_bucket(proxy, Headers({"X-Forwarded-For": "invalid"})) == "unverified"
    assert public_client_bucket(proxy, Headers({"X-Forwarded-For": "10.0.0.20"})) == "unverified"


@pytest.mark.parametrize("cidrs", ["*", "0.0.0.0/0", "::/0"])
def test_proxy_configuration_rejects_unconditional_trust(cidrs):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, API_TRUSTED_PROXY_CIDRS=cidrs)


@pytest.mark.parametrize("sql", [
    SQL,
    "SELECT name, ST_AsGeoJSON(ST_Transform(geom, 4326))::json AS geom FROM public.nyc_neighborhoods",
    "SELECT n.name, COUNT(s.gid) FROM nyc_neighborhoods n JOIN nyc_subway_stations s "
    "ON ST_Contains(n.geom, s.geom) GROUP BY n.name ORDER BY count(s.gid) DESC LIMIT 3",
    "SELECT gid FROM nyc_streets WHERE gid BETWEEN 1 AND 5 AND name ILIKE 'Broadway'",
])
def test_public_sql_accepts_known_spatial_queries(sql):
    assert validate_public_select(sql)


@pytest.mark.parametrize("sql", [
    "SELECT table_name FROM information_schema.tables",
    "SELECT private.transform(geom) FROM nyc_streets",
    "SELECT stats FROM public.extra_dataset",
    "SELECT name FROM nyc_neighborhoods FOR UPDATE",
    "SELECT gid FROM nyc_streets; SELECT gid FROM nyc_streets",
    "SELECT (",
])
def test_public_sql_rejects_out_of_policy_inputs_before_postgis(public_web, sql):
    client, _ = public_web
    assert not validate_public_select(sql)
    with patch("app.main.generate_sql", return_value=sql), \
         patch("app.services.query_service.get_db_connection") as db:
        response = client.post("/api/query", json=PAYLOAD, headers=HEADERS)
    assert response.json()["success"] is False
    db.assert_not_called()


def test_public_executor_keeps_read_only_timeout_and_caps_rows_in_sql(public_web):
    client, _ = public_web
    cur = MagicMock()
    cur.description = [SimpleNamespace(name="total")]
    cur.fetchmany.return_value = RESULT["rows"]
    conn = MagicMock()
    conn.transaction.return_value = nullcontext()
    conn.cursor.return_value = nullcontext(cur)
    with patch("app.main.generate_sql", return_value=SQL), \
         patch("app.services.query_service.get_db_connection", return_value=nullcontext(conn)):
        response = client.post("/api/query", json=PAYLOAD, headers=HEADERS)
    assert response.json()["success"] is True
    readonly, timeout, search_path, explain, execution = cur.execute.call_args_list
    assert readonly.args == ("SET TRANSACTION READ ONLY",)
    assert "statement_timeout" in timeout.args[0]
    assert search_path.args == ("SET LOCAL search_path TO pg_catalog, public, pg_temp",)
    assert explain.args == ("EXPLAIN (FORMAT JSON) " + execution.args[0], None)
    assert execution.args[0].endswith("LIMIT 501")
