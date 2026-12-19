"""Multi-Monitor & Custom Region Screen Capture, Win32 Ghost Mode, Cursor FX & GPU Probing."""
import ctypes
from ctypes import wintypes
import os
import subprocess
import threading
import time
import cv2
import imageio_ffmpeg
import mss
import numpy as np
from PIL import Image, ImageDraw, ImageFont

try:
    user32 = ctypes.windll.user32
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
    user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
except Exception:
    pass


def set_window_capture_visibility(tk_win, show_in_video: bool) -> None:
    """Uses Win32 WDA_EXCLUDEFROMCAPTURE (0x11) so the studio UI is invisible in recordings."""
    try:
        tk_win.update_idletasks()
        wid = tk_win.winfo_id()
        hwnd = ctypes.windll.user32.GetAncestor(wid, 2) or ctypes.windll.user32.GetParent(wid) or wid
        ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, 0x00000000 if show_in_video else 0x00000011)
        ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)
    except Exception:
        pass


def list_capture_monitors() -> list[dict]:
    """Enumerates all physical displays connected to the PC."""
    out = []
    with mss.MSS() as sct:
        for idx, m in enumerate(sct.monitors[1:], start=1):
            out.append({
                "index": idx,
                "label": f"Display {idx} ({m['width']}x{m['height']})",
                "rect": dict(m),
            })
    if not out:
        out.append({"index": 1, "label": "Display 1", "rect": {"left": 0, "top": 0, "width": 1920, "height": 1080}})
    return out


def create_xenoax_badge_bgra(logo_path: str) -> np.ndarray:
    bh, bw = 54, 265
    img = Image.new("RGB", (bw, bh), (8, 9, 12))
    draw = ImageDraw.Draw(img)
    draw.rectangle([1, 1, bw - 2, bh - 2], outline=(37, 99, 235), width=2)
    if logo_path and os.path.exists(logo_path):
        try:
            img.paste(Image.open(logo_path).convert("RGB").resize((36, 36), Image.LANCZOS), (12, 9))
        except Exception:
            pass
    try:
        f_sub = ImageFont.truetype("arialbd.ttf", 11)
        f_main = ImageFont.truetype("arialbd.ttf", 22)
    except Exception:
        f_sub = f_main = ImageFont.load_default()
    draw.text((58, 7), "POWERED BY", font=f_sub, fill=(200, 208, 220))
    draw.text((57, 21), "XENOAX", font=f_main, fill=(255, 255, 255))
    return cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGRA)


class StudioScreenRecorder:
    """Handles GPU encoder detection, multi-monitor/custom-region capture, cursor FX, and FFmpeg piping."""

    def __init__(self, logo_path: str):
        self.monitor_index = 1
        self.custom_region = None  # Optional dict: {"left", "top", "width", "height"}
        self.target_fps = 30
        self.badge_bgra = create_xenoax_badge_bgra(logo_path)
        self.video_encoder_args = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "17", "-threads", "0"]
        self.encoder_label = "CPU (libx264 ultrafast)"

        self.latest_screen_preview = None
        self.last_video_activity = time.perf_counter()
        self._click_ripples = []
        self._lclick_was_down = False
        self._idle_sct = None

        threading.Thread(target=self._probe_gpu_encoder_bg, daemon=True).start()

    def _probe_gpu_encoder_bg(self) -> None:
        try:
            ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
            for codec, label, extra in [
                ("h264_nvenc", "NVIDIA NVENC GPU", ["-preset", "p1", "-cq", "18"]),
                ("h264_amf", "AMD AMF GPU", ["-quality", "speed", "-rc", "cqp", "-qp_i", "18", "-qp_p", "18"]),
                ("h264_qsv", "Intel QuickSync GPU", ["-preset", "veryfast", "-global_quality", "18"]),
            ]:
                res = subprocess.run(
                    [ffmpeg_exe, "-f", "lavfi", "-i", "color=c=black:s=64x64:d=0.05", "-c:v", codec, "-f", "null", "-"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2.5,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if res.returncode == 0:
                    self.video_encoder_args = ["-c:v", codec] + extra
                    self.encoder_label = label
                    return
        except Exception:
            pass

    def resolve_capture_region(self, sct, hide_taskbar: bool) -> dict:
        if self.custom_region is not None:
            reg = dict(self.custom_region)
            reg["width"] = max(64, reg["width"] - (reg["width"] % 2))
            reg["height"] = max(64, reg["height"] - (reg["height"] % 2))
            return reg

        idx = min(max(1, int(self.monitor_index)), len(sct.monitors) - 1)
        mon = dict(sct.monitors[idx])
        if hide_taskbar and idx == 1:
            try:
                rect = wintypes.RECT()
                ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)
                w = (rect.right - rect.left) - ((rect.right - rect.left) % 2)
                h = (rect.bottom - rect.top) - ((rect.bottom - rect.top) % 2)
                if w > 200 and h > 200:
                    return {"left": int(rect.left), "top": int(rect.top), "width": int(w), "height": int(h)}
            except Exception:
                pass
        mon["width"] -= mon["width"] % 2
        mon["height"] -= mon["height"] % 2
        return mon

    def grab_live_thumbnail(self, target_w: int, target_h: int, is_recording: bool, hide_taskbar: bool) -> np.ndarray:
        if is_recording and self.latest_screen_preview is not None:
            return cv2.resize(self.latest_screen_preview, (target_w, target_h), interpolation=cv2.INTER_NEAREST)
        if self._idle_sct is None:
            self._idle_sct = mss.MSS()
        reg = self.resolve_capture_region(self._idle_sct, hide_taskbar)
        raw = np.asarray(self._idle_sct.grab(reg))
        step = 4 if raw.shape[1] >= 1280 else 2
        return cv2.resize(np.ascontiguousarray(raw[::step, ::step, :3]), (target_w, target_h), interpolation=cv2.INTER_LINEAR)

    def _draw_cursor_and_ripples(self, frame_bgra: np.ndarray, mon_left: int, mon_top: int, now: float) -> None:
        try:
            pt = wintypes.POINT()
            if not ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
                return
            cx, cy = int(pt.x - mon_left), int(pt.y - mon_top)
            fh, fw = frame_bgra.shape[:2]
            lclick = bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000)
            if lclick and not self._lclick_was_down and 0 <= cx < fw and 0 <= cy < fh:
                self._click_ripples.append((cx, cy, now))
            self._lclick_was_down = lclick

            kept = []
            for rx, ry, r_start in self._click_ripples:
                age = now - r_start
                if age < 0.35:
                    cv2.circle(frame_bgra, (rx, ry), int(10 + (age / 0.35) * 28), (235, 99, 37, 255), 2, cv2.LINE_AA)
                    kept.append((rx, ry, r_start))
            self._click_ripples = kept

            if 0 <= cx < fw and 0 <= cy < fh:
                cv2.circle(frame_bgra, (cx, cy), 14, (216, 222, 233, 255), 1, cv2.LINE_AA)
                cv2.circle(frame_bgra, (cx, cy), 3, (255, 255, 255, 255), -1, cv2.LINE_AA)
        except Exception:
            pass

    def _stamp_watermark(self, frame_bgra: np.ndarray) -> None:
        fh, fw = frame_bgra.shape[:2]
        bh, bw = self.badge_bgra.shape[:2]
        if fw > bw + 40 and fh > bh + 40:
            frame_bgra[fh - bh - 20:fh - 20, 20:20 + bw] = self.badge_bgra

    def record_loop(
        self,
        temp_video_path: str,
        camera_mgr,
        state_getter,
        sync_clock_setter,
        start_barrier: threading.Barrier,
    ) -> None:
        self._click_ripples.clear()
        with mss.MSS() as sct:
            st0 = state_getter()
            mon = self.resolve_capture_region(sct, st0["hide_taskbar"])
            w, h = mon["width"], mon["height"]
            pip_w = max(160, min(380, int(w * 0.22))) & ~1
            pip_h = int(pip_w * 0.75) & ~1
            camera_mgr.target_pip_size = (pip_w, pip_h)

            fps = float(self.target_fps)
            cmd = (
                [
                    imageio_ffmpeg.get_ffmpeg_exe(),
                    "-y", "-f", "rawvideo", "-vcodec", "rawvideo",
                    "-pix_fmt", "bgra", "-s", f"{w}x{h}", "-r", str(int(fps)),
                    "-i", "-", "-an",
                ]
                + self.video_encoder_args
                + ["-pix_fmt", "yuv420p", temp_video_path]
            )
            pipe_proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            last_frame = np.array(sct.grab(mon), copy=True)
            prev_gray_thumb = None

            try:
                start_barrier.wait()
            except Exception:
                pass

            t_start = time.perf_counter()
            sync_clock_setter(t_start)
            self.last_video_activity = t_start
            written = 0

            try:
                while True:
                    st = state_getter()
                    if not st["is_recording"]:
                        break
                    if st["is_paused"]:
                        time.sleep(0.03)
                        continue

                    t0 = time.perf_counter()
                    elapsed = t0 - st["sync_clock"]

                    if st["camera_mode"] == "FULL_CAM":
                        cam_img = camera_mgr.get_latest_frame()
                        frame_bgra = (
                            camera_mgr.render_full_camera_frame_bgra(cam_img, w, h)
                            if cam_img is not None
                            else last_frame.copy()
                        )
                        self.last_video_activity = t0
                    else:
                        frame_bgra = np.array(sct.grab(mon), copy=True)
                        last_frame = frame_bgra
                        if written % 4 == 0:
                            small = frame_bgra[::8, ::8, :3]
                            self.latest_screen_preview = small
                            if float(np.mean(np.abs(small.astype(np.int16) - (prev_gray_thumb if prev_gray_thumb is not None else small)))) > 1.2:
                                self.last_video_activity = t0
                            prev_gray_thumb = small.astype(np.int16)

                        if st["cursor_fx"]:
                            self._draw_cursor_and_ripples(frame_bgra, mon["left"], mon["top"], t0)
                        if st["camera_mode"] == "PIP":
                            camera_mgr.stamp_pip_onto_frame(frame_bgra)

                    if st["watermark"]:
                        self._stamp_watermark(frame_bgra)

                    target_idx = min(written + 4, int(elapsed * fps) + 1)
                    mv = memoryview(frame_bgra)
                    while written < target_idx:
                        pipe_proc.stdin.write(mv)
                        written += 1

                    slp = (st["sync_clock"] + written / fps) - time.perf_counter()
                    if slp > 0.002:
                        time.sleep(slp - 0.001)
            finally:
                self.latest_screen_preview = None
                try:
                    pipe_proc.stdin.close()
                    pipe_proc.wait(timeout=8.0)
                except Exception:
                    pass