"""Automated unit tests for Xenoax v2.0 Licensing, HWID & Security."""
import sys
from unittest.mock import patch

from xenoax.version import APP_VERSION
from xenoax import _build_flags
from xenoax.licensing.hwid import get_hardware_id, is_running_as_msix_store_app
from xenoax.licensing.admin_oauth import ADMIN_EMAIL_SHA256, hash_admin_email
from xenoax.licensing.subscription import sign_local_cache


def test_admin_hash_is_valid_64_char_sha256():
    assert len(ADMIN_EMAIL_SHA256) == 64, "ADMIN_EMAIL_SHA256 must be 64 hex chars!"
    int(ADMIN_EMAIL_SHA256, 16)


def test_email_hasher_normalization():
    h1 = hash_admin_email("  Creator@Example.com ")
    h2 = hash_admin_email("creator@example.com")
    assert h1 == h2
    assert len(h1) == 64


def test_hwid_stability_and_format():
    hwid = get_hardware_id()
    assert len(hwid) == 24
    assert hwid == get_hardware_id()


def test_windowsapps_folder_rename_cannot_bypass_license():
    with patch.object(_build_flags, "STORE_BUILD", False), patch.object(
        sys, "executable", r"C:\FakeFolder\WindowsApps\Xenoax.exe"
    ):
        assert is_running_as_msix_store_app() is False


def test_subscription_signature_tamper_detection():
    sig1 = sign_local_cache("user@test.com", "KEY-123", "HWID001", 1900000000)
    sig2 = sign_local_cache("user@test.com", "KEY-123", "HWID002", 1900000000)
    assert sig1 != sig2
    assert APP_VERSION == "2.0"