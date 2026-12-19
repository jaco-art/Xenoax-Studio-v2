"""Asyncio aiohttp WebSocket & QR Companion Server for iOS & Android Phones."""
import asyncio
import hmac
import secrets
import socket
import threading
from aiohttp import web
import cv2
import numpy as np
import qrcode
from PIL import Image

from xenoax.version import APP_VERSION
from xenoax.mobile.web_ui import build_mobile_companion_html


def get_lan_ip() -> str:
    """Detects the PC's active Wi-Fi / LAN IPv4 address so phones on the same Wi-Fi can connect."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except Exception:
        pass
    try:
        return socket.gethostbyname(socket.gethostname())
    except Exception:
        return "127.0.0.1"


class MobileCompanionServer:
    """
    Runs a lightweight background aiohttp + WebSocket server on the local Wi-Fi network.
    - Streams live desktop recorder telemetry (clock, scene, mic, prompter script) to the phone.
    - Receives touch Stream-Deck commands (Record, Pause, Mute, Scene, PiP Shape/Corner).
    - Receives binary JPEG frames over WebSocket from the phone camera -> pushes to StudioCameraManager!
    """

    def __init__(self, camera_mgr, command_callback, state_provider):
        self.camera_mgr = camera_mgr
        self.command_callback = command_callback
        self.state_provider = state_provider

        self.token = secrets.token_urlsafe(16)
        self.host_ip = get_lan_ip()
        self.port = 0
        self.is_running = False
        self.prompter_text = ""

        self._loop = None
        self._thread = None
        self._clients = set()
        self._ready_event = threading.Event()

    @property
    def pair_url(self) -> str:
        return f"http://{self.host_ip}:{self.port}/?token={self.token}"

    @property
    def connected_count(self) -> int:
        return len(self._clients)

    def generate_qr_pil_image(self, size: int = 230) -> Image.Image:
        qr = qrcode.QRCode(border=2, box_size=8)
        qr.add_data(self.pair_url)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#FFFFFF", back_color="#050608").convert("RGB")
        return img.resize((size, size), Image.NEAREST)

    def start(self) -> str:
        if self.is_running:
            return self.pair_url
        self.host_ip = get_lan_ip()
        self._ready_event.clear()
        self._thread = threading.Thread(target=self._run_server_thread, daemon=True)
        self._thread.start()
        self._ready_event.wait(timeout=4.0)
        return self.pair_url

    def stop(self) -> None:
        self.is_running = False
        if self._loop is not None:
            try:
                self._loop.call_soon_threadsafe(self._loop.stop)
            except Exception:
                pass

    def _check_token(self, request: web.Request) -> bool:
        tok = request.query.get("token", "")
        return bool(tok) and hmac.compare_digest(tok, self.token)

    async def _handle_index(self, request: web.Request) -> web.Response:
        if not self._check_token(request):
            return web.Response(status=403, text="Invalid or expired Xenoax QR pairing token.")
        html = build_mobile_companion_html(self.token, APP_VERSION)
        return web.Response(text=html, content_type="text/html")

    async def _handle_cmd(self, request: web.Request) -> web.Response:
        if not self._check_token(request):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=403)
        try:
            body = await request.json()
            action = str(body.get("action", "")).strip()
            value = str(body.get("value", "")).strip()
            if action and self.command_callback is not None:
                self.command_callback(action, value)
            return web.json_response({"ok": True})
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

    async def _handle_ws(self, request: web.Request) -> web.WebSocketResponse:
        if not self._check_token(request):
            return web.Response(status=403, text="Unauthorized")

        ws = web.WebSocketResponse(max_msg_size=4 * 1024 * 1024)
        await ws.prepare(request)
        self._clients.add(ws)
        try:
            async for msg in ws:
                if msg.type == web.WSMsgType.BINARY:
                    arr = np.frombuffer(msg.data, dtype=np.uint8)
                    bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                    if bgr is not None and self.camera_mgr is not None:
                        self.camera_mgr.push_wireless_phone_frame(bgr)
        finally:
            self._clients.discard(ws)
        return ws

    async def _broadcast_telemetry_loop(self) -> None:
        while self.is_running:
            if self._clients and self.state_provider is not None:
                try:
                    payload = dict(self.state_provider())
                    payload["type"] = "state"
                    payload["prompter_text"] = self.prompter_text
                    dead = []
                    for ws in list(self._clients):
                        try:
                            await ws.send_json(payload)
                        except Exception:
                            dead.append(ws)
                    for ws in dead:
                        self._clients.discard(ws)
                except Exception:
                    pass
            await asyncio.sleep(0.35)

    def _run_server_thread(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop

        app = web.Application()
        app.router.add_get("/", self._handle_index)
        app.router.add_post("/api/cmd", self._handle_cmd)
        app.router.add_get("/ws", self._handle_ws)

        async def _boot():
            runner = web.AppRunner(app, access_log=None)
            await runner.setup()
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("0.0.0.0", 0))
                self.port = s.getsockname()[1]
            site = web.TCPSite(runner, "0.0.0.0", self.port)
            await site.start()
            self.is_running = True
            self._ready_event.set()
            asyncio.create_task(self._broadcast_telemetry_loop())

        try:
            loop.run_until_complete(_boot())
            loop.run_forever()
        except Exception:
            self._ready_event.set()
        finally:
            self.is_running = False