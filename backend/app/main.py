from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select

from .config import ADMIN_PASSWORD, ADMIN_USERNAME, FRONTEND_DIST, UPLOAD_DIR
from .database import Base, SessionLocal, engine
from .errors import AppError
from .models import Transfer, User, utcnow
from .progress import EventBroker
from .routers import audit, auth, command_runs, health, mappings, match, servers, swaps, transfers
from .security import hash_password

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("file-transfer")


def _seed_admin() -> None:
    db = SessionLocal()
    try:
        existing = db.scalar(select(User).where(User.username == ADMIN_USERNAME))
        if not existing:
            db.add(
                User(
                    username=ADMIN_USERNAME,
                    password_hash=hash_password(ADMIN_PASSWORD),
                    role="admin",
                    enabled=True,
                )
            )
            db.commit()
            logger.warning(
                "已创建初始管理员 %s，密码来自 ADMIN_PASSWORD（默认 admin123），请尽快修改",
                ADMIN_USERNAME,
            )
    finally:
        db.close()


def _recover_interrupted() -> None:
    db = SessionLocal()
    try:
        active = ["CREATED", "RECEIVING", "QUEUED", "CONNECTING", "UPLOADING", "VERIFYING", "FINALIZING"]
        transfers = db.scalars(select(Transfer).where(Transfer.status.in_(active))).all()
        for transfer in transfers:
            transfer.status = "FAILED"
            transfer.error_code = "INTERRUPTED"
            transfer.error_message = "应用重启，传输中断，请重新上传"
            transfer.completed_at = utcnow()
        if transfers:
            db.commit()
            logger.warning("已将 %s 个中断的传输标记为 FAILED", len(transfers))
        for path in UPLOAD_DIR.glob("*.part"):
            try:
                path.unlink()
            except OSError:
                pass
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    _seed_admin()
    _recover_interrupted()
    broker = EventBroker()
    broker.bind_loop(asyncio.get_running_loop())
    app.state.broker = broker
    app.state.tasks = set()
    yield


app = FastAPI(title="文件传输与换包平台", version="1.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(AppError)
async def app_error_handler(_request: Request, exc: AppError):
    return JSONResponse(status_code=exc.http_status, content={"error": exc.as_dict()})


@app.exception_handler(Exception)
async def unhandled_error_handler(_request: Request, exc: Exception):
    logger.exception("unhandled error", exc_info=exc)
    return JSONResponse(
        status_code=500,
        content={"error": {"code": "INTERNAL_ERROR", "message": str(exc)}},
    )


API_PREFIX = "/api/v1"
for router in (auth.router, servers.router, mappings.router, match.router, transfers.router, swaps.router, command_runs.router, audit.router, health.router):
    app.include_router(router, prefix=API_PREFIX)


@app.get("/{full_path:path}")
async def serve_frontend(full_path: str):
    if full_path.startswith("api/") or full_path in {"docs", "redoc", "openapi.json"}:
        return JSONResponse(status_code=404, content={"error": {"code": "NOT_FOUND", "message": "Not found"}})
    if FRONTEND_DIST.exists():
        target = (FRONTEND_DIST / full_path).resolve()
        try:
            target.relative_to(FRONTEND_DIST.resolve())
        except ValueError:
            return JSONResponse(status_code=404, content={"error": {"code": "NOT_FOUND", "message": "Not found"}})
        if target.is_file():
            return FileResponse(target)
        index = FRONTEND_DIST / "index.html"
        if index.exists():
            return FileResponse(index)
    return JSONResponse(
        status_code=404,
        content={
            "error": {
                "code": "FRONTEND_NOT_BUILT",
                "message": "前端尚未构建。开发模式请运行 npm run dev；生产模式请先 npm run build。",
            }
        },
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, workers=1)
