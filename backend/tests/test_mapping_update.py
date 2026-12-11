from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from app.main import app


def test_update_mapping_replaces_targets_and_commands():
    with TestClient(app) as client:
        login = client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123"})
        headers = {"X-CSRF-Token": login.json()["csrfToken"]}
        suffix = uuid.uuid4().hex[:6]
        server = client.post(
            "/api/v1/servers",
            headers=headers,
            json={
                "name": f"update-{suffix}",
                "host": "127.0.0.1",
                "port": 22,
                "username": "deploy",
                "authType": "password",
                "password": "pass",
                "hostKeyPolicy": "pin",
                "shell": "/bin/bash -lc",
                "enabled": True,
            },
        ).json()

        payload = {
            "packageName": f"update-{suffix}",
            "displayName": "before",
            "matchType": "PREFIX",
            "matchValue": f"update-{suffix}",
            "caseSensitive": False,
            "priority": 0,
            "remoteFileName": "update.jar",
            "backupWarnDays": 3,
            "enabled": True,
            "targets": [
                {
                    "serverId": server["id"],
                    "remoteDir": "/opt/update",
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
                    "command": "echo old",
                    "workdir": None,
                    "timeoutSec": 30,
                    "continueOnError": False,
                    "enabled": True,
                }
            ],
        }
        created = client.post("/api/v1/mappings", headers=headers, json=payload)
        assert created.status_code == 200, created.text
        mapping_id = created.json()["id"]

        payload["displayName"] = "after"
        payload["targets"][0]["suffix"] = ".tmp"
        payload["commands"][0]["command"] = "echo new"
        updated = client.put(f"/api/v1/mappings/{mapping_id}", headers=headers, json=payload)
        assert updated.status_code == 200, updated.text
        data = updated.json()
        assert data["displayName"] == "after"
        assert data["targets"][0]["suffix"] == ".tmp"
        assert data["commands"][0]["command"] == "echo new"
