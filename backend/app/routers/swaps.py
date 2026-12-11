from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import write_audit
from ..database import get_db
from ..errors import AppError
from ..models import PackageMapping, Server, Swap, User, utcnow
from ..schemas import SwapOut
from ..security import get_current_user, require_csrf, require_roles
from ..serializers import swap_out
from ..services.swaps import rollback_swap_async
from ..ssh import connect_server

router = APIRouter(prefix="/swaps", tags=["swaps"])


@router.get("", response_model=list[SwapOut])
def list_swaps(db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    swaps = db.scalars(select(Swap).order_by(Swap.started_at.desc()).limit(200)).all()
    return [swap_out(swap) for swap in swaps]


@router.get("/backup-warnings")
def backup_warnings(db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    rows = db.execute(
        select(Swap, PackageMapping)
        .join(PackageMapping, PackageMapping.id == Swap.mapping_id)
        .where(Swap.backup_path.is_not(None))
        .order_by(Swap.finished_at.asc())
    ).all()
    now = utcnow()
    result = []
    for swap, mapping in rows:
        if not swap.finished_at:
            continue
        age_days = max((now - swap.finished_at).days, 0)
        warn_days = mapping.backup_warn_days or 3
        if age_days >= warn_days:
            item = swap_out(swap)
            item["ageDays"] = age_days
            item["warnDays"] = warn_days
            item["mappingName"] = mapping.package_name
            result.append(item)
    return result


@router.post("/{swap_id}/delete-backup")
def delete_backup(
    swap_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
    _csrf: None = Depends(require_csrf),
):
    swap = db.get(Swap, swap_id)
    if not swap:
        raise AppError("SWAP_NOT_FOUND", "换包记录不存在", http_status=404)
    if not swap.backup_path:
        return {"ok": True, "message": "备份已不存在"}
    server = db.get(Server, swap.server_id)
    if not server:
        raise AppError("SERVER_NOT_FOUND", "服务器不存在", http_status=404)
    connection = connect_server(server)
    sftp = None
    try:
        sftp = connection.open_sftp()
        try:
            sftp.remove(swap.backup_path)
        except IOError:
            pass
    finally:
        if sftp:
            try:
                sftp.close()
            except Exception:  # noqa: BLE001
                pass
        connection.close()
    removed = swap.backup_path
    swap.backup_path = None
    db.commit()
    write_audit(
        db,
        actor=user,
        action="BACKUP_DELETE",
        resource_type="swap",
        resource_id=swap.id,
        detail={"removed": removed},
        request=request,
    )
    db.commit()
    return {"ok": True, "removed": removed}


@router.get("/{swap_id}", response_model=SwapOut)
def get_swap(swap_id: str, db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    swap = db.get(Swap, swap_id)
    if not swap:
        raise AppError("SWAP_NOT_FOUND", "换包记录不存在", http_status=404)
    return swap_out(swap)


@router.post("/{swap_id}/rollback", response_model=SwapOut)
async def rollback_swap(
    swap_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
    _csrf: None = Depends(require_csrf),
):
    payload = await rollback_swap_async(swap_id)
    write_audit(
        db,
        actor=user,
        action="ROLLBACK_REQUEST",
        resource_type="swap",
        resource_id=swap_id,
        detail=payload,
        request=request,
    )
    db.commit()
    return payload
