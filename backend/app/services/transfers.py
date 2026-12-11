from __future__ import annotations

import asyncio
import os
import shlex
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ..config import MAX_CONCURRENT_TRANSFERS, UPLOAD_DIR
from ..database import SessionLocal
from ..errors import AppError
from ..locks import remote_locks
from ..matching import find_target
from ..models import MappingTarget, PackageMapping, Server, Transfer, utcnow
from ..naming import join_remote, resolve_available_name, sha256_file
from ..progress import EventBroker
from ..ssh import connect_server

_transfer_semaphore = asyncio.Semaphore(max(1, MAX_CONCURRENT_TRANSFERS))


def _load_transfer(db, transfer_id: str) -> Transfer:
    transfer = db.scalar(
        select(Transfer)
        .options(
            selectinload(Transfer.server),
            selectinload(Transfer.mapping).selectinload(PackageMapping.targets),
        )
        .where(Transfer.id == transfer_id)
    )
    if not transfer:
        raise AppError("TRANSFER_NOT_FOUND", "传输记录不存在", http_status=404)
    return transfer


def _target_for(transfer: Transfer) -> MappingTarget:
    target = find_target(transfer.mapping, transfer.server_id)
    if not target:
        raise AppError("TARGET_NOT_CONFIGURED", "该服务器未配置此包的目标目录")
    return target


def _local_path(transfer_id: str) -> str:
    return str(UPLOAD_DIR / f"{transfer_id}.part")


def _upload_blocking(transfer_id: str, broker: EventBroker, topic: str) -> dict[str, Any]:
    db = SessionLocal()
    try:
        transfer = _load_transfer(db, transfer_id)
        server = transfer.server
        mapping = transfer.mapping
        target = _target_for(transfer)
        local_path = _local_path(transfer_id)
        if not os.path.exists(local_path):
            raise AppError("UPLOAD_NOT_FOUND", "本地临时文件不存在，请重新上传")
        total = os.path.getsize(local_path)
        base = mapping.remote_file_name or mapping.package_name
        remote_dir = target.remote_dir

        local_sha = sha256_file(local_path) if target.verify_mode == "sha256" else None

        connection = connect_server(server)
        sftp = None
        remote_temp = join_remote(remote_dir, f".upload-{transfer_id}.part")
        try:
            sftp = connection.open_sftp()
            try:
                sftp.stat(remote_dir)
            except IOError as exc:
                raise AppError(
                    "REMOTE_DIR_MISSING",
                    "远程目录不存在",
                    detail={"path": remote_dir},
                ) from exc

            try:
                sftp.remove(remote_temp)
            except IOError:
                pass

            last_emit = [0.0]
            started = time.monotonic()

            def callback(done: int, size: int) -> None:
                now = time.monotonic()
                if now - last_emit[0] < 0.2 and done < size:
                    return
                last_emit[0] = now
                elapsed = max(now - started, 0.001)
                speed = done / elapsed
                remaining = max(size - done, 0)
                broker.publish_threadsafe(
                    topic,
                    "progress",
                    {
                        "phase": "uploading",
                        "bytes": done,
                        "total": size,
                        "percent": round(done / size * 100, 2) if size else 100,
                        "speedBps": round(speed),
                        "etaSec": round(remaining / speed) if speed else None,
                    },
                )

            with open(local_path, "rb") as handle:
                sftp.putfo(handle, remote_temp, file_size=total, callback=callback, confirm=True)

            remote_stat = sftp.stat(remote_temp)
            if int(remote_stat.st_size) != total:
                raise AppError(
                    "SIZE_MISMATCH",
                    "远程文件大小与本地不一致",
                    detail={"local": total, "remote": int(remote_stat.st_size)},
                )

            if target.verify_mode == "sha256" and local_sha:
                code, out, err, timed_out = connection.exec_command(
                    f"sha256sum {shlex.quote(remote_temp)}", timeout=60
                )
                if timed_out or code != 0:
                    raise AppError("CHECKSUM_FAILED", "远程校验和计算失败", detail={"stderr": err})
                remote_sha = out.strip().split()[0] if out.strip() else ""
                if remote_sha != local_sha:
                    raise AppError(
                        "CHECKSUM_MISMATCH",
                        "远程文件校验和不一致",
                        detail={"local": local_sha, "remote": remote_sha},
                    )

            lock = remote_locks.get(f"{server.id}:{mapping.id}")
            with lock:
                final_path = resolve_available_name(sftp, remote_dir, base, target.suffix)
                sftp.rename(remote_temp, final_path)

            return {
                "finalPath": final_path,
                "tempRemotePath": remote_temp,
                "sizeBytes": total,
                "sha256": local_sha,
            }
        except Exception:
            if sftp:
                try:
                    sftp.remove(remote_temp)
                except Exception:  # noqa: BLE001
                    pass
            raise
        finally:
            if sftp:
                try:
                    sftp.close()
                except Exception:  # noqa: BLE001
                    pass
            connection.close()
    finally:
        db.close()


async def process_transfer(transfer_id: str, broker: EventBroker) -> None:
    topic = f"transfer:{transfer_id}"
    db = SessionLocal()
    try:
        transfer = _load_transfer(db, transfer_id)
        transfer.status = "CONNECTING"
        transfer.error_code = None
        transfer.error_message = None
        db.commit()
        broker.publish(topic, "status", {"status": "CONNECTING"})

        async with _transfer_semaphore:
            result = await asyncio.to_thread(_upload_blocking, transfer_id, broker, topic)

        db.expire_all()
        transfer = _load_transfer(db, transfer_id)
        transfer.status = "READY"
        transfer.final_path = result["finalPath"]
        transfer.temp_remote_path = result["tempRemotePath"]
        transfer.size_bytes = result["sizeBytes"]
        transfer.sha256_local = result["sha256"]
        transfer.completed_at = utcnow()
        db.commit()
        broker.publish(
            topic,
            "done",
            {
                "status": "READY",
                "finalPath": transfer.final_path,
                "sizeBytes": transfer.size_bytes,
                "sha256": transfer.sha256_local,
                "autoSwap": transfer.auto_swap,
                "autoRunCommands": transfer.auto_run_commands,
            },
        )

        swap_payload = None
        command_payload = None
        overall = "SUCCESS"

        if transfer.auto_swap:
            broker.publish(topic, "status", {"status": "SWAPPING"})
            from .swaps import perform_swap_async

            try:
                swap_payload = await perform_swap_async(transfer.id, broker=broker, topic=topic)
            except Exception as exc:  # noqa: BLE001
                overall = "FAILED"
                broker.publish(topic, "error", _error_payload(exc))

        if transfer.auto_run_commands and (not transfer.auto_swap or swap_payload):
            broker.publish(topic, "status", {"status": "RUNNING_COMMANDS"})
            from .commands import run_for_transfer_async

            try:
                command_payload = await run_for_transfer_async(
                    transfer.id,
                    trigger="after_swap" if transfer.auto_swap and swap_payload else "after_upload",
                    broker=broker,
                    extra_topic=topic,
                )
                if command_payload.get("status") == "ROLLED_BACK":
                    overall = "ROLLED_BACK"
                elif command_payload.get("status") != "SUCCESS" and overall == "SUCCESS":
                    overall = "PARTIAL"
            except Exception as exc:  # noqa: BLE001
                overall = "PARTIAL" if overall == "SUCCESS" else overall
                broker.publish(topic, "error", _error_payload(exc))

        db.expire_all()
        transfer = _load_transfer(db, transfer_id)
        broker.publish(
            topic,
            "finished",
            {
                "status": overall,
                "transfer": {
                    "id": transfer.id,
                    "status": transfer.status,
                    "finalPath": transfer.final_path,
                },
                "swap": swap_payload,
                "commandRun": command_payload,
            },
        )
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        try:
            transfer = _load_transfer(db, transfer_id)
            transfer.status = "FAILED"
            transfer.error_code = getattr(exc, "code", "TRANSFER_FAILED")
            transfer.error_message = getattr(exc, "message", str(exc))
            transfer.completed_at = utcnow()
            db.commit()
        except Exception:  # noqa: BLE001
            pass
        broker.publish(topic, "error", _error_payload(exc))
        broker.publish(topic, "finished", {"status": "FAILED"})
    finally:
        db.close()
        try:
            os.remove(_local_path(transfer_id))
        except OSError:
            pass


def _error_payload(exc: Exception) -> dict[str, Any]:
    if isinstance(exc, AppError):
        return exc.as_dict()
    return {"code": "INTERNAL_ERROR", "message": str(exc)}
