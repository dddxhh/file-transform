from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..errors import AppError
from ..models import CommandRun, User
from ..schemas import CommandRunCreate, CommandRunOut
from ..security import get_current_user, require_csrf, require_roles
from ..serializers import command_run_out
from ..services.commands import create_run, process_command_run

router = APIRouter(prefix="/command-runs", tags=["command-runs"])


@router.get("", response_model=list[CommandRunOut])
def list_runs(db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    runs = db.scalars(select(CommandRun).order_by(CommandRun.started_at.desc()).limit(200)).all()
    return [command_run_out(run) for run in runs]


@router.post("", response_model=CommandRunOut)
async def start_run(
    body: CommandRunCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("operator", "admin")),
    _csrf: None = Depends(require_csrf),
):
    run = create_run(
        db,
        server_id=body.serverId,
        mapping_id=body.mappingId,
        transfer_id=body.transferId,
        swap_id=body.swapId,
        trigger=body.trigger,
        created_by=user.id,
    )
    run_id = run.id
    broker = request.app.state.broker

    async def runner() -> None:
        try:
            await process_command_run(run_id, broker)
        except Exception:  # noqa: BLE001
            pass

    task = asyncio.create_task(runner())
    request.app.state.tasks.add(task)
    task.add_done_callback(request.app.state.tasks.discard)
    return command_run_out(run)


@router.get("/{run_id}", response_model=CommandRunOut)
def get_run(run_id: str, db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    run = db.get(CommandRun, run_id)
    if not run:
        raise AppError("COMMAND_RUN_NOT_FOUND", "命令执行记录不存在", http_status=404)
    return command_run_out(run)


@router.get("/{run_id}/events")
async def run_events(
    run_id: str,
    request: Request,
    _user: User = Depends(get_current_user),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    last: str | None = Query(default=None, alias="lastEventId"),
):
    from ..database import SessionLocal

    db = SessionLocal()
    try:
        if not db.get(CommandRun, run_id):
            raise AppError("COMMAND_RUN_NOT_FOUND", "命令执行记录不存在", http_status=404)
    finally:
        db.close()
    raw = last_event_id or last
    parsed: int | None = None
    if raw:
        try:
            parsed = int(raw)
        except ValueError:
            parsed = None
    broker = request.app.state.broker
    return StreamingResponse(
        broker.stream(f"run:{run_id}", parsed),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
