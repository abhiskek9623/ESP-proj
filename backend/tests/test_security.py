from fastapi.testclient import TestClient

from backend.app.main import app


def test_security_headers_and_request_id_present():
    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.headers["x-request-id"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert response.headers["x-frame-options"] == "DENY"


def test_rejects_oversized_request_body():
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/chat",
            content="x" * 40000,
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 413
    body = response.json()
    assert body["error"]["code"] == "PAYLOAD_TOO_LARGE"
    assert body["request_id"]
