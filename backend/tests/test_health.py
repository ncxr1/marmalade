# SPDX-License-Identifier: AGPL-3.0-or-later
from fastapi.testclient import TestClient

from marmalade.main import app

client = TestClient(app)


def test_health_is_ok() -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
