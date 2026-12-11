from __future__ import annotations

import base64
import hashlib
import hmac
import io
import os
import shlex
import socket
import tempfile
import time
import uuid
from dataclasses import dataclass
from typing import Callable

import paramiko

from .crypto import decrypt_secret
from .errors import AppError, HostKeyMismatch, HostKeyUntrusted
from .models import Server
from .naming import normalize_remote_dir


def fingerprint_key(key: paramiko.PKey) -> str:
    digest = hashlib.sha256(key.asbytes()).digest()
    return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


def _load_private_key(pem: str, passphrase: str | None) -> paramiko.PKey:
    last_error: Exception | None = None
    for cls in (paramiko.RSAKey, paramiko.ECDSAKey, paramiko.Ed25519Key):
        try:
            return cls.from_private_key(io.StringIO(pem), password=passphrase or None)
        except Exception as exc:  # noqa: BLE001
            last_error = exc
    raise AppError(
        "PRIVATE_KEY_INVALID",
        "私钥解析失败，请检查私钥格式和口令",
        detail={"error": str(last_error) if last_error else None},
    )


def _known_hosts_check(server: Server, key: paramiko.PKey, fp: str) -> None:
    text = (server.known_hosts or "").strip()
    if not text:
        raise HostKeyUntrusted(fp)
    fd, path = tempfile.mkstemp(prefix="known_hosts_", suffix=".tmp", dir=os.getcwd())
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
        hostkeys = paramiko.HostKeys(path)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    entry = hostkeys.lookup(server.host)
    if not entry:
        raise HostKeyUntrusted(fp)
    for candidate in entry.values():
        if hmac.compare_digest(candidate.asbytes(), key.asbytes()):
            return
    raise HostKeyMismatch(server.host_key_fingerprint or "", fp)


class SSHConnection:
    def __init__(self, transport: paramiko.Transport, fingerprint: str) -> None:
        self.transport = transport
        self.fingerprint = fingerprint

    def open_sftp(self) -> paramiko.SFTPClient:
        return paramiko.SFTPClient.from_transport(self.transport)

    def close(self) -> None:
        try:
            self.transport.close()
        except Exception:  # noqa: BLE001
            pass

    def exec_command(self, command: str, timeout: int = 30) -> tuple[int | None, str, str, bool]:
        channel = self.transport.open_session(timeout=timeout)
        channel.settimeout(timeout)
        channel.exec_command(command)
        started = time.monotonic()
        out = bytearray()
        err = bytearray()
        timed_out = False
        while True:
            while channel.recv_ready():
                out.extend(channel.recv(32768))
            while channel.recv_stderr_ready():
                err.extend(channel.recv_stderr(32768))
            if channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready():
                break
            if time.monotonic() - started > timeout:
                timed_out = True
                channel.close()
                break
            time.sleep(0.03)
        exit_code = None if timed_out else channel.recv_exit_status()
        return (
            exit_code,
            out.decode("utf-8", errors="replace"),
            err.decode("utf-8", errors="replace"),
            timed_out,
        )

    def run_command_streaming(
        self,
        command: str,
        timeout: int,
        on_chunk: Callable[[str, str], None] | None = None,
        max_output_bytes: int = 512 * 1024,
    ) -> dict:
        channel = self.transport.open_session(timeout=timeout)
        channel.settimeout(timeout)
        channel.exec_command(command)
        started = time.monotonic()
        out = bytearray()
        err = bytearray()
        used = 0
        truncated = False
        timed_out = False

        def collect(stream: str, data: bytes) -> None:
            nonlocal used, truncated
            remaining = max_output_bytes - used
            if remaining <= 0:
                truncated = True
                return
            piece = data[:remaining]
            if len(piece) < len(data):
                truncated = True
            used += len(piece)
            (out if stream == "stdout" else err).extend(piece)
            if on_chunk:
                on_chunk(stream, piece.decode("utf-8", errors="replace"))

        while True:
            while channel.recv_ready():
                collect("stdout", channel.recv(32768))
            while channel.recv_stderr_ready():
                collect("stderr", channel.recv_stderr(32768))
            if channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready():
                break
            if time.monotonic() - started > timeout:
                timed_out = True
                channel.close()
                break
            time.sleep(0.03)

        exit_code = None if timed_out else channel.recv_exit_status()
        return {
            "exitCode": exit_code,
            "stdout": out.decode("utf-8", errors="replace"),
            "stderr": err.decode("utf-8", errors="replace"),
            "truncated": truncated,
            "timedOut": timed_out,
            "durationMs": int((time.monotonic() - started) * 1000),
        }


def connect_server(server: Server, *, trust_host_key: bool = False) -> SSHConnection:
    password = decrypt_secret(server.password_enc, server.id) if server.auth_type == "password" else None
    private_key = decrypt_secret(server.private_key_enc, server.id) if server.auth_type == "key" else None
    passphrase = decrypt_secret(server.key_passphrase_enc, server.id) if server.key_passphrase_enc else None

    sock = None
    transport = None
    try:
        sock = socket.create_connection((server.host, server.port), timeout=10)
        transport = paramiko.Transport(sock)
        transport.banner_timeout = 10
        transport.auth_timeout = 10
        transport.start_client(timeout=10)
        key = transport.get_remote_server_key()
        fp = fingerprint_key(key)

        if server.host_key_policy == "insecure":
            pass
        elif server.host_key_policy == "known_hosts":
            _known_hosts_check(server, key, fp)
        else:  # pin
            expected = (server.host_key_fingerprint or "").strip()
            if expected:
                if not hmac.compare_digest(expected, fp):
                    raise HostKeyMismatch(expected, fp)
            elif trust_host_key:
                pass
            else:
                raise HostKeyUntrusted(fp)

        if server.auth_type == "key":
            if not private_key:
                raise AppError("AUTH_FAILED", "服务器未配置私钥")
            pkey = _load_private_key(private_key, passphrase)
            transport.auth_publickey(server.username, pkey)
        else:
            if not password:
                raise AppError("AUTH_FAILED", "服务器未配置密码")
            transport.auth_password(server.username, password)

        if not transport.is_authenticated():
            raise AppError("AUTH_FAILED", "SSH 认证失败")
        transport.set_keepalive(30)
        return SSHConnection(transport, fp)
    except AppError:
        if transport:
            transport.close()
        raise
    except paramiko.AuthenticationException as exc:
        if transport:
            transport.close()
        raise AppError("AUTH_FAILED", "SSH 认证失败，请检查用户名/密码/私钥") from exc
    except Exception as exc:  # noqa: BLE001
        if transport:
            transport.close()
        if isinstance(exc, (socket.timeout, TimeoutError)):
            raise AppError("SERVER_UNREACHABLE", "连接服务器超时") from exc
        raise AppError("SERVER_UNREACHABLE", f"连接服务器失败：{exc}") from exc


def build_shell_command(shell: str, workdir: str, command: str) -> str:
    inner = f"cd {shlex.quote(workdir)} && {command}"
    return f"{shell} {shlex.quote(inner)}"


def server_timestamp(connection: SSHConnection) -> str:
    code, out, _err, timed_out = connection.exec_command("date +%Y%m%d%H%M%S", timeout=10)
    value = out.strip()
    if timed_out or code != 0 or not value.isdigit():
        return time.strftime("%Y%m%d%H%M%S")
    return value


def test_connection(server: Server, remote_dirs: list[str], *, trust_host_key: bool = False) -> dict:
    started = time.monotonic()
    connection = connect_server(server, trust_host_key=trust_host_key)
    result: dict = {
        "ok": False,
        "fingerprint": connection.fingerprint,
        "authOk": True,
        "sftpOk": False,
        "dirs": [],
        "dockerCompose": None,
        "message": None,
    }
    try:
        sftp = connection.open_sftp()
        result["sftpOk"] = True
        for raw_dir in remote_dirs:
            item = {"path": raw_dir, "exists": False, "writable": False, "message": None}
            try:
                remote_dir = normalize_remote_dir(raw_dir)
                sftp.stat(remote_dir)
                item["exists"] = True
                test_path = f"{remote_dir.rstrip('/')}/.perm-test-{uuid.uuid4().hex[:8]}"
                with sftp.open(test_path, "w") as handle:
                    handle.write("ok")
                sftp.remove(test_path)
                item["writable"] = True
            except Exception as exc:  # noqa: BLE001
                item["message"] = str(exc)
            result["dirs"].append(item)
        sftp.close()
        code, out, _err, _timed = connection.exec_command(
            "docker compose version 2>/dev/null || docker-compose version 2>/dev/null", timeout=10
        )
        if code == 0 and out.strip():
            result["dockerCompose"] = out.strip().splitlines()[0]
        result["ok"] = all(bool(item.get("exists") and item.get("writable")) for item in result["dirs"])
        if not result["ok"]:
            result["message"] = "连接成功，但存在不可用目录"
    finally:
        connection.close()
        result["latencyMs"] = int((time.monotonic() - started) * 1000)
    return result
