from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter
from sqlalchemy import text

from ..database import SessionLocal

router = APIRouter(tags=["health"])


@router.get("/health")
def health():
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
        ok = True
    except Exception:  # noqa: BLE001
        ok = False
    finally:
        db.close()
    return {
        "ok": ok,
        "version": "1.1.0",
        "time": datetime.now(timezone.utc).isoformat(),
    }
