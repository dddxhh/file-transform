from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .errors import AppError
from .models import MappingTarget, PackageMapping
from .naming import join_remote, sanitize_filename


def find_target(mapping: PackageMapping, server_id: str) -> MappingTarget | None:
    return next((target for target in mapping.targets if target.server_id == server_id), None)


def _matches(mapping: PackageMapping, filename: str) -> bool:
    source = filename if mapping.case_sensitive else filename.lower()
    value = mapping.match_value if mapping.case_sensitive else mapping.match_value.lower()
    if mapping.match_type == "EXACT":
        return source == value
    if mapping.match_type == "PREFIX":
        return source.startswith(value)
    if mapping.match_type == "REGEX":
        flags = 0 if mapping.case_sensitive else re.IGNORECASE
        try:
            return re.search(mapping.match_value, filename, flags) is not None
        except re.error:
            return False
    return False


def _score(mapping: PackageMapping) -> int:
    if mapping.match_type == "EXACT":
        return 300
    if mapping.match_type == "PREFIX":
        return 200 + len(mapping.match_value)
    return 100 + mapping.priority


def _commands(mapping: PackageMapping) -> list[dict]:
    return [
        {
            "id": command.id,
            "sortOrder": command.sort_order,
            "name": command.name,
            "command": command.command,
            "workdir": command.workdir,
            "timeoutSec": command.timeout_sec,
            "continueOnError": command.continue_on_error,
            "enabled": command.enabled,
        }
        for command in mapping.commands
        if command.enabled
    ]


def _candidate(mapping: PackageMapping, target: MappingTarget) -> dict:
    base = mapping.remote_file_name or mapping.package_name
    planned = join_remote(target.remote_dir, f"{base}{target.suffix}")
    return {
        "mappingId": mapping.id,
        "packageName": mapping.package_name,
        "displayName": mapping.display_name,
        "remoteFileName": mapping.remote_file_name,
        "matchType": mapping.match_type,
        "target": {
            "remoteDir": target.remote_dir,
            "suffix": target.suffix,
            "plannedPath": planned,
            "verifyMode": target.verify_mode,
            "allowFirstDeploy": target.allow_first_deploy,
            "onCommandFailure": target.on_command_failure,
        },
        "commands": _commands(mapping),
    }


def match_candidates(
    db: Session, *, server_id: str, filename: str, mapping_id: str | None = None
) -> list[dict]:
    filename = sanitize_filename(filename)
    stmt = (
        select(PackageMapping)
        .options(selectinload(PackageMapping.targets), selectinload(PackageMapping.commands))
        .where(PackageMapping.enabled.is_(True))
    )
    if mapping_id:
        stmt = stmt.where(PackageMapping.id == mapping_id)
    mappings = list(db.scalars(stmt).unique())

    scored: list[tuple[int, dict]] = []
    for mapping in mappings:
        target = find_target(mapping, server_id)
        if not target:
            if mapping_id:
                raise AppError(
                    "TARGET_NOT_CONFIGURED",
                    "该服务器未配置此包的目标目录",
                    detail={"mappingId": mapping.id, "serverId": server_id},
                )
            continue
        if mapping_id or _matches(mapping, filename):
            scored.append((_score(mapping), _candidate(mapping, target)))

    scored.sort(key=lambda item: item[0], reverse=True)
    return [candidate for _score_value, candidate in scored]
