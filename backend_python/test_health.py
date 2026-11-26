from starlette.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_root():
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert 'id="chatForm"' in response.text
    assert 'id="browserLoginForm"' not in response.text
    for path in ("/css/styles.css", "/js/map.js", "/js/app.js"):
        assert client.get(path).status_code == 200


def test_liveness():
    from unittest.mock import patch

    with patch("app.main.test_connection") as db, patch("app.main.generate_sql") as groq:
        response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "OK"}
    db.assert_not_called()
    groq.assert_not_called()

def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "OK"
    assert data["database"]["status"] == "Connected"
    assert data["database"]["driver"] == "psycopg3"

if __name__ == "__main__":
    test_root()
    test_health()
    print("Todas las pruebas pasaron correctamente.")
