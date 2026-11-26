from secrets import token_urlsafe

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import settings
from app.main import app
from app.services.query_protection import QueryGate


@pytest.fixture
def query_security(monkeypatch):
    key = token_urlsafe(32)
    monkeypatch.setattr(settings, "API_QUERY_KEY", SecretStr(key))
    monkeypatch.setattr(settings, "API_QUERY_REQUESTS_PER_MINUTE", 10)
    monkeypatch.setattr(settings, "API_QUERY_REQUESTS_PER_DAY", 100)
    monkeypatch.setattr(settings, "API_QUERY_MAX_CONCURRENT", 2)
    monkeypatch.setattr(settings, "API_QUERY_MAX_BODY_BYTES", 65536)
    original_gate = app.state.query_gate
    app.state.query_gate = QueryGate()
    try:
        yield {"X-API-Key": key}
    finally:
        app.state.query_gate = original_gate


@pytest.fixture
def query_client(query_security):
    return TestClient(app, headers=query_security)
