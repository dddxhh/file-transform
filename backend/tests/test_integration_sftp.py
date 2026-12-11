from __future__ import annotations

import asyncio
import hashlib
import shlex
import socket
import threading
import time
import uuid
from pathlib import Path

import asyncssh
import pytest
from fastapi.testclient import TestClient

from app.main import app

pytest.importorskip("asyncssh")

FIXED_TIMESTAMP = "20261211103000"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class FakeSSHServer(asyncssh.SSHServer):
    def begin_auth(self, username: str) -> bool:  # noqa: ARG002
        return True

    def password_auth_supported(self) -> bool:
        return True

    def validate_password(self, username: str, password: str) -> bool:
        return username == "deploy" and password == "pass"


class FakeSFTPServer(asyncssh.SFTPServer):
    def __init__(self, chan, root: Path):
        super().__init__(chan, chroot=str(root))


async def _handle_process(process: asyncssh.SSHServerProcess, root: Path):
    command = process.command or ""
    try:
        args = shlex.split(command)
    except ValueError:
        args = []
    inner = command
    if len(args) >= 3 and args[0].endswith("bash") and args[1].startswith("-"):
        inner = args[-1]
    try:
        tokens = shlex.split(inner)
    except ValueError:
        tokens = inner.split()

    cwd = root
    if len(tokens) >= 3 and tokens[0] == "cd" and tokens[2] == "&&":
        cwd = root / tokens[1].lstrip("/")
        tokens = tokens[3:]
        if not cwd.exists():
            process.stderr.write(f"cd: {cwd}: No such file or directory\n")
            process.exit(1)
            return

    if not tokens:
        process.exit(0)
        return

    if tokens[0] == "date":
        process.stdout.write(FIXED_TIMESTAMP + "\n")
        process.exit(0)
        return
    if tokens[0] == "sha256sum" and len(tokens) > 1:
        target = cwd / tokens[1].lstrip("/")
        if not target.exists():
            process.stderr.write(f"sha256sum: {tokens[1]}: No such file\n")
            process.exit(1)
            return
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        process.stdout.write(f"{digest}  {tokens[1]}\n")
        process.exit(0)
        return
    if tokens[0] in {"docker", "docker-compose"} and "version" in tokens:
        process.stdout.write("Docker Compose version v2.24.0\n")
        process.exit(0)
        return
    if tokens[0] == "curl":
        process.stdout.write("ok\n")
        process.exit(0)
        return
    if tokens[0] in {"false", "exit"}:
        process.stderr.write("command failed\n")
        process.exit(1)
        return
    # echo / printf / anything else: emulate a simple shell output
    text = " ".join(tokens[1:]) if tokens[0] == "echo" else " ".join(tokens)
    process.stdout.write(text + "\n")
    process.exit(0)


def _start_server(root: Path, port: int):
    loop = asyncio.new_event_loop()
    holder: dict = {}
    ready = threading.Event()

    def run():
        asyncio.set_event_loop(loop)

        async def main():
            host_key = asyncssh.generate_private_key("ssh-ed25519")
            server = await asyncssh.create_server(
                lambda: FakeSSHServer(),
                "127.0.0.1",
                port,
                server_host_keys=[host_key],
                process_factory=lambda process: _handle_process(process, root),
                sftp_factory=lambda chan: FakeSFTPServer(chan, root),
                encoding="utf-8",
            )
            holder["server"] = server
            holder["stop"] = asyncio.Event()
            ready.set()
            await holder["stop"].wait()

        try:
            loop.run_until_complete(main())
        except Exception as exc:  # noqa: BLE001
            holder["error"] = exc
            ready.set()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    ready.wait(timeout=10)
    if "error" in holder:
        raise holder["error"]
    return thread, loop, holder


def _stop_server(loop, holder, thread):
    server = holder.get("server")
    stop_event = holder.get("stop")

    async def shutdown():
        if server:
            server.close()
            await server.wait_closed()
        if stop_event:
            stop_event.set()

    loop.call_soon_threadsafe(lambda: asyncio.ensure_future(shutdown()))
    thread.join(timeout=5)


def _wait_status(client, url, headers, expected, timeout=15):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        response = client.get(url, headers=headers)
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] in expected:
            return last
        time.sleep(0.1)
    raise AssertionError(f"timeout waiting for {expected}, last={last}")


def test_host_key_pin_trust_flow(tmp_path):
    root = tmp_path / "remote"
    root.mkdir()
    port = _free_port()
    thread, loop, holder = _start_server(root, port)
    try:
        with TestClient(app) as client:
            login = client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123"})
            headers = {"X-CSRF-Token": login.json()["csrfToken"]}
            suffix = uuid.uuid4().hex[:6]
            server = client.post(
                "/api/v1/servers",
                headers=headers,
                json={
                    "name": f"pin-{suffix}",
                    "host": "127.0.0.1",
                    "port": port,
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

            untrusted = client.post(
                f"/api/v1/servers/{server_id}/test",
                headers=headers,
                json={"trustHostKey": False},
            )
            assert untrusted.status_code == 409, untrusted.text
            payload = untrusted.json()["error"]
            assert payload["code"] == "HOST_KEY_UNTRUSTED"
            assert payload["fingerprint"].startswith("SHA256:")

            trusted = client.post(
                f"/api/v1/servers/{server_id}/test",
                headers=headers,
                json={"trustHostKey": True},
            )
            assert trusted.status_code == 200, trusted.text
            assert trusted.json()["ok"] is True
            detail = client.get(f"/api/v1/servers/{server_id}", headers=headers).json()
            assert detail["hostKeyFingerprint"] == payload["fingerprint"]
    finally:
        _stop_server(loop, holder, thread)


def test_transfer_swap_and_command_run(tmp_path):
    root = tmp_path / "remote"
    target_dir = root / "opt" / "apps" / "order-service"
    target_dir.mkdir(parents=True)
    (target_dir / "order-service.jar").write_bytes(b"old-package")

    port = _free_port()
    thread, loop, holder = _start_server(root, port)
    try:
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
                    "name": f"sftp-{suffix}",
                    "host": "127.0.0.1",
                    "port": port,
                    "username": "deploy",
                    "authType": "password",
                    "password": "pass",
                    "hostKeyPolicy": "insecure",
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

            transfer = client.post(
                "/api/v1/transfers",
                headers=headers,
                json={
                    "serverId": server_id,
                    "mappingId": mapping_id,
                    "filename": f"order-service-{suffix}-1.2.3.jar",
                    "sizeBytes": 11,
                },
            )
            assert transfer.status_code == 200, transfer.text
            transfer_id = transfer.json()["id"]

            uploaded = client.put(
                f"/api/v1/transfers/{transfer_id}/content",
                headers={**headers, "Content-Type": "application/octet-stream"},
                content=b"hello world",
            )
            assert uploaded.status_code == 200, uploaded.text
            ready = _wait_status(client, f"/api/v1/transfers/{transfer_id}", headers, {"READY", "FAILED"})
            assert ready["status"] == "READY", ready
            assert (target_dir / "order-service.jar.new").read_bytes() == b"hello world"

            swapped = client.post(f"/api/v1/transfers/{transfer_id}/swap", headers=headers)
            assert swapped.status_code == 200, swapped.text
            assert (target_dir / "order-service.jar").read_bytes() == b"hello world"
            assert (target_dir / f"order-service.jar.{FIXED_TIMESTAMP}").read_bytes() == b"old-package"

            run = client.post(
                "/api/v1/command-runs",
                headers=headers,
                json={
                    "serverId": server_id,
                    "mappingId": mapping_id,
                    "transferId": transfer_id,
                    "trigger": "manual",
                },
            )
            assert run.status_code == 200, run.text
            run_id = run.json()["id"]
            finished = _wait_status(client, f"/api/v1/command-runs/{run_id}", headers, {"SUCCESS", "FAILED"})
            assert finished["status"] == "SUCCESS", finished
            assert finished["results"][0]["stdout"].strip() == "restarted"

            # 自动换包 + 自动执行命令
            auto_transfer = client.post(
                "/api/v1/transfers",
                headers=headers,
                json={
                    "serverId": server_id,
                    "mappingId": mapping_id,
                    "filename": f"order-service-{suffix}-2.0.0.jar",
                    "sizeBytes": 6,
                    "autoSwap": True,
                    "autoRunCommands": True,
                },
            )
            assert auto_transfer.status_code == 200, auto_transfer.text
            auto_id = auto_transfer.json()["id"]
            uploaded = client.put(
                f"/api/v1/transfers/{auto_id}/content",
                headers={**headers, "Content-Type": "application/octet-stream"},
                content=b"second",
            )
            assert uploaded.status_code == 200, uploaded.text

            deadline = time.time() + 15
            detail = None
            while time.time() < deadline:
                detail = client.get(f"/api/v1/transfers/{auto_id}", headers=headers).json()
                if (detail.get("commandRun") or {}).get("status") in {"SUCCESS", "FAILED", "ROLLED_BACK"}:
                    break
                time.sleep(0.1)
            assert detail is not None
            assert detail["status"] == "SWAPPED", detail
            assert detail["commandRun"]["status"] == "SUCCESS", detail
            assert (target_dir / "order-service.jar").read_bytes() == b"second"

            # 命令失败 + 配置 rollback：自动恢复上一版本
            rollback_mapping = client.post(
                "/api/v1/mappings",
                headers=headers,
                json={
                    "packageName": f"rollback-{suffix}",
                    "displayName": "回滚测试",
                    "matchType": "PREFIX",
                    "matchValue": f"rollback-{suffix}",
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
                            "onCommandFailure": "rollback",
                            "verifyMode": "size",
                            "fileMode": None,
                        }
                    ],
                    "commands": [
                        {
                            "name": "fail",
                            "command": "false",
                            "workdir": None,
                            "timeoutSec": 30,
                            "continueOnError": False,
                            "enabled": True,
                        }
                    ],
                },
            )
            assert rollback_mapping.status_code == 200, rollback_mapping.text
            rollback_mapping_id = rollback_mapping.json()["id"]

            rollback_transfer = client.post(
                "/api/v1/transfers",
                headers=headers,
                json={
                    "serverId": server_id,
                    "mappingId": rollback_mapping_id,
                    "filename": f"rollback-{suffix}-3.0.0.jar",
                    "sizeBytes": 5,
                    "autoSwap": True,
                    "autoRunCommands": True,
                },
            )
            assert rollback_transfer.status_code == 200, rollback_transfer.text
            rollback_id = rollback_transfer.json()["id"]
            client.put(
                f"/api/v1/transfers/{rollback_id}/content",
                headers={**headers, "Content-Type": "application/octet-stream"},
                content=b"third",
            )

            deadline = time.time() + 15
            rollback_detail = None
            while time.time() < deadline:
                rollback_detail = client.get(
                    f"/api/v1/transfers/{rollback_id}", headers=headers
                ).json()
                if (rollback_detail.get("commandRun") or {}).get("status") == "ROLLED_BACK":
                    break
                time.sleep(0.1)
            assert rollback_detail is not None
            assert rollback_detail["commandRun"]["status"] == "ROLLED_BACK", rollback_detail
            assert (target_dir / "order-service.jar").read_bytes() == b"second"
            assert list(target_dir.glob("order-service.jar.rejected.*"))
    finally:
        _stop_server(loop, holder, thread)
