# SPDX-License-Identifier: AGPL-3.0-or-later
import httpx2


def test_health_is_ok(client: httpx2.Client) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
