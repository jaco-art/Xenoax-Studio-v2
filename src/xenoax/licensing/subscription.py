"""Trial, Account Auth, Password Reset & PayFast Subscription Verification."""
import hashlib
import hmac
import json
import os
import time
import urllib.request

from xenoax.version import (
    APP_VERSION,
    TRIAL_DAYS,
    SUBSCRIPTION_VERIFY_URL,
    AUTH_REQUEST_CODE_URL,
    AUTH_VERIFY_CODE_URL,
    AUTH_LOGIN_URL,
    AUTH_FORGOT_PASSWORD_URL,
)
from xenoax.licensing.hwid import get_hardware_id, SECRET_SALT
from xenoax.licensing.admin_oauth import get_appdata_license_path

OFFLINE_GRACE_DAYS = 3


def sign_local_cache(email: str, key: str, hwid: str, expires_ts: int, mode: str = "paid") -> str:
    payload = f"{email.lower().strip()}|{key.strip()}|{hwid}|{int(expires_ts)}|{mode}|{SECRET_SALT}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _post_json(url: str, body: dict, timeout: int = 10) -> dict:
    try:
        payload = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "User-Agent": f"XenoaxStudioRecorder/{APP_VERSION}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return {"ok": False, "valid": None, "error": str(exc)}


def request_trial_email_code(email: str, password: str) -> dict:
    """Sends a verification code to email (username=email) to start the 30-day free trial."""
    return _post_json(
        AUTH_REQUEST_CODE_URL,
        {
            "email": email.strip().lower(),
            "username": email.strip().lower(),
            "password": password,
            "hardware_id": get_hardware_id(),
            "trial_days": TRIAL_DAYS,
            "product": "xenoax_studio_v2",
        },
    )


def verify_trial_email_code(email: str, code: str) -> dict:
    """Verifies the email code and returns trial status + expires_timestamp."""
    return _post_json(
        AUTH_VERIFY_CODE_URL,
        {
            "email": email.strip().lower(),
            "code": code.strip(),
            "hardware_id": get_hardware_id(),
            "product": "xenoax_studio_v2",
        },
    )


def login_account(email: str, password: str) -> dict:
    """Signs into an existing account (email=username + password)."""
    return _post_json(
        AUTH_LOGIN_URL,
        {
            "email": email.strip().lower(),
            "password": password,
            "hardware_id": get_hardware_id(),
            "product": "xenoax_studio_v2",
        },
    )


def request_password_reset(email: str) -> dict:
    """Triggers a password-reset link to the user's email address."""
    return _post_json(
        AUTH_FORGOT_PASSWORD_URL,
        {
            "email": email.strip().lower(),
            "product": "xenoax_studio_v2",
        },
    )


def verify_with_payfast_server(email: str, sub_key: str, hwid: str) -> dict:
    return _post_json(
        SUBSCRIPTION_VERIFY_URL,
        {
            "email": email.strip().lower(),
            "license_key": sub_key.strip(),
            "hardware_id": hwid,
            "product": "xenoax_studio_v2",
            "version": APP_VERSION,
        },
        timeout=8,
    )


def save_local_subscription(email: str, key: str, expires_ts: int, mode: str = "paid") -> None:
    hwid = get_hardware_id()
    mode_clean = "trial" if mode == "trial" else "paid"
    sig = sign_local_cache(email, key, hwid, expires_ts, mode=mode_clean)
    data = {
        "email": email.strip().lower(),
        "key": key.strip(),
        "mode": mode_clean,
        "hwid": hwid,
        "expires_timestamp": int(expires_ts),
        "last_checked": int(time.time()),
        "signature": sig,
    }
    with open(get_appdata_license_path(), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def get_license_status_info() -> dict:
    """Returns active state, mode ('trial'|'paid'|'none'), days_left, and message."""
    lic_file = get_appdata_license_path()
    if not os.path.exists(lic_file):
        return {
            "active": False,
            "mode": "none",
            "days_left": 0,
            "email": "",
            "message": f"Start a {TRIAL_DAYS}-day free trial with your email or sign in.",
        }

    try:
        with open(lic_file, "r", encoding="utf-8") as f:
            saved = json.load(f)

        email = str(saved.get("email", "")).strip().lower()
        key = str(saved.get("key", "")).strip()
        mode = "trial" if saved.get("mode") == "trial" else "paid"
        hwid = get_hardware_id()
        expires_ts = int(saved.get("expires_timestamp", 0))
        last_checked = int(saved.get("last_checked", 0))
        sig = str(saved.get("signature", ""))

        expected_sig = sign_local_cache(email, key, hwid, expires_ts, mode=mode)
        if not hmac.compare_digest(sig, expected_sig):
            return {
                "active": False,
                "mode": "none",
                "days_left": 0,
                "email": email,
                "message": "License cache does not match this PC. Please sign in again.",
            }

        now = int(time.time())
        if now > expires_ts:
            if mode == "paid" and key:
                srv = verify_with_payfast_server(email, key, hwid)
                if srv.get("valid") is True and srv.get("status") == "active":
                    new_exp = int(srv.get("expires_timestamp", now + 30 * 86400))
                    save_local_subscription(email, key, new_exp, mode="paid")
                    days_left = max(0, (new_exp - now) // 86400)
                    return {
                        "active": True,
                        "mode": "paid",
                        "days_left": days_left,
                        "email": email,
                        "message": "Subscription renewed.",
                    }
            return {
                "active": False,
                "mode": mode,
                "days_left": 0,
                "email": email,
                "message": (
                    "Your 30-day free trial has ended. Upgrade for $5/mo or $40/yr for unlimited use."
                    if mode == "trial"
                    else "Your subscription has expired. Renew for $5/mo or $40/yr."
                ),
            }

        if (now - last_checked) > 86400:
            if mode == "paid" and key:
                srv = verify_with_payfast_server(email, key, hwid)
                if srv.get("valid") is True and srv.get("status") == "active":
                    new_exp = int(srv.get("expires_timestamp", expires_ts))
                    save_local_subscription(email, key, new_exp, mode="paid")
                    expires_ts = new_exp
                elif srv.get("valid") is False:
                    try:
                        os.remove(lic_file)
                    except Exception:
                        pass
                    return {
                        "active": False,
                        "mode": "none",
                        "days_left": 0,
                        "email": email,
                        "message": srv.get("message", "Subscription is no longer active."),
                    }
                elif (now - last_checked) > (OFFLINE_GRACE_DAYS * 86400):
                    return {
                        "active": False,
                        "mode": mode,
                        "days_left": 0,
                        "email": email,
                        "message": "Connect to the internet to verify your subscription.",
                    }

        days_left = max(1, (expires_ts - now + 86399) // 86400)
        return {
            "active": True,
            "mode": mode,
            "days_left": days_left,
            "email": email,
            "message": f"Trial ({days_left}d left)" if mode == "trial" else "Active Pro",
        }
    except Exception:
        return {
            "active": False,
            "mode": "none",
            "days_left": 0,
            "email": "",
            "message": "Could not read local license cache.",
        }


def check_saved_subscription():
    info = get_license_status_info()
    return bool(info["active"]), str(info["message"])