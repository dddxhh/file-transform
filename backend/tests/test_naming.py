from __future__ import annotations

import pytest

from app.errors import AppError
from app.naming import candidate_name, normalize_remote_dir, sanitize_filename


def test_candidate_name_inserts_counter_before_suffix():
    assert candidate_name("order-service.jar", ".new", 0) == "order-service.jar.new"
    assert candidate_name("order-service.jar", ".new", 1) == "order-service.jar.1.new"
    assert candidate_name("order-service.jar", "", 2) == "order-service.jar.2"


def test_sanitize_filename_strips_paths():
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("C:\\temp\\order-service.jar") == "order-service.jar"
    with pytest.raises(AppError):
        sanitize_filename("..")


def test_normalize_remote_dir():
    assert normalize_remote_dir("/opt/apps/order-service/") == "/opt/apps/order-service"
    assert normalize_remote_dir("/") == "/"
    with pytest.raises(AppError):
        normalize_remote_dir("/opt/../etc")
    with pytest.raises(AppError):
        normalize_remote_dir("relative/path")
