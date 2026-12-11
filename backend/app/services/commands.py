from __future__ import annotations

import asyncio
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ..audit import write_audit
from ..database import SessionLocal
from ..errors import AppError
from ..matching import find_target
from ..models import CommandRun, MappingTarget, PackageMapping, Swap, Transfer, utcnow
from ..progress import EventBroker
from ..serializers import command_run_out
from ..ssh import build_shell_command, connect_server


def _load_context(db, run_id: str):
    run = db.scalar(select(CommandRun).where(CommandRun.id == run_id))
    if not run:
        raise AppError("COMMAND_RUN_NOT_FOUND", "命令执行记录不存在", http_status=404)
    mapping = db.scalar(
        select(PackageMapping)
        .options(selectinload(PackageMapping.commands), selectinload(PackageMapping.targets))
        .where(PackageMapping.id == run.mapping_id)
    )
    if not mapping:
        raise AppError("MAPPING_NOT_FOUND", "包映射不存在", http_status=404)
    target = find_target(mapping, run.server_id)
    if not target:
        raise AppError("TARGET_NOT_CONFIGURED", "该服务器未配置此包的目标目录")
    return run, mapping, target


def _load_server(db, server_id: str):
    from ..models import Server

    server = db.get(Server, server_id)
    if not server:
        raise AppError("SERVER_NOT_FOUND", "服务器不存在", http_status=404)
    return server


async def process_command_run(
    run_id: str, broker: EventBroker, extra_topic: str | None = None
) -> dict[str, Any]:
    return await asyncio.to_thread(_run_blocking, run_id, broker, extra_topic)


def _run_blocking(run_id: str, broker: EventBroker, extra_topic: str | None) -> dict[str, Any]:
    db = SessionLocal()
    try:
        run, mapping, target = _load_context(db, run_id)
        server = _load_server(db, run.server_id)
        if not run.swap_id and run.transfer_id:
            swap = db.scalar(
                select(Swap)
                .where(Swap.transfer_id == run.transfer_id, Swap.status == "SUCCESS")
                .order_by(Swap.finished_at.desc())
            )
            if swap:
                run.swap_id = swap.id

        commands = [command for command in mapping.commands if command.enabled]
        results: list[dict[str, Any]] = []
        failed = False
        topic = f"run:{run.id}"

        def publish(event: str, data: dict[str, Any]) -> None:
            broker.publish_threadsafe(topic, event, data)
            if extra_topic:
                broker.publish_threadsafe(extra_topic, event, data)

        publish("status", {"status": "RUNNING", "total": len(commands)})
        connection = None
        try:
            connection = connect_server(server)
            for index, command in enumerate(commands):
                workdir = command.workdir or target.remote_dir
                shell_command = build_shell_command(server.shell or "/bin/bash -lc", workdir, command.command)
                publish(
                    "status",
                    {
                        "status": "RUNNING",
                        "phase": "command",
                        "name": command.name,
                        "index": index + 1,
                        "total": len(commands),
                    },
                )

                def on_chunk(stream: str, chunk: str, command_name: str = command.name) -> None:
                    publish("command", {"name": command_name, "stream": stream, "chunk": chunk})

                result = connection.run_command_streaming(
                    shell_command,
                    timeout=max(int(command.timeout_sec or 120), 1),
                    on_chunk=on_chunk,
                )
                result.update(
                    {
                        "name": command.name,
                        "command": command.command,
                        "workdir": workdir,
                    }
                )
                results.append(result)
                publish("command_done", {"name": command.name, "result": result})
                command_failed = bool(result.get("timedOut")) or result.get("exitCode") != 0
                if command_failed:
                    failed = True
                    if not command.continue_on_error:
                        break
        finally:
            if connection:
                connection.close()

        run.status = "FAILED" if failed else "SUCCESS"
        run.results_json = json.dumps(results, ensure_ascii=False)
        run.finished_at = utcnow()
        run.error_code = "COMMAND_FAILED" if failed else None
        run.error_message = "至少一条命令执行失败" if failed else None
        db.commit()

        if failed and target.on_command_failure == "rollback" and run.swap_id:
            try:
                from .swaps import rollback_swap_blocking

                rollback_swap_blocking(run.swap_id)
                run.status = "ROLLED_BACK"
                run.error_message = "命令失败，已自动回滚到上一版本"
                db.commit()
            except Exception as exc:  # noqa: BLE001
                run.error_message = f"命令失败，自动回滚也失败：{exc}"
                db.commit()

        write_audit(
            db,
            actor=run.created_by or "system",
            action="COMMAND_RUN",
            resource_type="command_run",
            resource_id=run.id,
            detail={
                "trigger": run.trigger,
                "status": run.status,
                "commands": [
                    {
                        "name": item.get("name"),
                        "exitCode": item.get("exitCode"),
                        "timedOut": item.get("timedOut"),
                    }
                    for item in results
                ],
            },
        )
        db.commit()
        payload = command_run_out(run)
        publish("done", payload)
        return payload
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        try:
            run = db.get(CommandRun, run_id)
            if run:
                run.status = "FAILED"
                run.error_code = getattr(exc, "code", "COMMAND_RUN_FAILED")
                run.error_message = getattr(exc, "message", str(exc))
                run.finished_at = utcnow()
                db.commit()
        except Exception:  # noqa: BLE001
            pass
        broker.publish_threadsafe(
            f"run:{run_id}",
            "error",
            {"code": getattr(exc, "code", "COMMAND_RUN_FAILED"), "message": str(exc)},
        )
        if extra_topic:
            broker.publish_threadsafe(
                extra_topic,
                "error",
                {"code": getattr(exc, "code", "COMMAND_RUN_FAILED"), "message": str(exc)},
            )
        raise
    finally:
        db.close()


def create_run(
    db,
    *,
    server_id: str,
    mapping_id: str,
    transfer_id: str | None,
    swap_id: str | None,
    trigger: str,
    created_by: str | None,
) -> CommandRun:
    mapping = db.scalar(
        select(PackageMapping)
        .options(selectinload(PackageMapping.commands), selectinload(PackageMapping.targets))
        .where(PackageMapping.id == mapping_id)
    )
    if not mapping:
        raise AppError("MAPPING_NOT_FOUND", "包映射不存在", http_status=404)
    target = find_target(mapping, server_id)
    if not target:
        raise AppError("TARGET_NOT_CONFIGURED", "该服务器未配置此包的目标目录")
    if not any(command.enabled for command in mapping.commands):
        raise AppError("NO_COMMANDS", "该包没有可执行命令")
    if transfer_id and not db.get(Transfer, transfer_id):
        raise AppError("TRANSFER_NOT_FOUND", "传输记录不存在", http_status=404)
    if swap_id and not db.get(Swap, swap_id):
        raise AppError("SWAP_NOT_FOUND", "换包记录不存在", http_status=404)
    run = CommandRun(
        server_id=server_id,
        mapping_id=mapping_id,
        transfer_id=transfer_id,
        swap_id=swap_id,
        trigger=trigger,
        status="RUNNING",
        created_by=created_by,
    )
    db.add(run)
    db.commit()
    return run


async def run_for_transfer_async(
    transfer_id: str,
    *,
    trigger: str,
    broker: EventBroker,
    extra_topic: str | None = None,
) -> dict[str, Any]:
    db = SessionLocal()
    try:
        transfer = db.get(Transfer, transfer_id)
        if not transfer:
            raise AppError("TRANSFER_NOT_FOUND", "传输记录不存在", http_status=404)
        swap = db.scalar(
            select(Swap)
            .where(Swap.transfer_id == transfer_id, Swap.status == "SUCCESS")
            .order_by(Swap.finished_at.desc())
        )
        run = create_run(
            db,
            server_id=transfer.server_id,
            mapping_id=transfer.mapping_id,
            transfer_id=transfer.id,
            swap_id=swap.id if swap else None,
            trigger=trigger,
            created_by=transfer.created_by,
        )
        run_id = run.id
    finally:
        db.close()
    return await process_command_run(run_id, broker, extra_topic)
