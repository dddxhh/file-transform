from __future__ import annotations

import hashlib
import io
from pathlib import PurePosixPath

from .errors import AppError


def sanitize_filename(name: str) -> str:
    name = (name or "").replace("\\", "/")
    name = PurePosixPath(name).name
    name = "".join(ch for ch in name if ord(ch) >= 32 and ch != "\x7f")
    if not name or name in {".", ".."}:
        raise AppError("INVALID_FILENAME", "文件名不合法")
    return name[:255]


def normalize_remote_dir(path: str) -> str:
    raw = (path or "").strip()
    if not raw.startswith("/"):
        raise AppError("INVALID_REMOTE_DIR", "远程目录必须是绝对路径")
    parts = [part for part in raw.split("/") if part not in {"", "."}]
    if any(part == ".." for part in parts):
        raise AppError("INVALID_REMOTE_DIR", "远程目录不能包含 ..")
    return "/" + "/".join(parts)


def join_remote(remote_dir: str, name: str) -> str:
    return str(PurePosixPath(normalize_remote_dir(remote_dir)) / name)


def candidate_name(base: str, suffix: str, counter: int = 0) -> str:
    if counter:
        return f"{base}.{counter}{suffix}"
    return f"{base}{suffix}"


def resolve_available_name(sftp, remote_dir: str, base: str, suffix: str) -> str:
    remote_dir = normalize_remote_dir(remote_dir)
    for counter in range(0, 1000):
        name = candidate_name(base, suffix, counter)
        path = join_remote(remote_dir, name)
        try:
            sftp.stat(path)
        except IOError:
            return path
    raise AppError("TARGET_CONFLICT", "同名文件过多，无法生成可用文件名")


def resolve_backup_path(sftp, remote_dir: str, base: str, timestamp: str) -> str:
    remote_dir = normalize_remote_dir(remote_dir)
    for counter in range(0, 1000):
        name = f"{base}.{timestamp}" if counter == 0 else f"{base}.{timestamp}-{counter}"
        path = join_remote(remote_dir, name)
        try:
            sftp.stat(path)
        except IOError:
            return path
    raise AppError("BACKUP_CONFLICT", "备份文件名冲突过多")


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_stream(handle: io.BufferedReader) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()
