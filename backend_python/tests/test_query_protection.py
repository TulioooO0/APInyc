import json
from concurrent.futures import ThreadPoolExecutor
from secrets import token_urlsafe
from threading import Event
from unittest.mock import patch

import anyio
import httpx
import pytest
from fastapi.testclient import TestClient
from groq import APITimeoutError, RateLimitError

from app.config import Settings, settings
from app.main import app
from app.services.query_protection import QueryGate
from app.services.query_service import QueryRejected


PAYLOAD = {"question": "Cuenta las estaciones de metro"}
SQL = "SELECT 1 AS total"
RESULT = {"columns": ["total"], "rows": [{"total": 1}], "rowCount": 1, "truncated": False}


def test_key_is_configured_from_environment_without_repr(monkeypatch, query_security):
    key = query_security["X-API-Key"]
    monkeypatch.setenv("API_QUERY_KEY", key)
    configured = Settings(_env_file=None)
    assert configured.API_QUERY_KEY.get_secret_value() == key
    assert key not in repr(configured)


@pytest.mark.parametrize("header", [None, "invalid", "duplicate"])
def test_missing_or_invalid_key_blocks_before_json_or_admission(header, query_security):
    headers = [] if header is None else [("X-API-Key", header)]
    if header == "duplicate":
        headers = list(query_security.items()) * 2
    with patch.object(app.state.query_gate, "acquire") as acquire, \
         patch("app.main.generate_sql") as groq, patch("app.main.execute_readonly_query") as db:
        response = TestClient(app).post("/api/query", headers=headers, content=b"{invalid")
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "ApiKey"
    assert query_security["X-API-Key"] not in response.text
    acquire.assert_not_called()
    groq.assert_not_called()
    db.assert_not_called()


def test_no_configured_key_rejects_key_clients_but_root_stays_public(query_client, monkeypatch):
    monkeypatch.setattr(settings, "API_QUERY_KEY", None)
    with patch("app.main.generate_sql") as groq:
        assert query_client.post("/api/query", json=PAYLOAD).status_code == 503
        assert TestClient(app).get("/").status_code == 200
    groq.assert_not_called()


@pytest.mark.parametrize("window, setting", [
    (60, "API_QUERY_REQUESTS_PER_MINUTE"),
    (86400, "API_QUERY_REQUESTS_PER_DAY"),
])
def test_rate_limit_and_retry_after(query_client, monkeypatch, window, setting):
    clock = [100.0]
    app.state.query_gate = QueryGate(clock=lambda: clock[0])
    monkeypatch.setattr(settings, setting, 1)
    with patch("app.main.generate_sql", return_value=SQL) as groq, \
         patch("app.main.execute_readonly_query", return_value=RESULT) as db:
        success = query_client.post("/api/query", json=PAYLOAD)
        refused = query_client.post("/api/query", json=PAYLOAD)
        assert success.status_code == 200
        assert success.json()["data"] == RESULT["rows"]
        assert success.json()["sql"] == SQL
        assert refused.status_code == 429
        assert refused.headers["Retry-After"] == str(window)
        groq.assert_called_once()
        db.assert_called_once()
        clock[0] += window
        assert query_client.post("/api/query", json=PAYLOAD).status_code == 200


def test_concurrency_rejects_without_calling_groq_and_releases_slot(query_client, monkeypatch):
    monkeypatch.setattr(settings, "API_QUERY_MAX_CONCURRENT", 1)
    entered, finish = Event(), Event()

    def generate(_question):
        entered.set()
        assert finish.wait(5)
        return SQL

    with patch("app.main.generate_sql", side_effect=generate) as groq, \
         patch("app.main.execute_readonly_query", return_value=RESULT), \
         ThreadPoolExecutor(max_workers=1) as worker:
        first = worker.submit(query_client.post, "/api/query", json=PAYLOAD)
        try:
            assert entered.wait(5)
            other = query_client.post("/api/query", json=PAYLOAD)
            assert other.status_code == 429
            assert other.headers["Retry-After"] == "1"
            groq.assert_called_once()
        finally:
            finish.set()
        assert first.result(timeout=5).json()["success"] is True
        assert query_client.post("/api/query", json=PAYLOAD).json()["success"] is True


def test_content_length_is_checked_before_reading_the_body(query_client, monkeypatch):
    monkeypatch.setattr(settings, "API_QUERY_MAX_BODY_BYTES", 1024)
    with patch.object(app.state.query_gate, "acquire") as acquire, patch("app.main.generate_sql") as groq:
        oversized = query_client.post("/api/query", content=b"x" * 1025)
        invalid = query_client.post("/api/query", headers={"Content-Length": "-1"}, content=b"{}")
    assert oversized.status_code == 413
    assert invalid.status_code == 400
    acquire.assert_not_called()
    groq.assert_not_called()


def asgi_post(headers, messages, path="/api/query", root_path=""):
    sent = []
    inbound = iter(messages)

    async def receive():
        message = next(inbound)
        if message is None:
            await anyio.sleep_forever()
        return message

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http", "method": "POST", "path": path, "root_path": root_path,
        "headers": headers, "query_string": b"", "scheme": "https",
        "server": ("testserver", 443), "http_version": "1.1",
    }
    anyio.run(app, scope, receive, send)
    return sent


@pytest.mark.parametrize("size, expected", [(1024, 200), (1025, 413)])
@pytest.mark.parametrize("declared_size", [None, b"100"])
def test_streamed_body_is_bounded_even_without_reliable_length(
    query_security, monkeypatch, size, expected, declared_size
):
    monkeypatch.setattr(settings, "API_QUERY_MAX_BODY_BYTES", 1024)
    headers = [(b"x-api-key", query_security["X-API-Key"].encode()), (b"content-type", b"application/json")]
    if declared_size:
        headers.append((b"content-length", declared_size))
    raw = json.dumps(PAYLOAD).encode().ljust(size)
    messages = [
        {"type": "http.request", "body": raw[:700], "more_body": True},
        {"type": "http.request", "body": raw[700:], "more_body": False},
    ]
    with patch("app.main.generate_sql", return_value=SQL) as groq, \
         patch("app.main.execute_readonly_query", return_value=RESULT):
        sent = asgi_post(headers, messages, path="/prefix/api/query", root_path="/prefix")
    assert sent[0]["status"] == expected
    assert groq.call_count == int(expected == 200)


def test_client_disconnect_releases_an_admitted_slot(query_client, query_security, monkeypatch):
    monkeypatch.setattr(settings, "API_QUERY_MAX_CONCURRENT", 1)
    headers = [(b"x-api-key", query_security["X-API-Key"].encode())]
    with patch("app.main.generate_sql", return_value=SQL) as groq, \
         patch("app.main.execute_readonly_query", return_value=RESULT):
        assert asgi_post(headers, [{"type": "http.disconnect"}]) == []
        groq.assert_not_called()
        assert query_client.post("/api/query", json=PAYLOAD).json()["success"] is True


def test_body_timeout_releases_an_admitted_slot(query_client, query_security, monkeypatch):
    monkeypatch.setattr(settings, "API_QUERY_MAX_CONCURRENT", 1)
    headers = [(b"x-api-key", query_security["X-API-Key"].encode())]
    with patch("app.services.query_protection.fail_after", lambda _: anyio.fail_after(0)), \
         patch("app.main.generate_sql") as groq:
        sent = asgi_post(headers, [None])
    assert sent[0]["status"] == 408
    groq.assert_not_called()
    with patch("app.main.generate_sql", return_value=SQL), \
         patch("app.main.execute_readonly_query", return_value=RESULT):
        assert query_client.post("/api/query", json=PAYLOAD).json()["success"] is True


@pytest.mark.parametrize("exception", [ValueError, RuntimeError])
def test_internal_query_errors_hide_exception_and_sql_and_release_slot(query_client, monkeypatch, exception):
    marker = token_urlsafe(16)
    monkeypatch.setattr(settings, "API_QUERY_MAX_CONCURRENT", 1)
    with patch("app.main.generate_sql", return_value=f"SELECT '{marker}'"), \
         patch("app.main.execute_readonly_query", side_effect=[exception(marker), RESULT]):
        error = query_client.post("/api/query", json=PAYLOAD)
        success = query_client.post("/api/query", json=PAYLOAD)
    assert error.json()["success"] is False
    assert error.json()["sql"] is None
    assert marker not in error.text
    assert success.json()["success"] is True


def test_expected_rejection_keeps_safe_message_but_does_not_return_sql(query_client):
    with patch("app.main.generate_sql", return_value=SQL), \
         patch("app.main.execute_readonly_query", side_effect=QueryRejected("Consulta no permitida.")):
        response = query_client.post("/api/query", json=PAYLOAD)
    assert response.json()["error"] == "Consulta no permitida."
    assert response.json()["sql"] is None


@pytest.mark.parametrize("drawing", [False, True])
@pytest.mark.parametrize("status", [429, 504])
def test_groq_failure_is_sanitized_with_no_retry_or_sql(query_client, drawing, status):
    marker = token_urlsafe(16)
    request = httpx.Request("POST", "https://testserver.invalid")
    error = RateLimitError(marker, response=httpx.Response(429, request=request), body=None)
    if status == 504:
        error = APITimeoutError(request=request)
    payload = dict(PAYLOAD)
    if drawing:
        payload["geometry"] = {"type": "Point", "coordinates": [-73.99, 40.73]}
    with patch("app.services.groq_service.settings.GROQ_API_KEY", token_urlsafe(32)), \
         patch("app.services.groq_service._build_schema_context", return_value="Esquema simulado"), \
         patch("app.services.groq_service.Groq") as new_client, \
         patch("app.main.execute_readonly_query") as db:
        completion = new_client.return_value.chat.completions.create
        completion.side_effect = error
        response = query_client.post("/api/query", json=payload)
    assert response.status_code == status
    if status == 429:
        assert response.headers["Retry-After"] == "60"
    assert marker not in response.text
    assert new_client.call_args.kwargs["max_retries"] == 0
    assert new_client.call_args.kwargs["timeout"] == settings.GROQ_TIMEOUT_SECONDS
    completion.assert_called_once()
    db.assert_not_called()


def test_public_health_and_catalog_errors_do_not_expose_connection_info(query_client):
    marker = token_urlsafe(16)
    with patch("app.main.test_connection", return_value={
        "connected": False, "host": marker, "port": 5432, "database": marker, "error": marker,
    }), patch("app.main.inspect_real_schema", side_effect=RuntimeError(marker)):
        health = query_client.get("/health")
        tables = query_client.get("/api/tables")
    assert health.json()["status"] == "Degraded"
    assert health.json()["database"]["host"] is None
    assert tables.status_code == 503
    assert marker not in health.text + tables.text


def test_validation_errors_do_not_echo_request_input(query_client):
    marker = token_urlsafe(16)
    response = query_client.post("/api/query", json={"question": {"invalid": marker}})
    assert response.status_code == 422
    assert marker not in response.text
    assert response.json()["detail"][0]["loc"] == ["body", "question"]
