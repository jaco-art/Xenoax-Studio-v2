"""Google OAuth 2.0 + PKCE Loopback Creator Admin Authentication."""
import base64
import hashlib
import hmac
import http.server
import json
import os
import secrets
import socket
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser

from xenoax.version import get_appdata_dir, get_bundle_dir
from xenoax.licensing.hwid import get_hardware_id, SECRET_SALT

GOOGLE_OAUTH_CLIENT_ID = "PASTE_YOUR_GOOGLE_CLIENT_ID_HERE.apps.googleusercontent.com"
GOOGLE_OAUTH_CLIENT_SECRET = "PASTE_YOUR_GOOGLE_CLIENT_SECRET_HERE"

ADMIN_EMAIL_SALT = "XENOAX_CREATOR_OAUTH_SALT_9F4A2C8E_2026"

# Run `python scripts/hash_admin_email.py` to generate and paste your exact 64-char SHA-256 hash here!
ADMIN_EMAIL_SHA256 = "21509ba8c0127e56814117cf37ae8ba5eeb836b08d72d47043c648dd2aaa52c3"


def get_appdata_admin_path() -> str:
    return os.path.join(get_appdata_dir(), "xenoax_creator_admin.json")


def get_appdata_license_path() -> str:
    return os.path.join(get_appdata_dir(), "xenoax_subscription.json")


def hash_admin_email(email_str: str) -> str:
    clean = email_str.lower().strip()
    return hashlib.sha256(f"{clean}|{ADMIN_EMAIL_SALT}".encode("utf-8")).hexdigest()


def _sign_admin_token(email_hash: str, hwid: str, expires_ts: int) -> str:
    payload = f"CREATOR_ADMIN|{email_hash}|{hwid}|{int(expires_ts)}|{ADMIN_EMAIL_SALT}|{SECRET_SALT}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _resolve_google_oauth_credentials():
    search_dirs = [get_appdata_dir(), get_bundle_dir()]
    if getattr(sys, "frozen", False):
        search_dirs.insert(1, os.path.dirname(os.path.abspath(sys.executable)))

    for folder in search_dirs:
        path = os.path.join(folder, "google_oauth_client.json")
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                block = raw.get("installed") or raw.get("web") or raw
                cid = block.get("client_id", "").strip()
                csec = block.get("client_secret", "").strip()
                if cid and csec:
                    return cid, csec
            except Exception:
                pass

    cid = GOOGLE_OAUTH_CLIENT_ID.strip()
    csec = GOOGLE_OAUTH_CLIENT_SECRET.strip()
    if cid and not cid.startswith("PASTE_YOUR_") and csec and not csec.startswith("PASTE_YOUR_"):
        return cid, csec
    return None, None


def save_admin_session(email_hash: str, days_valid: int = 365) -> None:
    hwid = get_hardware_id()
    expires_ts = int(time.time()) + (int(days_valid) * 86400)
    sig = _sign_admin_token(email_hash, hwid, expires_ts)
    data = {
        "role": "creator_admin",
        "email_hash": email_hash,
        "hwid": hwid,
        "expires_timestamp": expires_ts,
        "verified_at": int(time.time()),
        "signature": sig,
    }
    with open(get_appdata_admin_path(), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def is_admin_logged_in() -> bool:
    adm_file = get_appdata_admin_path()
    if not os.path.exists(adm_file) or len(ADMIN_EMAIL_SHA256) != 64:
        return False
    try:
        with open(adm_file, "r", encoding="utf-8") as f:
            saved = json.load(f)
        email_hash = str(saved.get("email_hash", ""))
        expires_ts = int(saved.get("expires_timestamp", 0))
        sig = str(saved.get("signature", ""))
        if len(email_hash) != 64 or not hmac.compare_digest(email_hash, ADMIN_EMAIL_SHA256):
            return False
        if int(time.time()) > expires_ts:
            return False
        expected_sig = _sign_admin_token(email_hash, get_hardware_id(), expires_ts)
        return hmac.compare_digest(sig, expected_sig)
    except Exception:
        return False


def logout_admin_session(clear_customer_sub: bool = False) -> None:
    targets = [get_appdata_admin_path()]
    if clear_customer_sub:
        targets.append(get_appdata_license_path())
    for p in targets:
        if os.path.exists(p):
            try:
                os.remove(p)
            except Exception:
                pass


def google_admin_oauth_login(timeout_secs: int = 120):
    if len(ADMIN_EMAIL_SHA256) != 64:
        return False, "ADMIN_EMAIL_SHA256 must be an exact 64-character SHA-256 hex digest."

    client_id, client_secret = _resolve_google_oauth_credentials()
    if not client_id or not client_secret:
        return (
            False,
            "Google OAuth credentials not found.\n\n"
            f"Place 'google_oauth_client.json' in:\n{get_appdata_dir()}",
        )

    code_verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
    challenge_digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = base64.urlsafe_b64encode(challenge_digest).rstrip(b"=").decode("ascii")
    expected_state = secrets.token_urlsafe(24)

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    redirect_uri = f"http://127.0.0.1:{port}/callback"

    oauth_result = {"code": None, "state": None, "error": None}
    done_event = threading.Event()

    class _OAuthCallbackHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            params = urllib.parse.parse_qs(parsed.query)
            oauth_result["code"] = params.get("code", [None])[0]
            oauth_result["state"] = params.get("state", [None])[0]
            oauth_result["error"] = params.get("error", [None])[0]

            ok_ui = oauth_result["code"] is not None and oauth_result["error"] is None
            title_txt = "Google Sign-In Received" if ok_ui else "Sign-In Cancelled"
            sub_txt = (
                "Verifying Creator Admin access... You may close this tab and return to Xenoax Studio."
                if ok_ui
                else "You may close this browser tab."
            )
            html = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Xenoax Studio</title></head>
            <body style="background:#050608;color:#FFFFFF;font-family:'Segoe UI',sans-serif;display:flex;align-items:center;justify-content:center;height:95vh;margin:0;">
            <div style="background:#0C0F17;border:2px solid #2563EB;border-radius:14px;padding:34px 44px;text-align:center;max-width:460px;">
            <h2 style="margin:0 0 10px 0;color:#FFFFFF;">{title_txt}</h2>
            <p style="color:#CBD5E1;font-size:14px;margin:0;">{sub_txt}</p>
            </div></body></html>""".encode("utf-8")

            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            done_event.set()

        def log_message(self, format, *args):
            return

    server = http.server.HTTPServer(("127.0.0.1", port), _OAuthCallbackHandler)
    server.timeout = 1.0

    def _serve_until_done():
        deadline = time.time() + timeout_secs
        while not done_event.is_set() and time.time() < deadline:
            server.handle_request()
        server.server_close()

    threading.Thread(target=_serve_until_done, daemon=True).start()

    auth_params = urllib.parse.urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": expected_state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    })
    webbrowser.open(f"https://accounts.google.com/o/oauth2/v2/auth?{auth_params}")

    if not done_event.wait(timeout=timeout_secs):
        return False, "Google Sign-In timed out before completion."
    if oauth_result["error"]:
        return False, f"Google Sign-In cancelled ({oauth_result['error']})."
    if not oauth_result["code"] or oauth_result["state"] != expected_state:
        return False, "Invalid OAuth security state returned."

    try:
        token_data = urllib.parse.urlencode({
            "client_id": client_id,
            "client_secret": client_secret,
            "code": oauth_result["code"],
            "code_verifier": code_verifier,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        }).encode("utf-8")

        tok_req = urllib.request.Request(
            "https://oauth2.googleapis.com/token",
            data=token_data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urllib.request.urlopen(tok_req, timeout=10) as resp:
            tok_json = json.loads(resp.read().decode("utf-8"))

        access_token = tok_json.get("access_token")
        if not access_token:
            return False, "Google did not return an access token."

        info_req = urllib.request.Request(
            "https://www.googleapis.com/oauth2/v3/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
            method="GET",
        )
        with urllib.request.urlopen(info_req, timeout=10) as resp:
            profile = json.loads(resp.read().decode("utf-8"))

        email = str(profile.get("email", "")).lower().strip()
        email_verified = bool(profile.get("email_verified", False))
        if not email or not email_verified:
            return False, "Google account email is not verified."

        candidate_hash = hash_admin_email(email)
        if not hmac.compare_digest(candidate_hash, ADMIN_EMAIL_SHA256):
            return False, "Access Denied: This Google account is not authorized as Creator Admin."

        save_admin_session(candidate_hash, days_valid=365)
        return True, f"Creator Admin Verified ({email})"
    except Exception as e:
        return False, f"Google verification failed: {e}"