from starlette.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_root():
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["framework"] == "FastAPI"
    assert data["docs"] == "/docs"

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
