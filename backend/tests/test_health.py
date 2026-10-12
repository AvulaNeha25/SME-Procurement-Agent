from fastapi.testclient import TestClient
from app.main import app
from app.core.database import get_db

def test_liveness_endpoint(client: TestClient):
    """Verify GET /api/v1/health returns HTTP 200 and status healthy."""
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "healthy"
    assert body["version"] == "1.0.0"
    assert "timestamp" in body

def test_readiness_endpoint_healthy(client: TestClient):
    """Verify GET /api/v1/ready succeeds when database session executes SELECT 1."""
    res = client.get("/api/v1/ready")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ready"
    assert body["database"]["connected"] is True

def test_readiness_endpoint_masked_failure():
    """Verify GET /api/v1/ready masks internal database errors and returns HTTP 503."""
    class BrokenSession:
        def execute(self, *args, **kwargs):
            raise RuntimeError("FATAL: password authentication failed for user 'postgres' at secret-host:5432")

    def override_broken_db():
        yield BrokenSession()

    app.dependency_overrides[get_db] = override_broken_db
    try:
        with TestClient(app) as c:
            res = c.get("/api/v1/ready")
            assert res.status_code == 503
            body = res.json()
            assert body["status"] == "not_ready"
            assert body["database"]["connected"] is False
            assert body["database"]["error"] == "Database service unavailable"
            # Verify sensitive internal details are strictly masked
            raw_text = res.text.lower()
            assert "password" not in raw_text
            assert "secret-host" not in raw_text
    finally:
        app.dependency_overrides.clear()

def test_database_url_handles_special_password_characters():
    """Verify Settings.database_url uses URL.create() to preserve host/port/user when password has reserved characters."""
    from app.core.config import Settings
    from sqlalchemy import create_engine

    test_settings = Settings(
        DB_USER="postgres",
        DB_PASSWORD="p@ss:w/rd?#[]%test",
        DB_HOST="localhost",
        DB_PORT=5432,
        DB_NAME="sme_procurement",
    )
    url_obj = test_settings.database_url
    assert url_obj.drivername == "postgresql+psycopg"
    assert url_obj.username == "postgres"
    assert url_obj.password == "p@ss:w/rd?#[]%test"
    assert url_obj.host == "localhost"
    assert url_obj.port == 5432
    assert url_obj.database == "sme_procurement"

    # Verify default string representation masks the password
    assert "***" in str(url_obj)
    assert "p@ss:w/rd" not in str(url_obj)

    # Verify SQLAlchemy create_engine parses the URL object cleanly without corrupting host
    test_engine = create_engine(url_obj)
    assert test_engine.url.host == "localhost"
    assert test_engine.url.database == "sme_procurement"

