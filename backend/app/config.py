from __future__ import annotations

import base64
import os
import secrets
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data"))).resolve()
UPLOAD_DIR = Path(os.getenv("UPLOAD_TMP_DIR", str(DATA_DIR / "uploads"))).resolve()
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"

DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def _load_master_key() -> bytes:
    raw = os.getenv("MASTER_KEY")
    if raw:
        try:
            key = base64.b64decode(raw)
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError("MASTER_KEY 必须是 Base64 编码的 32 字节密钥") from exc
        if len(key) != 32:
            raise RuntimeError("MASTER_KEY 解码后必须是 32 字节")
        return key

    key_file = DATA_DIR / "master.key"
    if key_file.exists():
        return base64.b64decode(key_file.read_text(encoding="utf-8").strip())
    key = secrets.token_bytes(32)
    key_file.write_text(base64.b64encode(key).decode("ascii"), encoding="utf-8")
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    print(f"[config] 已生成主密钥：{key_file}（请备份，丢失后无法解密服务器密码）")
    return key


def _load_session_secret() -> str:
    raw = os.getenv("SESSION_SECRET")
    if raw:
        return raw
    secret_file = DATA_DIR / "session.secret"
    if secret_file.exists():
        return secret_file.read_text(encoding="utf-8").strip()
    value = secrets.token_urlsafe(48)
    secret_file.write_text(value, encoding="utf-8")
    try:
        os.chmod(secret_file, 0o600)
    except OSError:
        pass
    return value


MASTER_KEY = _load_master_key()
SESSION_SECRET = _load_session_secret()

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{(DATA_DIR / 'app.db').as_posix()}")
SESSION_MAX_AGE_SECONDS = int(os.getenv("SESSION_MAX_AGE_SECONDS", str(8 * 3600)))
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() in {"1", "true", "yes"}

ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")

MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "0"))
MAX_CONCURRENT_TRANSFERS = int(os.getenv("MAX_CONCURRENT_TRANSFERS", "3"))
BACKUP_WARN_DAYS = int(os.getenv("BACKUP_WARN_DAYS", "3"))

DEFAULT_SHELL = os.getenv("DEFAULT_SHELL", "/bin/bash -lc")
