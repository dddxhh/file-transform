from __future__ import annotations

import asyncio
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ..audit import write_audit
from ..database import SessionLocal
from ..errors import AppError
from ..locks import remote_locks
from ..matching import find_target
from ..models import MappingTarget, PackageMapping, Swap, Transfer, utcnow
from ..naming import join_remote, resolve_backup_path
from ..progress import EventBroker
from ..serializers import swap_out
from ..ssh import connect_server, server_timestamp


def _load_transfer(db, transfer_id: str) -> Transfer:
    transfer = db.scalar(
        select(Transfer)
        .options(selectinload(Transfer.server), selectinload(Transfer.mapping).selectinload(PackageMapping.targets))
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


def _swap_blocking(transfer_id: str, broker: EventBroker | None, topic: str | None) -> dict[str, Any]:
    db = SessionLocal()
    try:
        transfer = _load_transfer(db, transfer_id)
        if transfer.status != "READY":
            raise AppError("INVALID_TRANSFER_STATUS", f"当前状态 {transfer.status} 不能换包")
        target = _target_for(transfer)
        mapping = transfer.mapping
        server = transfer.server
        base = mapping.remote_file_name or mapping.package_name
        original = join_remote(target.remote_dir, base)
        uploaded = transfer.final_path
        if not uploaded:
            raise AppError("UPLOAD_NOT_FOUND", "上传文件路径为空")

        existing = db.scalar(select(Swap).where(Swap.transfer_id == transfer.id))
        if existing and existing.status == "SUCCESS":
            raise AppError("ALREADY_SWAPPED", "该传输已经换过包")
        swap = existing or Swap(
            transfer_id=transfer.id,
            server_id=server.id,
            mapping_id=mapping.id,
            original_path=original,
            status="PENDING",
        )
        if not existing:
            db.add(swap)
        swap.original_path = original
        swap.status = "BACKING_UP"
        swap.error_code = None
        swap.error_message = None
        swap.started_at = utcnow()
        swap.finished_at = None
        db.commit()

        if broker and topic:
            broker.publish_threadsafe(topic, "status", {"status": "BACKING_UP", "backupPath": None})

        connection = connect_server(server)
        sftp = None
        backup_path = None
        try:
            sftp = connection.open_sftp()
            try:
                sftp.stat(uploaded)
            except IOError as exc:
                raise AppError("UPLOAD_NOT_FOUND", "上传的新包不存在", detail={"path": uploaded}) from exc

            try:
                original_stat = sftp.stat(original)
                original_exists = True
            except IOError:
                original_stat = None
                original_exists = False
            if not original_exists and not target.allow_first_deploy:
                raise AppError(
                    "ORIGINAL_NOT_FOUND",
                    "原包不存在，且该目标不允许首次发布",
                    detail={"path": original},
                )

            timestamp = server_timestamp(connection)
            mode = (original_stat.st_mode & 0o777) if original_stat else None
            lock = remote_locks.get(f"{server.id}:{mapping.id}")
            with lock:
                if original_exists:
                    backup_path = resolve_backup_path(
                        sftp, target.remote_dir, base, timestamp
                    )
                    sftp.rename(original, backup_path)
                try:
                    sftp.rename(uploaded, original)
                except Exception:
                    if backup_path:
                        try:
                            sftp.rename(backup_path, original)
                        except Exception:  # noqa: BLE001
                            pass
                    raise
                if mode is not None:
                    try:
                        sftp.chmod(original, mode)
                    except Exception:  # noqa: BLE001
                        pass

            swap.status = "SUCCESS"
            swap.backup_path = backup_path
            swap.finished_at = utcnow()
            transfer.status = "SWAPPED"
            transfer.final_path = original
            transfer.completed_at = utcnow()
            db.commit()
            write_audit(
                db,
                actor=transfer.created_by or "system",
                action="SWAP",
                resource_type="transfer",
                resource_id=transfer.id,
                detail={
                    "originalPath": original,
                    "backupPath": backup_path,
                    "uploadedPath": uploaded,
                },
            )
            db.commit()
            if broker and topic:
                broker.publish_threadsafe(
                    topic,
                    "status",
                    {"status": "SWAPPED", "backupPath": backup_path, "replacedPath": original},
                )
            return swap_out(swap)
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            swap = db.scalar(select(Swap).where(Swap.transfer_id == transfer_id))
            if swap:
                swap.status = "FAILED"
                swap.error_code = getattr(exc, "code", "SWAP_FAILED")
                swap.error_message = getattr(exc, "message", str(exc))
                swap.finished_at = utcnow()
                db.commit()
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


async def perform_swap_async(
    transfer_id: str, broker: EventBroker | None = None, topic: str | None = None
) -> dict[str, Any]:
    return await asyncio.to_thread(_swap_blocking, transfer_id, broker, topic)


def _rollback_blocking(swap_id: str) -> dict[str, Any]:
    db = SessionLocal()
    try:
        swap = db.get(Swap, swap_id)
        if not swap:
            raise AppError("SWAP_NOT_FOUND", "换包记录不存在", http_status=404)
        if swap.status != "SUCCESS":
            raise AppError("INVALID_SWAP_STATUS", f"当前状态 {swap.status} 不能回滚")
        transfer = db.get(Transfer, swap.transfer_id)
        if not transfer:
            raise AppError("TRANSFER_NOT_FOUND", "传输记录不存在", http_status=404)
        if not swap.backup_path:
            raise AppError("BACKUP_NOT_FOUND", "没有可用于回滚的备份")
        from ..models import Server

        server = db.get(Server, swap.server_id)
        if not server:
            raise AppError("SERVER_NOT_FOUND", "服务器不存在", http_status=404)

        connection = connect_server(server)
        sftp = None
        try:
            sftp = connection.open_sftp()
            base = swap.original_path
            rejected = f"{base}.rejected.{time.strftime('%Y%m%d%H%M%S')}"
            try:
                sftp.stat(base)
                sftp.rename(base, rejected)
            except IOError:
                rejected = None
            try:
                sftp.rename(swap.backup_path, base)
            except Exception as exc:
                if rejected:
                    try:
                        sftp.rename(rejected, base)
                    except Exception:  # noqa: BLE001
                        pass
                raise AppError("ROLLBACK_FAILED", "恢复备份失败", detail={"error": str(exc)}) from exc

            swap.rejected_path = rejected
            swap.status = "ROLLED_BACK"
            swap.finished_at = utcnow()
            transfer.status = "ROLLED_BACK"
            db.commit()
            write_audit(
                db,
                actor=swap.created_by or "system",
                action="ROLLBACK",
                resource_type="swap",
                resource_id=swap.id,
                detail={"rejectedPath": rejected, "restored": base, "backup": swap.backup_path},
            )
            db.commit()
            return swap_out(swap)
        finally:
            if sftp:
                try:
                    sftp.close()
                except Exception:  # noqa: BLE001
                    pass
            connection.close()
    finally:
        db.close()


async def rollback_swap_async(swap_id: str) -> dict[str, Any]:
    return await asyncio.to_thread(_rollback_blocking, swap_id)


def rollback_swap_blocking(swap_id: str) -> dict[str, Any]:
    return _rollback_blocking(swap_id)
