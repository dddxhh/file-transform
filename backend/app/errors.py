from __future__ import annotations

from typing import Any


class AppError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        detail: dict[str, Any] | None = None,
        http_status: int = 400,
        fingerprint: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail or {}
        self.http_status = http_status
        self.fingerprint = fingerprint

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.detail:
            payload["detail"] = self.detail
        if self.fingerprint:
            payload["fingerprint"] = self.fingerprint
        return payload


class HostKeyUntrusted(AppError):
    def __init__(self, fingerprint: str) -> None:
        super().__init__(
            "HOST_KEY_UNTRUSTED",
            "首次连接，主机指纹尚未信任",
            detail={"fingerprint": fingerprint},
            http_status=409,
            fingerprint=fingerprint,
        )


class HostKeyMismatch(AppError):
    def __init__(self, expected: str, actual: str) -> None:
        super().__init__(
            "HOST_KEY_MISMATCH",
            "主机指纹与已保存的不一致，已阻断连接",
            detail={"expected": expected, "actual": actual},
            http_status=409,
            fingerprint=actual,
        )
