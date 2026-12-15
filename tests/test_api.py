from fastapi.testclient import TestClient

from app.config import Environment
from app.main import create_app


def test_local_dashboard_and_csrf(system):
    with TestClient(create_app(Environment(), system.engine)) as client:
        assert client.get("/healthz").status_code == 200
        page = client.get("/")
        assert page.status_code == 200
        assert 'lang="vi"' in page.text
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
        assert client.get("/static/app.js").status_code == 200
        assert client.post("/api/sync", json={"rows": [176]}).status_code == 403
        assert client.post("/api/sync", headers={"X-App-Request": "1", "Origin": "https://evil.example"},
                           json={"rows": [176]}).status_code == 403
        response = client.post("/api/sync", headers={"X-App-Request": "1"}, json={"rows": [176]})
        assert response.status_code == 200
        assert len(response.json()["job_ids"]) == 1
        state = client.get("/api/state").json()
        assert "document" not in state["jobs"][0]
        assert "unit-test-key-not-a-real-key" not in str(state)


def test_production_rejects_unsigned_requests_and_wrong_role(system):
    env = Environment(app_env="production", service_role="worker", worker_url="https://worker.run.app",
                      tasks_service_account="worker@example.iam.gserviceaccount.com")
    with TestClient(create_app(env, system.engine)) as client:
        assert client.get("/").status_code == 404
        assert client.get("/healthz").status_code == 200
        assert client.post("/worker/task", json={"job_id": "a"*40, "task_id": "b"*32}).status_code == 401


def test_untrusted_host_cannot_access_development_dashboard(system):
    with TestClient(create_app(Environment(), system.engine), base_url="http://evil.example") as client:
        assert client.get("/").status_code == 403


def test_health_version_matches_pyproject(system):
    import re
    from pathlib import Path
    pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
    expected = re.search(r'^version = "([^"]+)"', pyproject.read_text(), re.M).group(1)
    with TestClient(create_app(Environment(), system.engine)) as client:
        assert client.get("/healthz").json()["version"] == expected
