from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..audit import write_audit
from ..crypto import encrypt_secret
from ..database import get_db
from ..errors import AppError
from ..models import MappingTarget, Server, Transfer, User, utcnow
from ..schemas import ServerCreate, ServerOut, TestConnectionRequest, TestConnectionResponse
from ..security import get_current_user, require_csrf, require_roles
from ..serializers import server_out
from ..ssh import test_connection

router = APIRouter(prefix="/servers", tags=["servers"])


def _get_server(db: Session, server_id: str) -> Server:
    server = db.get(Server, server_id)
    if not server:
        raise AppError("SERVER_NOT_FOUND", "服务器不存在", http_status=404)
    return server


@router.get("", response_model=list[ServerOut])
def list_servers(db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    servers = db.scalars(select(Server).order_by(Server.name)).all()
    return [server_out(server) for server in servers]


@router.post("", response_model=ServerOut)
def create_server(
    body: ServerCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
    _csrf: None = Depends(require_csrf),
):
    if body.authType == "password" and not body.password:
        raise AppError("PASSWORD_REQUIRED", "密码认证必须填写密码")
    if body.authType == "key" and not body.privateKey:
        raise AppError("PRIVATE_KEY_REQUIRED", "密钥认证必须填写私钥")
    server = Server(id=uuid.uuid4().hex)
    server.name = body.name
    server.host = body.host
    server.port = body.port
    server.username = body.username
    server.auth_type = body.authType
    server.password_enc = encrypt_secret(body.password, server.id)
    server.private_key_enc = encrypt_secret(body.privateKey, server.id)
    server.key_passphrase_enc = encrypt_secret(body.passphrase, server.id)
    server.host_key_policy = body.hostKeyPolicy
    server.host_key_fingerprint = body.hostKeyFingerprint
    server.known_hosts = body.knownHosts
    server.shell = body.shell
    server.enabled = body.enabled
    db.add(server)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError("SERVER_NAME_EXISTS", "服务器名称已存在", http_status=409) from exc
    write_audit(db, actor=user, action="SERVER_CREATE", resource_type="server", resource_id=server.id, request=request)
    db.commit()
    return server_out(server)


@router.get("/{server_id}", response_model=ServerOut)
def get_server(server_id: str, db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    return server_out(_get_server(db, server_id))


@router.put("/{server_id}", response_model=ServerOut)
def update_server(
    server_id: str,
    body: ServerCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
    _csrf: None = Depends(require_csrf),
):
    server = _get_server(db, server_id)
    server.name = body.name
    server.host = body.host
    server.port = body.port
    server.username = body.username
    server.auth_type = body.authType
    if body.password:
        server.password_enc = encrypt_secret(body.password, server.id)
    if body.privateKey:
        server.private_key_enc = encrypt_secret(body.privateKey, server.id)
    if body.passphrase:
        server.key_passphrase_enc = encrypt_secret(body.passphrase, server.id)
    server.host_key_policy = body.hostKeyPolicy
    if body.hostKeyFingerprint is not None:
        server.host_key_fingerprint = body.hostKeyFingerprint or server.host_key_fingerprint
    if body.knownHosts is not None:
        server.known_hosts = body.knownHosts
    server.shell = body.shell
    server.enabled = body.enabled
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError("SERVER_NAME_EXISTS", "服务器名称已存在", http_status=409) from exc
    write_audit(db, actor=user, action="SERVER_UPDATE", resource_type="server", resource_id=server.id, request=request)
    db.commit()
    return server_out(server)


@router.delete("/{server_id}")
def delete_server(
    server_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
    _csrf: None = Depends(require_csrf),
):
    server = _get_server(db, server_id)
    if db.scalar(select(MappingTarget.id).where(MappingTarget.server_id == server_id).limit(1)):
        raise AppError("SERVER_IN_USE", "服务器仍被包映射引用，请先删除对应目标", http_status=409)
    if db.scalar(select(Transfer.id).where(Transfer.server_id == server_id).limit(1)):
        raise AppError("SERVER_IN_USE", "服务器已有传输历史，不能删除", http_status=409)
    db.delete(server)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError("SERVER_IN_USE", "服务器仍被引用，不能删除", http_status=409) from exc
    write_audit(db, actor=user, action="SERVER_DELETE", resource_type="server", resource_id=server_id, request=request)
    db.commit()
    return {"ok": True}


@router.post("/{server_id}/test", response_model=TestConnectionResponse)
def test_server(
    server_id: str,
    body: TestConnectionRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
    _csrf: None = Depends(require_csrf),
):
    server = _get_server(db, server_id)
    dirs = [
        target.remote_dir
        for target in db.scalars(select(MappingTarget).where(MappingTarget.server_id == server.id)).all()
    ]
    try:
        result = test_connection(server, dirs, trust_host_key=body.trustHostKey)
        if body.trustHostKey and result.get("fingerprint"):
            server.host_key_fingerprint = result["fingerprint"]
            server.host_key_policy = "pin"
        server.last_test_at = utcnow()
        server.last_test_ok = bool(result.get("ok"))
        server.last_test_message = result.get("message")
        db.commit()
        write_audit(
            db,
            actor=user,
            action="SERVER_TEST",
            resource_type="server",
            resource_id=server.id,
            detail={"ok": result.get("ok"), "fingerprint": result.get("fingerprint")},
            request=request,
        )
        db.commit()
        return result
    except AppError as exc:
        server.last_test_at = utcnow()
        server.last_test_ok = False
        server.last_test_message = exc.message
        db.commit()
        raise
    except Exception as exc:  # noqa: BLE001
        server.last_test_at = utcnow()
        server.last_test_ok = False
        server.last_test_message = str(exc)
        db.commit()
        raise AppError("SERVER_TEST_FAILED", f"测试连接失败：{exc}") from exc
