from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import AuditLog, User
from ..schemas import AuditOut
from ..security import require_roles

router = APIRouter(prefix="/audit-logs", tags=["audit"])


@router.get("", response_model=list[AuditOut])
def list_audit(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("admin")),
    limit: int = Query(200, ge=1, le=1000),
):
    logs = db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)).all()
    return [
        {
            "id": log.id,
            "actor": log.actor,
            "action": log.action,
            "resourceType": log.resource_type,
            "resourceId": log.resource_id,
            "detailJson": log.detail_json,
            "clientIp": log.client_ip,
            "createdAt": log.created_at,
        }
        for log in logs
    ]
