"""Xenoax Studio v2.0 Licensing, MSIX & Creator Admin Auth."""
from xenoax.licensing.hwid import get_hardware_id, is_running_as_msix_store_app
from xenoax.licensing.admin_oauth import (
    is_admin_logged_in,
    google_admin_oauth_login,
    logout_admin_session,
)
from xenoax.licensing.activation_ui import require_license_or_exit

__all__ = [
    "get_hardware_id",
    "is_running_as_msix_store_app",
    "is_admin_logged_in",
    "google_admin_oauth_login",
    "logout_admin_session",
    "require_license_or_exit",
]