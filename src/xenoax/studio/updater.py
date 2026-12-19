"""Asynchronous semantic version checker against official Xenoax release JSON."""
import json
import threading
import urllib.request
from xenoax.version import APP_VERSION, VERSION_CHECK_URL, DOWNLOADS_ACCOUNT_URL


def _parse_version_tuple(v_str: str) -> tuple[int, ...]:
    cleaned = "".join(ch if (ch.isdigit() or ch == ".") else "" for ch in str(v_str))
    parts = [int(p) for p in cleaned.split(".") if p.isdigit()]
    return tuple(parts or [0])


def is_newer_version(remote_ver: str, local_ver: str = APP_VERSION) -> bool:
    r_tup = _parse_version_tuple(remote_ver)
    l_tup = _parse_version_tuple(local_ver)
    max_len = max(len(r_tup), len(l_tup))
    r_pad = r_tup + (0,) * (max_len - len(r_tup))
    l_pad = l_tup + (0,) * (max_len - len(l_tup))
    return r_pad > l_pad


def check_for_updates_async(callback) -> None:
    """
    Checks VERSION_CHECK_URL in a background thread and invokes:
      callback(result_dict)
    where result_dict has keys: has_update, latest_version, download_url, notes, error
    """
    def _worker():
        try:
            req = urllib.request.Request(
                VERSION_CHECK_URL,
                headers={"User-Agent": f"XenoaxStudioRecorder/{APP_VERSION}"},
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=6) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            latest = str(data.get("version") or data.get("latest_version") or APP_VERSION).strip()
            dl_url = str(data.get("download_url") or DOWNLOADS_ACCOUNT_URL).strip()
            notes = str(data.get("notes") or data.get("changelog") or "").strip()
            callback({
                "has_update": is_newer_version(latest, APP_VERSION),
                "latest_version": latest,
                "download_url": dl_url,
                "notes": notes,
                "error": None,
            })
        except Exception as exc:
            callback({
                "has_update": False,
                "latest_version": APP_VERSION,
                "download_url": DOWNLOADS_ACCOUNT_URL,
                "notes": "",
                "error": str(exc),
            })

    threading.Thread(target=_worker, daemon=True).start()