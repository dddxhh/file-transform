from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from app.main import app


def test_login_and_crud_smoke():
    with TestClient(app) as client:
        login = client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123"})
        assert login.status_code == 200, login.text
        csrf = login.json()["csrfToken"]
        headers = {"X-CSRF-Token": csrf}
        suffix = uuid.uuid4().hex[:6]

        server = client.post(
            "/api/v1/servers",
            headers=headers,
            json={
                "name": f"demo-{suffix}",
                "host": "127.0.0.1",
                "port": 22,
                "username": "deploy",
                "authType": "password",
                "password": "pass",
                "hostKeyPolicy": "pin",
                "shell": "/bin/bash -lc",
                "enabled": True,
            },
        )
        assert server.status_code == 200, server.text
        server_id = server.json()["id"]

        mapping = client.post(
            "/api/v1/mappings",
            headers=headers,
            json={
                "packageName": f"order-service-{suffix}",
                "displayName": "订单服务",
                "matchType": "PREFIX",
                "matchValue": f"order-service-{suffix}",
                "caseSensitive": False,
                "priority": 0,
                "remoteFileName": "order-service.jar",
                "backupWarnDays": 3,
                "enabled": True,
                "targets": [
                    {
                        "serverId": server_id,
                        "remoteDir": "/opt/apps/order-service",
                        "suffix": ".new",
                        "allowFirstDeploy": True,
                        "onCommandFailure": "keep",
                        "verifyMode": "size",
                        "fileMode": None,
                    }
                ],
                "commands": [
                    {
                        "name": "restart",
                        "command": "echo restarted",
                        "workdir": None,
                        "timeoutSec": 30,
                        "continueOnError": False,
                        "enabled": True,
                    }
                ],
            },
        )
        assert mapping.status_code == 200, mapping.text
        mapping_id = mapping.json()["id"]

        match = client.post(
            "/api/v1/match",
            headers=headers,
            json={"serverId": server_id, "filename": f"order-service-{suffix}-1.2.3.jar"},
        )
        assert match.status_code == 200, match.text
        data = match.json()
        assert data["candidates"], data
        assert data["candidates"][0]["mappingId"] == mapping_id
        assert data["candidates"][0]["target"]["plannedPath"].endswith("/order-service.jar.new")

        transfer = client.post(
            "/api/v1/transfers",
            headers=headers,
            json={
                "serverId": server_id,
                "mappingId": mapping_id,
                "filename": f"order-service-{suffix}-1.2.3.jar",
                "sizeBytes": 123,
            },
        )
        assert transfer.status_code == 200, transfer.text
        assert transfer.json()["status"] == "CREATED"
        assert transfer.json()["plannedPath"].endswith("/order-service.jar.new")

        detail = client.get(f"/api/v1/transfers/{transfer.json()['id']}")
        assert detail.status_code == 200, detail.text
        assert detail.json()["mappingName"] == f"order-service-{suffix}"

        unauthorized = client.get("/api/v1/transfers")
        assert unauthorized.status_code == 200  # still logged in; logout should invalidate
        client.post("/api/v1/auth/logout")
        assert client.get("/api/v1/transfers").status_code == 401

