"""Single source of truth for Xenoax Studio v2.0 versions, pricing, and xenoax.com endpoints."""
import os
import sys

APP_NAME = "Xenoax Studio"
APP_VERSION = "2.0"
APP_VERSION_FULL = "2.0.0"
APP_VERSION_MSIX = "2.0.0.0"
APPDATA_FOLDER_NAME = "XenoaxStudioRecorder"

# Trial & Pricing Spec
TRIAL_DAYS = 30
PRICE_MONTHLY_USD = 5
PRICE_YEARLY_USD = 40

# Microsoft Partner Center Identity
PARTNER_IDENTITY_NAME = "AndersonProjects.XenoaxStudioRecorder"
PARTNER_PUBLISHER_CN = "CN=00000000-0000-0000-0000-000000000000"
PARTNER_DISPLAY_NAME = "Xenoax"

# Official xenoax.com Product & REST API Endpoints
SITE_BASE_URL = "https://xenoax.com"
PRODUCT_LANDING_URL = f"{SITE_BASE_URL}/studio-recorder/"
PAYFAST_SUBSCRIBE_URL = f"{SITE_BASE_URL}/studio-recorder/?checkout=1"
DOWNLOADS_ACCOUNT_URL = f"{SITE_BASE_URL}/my-account/downloads/"
ACCOUNT_BILLING_URL = f"{SITE_BASE_URL}/my-account/subscriptions/"
VERSION_CHECK_URL = f"{SITE_BASE_URL}/wp-json/xenoax/v1/version"

SUBSCRIPTION_VERIFY_URL = f"{SITE_BASE_URL}/wp-json/xenoax/v1/verify-subscription"
AUTH_REQUEST_CODE_URL = f"{SITE_BASE_URL}/wp-json/xenoax/v1/auth/request-code"
AUTH_VERIFY_CODE_URL = f"{SITE_BASE_URL}/wp-json/xenoax/v1/auth/verify-code"
AUTH_LOGIN_URL = f"{SITE_BASE_URL}/wp-json/xenoax/v1/auth/login"
AUTH_FORGOT_PASSWORD_URL = f"{SITE_BASE_URL}/wp-json/xenoax/v1/auth/forgot-password"


def get_appdata_dir() -> str:
    base = os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))
    folder = os.path.join(base, APPDATA_FOLDER_NAME)
    os.makedirs(folder, exist_ok=True)
    return folder


def get_bundle_dir() -> str:
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def resolve_asset_path(filename: str) -> str:
    bundle = get_bundle_dir()
    appdata = get_appdata_dir()
    for path in (
        os.path.join(bundle, "assets", filename),
        os.path.join(bundle, filename),
        os.path.join(appdata, filename),
    ):
        if os.path.exists(path):
            return path
    return os.path.join(bundle, "assets", filename)