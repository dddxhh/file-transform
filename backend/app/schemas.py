from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    username: str
    password: str


class UserOut(BaseModel):
    id: str
    username: str
    role: str


class LoginResponse(BaseModel):
    user: UserOut
    csrfToken: str


class ServerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=22, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=128)
    authType: Literal["password", "key"] = "password"
    password: str | None = None
    privateKey: str | None = None
    passphrase: str | None = None
    hostKeyPolicy: Literal["pin", "insecure", "known_hosts"] = "pin"
    hostKeyFingerprint: str | None = None
    knownHosts: str | None = None
    shell: str = "/bin/bash -lc"
    enabled: bool = True


class ServerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    host: str
    port: int
    username: str
    authType: str
    hasPassword: bool
    hasPrivateKey: bool
    hostKeyPolicy: str
    hostKeyFingerprint: str | None
    shell: str
    enabled: bool
    lastTestAt: datetime | None
    lastTestOk: bool | None
    lastTestMessage: str | None


class TestConnectionRequest(BaseModel):
    trustHostKey: bool = False


class RemoteDirCheck(BaseModel):
    path: str
    exists: bool
    writable: bool
    message: str | None = None


class TestConnectionResponse(BaseModel):
    ok: bool
    fingerprint: str | None = None
    latencyMs: int | None = None
    authOk: bool = False
    sftpOk: bool = False
    dirs: list[RemoteDirCheck] = []
    dockerCompose: str | None = None
    message: str | None = None


class TargetIn(BaseModel):
    serverId: str
    remoteDir: str
    suffix: str = ".new"
    allowFirstDeploy: bool = True
    onCommandFailure: Literal["keep", "rollback"] = "keep"
    verifyMode: Literal["size", "sha256"] = "size"
    fileMode: str | None = None


class TargetOut(BaseModel):
    id: str
    serverId: str
    remoteDir: str
    suffix: str
    allowFirstDeploy: bool
    onCommandFailure: str
    verifyMode: str
    fileMode: str | None


class CommandIn(BaseModel):
    name: str
    command: str
    workdir: str | None = None
    timeoutSec: int = 120
    continueOnError: bool = False
    enabled: bool = True


class CommandOut(BaseModel):
    id: str
    sortOrder: int
    name: str
    command: str
    workdir: str | None
    timeoutSec: int
    continueOnError: bool
    enabled: bool


class MappingCreate(BaseModel):
    packageName: str = Field(min_length=1, max_length=128)
    displayName: str | None = None
    matchType: Literal["EXACT", "PREFIX", "REGEX"] = "PREFIX"
    matchValue: str = Field(min_length=1)
    caseSensitive: bool = False
    priority: int = 0
    remoteFileName: str = Field(min_length=1)
    versionRegex: str | None = None
    backupWarnDays: int = 3
    enabled: bool = True
    description: str | None = None
    targets: list[TargetIn] = []
    commands: list[CommandIn] = []


class MappingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    packageName: str
    displayName: str | None
    matchType: str
    matchValue: str
    caseSensitive: bool
    priority: int
    remoteFileName: str
    versionRegex: str | None
    backupWarnDays: int
    enabled: bool
    description: str | None
    targets: list[TargetOut]
    commands: list[CommandOut]


class MatchRequest(BaseModel):
    serverId: str
    filename: str
    mappingId: str | None = None


class MatchTarget(BaseModel):
    remoteDir: str
    suffix: str
    plannedPath: str
    verifyMode: str
    allowFirstDeploy: bool
    onCommandFailure: str


class MatchCandidate(BaseModel):
    mappingId: str
    packageName: str
    displayName: str | None
    remoteFileName: str
    matchType: str
    target: MatchTarget
    commands: list[CommandOut]


class MatchResponse(BaseModel):
    candidates: list[MatchCandidate]
    ambiguous: bool


class TransferCreate(BaseModel):
    serverId: str
    mappingId: str
    filename: str
    sizeBytes: int = 0
    autoSwap: bool = False
    autoRunCommands: bool = False


class TransferOut(BaseModel):
    id: str
    serverId: str
    serverName: str | None = None
    mappingId: str
    mappingName: str | None = None
    originalFilename: str
    sizeBytes: int
    sha256Local: str | None
    remoteDir: str
    plannedPath: str
    finalPath: str | None
    autoSwap: bool
    autoRunCommands: bool
    status: str
    errorCode: str | None
    errorMessage: str | None
    createdAt: datetime
    completedAt: datetime | None


class TransferDetail(TransferOut):
    swap: SwapOut | None = None
    commandRun: CommandRunOut | None = None


class SwapOut(BaseModel):
    id: str
    transferId: str
    serverId: str
    mappingId: str
    originalPath: str
    backupPath: str | None
    rejectedPath: str | None
    status: str
    errorCode: str | None
    errorMessage: str | None
    startedAt: datetime
    finishedAt: datetime | None


class CommandRunCreate(BaseModel):
    serverId: str
    mappingId: str
    transferId: str | None = None
    swapId: str | None = None
    trigger: Literal["manual", "after_upload", "after_swap"] = "manual"


class CommandResult(BaseModel):
    name: str
    command: str
    workdir: str
    exitCode: int | None
    durationMs: int
    stdout: str
    stderr: str
    truncated: bool = False
    timedOut: bool = False


class CommandRunOut(BaseModel):
    id: str
    serverId: str
    mappingId: str
    transferId: str | None
    swapId: str | None
    trigger: str
    status: str
    results: list[CommandResult] = []
    errorCode: str | None
    errorMessage: str | None
    startedAt: datetime
    finishedAt: datetime | None


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    actor: str | None
    action: str
    resourceType: str | None = None
    resourceId: str | None = None
    detailJson: str | None = None
    clientIp: str | None = None
    createdAt: datetime


class HealthOut(BaseModel):
    ok: bool
    version: str
    time: datetime
