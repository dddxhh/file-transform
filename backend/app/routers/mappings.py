from __future__ import annotations

import re
import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from ..audit import write_audit
from ..database import get_db
from ..errors import AppError
from ..models import MappingCommand, MappingTarget, PackageMapping, Server, Transfer, User
from ..naming import normalize_remote_dir
from ..schemas import MappingCreate, MappingOut
from ..security import get_current_user, require_csrf, require_roles
from ..serializers import mapping_out

router = APIRouter(prefix="/mappings", tags=["mappings"])


def _load_mapping(db: Session, mapping_id: str) -> PackageMapping:
    mapping = db.scalar(
        select(PackageMapping)
        .options(selectinload(PackageMapping.targets), selectinload(PackageMapping.commands))
        .where(PackageMapping.id == mapping_id)
    )
    if not mapping:
        raise AppError("MAPPING_NOT_FOUND", "包映射不存在", http_status=404)
    return mapping


def _validate(db: Session, body: MappingCreate) -> None:
    if body.matchType == "REGEX":
        try:
            re.compile(body.matchValue)
        except re.error as exc:
            raise AppError("INVALID_REGEX", f"正则表达式不合法：{exc}") from exc
    if "/" in body.remoteFileName or "\\" in body.remoteFileName:
        raise AppError("INVALID_REMOTE_FILE_NAME", "远程文件名不能包含路径分隔符")
    seen: set[str] = set()
    for target in body.targets:
        if target.serverId in seen:
            raise AppError("DUPLICATE_TARGET", "同一服务器只能配置一个目标")
        seen.add(target.serverId)
        if not db.get(Server, target.serverId):
            raise AppError("SERVER_NOT_FOUND", "目标服务器不存在", detail={"serverId": target.serverId})
        normalize_remote_dir(target.remoteDir)
    for command in body.commands:
        if not command.name.strip() or not command.command.strip():
            raise AppError("INVALID_COMMAND", "命令名称和命令内容不能为空")


def _apply(mapping: PackageMapping, body: MappingCreate) -> None:
    mapping.package_name = body.packageName
    mapping.display_name = body.displayName
    mapping.match_type = body.matchType
    mapping.match_value = body.matchValue
    mapping.case_sensitive = body.caseSensitive
    mapping.priority = body.priority
    mapping.remote_file_name = body.remoteFileName
    mapping.version_regex = body.versionRegex
    mapping.backup_warn_days = body.backupWarnDays
    mapping.enabled = body.enabled
    mapping.description = body.description


@router.get("", response_model=list[MappingOut])
def list_mappings(db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    mappings = db.scalars(
        select(PackageMapping)
        .options(selectinload(PackageMapping.targets), selectinload(PackageMapping.commands))
        .order_by(PackageMapping.package_name)
    ).unique()
    return [mapping_out(mapping) for mapping in mappings]


@router.post("", response_model=MappingOut)
def create_mapping(
    body: MappingCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
    _csrf: None = Depends(require_csrf),
):
    _validate(db, body)
    mapping = PackageMapping(id=uuid.uuid4().hex)
    _apply(mapping, body)
    for target in body.targets:
        mapping.targets.append(
            MappingTarget(
                id=uuid.uuid4().hex,
                server_id=target.serverId,
                remote_dir=normalize_remote_dir(target.remoteDir),
                suffix=target.suffix,
                allow_first_deploy=target.allowFirstDeploy,
                on_command_failure=target.onCommandFailure,
                verify_mode=target.verifyMode,
                file_mode=target.fileMode,
            )
        )
    for index, command in enumerate(body.commands):
        mapping.commands.append(
            MappingCommand(
                id=uuid.uuid4().hex,
                sort_order=index,
                name=command.name,
                command=command.command,
                workdir=command.workdir,
                timeout_sec=command.timeoutSec,
                continue_on_error=command.continueOnError,
                enabled=command.enabled,
            )
        )
    db.add(mapping)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError("PACKAGE_NAME_EXISTS", "包名已存在", http_status=409) from exc
    write_audit(db, actor=user, action="MAPPING_CREATE", resource_type="mapping", resource_id=mapping.id, request=request)
    db.commit()
    return mapping_out(_load_mapping(db, mapping.id))


@router.get("/{mapping_id}", response_model=MappingOut)
def get_mapping(mapping_id: str, db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    return mapping_out(_load_mapping(db, mapping_id))


@router.put("/{mapping_id}", response_model=MappingOut)
def update_mapping(
    mapping_id: str,
    body: MappingCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
    _csrf: None = Depends(require_csrf),
):
    mapping = _load_mapping(db, mapping_id)
    _validate(db, body)
    _apply(mapping, body)
    mapping.targets.clear()
    mapping.commands.clear()
    db.flush()
    for target in body.targets:
        mapping.targets.append(
            MappingTarget(
                id=uuid.uuid4().hex,
                server_id=target.serverId,
                remote_dir=normalize_remote_dir(target.remoteDir),
                suffix=target.suffix,
                allow_first_deploy=target.allowFirstDeploy,
                on_command_failure=target.onCommandFailure,
                verify_mode=target.verifyMode,
                file_mode=target.fileMode,
            )
        )
    for index, command in enumerate(body.commands):
        mapping.commands.append(
            MappingCommand(
                id=uuid.uuid4().hex,
                sort_order=index,
                name=command.name,
                command=command.command,
                workdir=command.workdir,
                timeout_sec=command.timeoutSec,
                continue_on_error=command.continueOnError,
                enabled=command.enabled,
            )
        )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError("PACKAGE_NAME_EXISTS", "包名已存在", http_status=409) from exc
    write_audit(db, actor=user, action="MAPPING_UPDATE", resource_type="mapping", resource_id=mapping.id, request=request)
    db.commit()
    return mapping_out(_load_mapping(db, mapping.id))


@router.delete("/{mapping_id}")
def delete_mapping(
    mapping_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
    _csrf: None = Depends(require_csrf),
):
    mapping = _load_mapping(db, mapping_id)
    if db.scalar(select(Transfer.id).where(Transfer.mapping_id == mapping_id).limit(1)):
        raise AppError("MAPPING_IN_USE", "该包已有传输历史，不能删除", http_status=409)
    db.delete(mapping)
    db.commit()
    write_audit(db, actor=user, action="MAPPING_DELETE", resource_type="mapping", resource_id=mapping_id, request=request)
    db.commit()
    return {"ok": True}
