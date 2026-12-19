"""Immutable Windows Hardware ID & genuine Win32 MSIX package detection."""
import ctypes
import hashlib
import os
import uuid
from xenoax import _build_flags

SECRET_SALT = "XENOAX_PRO_STUDIO_2026_PAYFAST_SALT"
APPMODEL_ERROR_NO_PACKAGE = 15700


def _read_windows_machine_guid() -> str:
    """Reads immutable Windows Cryptography MachineGuid (survives VPN, Wi-Fi & dock switches)."""
    try:
        import winreg
        access = winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0)
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Cryptography",
            0,
            access,
        ) as key:
            val, _ = winreg.QueryValueEx(key, "MachineGuid")
            if val and str(val).strip():
                return str(val).strip()
    except Exception:
        pass
    return str(uuid.getnode())


def get_hardware_id() -> str:
    machine_guid = _read_windows_machine_guid()
    pc_name = os.environ.get("COMPUTERNAME", "WIN_PC")
    digest = hashlib.sha256(
        f"{machine_guid}:{pc_name}:{SECRET_SALT}".encode("utf-8")
    ).hexdigest()
    return digest[:24].upper()


def is_running_as_msix_store_app() -> bool:
    """
    Verifies MSIX Store container via build flag OR Windows Kernel32
    GetCurrentPackageFullName API (cannot be spoofed by folder renaming).
    """
    if getattr(_build_flags, "STORE_BUILD", False):
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        length = ctypes.c_uint32(0)
        rc = kernel32.GetCurrentPackageFullName(ctypes.byref(length), None)
        if rc == APPMODEL_ERROR_NO_PACKAGE or length.value == 0:
            return False
        buf = ctypes.create_unicode_buffer(length.value)
        rc = kernel32.GetCurrentPackageFullName(ctypes.byref(length), buf)
        return rc == 0 and len(buf.value) > 0
    except Exception:
        return False