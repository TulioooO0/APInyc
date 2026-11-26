import struct

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_manifest_and_install_icons():
    page = client.get("/")
    assert 'rel="manifest" href="/manifest.webmanifest"' in page.text
    assert 'name="theme-color"' in page.text

    response = client.get("/manifest.webmanifest")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/manifest+json"
    manifest = response.json()
    assert manifest["id"] == manifest["start_url"] == manifest["scope"] == "/"
    assert manifest["display"] == "standalone"
    assert {icon["sizes"] for icon in manifest["icons"]} == {"192x192", "512x512"}

    for icon in manifest["icons"]:
        response = client.get(icon["src"])
        assert response.status_code == 200
        assert response.headers["content-type"] == icon["type"] == "image/png"
        assert response.content[:8] == b"\x89PNG\r\n\x1a\n"
        assert response.content[12:16] == b"IHDR"
        assert struct.unpack(">II", response.content[16:24]) == tuple(map(int, icon["sizes"].split("x")))


def test_worker_and_offline_routes():
    worker = client.get("/sw.js")
    assert worker.status_code == 200
    assert worker.headers["content-type"].startswith("text/javascript")
    assert worker.headers["cache-control"] == "no-cache"

    offline = client.get("/offline.html")
    assert offline.status_code == 200
    assert offline.headers["content-type"].startswith("text/html")
    assert "APInyc está sin conexión" in offline.text

    assert client.get("/icons/missing.png").status_code == 404
    assert client.get("/frontend/sw.js").status_code == 404
