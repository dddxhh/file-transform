from __future__ import annotations

import asyncio
import os
import time
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..audit import write_audit
from ..config import UPLOAD_DIR
from ..database import get_db
from ..errors import AppError
from ..matching import find_target
from ..models import CommandRun, PackageMapping, Server, Swap, Transfer, User
from ..naming import join_remote, sanitize_filename
from ..schemas import SwapOut, TransferCreate, TransferDetail, TransferOut
from ..security import get_current_user, require_csrf, require_roles
from ..serializers import command_run_out, swap_out, transfer_out
from ..services.swaps import perform_swap_async
from ..services.transfers import process_transfer, _load_transfer

router = APIRouter(prefix="/transfers", tags=["transfers"])


@router.get("", response_model=list[TransferOut])
def list_transfers(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
    limit: int = Query(100, ge=1, le=500),
):
    transfers = db.scalars(
        select(Transfer)
        .options(selectinload(Transfer.server), selectinload(Transfer.mapping))
        .order_by(Transfer.created_at.desc())
        .limit(limit)
    ).all()
    return [transfer_out(transfer) for transfer in transfers]


@router.post("", response_model=TransferOut)
def create_transfer(
    body: TransferCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("operator", "admin")),
    _csrf: None = Depends(require_csrf),
):
    server = db.get(Server, body.serverId)
    if not server:
        raise AppError("SERVER_NOT_FOUND", "服务器不存在", http_status=404)
    mapping = db.scalar(
        select(PackageMapping)
        .options(selectinload(PackageMapping.targets))
        .where(PackageMapping.id == body.mappingId)
    )
    if not mapping:
        raise AppError("MAPPING_NOT_FOUND", "包映射不存在", http_status=404)
    target = find_target(mapping, server.id)
    if not target:
        raise AppError("TARGET_NOT_CONFIGURED", "该服务器未配置此包的目标目录")
    filename = sanitize_filename(body.filename)
    base = mapping.remote_file_name or mapping.package_name
    planned = join_remote(target.remote_dir, f"{base}{target.suffix}")
    transfer = Transfer(
        server_id=server.id,
        mapping_id=mapping.id,
        original_filename=filename,
        size_bytes=max(body.sizeBytes, 0),
        remote_dir=target.remote_dir,
        planned_path=planned,
        auto_swap=body.autoSwap,
        auto_run_commands=body.autoRunCommands,
        status="CREATED",
        created_by=user.id,
        client_ip=request.client.host if request.client else None,
        request_id=request.headers.get("x-request-id"),
    )
    db.add(transfer)
    db.commit()
    write_audit(
        db,
        actor=user,
        action="TRANSFER_CREATE",
        resource_type="transfer",
        resource_id=transfer.id,
        detail={
            "serverId": server.id,
            "mappingId": mapping.id,
            "filename": filename,
            "autoSwap": body.autoSwap,
            "autoRunCommands": body.autoRunCommands,
        },
        request=request,
    )
    db.commit()
    return transfer_out(transfer)


@router.put("/{transfer_id}/content")
async def upload_content(
    transfer_id: str,
    request: Request,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("operator", "admin")),
    _csrf: None = Depends(require_csrf),
):
    transfer = _load_transfer(db, transfer_id)
    if transfer.status not in {"CREATED", "RECEIVING"}:
        raise AppError("INVALID_TRANSFER_STATUS", f"当前状态 {transfer.status} 不能上传")
    local_path = str(UPLOAD_DIR / f"{transfer_id}.part")
    total = int(request.headers.get("content-length") or 0)
    received = 0
    last_emit = 0.0
    broker = request.app.state.broker
    topic = f"transfer:{transfer_id}"
    transfer.status = "RECEIVING"
    db.commit()
    broker.publish(topic, "status", {"status": "RECEIVING"})
    try:
        with open(local_path, "wb") as handle:
            async for chunk in request.stream():
                if not chunk:
                    continue
                handle.write(chunk)
                received += len(chunk)
                now = time.monotonic()
                if now - last_emit >= 0.2:
                    last_emit = now
                    broker.publish(
                        topic,
                        "progress",
                        {
                            "phase": "receiving",
                            "bytes": received,
                            "total": total or received,
                            "percent": round(received / total * 100, 2) if total else None,
                        },
                    )
    except Exception as exc:  # noqa: BLE001
        try:
            os.remove(local_path)
        except OSError:
            pass
        transfer = _load_transfer(db, transfer_id)
        transfer.status = "FAILED"
        transfer.error_code = "UPLOAD_INTERRUPTED"
        transfer.error_message = str(exc)
        db.commit()
        broker.publish(topic, "error", {"code": "UPLOAD_INTERRUPTED", "message": str(exc)})
        raise AppError("UPLOAD_INTERRUPTED", "上传中断") from exc

    if received == 0:
        try:
            os.remove(local_path)
        except OSError:
            pass
        raise AppError("EMPTY_FILE", "不能上传空文件")
    transfer = _load_transfer(db, transfer_id)
    transfer.size_bytes = received
    transfer.status = "QUEUED"
    db.commit()
    broker.publish(topic, "progress", {"phase": "receiving", "bytes": received, "total": received, "percent": 100})
    broker.publish(topic, "status", {"status": "QUEUED"})

    task = asyncio.create_task(process_transfer(transfer_id, broker))
    request.app.state.tasks.add(task)
    task.add_done_callback(request.app.state.tasks.discard)
    return {"ok": True, "status": "QUEUED", "sizeBytes": received}


@router.get("/{transfer_id}", response_model=TransferDetail)
def get_transfer(transfer_id: str, db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    transfer = _load_transfer(db, transfer_id)
    swap = db.scalar(select(Swap).where(Swap.transfer_id == transfer.id).order_by(Swap.started_at.desc()))
    run = db.scalar(
        select(CommandRun)
        .where(CommandRun.transfer_id == transfer.id)
        .order_by(CommandRun.started_at.desc())
    )
    payload: dict[str, Any] = transfer_out(transfer)
    payload["swap"] = swap_out(swap) if swap else None
    payload["commandRun"] = command_run_out(run) if run else None
    return payload


@router.get("/{transfer_id}/events")
async def transfer_events(
    transfer_id: str,
    request: Request,
    _user: User = Depends(get_current_user),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    last: str | None = Query(default=None, alias="lastEventId"),
):
    from ..database import SessionLocal

    db = SessionLocal()
    try:
        if not db.get(Transfer, transfer_id):
            raise AppError("TRANSFER_NOT_FOUND", "传输记录不存在", http_status=404)
    finally:
        db.close()
    parsed = None
    raw = last_event_id or last
    if raw:
        try:
            parsed = int(raw)
        except ValueError:
            parsed = None
    broker = request.app.state.broker
    return StreamingResponse(
        broker.stream(f"transfer:{transfer_id}", parsed),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.post("/{transfer_id}/swap", response_model=SwapOut)
async def swap_transfer(
    transfer_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("operator", "admin")),
    _csrf: None = Depends(require_csrf),
):
    _load_transfer(db, transfer_id)
    payload = await perform_swap_async(transfer_id)
    write_audit(
        db,
        actor=user,
        action="SWAP_REQUEST",
        resource_type="transfer",
        resource_id=transfer_id,
        detail=payload,
        request=request,
    )
    db.commit()
    return payload
