from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def new_id() -> str:
    return uuid.uuid4().hex


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(16), default="operator")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Server(Base):
    __tablename__ = "servers"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int] = mapped_column(Integer, default=22)
    username: Mapped[str] = mapped_column(String(128))
    auth_type: Mapped[str] = mapped_column(String(16), default="password")
    password_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    private_key_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    key_passphrase_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    host_key_policy: Mapped[str] = mapped_column(String(16), default="pin")
    host_key_fingerprint: Mapped[str | None] = mapped_column(String(255), nullable=True)
    known_hosts: Mapped[str | None] = mapped_column(Text, nullable=True)
    shell: Mapped[str] = mapped_column(String(128), default="/bin/bash -lc")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_test_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    targets: Mapped[list[MappingTarget]] = relationship(back_populates="server")


class PackageMapping(Base):
    __tablename__ = "package_mappings"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    package_name: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    display_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    match_type: Mapped[str] = mapped_column(String(16), default="PREFIX")
    match_value: Mapped[str] = mapped_column(String(255))
    case_sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    remote_file_name: Mapped[str] = mapped_column(String(255))
    version_regex: Mapped[str | None] = mapped_column(String(255), nullable=True)
    backup_warn_days: Mapped[int] = mapped_column(Integer, default=3)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    targets: Mapped[list[MappingTarget]] = relationship(
        back_populates="mapping", cascade="all, delete-orphan", order_by="MappingTarget.created_at"
    )
    commands: Mapped[list[MappingCommand]] = relationship(
        back_populates="mapping", cascade="all, delete-orphan", order_by="MappingCommand.sort_order"
    )


class MappingTarget(Base):
    __tablename__ = "mapping_targets"
    __table_args__ = (UniqueConstraint("mapping_id", "server_id", name="uq_mapping_server"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    mapping_id: Mapped[str] = mapped_column(ForeignKey("package_mappings.id", ondelete="CASCADE"))
    server_id: Mapped[str] = mapped_column(ForeignKey("servers.id", ondelete="CASCADE"))
    remote_dir: Mapped[str] = mapped_column(String(1024))
    suffix: Mapped[str] = mapped_column(String(64), default=".new")
    allow_first_deploy: Mapped[bool] = mapped_column(Boolean, default=True)
    on_command_failure: Mapped[str] = mapped_column(String(16), default="keep")
    verify_mode: Mapped[str] = mapped_column(String(16), default="size")
    file_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    mapping: Mapped[PackageMapping] = relationship(back_populates="targets")
    server: Mapped[Server] = relationship(back_populates="targets")


class MappingCommand(Base):
    __tablename__ = "mapping_commands"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    mapping_id: Mapped[str] = mapped_column(ForeignKey("package_mappings.id", ondelete="CASCADE"))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(128))
    command: Mapped[str] = mapped_column(Text)
    workdir: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    timeout_sec: Mapped[int] = mapped_column(Integer, default=120)
    continue_on_error: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    mapping: Mapped[PackageMapping] = relationship(back_populates="commands")


class Transfer(Base):
    __tablename__ = "transfers"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    server_id: Mapped[str] = mapped_column(ForeignKey("servers.id", ondelete="CASCADE"))
    mapping_id: Mapped[str] = mapped_column(ForeignKey("package_mappings.id", ondelete="CASCADE"))
    original_filename: Mapped[str] = mapped_column(String(512))
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    sha256_local: Mapped[str | None] = mapped_column(String(128), nullable=True)
    remote_dir: Mapped[str] = mapped_column(String(1024))
    planned_path: Mapped[str] = mapped_column(String(2048))
    temp_remote_path: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    final_path: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    auto_swap: Mapped[bool] = mapped_column(Boolean, default=False)
    auto_run_commands: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(32), default="CREATED", index=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    client_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    server: Mapped[Server] = relationship()
    mapping: Mapped[PackageMapping] = relationship()
    swaps: Mapped[list[Swap]] = relationship(back_populates="transfer")
    command_runs: Mapped[list[CommandRun]] = relationship(back_populates="transfer")


class Swap(Base):
    __tablename__ = "swaps"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    transfer_id: Mapped[str] = mapped_column(ForeignKey("transfers.id", ondelete="CASCADE"), unique=True)
    server_id: Mapped[str] = mapped_column(ForeignKey("servers.id", ondelete="CASCADE"))
    mapping_id: Mapped[str] = mapped_column(ForeignKey("package_mappings.id", ondelete="CASCADE"))
    original_path: Mapped[str] = mapped_column(String(2048))
    backup_path: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    rejected_path: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="PENDING", index=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    transfer: Mapped[Transfer] = relationship(back_populates="swaps")


class CommandRun(Base):
    __tablename__ = "command_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    server_id: Mapped[str] = mapped_column(ForeignKey("servers.id", ondelete="CASCADE"))
    mapping_id: Mapped[str] = mapped_column(ForeignKey("package_mappings.id", ondelete="CASCADE"))
    transfer_id: Mapped[str | None] = mapped_column(
        ForeignKey("transfers.id", ondelete="SET NULL"), nullable=True
    )
    swap_id: Mapped[str | None] = mapped_column(ForeignKey("swaps.id", ondelete="SET NULL"), nullable=True)
    trigger: Mapped[str] = mapped_column(String(32), default="manual")
    status: Mapped[str] = mapped_column(String(32), default="RUNNING", index=True)
    results_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    transfer: Mapped[Transfer | None] = relationship(back_populates="command_runs")
    server: Mapped[Server] = relationship()
    mapping: Mapped[PackageMapping] = relationship()


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    actor: Mapped[str | None] = mapped_column(String(64), nullable=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    resource_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    client_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
