"""Automated tests for Xenoax v2.0 QR Wireless Mobile Companion Server."""
import json
import urllib.error
import urllib.request
from xenoax.capture.camera import StudioCameraManager
from xenoax.mobile.companion_server import MobileCompanionServer


def test_mobile_companion_qr_auth_and_remote_commands():
    received_cmds = []
    cam = StudioCameraManager()

    def on_cmd(action, value):
        received_cmds.append((action, value))

    def get_state():
        return {
            "is_recording": False,
            "is_paused": False,
            "mic_enabled": True,
            "camera_mode": "PIP",
            "pip_shape": "CIRCLE",
            "pip_corner": "BR",
            "elapsed": "00:00:00",
        }

    srv = MobileCompanionServer(cam, on_cmd, get_state)
    url = srv.start()
    try:
        assert srv.is_running is True
        assert srv.port > 0
        qr_img = srv.generate_qr_pil_image(180)
        assert qr_img.size == (180, 180)

        # 1. Unauthorized request without token must return 403 Forbidden
        bad_url = f"http://127.0.0.1:{srv.port}/?token=WRONG"
        try:
            urllib.request.urlopen(bad_url, timeout=3)
            assert False, "Expected 403 Forbidden for wrong token"
        except urllib.error.HTTPError as err:
            assert err.code == 403

        # 2. Valid QR URL serves the Xenoax Mobile Deck HTML
        good_url = f"http://127.0.0.1:{srv.port}/?token={srv.token}"
        with urllib.request.urlopen(good_url, timeout=3) as resp:
            html = resp.read().decode("utf-8")
            assert "XENOAX" in html and "MOBILE DECK" in html

        # 3. Remote touch command dispatches straight to Desktop callback
        cmd_url = f"http://127.0.0.1:{srv.port}/api/cmd?token={srv.token}"
        req = urllib.request.Request(
            cmd_url,
            data=json.dumps({"action": "set_scene", "value": "FULL_CAM"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            assert res["ok"] is True
        assert ("set_scene", "FULL_CAM") in received_cmds
    finally:
        srv.stop()