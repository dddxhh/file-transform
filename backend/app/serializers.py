from __future__ import annotations

import json

from .models import CommandRun, MappingCommand, MappingTarget, PackageMapping, Server, Swap, Transfer


def server_out(server: Server) -> dict:
    return {
        "id": server.id,
        "name": server.name,
        "host": server.host,
        "port": server.port,
        "username": server.username,
        "authType": server.auth_type,
        "hasPassword": bool(server.password_enc),
        "hasPrivateKey": bool(server.private_key_enc),
        "hostKeyPolicy": server.host_key_policy,
        "hostKeyFingerprint": server.host_key_fingerprint,
        "shell": server.shell,
        "enabled": server.enabled,
        "lastTestAt": server.last_test_at,
        "lastTestOk": server.last_test_ok,
        "lastTestMessage": server.last_test_message,
    }


def target_out(target: MappingTarget) -> dict:
    return {
        "id": target.id,
        "serverId": target.server_id,
        "remoteDir": target.remote_dir,
        "suffix": target.suffix,
        "allowFirstDeploy": target.allow_first_deploy,
        "onCommandFailure": target.on_command_failure,
        "verifyMode": target.verify_mode,
        "fileMode": target.file_mode,
    }


def command_out(command: MappingCommand) -> dict:
    return {
        "id": command.id,
        "sortOrder": command.sort_order,
        "name": command.name,
        "command": command.command,
        "workdir": command.workdir,
        "timeoutSec": command.timeout_sec,
        "continueOnError": command.continue_on_error,
        "enabled": command.enabled,
    }


def mapping_out(mapping: PackageMapping) -> dict:
    return {
        "id": mapping.id,
        "packageName": mapping.package_name,
        "displayName": mapping.display_name,
        "matchType": mapping.match_type,
        "matchValue": mapping.match_value,
        "caseSensitive": mapping.case_sensitive,
        "priority": mapping.priority,
        "remoteFileName": mapping.remote_file_name,
        "versionRegex": mapping.version_regex,
        "backupWarnDays": mapping.backup_warn_days,
        "enabled": mapping.enabled,
        "description": mapping.description,
        "targets": [target_out(target) for target in mapping.targets],
        "commands": [command_out(command) for command in mapping.commands],
    }


def transfer_out(transfer: Transfer) -> dict:
    return {
        "id": transfer.id,
        "serverId": transfer.server_id,
        "serverName": transfer.server.name if transfer.server else None,
        "mappingId": transfer.mapping_id,
        "mappingName": transfer.mapping.package_name if transfer.mapping else None,
        "originalFilename": transfer.original_filename,
        "sizeBytes": transfer.size_bytes,
        "sha256Local": transfer.sha256_local,
        "remoteDir": transfer.remote_dir,
        "plannedPath": transfer.planned_path,
        "finalPath": transfer.final_path,
        "autoSwap": transfer.auto_swap,
        "autoRunCommands": transfer.auto_run_commands,
        "status": transfer.status,
        "errorCode": transfer.error_code,
        "errorMessage": transfer.error_message,
        "createdAt": transfer.created_at,
        "completedAt": transfer.completed_at,
    }


def swap_out(swap: Swap) -> dict:
    return {
        "id": swap.id,
        "transferId": swap.transfer_id,
        "serverId": swap.server_id,
        "mappingId": swap.mapping_id,
        "originalPath": swap.original_path,
        "backupPath": swap.backup_path,
        "rejectedPath": swap.rejected_path,
        "status": swap.status,
        "errorCode": swap.error_code,
        "errorMessage": swap.error_message,
        "startedAt": swap.started_at,
        "finishedAt": swap.finished_at,
    }


def command_run_out(run: CommandRun) -> dict:
    try:
        results = json.loads(run.results_json) if run.results_json else []
    except json.JSONDecodeError:
        results = []
    return {
        "id": run.id,
        "serverId": run.server_id,
        "mappingId": run.mapping_id,
        "transferId": run.transfer_id,
        "swapId": run.swap_id,
        "trigger": run.trigger,
        "status": run.status,
        "results": results,
        "errorCode": run.error_code,
        "errorMessage": run.error_message,
        "startedAt": run.started_at,
        "finishedAt": run.finished_at,
    }
