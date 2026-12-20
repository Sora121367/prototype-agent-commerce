from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app


def test_health() -> None:
    res = TestClient(app).get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"ok": True}


def test_cors_origin_list_parsing() -> None:
    s = Settings(cors_origins="http://localhost:3000, http://127.0.0.1:3000,")
    assert s.cors_origin_list == ["http://localhost:3000", "http://127.0.0.1:3000"]
