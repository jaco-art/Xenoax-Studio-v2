"""Xenoax Studio v2.0 — Permanent Live Mic VU Monitor, 200% Larger Lower Logo & Compact Playback Screen."""
import ctypes
import glob
import os
import shutil
import subprocess
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox
import webbrowser
import customtkinter as ctk
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageTk

from xenoax.version import (
    APP_VERSION,
    TRIAL_DAYS,
    PAYFAST_SUBSCRIBE_URL,
    PRODUCT_LANDING_URL,
    get_appdata_dir,
    resolve_asset_path,
)
import xenoax.licensing as xenoax_lic_mod
from xenoax.licensing import is_admin_logged_in, google_admin_oauth_login
import xenoax.licensing.subscription as xenoax_sub_mod
from xenoax.licensing.subscription import get_license_status_info
from xenoax.capture import (
    WindowsWasapiSpeakerController,
    StudioAudioEngine,
    StudioCameraManager,
    StudioScreenRecorder,
    list_capture_monitors,
    set_window_capture_visibility,
)
from xenoax.studio import (
    check_for_updates_async,
    SpeechTranscriptionWorker,
    build_script_tts_track_and_words,
    duck_sys_wav_where_voice_speaks,
    build_word_timeline_from_segments,
    render_karaoke_captions_into_video,
    export_final_mp4,
)
from xenoax.mobile import MobileCompanionServer
from xenoax.ui import theme as T
from xenoax.ui.dialogs import (
    select_custom_screen_region,
    ask_stop_timer_dialog,
    run_studio_countdown,
    open_mobile_qr_companion_dialog,
    open_universal_post_studio,
    open_admin_qa_console,
)

# Cyber-Blue Palette + Candy-Apple Red Record Button + Emerald Status/Save
CLR_BLUE = getattr(T, "CLR_BLUE", "#2563EB")
CLR_BLUE_HOVER = getattr(T, "CLR_BLUE_HOVER", "#1D4ED8")
CLR_BLUE_DARK = getattr(T, "CLR_BLUE_DARK", "#0F1D38")
CLR_CYAN = getattr(T, "CLR_CYAN", "#38BDF8")
CLR_CANDY_RED = getattr(T, "CLR_CANDY_RED", "#E11D38")
CLR_CANDY_HOVER = getattr(T, "CLR_CANDY_HOVER", "#BE123C")
CLR_SAVE_GREEN = "#10B981"
CLR_SAVE_HOVER = "#059669"

CORNER_CODE_TO_LABEL = {
    "BR": "Bottom Right",
    "BL": "Bottom Left",
    "TR": "Top Right",
    "TL": "Top Left",
}

SCENE_LABEL_TO_MODE = {
    "Screen + Cam": "PIP",
    "Screen Only": "SCREEN_ONLY",
    "Camera Only": "FULL_CAM",
}
MODE_TO_SCENE_LABEL = {v: k for k, v in SCENE_LABEL_TO_MODE.items()}


def _find_project_asset(filename: str) -> str:
    candidates = [
        os.path.join(get_appdata_dir(), filename),
        resolve_asset_path(os.path.join("assets", filename)),
        resolve_asset_path(filename),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "assets", filename)),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", filename)),
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return candidates[2]


def _find_ffplay_exe() -> str | None:
    found = shutil.which("ffplay")
    if found:
        return found
    try:
        import imageio_ffmpeg
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        cand = os.path.join(os.path.dirname(ff), "ffplay.exe")
        if os.path.exists(cand):
            return cand
    except Exception:
        pass
    return None


def _load_font(names: tuple[str, ...], size: int) -> ImageFont.FreeTypeFont:
    win_fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for name in names:
        fp = os.path.join(win_fonts, name)
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _fit_uncropped_bgr(bgr: np.ndarray, target_w: int, target_h: int) -> np.ndarray:
    """Fits the ENTIRE frame inside (target_w x target_h) preserving exact aspect ratio (never stretches or crops)."""
    if bgr is None or bgr.size == 0 or target_w < 16 or target_h < 16:
        return np.zeros((max(16, target_h), max(16, target_w), 3), dtype=np.uint8)
    sh, sw = bgr.shape[:2]
    scale = min(target_w / max(1, sw), target_h / max(1, sh))
    nw = max(1, int(round(sw * scale)))
    nh = max(1, int(round(sh * scale)))
    interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
    resized = cv2.resize(bgr, (nw, nh), interpolation=interp)
    if nw == target_w and nh == target_h:
        return resized
    canvas = np.full((target_h, target_w, 3), (11, 13, 19), dtype=np.uint8)
    x0 = (target_w - nw) // 2
    y0 = (target_h - nh) // 2
    canvas[y0:y0 + nh, x0:x0 + nw] = resized
    return canvas


def _make_blue_stripe_bar(width: int, height: int = 4, stripe_w: int = 7, gap: int = 7) -> ctk.CTkImage:
    s = 2
    W, H = width * s, height * s
    img = Image.new("RGBA", (W, H), (11, 13, 19, 255))
    draw = ImageDraw.Draw(img)
    step = (stripe_w + gap) * s
    sw = stripe_w * s
    idx = 0
    for x in range(-H * 2, W + H * 2, step):
        clr = (37, 99, 235, 255) if idx % 2 == 0 else (56, 189, 248, 235)
        draw.polygon([(x, H), (x + sw, H), (x + sw + H, 0), (x + H, 0)], fill=clr)
        idx += 1
    return ctk.CTkImage(light_image=img, dark_image=img, size=(width, height))


def _make_blue_deck_frame(width: int, height: int, radius: int = 10, border_band: int = 3) -> ctk.CTkImage:
    s = 2
    W, H = width * s, height * s
    img = Image.new("RGBA", (W, H), (15, 20, 32, 255))
    draw = ImageDraw.Draw(img)

    step = 11 * s
    sw = 5 * s
    for x in range(-H * 2, W + H * 2, step):
        draw.polygon([(x, H), (x + sw, H), (x + sw + H, 0), (x + H, 0)], fill=(37, 99, 235, 38))

    draw.rounded_rectangle([1, 1, W - 2, H - 2], radius=radius * s, outline=(45, 64, 102, 235), width=2)
    ins = border_band * s
    ir = max(4, (radius - border_band + 2) * s)
    draw.rounded_rectangle(
        [ins, ins, W - ins - 1, H - ins - 1],
        radius=ir,
        fill=(20, 26, 40, 255),
        outline=(40, 54, 85, 255),
        width=2,
    )

    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, W - 1, H - 1], radius=radius * s, fill=255)
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return ctk.CTkImage(light_image=out, dark_image=out, size=(width, height))


def _render_blue_vu_pills(width: int, height: int, level_pct: float, num_pills: int = 18) -> ImageTk.PhotoImage:
    s = 2
    W, H = width * s, height * s
    base = Image.new("RGBA", (W, H), (20, 26, 40, 255))
    glow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g_draw = ImageDraw.Draw(glow_layer)
    b_draw = ImageDraw.Draw(base)

    lit_count = int(round(max(0.0, min(1.0, level_pct)) * num_pills))
    pill_w = 9
    gap = 10
    total_w = num_pills * pill_w + (num_pills - 1) * gap
    start_x = max(4, (W - total_w) // 2)
    y0, y1 = 7, H - 7

    for i in range(num_pills):
        x0 = start_x + i * (pill_w + gap)
        x1 = x0 + pill_w
        if i < lit_count:
            if i < 7:
                clr, g_clr = (37, 99, 235, 255), (37, 99, 235, 130)
            elif i < 13:
                clr, g_clr = (56, 189, 248, 255), (56, 189, 248, 145)
            else:
                clr, g_clr = (240, 249, 255, 255), (125, 211, 252, 175)
            g_draw.rounded_rectangle([x0 - 3, y0 - 3, x1 + 3, y1 + 3], radius=6, fill=g_clr)
            b_draw.rounded_rectangle([x0, y0, x1, y1], radius=4, fill=clr)
        else:
            b_draw.rounded_rectangle([x0, y0, x1, y1], radius=4, fill=(38, 46, 66, 255))

    blurred = glow_layer.filter(ImageFilter.GaussianBlur(radius=4))
    merged = Image.alpha_composite(base, blurred)
    top_draw = ImageDraw.Draw(merged)
    for i in range(min(lit_count, num_pills)):
        x0 = start_x + i * (pill_w + gap)
        x1 = x0 + pill_w
        clr = (59, 130, 246, 255) if i < 7 else ((56, 189, 248, 255) if i < 13 else (255, 255, 255, 255))
        top_draw.rounded_rectangle([x0, y0, x1, y1], radius=4, fill=clr)

    return ImageTk.PhotoImage(merged.resize((width, height), Image.LANCZOS))


class XenoaxStudioApp:
    """Wider Home Deck + Permanent Live Mic VU Meter + 200% Bigger Lower Logo + Compact Playback Screen."""

    HOME_W = 528
    VIEW_W = 528
    VIEW_H = 297

    PB_WIN_W = 468
    PB_VIEW_W = 452
    PB_VIEW_H = 254

    LIVE_CAM_W = 240
    LIVE_CAM_H = 135

    def __init__(self, root: ctk.CTk):
        self.root = root
        self.root.title(f"Xenoax Studio Recorder v{APP_VERSION}")
        self.root.configure(fg_color=T.CLR_SURFACE)
        self.root.attributes("-topmost", True)
        self._enable_windows_dark_titlebar(self.root)

        self.work_dir = get_appdata_dir()
        self.logo_path = _find_project_asset("xenoax_logo.png")
        self._ffplay_exe = _find_ffplay_exe()

        self._font_clock = _load_font(("consolab.ttf", "lucon.ttf", "segoeuib.ttf"), 15)
        self._font_hud = _load_font(("segoeuib.ttf", "arialbd.ttf"), 9)

        icon_path = _find_project_asset("xenoax_icon.ico")
        if os.path.exists(icon_path):
            try:
                self.root.iconbitmap(icon_path)
            except Exception:
                pass
        elif os.path.exists(self.logo_path):
            try:
                ico_pil = self._load_original_logo_pil(self.logo_path).resize((64, 64), Image.LANCZOS)
                self._window_icon_photo = ImageTk.PhotoImage(ico_pil)
                self.root.wm_iconphoto(True, self._window_icon_photo)
            except Exception:
                pass

        self.temp_video = os.path.join(self.work_dir, "xenoax_temp_video.mp4")
        self.temp_audio = os.path.join(self.work_dir, "xenoax_temp_audio.wav")
        self.temp_mic = os.path.join(self.work_dir, "xenoax_temp_mic.wav")
        self.temp_post_vo = os.path.join(self.work_dir, "xenoax_temp_post_vo.wav")
        self.recent_preview_mp4 = os.path.join(self.work_dir, "xenoax_recent_review.mp4")
        self.recent_preview_wav = os.path.join(self.work_dir, "xenoax_recent_review_audio.wav")

        # Core Engines
        self.speaker_ctrl = WindowsWasapiSpeakerController()
        self.audio_eng = StudioAudioEngine(self.speaker_ctrl)
        self.camera_mgr = StudioCameraManager()
        self.camera_mgr.set_pip_style(shape="RECT")
        if getattr(self.camera_mgr, "pip_corner", "BR") not in CORNER_CODE_TO_LABEL:
            self.camera_mgr.set_pip_style(corner="BR")

        # DirectShow Camera Auto-Recovery
        self._fallback_cap = None
        self._fallback_frame = None
        self._fallback_lock = threading.Lock()
        self._fallback_running = False
        self._cam_diag_busy = False
        self._cam_status_note = ""
        self._preview_sct = None

        # Always-On Live Microphone Monitor State (runs even before recording starts)
        self._live_mic_rms = 0.0
        self._smoothed_vu_pct = 0.0
        self._mic_mon_running = False
        self._mic_mon_thread = None
        self._mic_mon_lock = threading.Lock()

        self.screen_rec = StudioScreenRecorder(self.logo_path)
        self.stt_worker = SpeechTranscriptionWorker()
        self.mobile_srv = MobileCompanionServer(
            self.camera_mgr,
            command_callback=self._on_mobile_remote_command,
            state_provider=self._get_mobile_telemetry_state,
        )

        self._orig_cam_get_frame = self.camera_mgr.get_latest_frame
        self.camera_mgr.get_latest_frame = self._get_resilient_camera_frame

        # Active Screen Mode ("RECORDER" | "PLAYBACK" | "LOGGED_OUT")
        self._active_screen = "RECORDER"
        self._session_logged_out = False

        # Recording Session State
        self.is_recording = False
        self.is_paused = False
        self.pause_start_time = None
        self.pause_lock = threading.Lock()
        self.sync_clock = None
        self.recorded_duration_secs = 1.0
        self.target_duration_secs = 0
        self.camera_mode = "PIP"
        self.camera_used_in_session = True
        self._admin_oauth_busy = False
        self._f7_down = self._f9_down = self._f10_down = False
        self._ui_alive = True
        self._elapsed_str = "00:00:00"
        self._hud_status_text = "READY · PRESS F9 TO RECORD"
        self._settings_win = None
        self._pulse_on = True

        # Playback Screen State
        self._pb_cap = None
        self._pb_playing = False
        self._pb_fps = 30.0
        self._pb_total_frames = 0
        self._pb_duration = 0.0
        self._pb_play_t0 = 0.0
        self._pb_start_offset = 0.0
        self._pb_cur_sec = 0.0
        self._pb_photo = None
        self._pb_audio_proc = None

        # Floating On-Screen Camera Overlay During Recording
        self._live_cam_win = None
        self._live_cam_lbl = None
        self._live_cam_photo = None
        self._live_cam_last_geom = None
        self._corner_buttons = {}

        self.video_thread = self.audio_thread = self.mic_thread = None
        self.monitor_photo = None
        self.header_ctk_logo = None
        self.footer_ctk_logo = None
        self.logout_ctk_logo = None
        self._vu_photo = None
        self._last_vu_bucket = -1

        # Hardware Lists
        self.monitors_list = list_capture_monitors()
        self.mics_list = StudioAudioEngine.list_input_microphones()

        # Studio Preferences
        self.mic_var = tk.BooleanVar(value=True)
        self.show_captions_var = tk.BooleanVar(value=True)
        self.hide_taskbar_var = tk.BooleanVar(value=False)
        self.cursor_fx_var = tk.BooleanVar(value=True)
        self.watermark_var = tk.BooleanVar(value=True)
        self.show_recorder_var = tk.BooleanVar(value=False)
        self.auto_stop_silence_var = tk.BooleanVar(value=False)
        self.use_stop_timer_var = tk.BooleanVar(value=False)
        self.master_vol_var = tk.IntVar(value=int(round(self.speaker_ctrl.get_initial_hw_vol() * 100)))

        self._build_three_screen_studio_ui()

        self.root.update_idletasks()
        self._home_req_h = self.recorder_page.winfo_reqheight()
        scr_w, scr_h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        pos_x = max(12, scr_w - self.HOME_W - 22)
        pos_y = max(8, (scr_h - self._home_req_h) // 2)
        self.root.geometry(f"{self.HOME_W}x{self._home_req_h}+{pos_x}+{pos_y}")
        self.root.resizable(False, False)

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.bind("<Control-Shift-A>", self.open_creator_admin)
        self.root.bind("<Control-Shift-a>", self.open_creator_admin)
        self.refresh_admin_badge()
        self._refresh_recent_playback_button()

        self.camera_mgr.start()
        self._start_live_mic_monitor()

        self.root.after(1500, lambda: self.auto_verify_and_fix_camera(silent=True))
        self.root.after(200, self.apply_ghost_mode)
        self.root.after(160, self._update_viewfinder_loop)
        self.root.after(45, self._update_vu_meters_loop)
        self.root.after(100, self._poll_global_hotkeys_loop)

    @staticmethod
    def _enable_windows_dark_titlebar(window) -> None:
        try:
            window.update()
            hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
            val = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
        except Exception:
            pass

    @staticmethod
    def _load_original_logo_pil(path: str) -> Image.Image:
        pil = Image.open(path).convert("RGBA")
        arr = np.array(pil)
        corners = [arr[0, 0], arr[0, -1], arr[-1, 0], arr[-1, -1]]
        if all(c[3] > 245 and c[0] > 244 and c[1] > 244 and c[2] > 244 for c in corners):
            lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
            sat = np.max(arr[:, :, :3], axis=2) - np.min(arr[:, :, :3], axis=2)
            bg_mask = (lum > 242) & (sat < 12)
            arr[bg_mask, 3] = 0
            pil = Image.fromarray(arr)
        bbox = pil.getbbox()
        if bbox:
            pil = pil.crop(bbox)
        return pil

    def _resize_window_preserving_anchor(self, target_w: int, target_h: int) -> None:
        scr_w, scr_h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        cur_x = self.root.winfo_x()
        cur_y = self.root.winfo_y()
        cur_w = self.root.winfo_width()
        right_edge = cur_x + cur_w if cur_w > 100 else scr_w - 22
        new_x = max(10, min(scr_w - target_w - 10, right_edge - target_w))
        new_y = max(8, min(scr_h - target_h - 38, cur_y))
        self.root.geometry(f"{target_w}x{target_h}+{new_x}+{new_y}")

    # ------------------------------------------------------------------
    # PERMANENT LIVE MICROPHONE TEST MONITOR (MOVES WITH SOUND EVEN BEFORE RECORDING)
    # ------------------------------------------------------------------
    def _start_live_mic_monitor(self) -> None:
        """Opens a lightweight low-latency audio stream so the VU bar reacts to your voice at all times."""
        with self._mic_mon_lock:
            if self._mic_mon_running or self.is_recording or not self._ui_alive:
                return
            self._mic_mon_running = True

        def _monitor_worker():
            try:
                mic_idx = getattr(self.audio_eng, "selected_mic_index", None)

                pa_mod = None
                for mod_name in ("pyaudiowpatch", "pyaudio"):
                    try:
                        pa_mod = __import__(mod_name)
                        break
                    except Exception:
                        continue

                if pa_mod is not None:
                    pa = None
                    stream = None
                    try:
                        pa = pa_mod.PyAudio()
                        open_kw = dict(
                            format=pa_mod.paInt16,
                            channels=1,
                            rate=16000,
                            input=True,
                            frames_per_buffer=512,
                        )
                        if mic_idx is not None:
                            open_kw["input_device_index"] = int(mic_idx)
                        try:
                            stream = pa.open(**open_kw)
                        except Exception:
                            dev_info = (
                                pa.get_device_info_by_index(int(mic_idx))
                                if mic_idx is not None
                                else pa.get_default_input_device_info()
                            )
                            ch = max(1, min(2, int(dev_info.get("maxInputChannels", 1))))
                            sr = int(dev_info.get("defaultSampleRate", 44100))
                            idx_use = int(dev_info.get("index", 0))
                            stream = pa.open(
                                format=pa_mod.paInt16,
                                channels=ch,
                                rate=sr,
                                input=True,
                                input_device_index=idx_use,
                                frames_per_buffer=1024,
                            )

                        while self._ui_alive and self._mic_mon_running and not self.is_recording:
                            if not self.mic_var.get():
                                self._live_mic_rms = 0.0
                                time.sleep(0.04)
                                continue
                            data = stream.read(512, exception_on_overflow=False)
                            samples = np.frombuffer(data, dtype=np.int16).astype(np.float32)
                            if samples.size > 0:
                                self._live_mic_rms = float(np.sqrt(np.mean(samples * samples)))
                        return
                    except Exception:
                        pass
                    finally:
                        self._live_mic_rms = 0.0
                        if stream is not None:
                            try:
                                stream.stop_stream()
                                stream.close()
                            except Exception:
                                pass
                        if pa is not None:
                            try:
                                pa.terminate()
                            except Exception:
                                pass

                try:
                    import sounddevice as sd

                    def _sd_cb(indata, _frames, _time_info, _status):
                        if not self.mic_var.get():
                            self._live_mic_rms = 0.0
                            return
                        arr = indata.astype(np.float32) * 32768.0
                        self._live_mic_rms = float(np.sqrt(np.mean(arr * arr)))

                    with sd.InputStream(device=mic_idx, channels=1, callback=_sd_cb, blocksize=512):
                        while self._ui_alive and self._mic_mon_running and not self.is_recording:
                            time.sleep(0.04)
                except Exception:
                    self._live_mic_rms = 0.0
            finally:
                with self._mic_mon_lock:
                    self._mic_mon_running = False

        self._mic_mon_thread = threading.Thread(target=_monitor_worker, daemon=True)
        self._mic_mon_thread.start()

    def _stop_live_mic_monitor(self) -> None:
        with self._mic_mon_lock:
            self._mic_mon_running = False
        t = self._mic_mon_thread
        if t is not None and t.is_alive():
            t.join(timeout=0.6)
        self._mic_mon_thread = None
        self._live_mic_rms = 0.0

    def _restart_live_mic_monitor(self) -> None:
        def _cycle():
            self._stop_live_mic_monitor()
            if self._ui_alive and not self.is_recording and self._active_screen != "LOGGED_OUT":
                self._start_live_mic_monitor()

        threading.Thread(target=_cycle, daemon=True).start()

    # ------------------------------------------------------------------
    # LOGIN / LOGOUT DETECTION & PROFESSIONAL JET-BLACK SWITCH-OFF SCREEN
    # ------------------------------------------------------------------
    def _is_user_logged_in(self) -> bool:
        if self._session_logged_out:
            return False
        if is_admin_logged_in():
            return True
        try:
            lic = get_license_status_info()
            return bool(lic.get("active"))
        except Exception:
            return False

    def _clear_stored_auth_tokens(self) -> None:
        for mod in (xenoax_lic_mod, xenoax_sub_mod):
            for fn_name in ("logout", "admin_logout", "google_admin_logout", "clear_admin_session", "sign_out"):
                fn = getattr(mod, fn_name, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass

        patterns = ("*admin*token*", "*oauth*", "*session*.json", "*auth*.json")
        for pat in patterns:
            for fp in glob.glob(os.path.join(self.work_dir, pat)):
                try:
                    os.remove(fp)
                except Exception:
                    pass

    def logout_and_show_switchoff_screen(self) -> None:
        if self.is_recording:
            if not messagebox.askyesno(
                "Recording in Progress",
                "Stop the active recording and log out of Xenoax Studio?",
            ):
                return
            with self.pause_lock:
                self.is_recording = False
                self.is_paused = False

        if self._settings_win is not None and self._settings_win.winfo_exists():
            try:
                self._settings_win.destroy()
            except Exception:
                pass

        self._session_logged_out = True
        self._clear_stored_auth_tokens()
        self._stop_live_mic_monitor()
        self._stop_playback()
        self._release_playback_capture()
        self._hide_live_cam_window()
        self._stop_fallback_camera()
        try:
            self.speaker_ctrl.set_speakers_ducked_to_25pct(False, immediate=True)
            self.mobile_srv.stop()
            self.camera_mgr.stop()
        except Exception:
            pass

        self._active_screen = "LOGGED_OUT"
        self.recorder_page.pack_forget()
        self.playback_page.pack_forget()
        self.root.configure(fg_color="#050608")
        self.logout_page.pack(fill="both", expand=True)
        self._resize_window_preserving_anchor(480, 460)
        self.root.lift()

    # ------------------------------------------------------------------
    # THREE-SCREEN ARCHITECTURE: 1) HOME RECORDER  2) PLAYBACK  3) BLACK LOGOUT
    # ------------------------------------------------------------------
    def _build_three_screen_studio_ui(self) -> None:
        self.recorder_page = ctk.CTkFrame(self.root, fg_color=T.CLR_SURFACE, corner_radius=0, border_width=0)
        self.playback_page = ctk.CTkFrame(self.root, fg_color=T.CLR_SURFACE, corner_radius=0, border_width=0)
        self.logout_page = ctk.CTkFrame(self.root, fg_color="#050608", corner_radius=0, border_width=0)

        self._build_recorder_page(self.recorder_page)
        self._build_playback_page(self.playback_page)
        self._build_professional_logout_page(self.logout_page)

        self.recorder_page.pack(fill="both", expand=True)

    def _build_professional_logout_page(self, page: ctk.CTkFrame) -> None:
        ctk.CTkFrame(page, height=2, fg_color="#181C26").pack(side="top", fill="x")

        center_box = ctk.CTkFrame(page, fg_color="transparent")
        center_box.place(relx=0.5, rely=0.47, anchor="center")

        self.logout_logo_lbl = ctk.CTkLabel(center_box, text="")
        self.logout_logo_lbl.pack(anchor="center", pady=(0, 18))
        self._load_giant_logout_logo()

        status_pill = ctk.CTkFrame(
            center_box,
            fg_color="#0E1117",
            border_color="#232938",
            border_width=1,
            corner_radius=99,
        )
        status_pill.pack(anchor="center", pady=(0, 10))
        ctk.CTkLabel(
            status_pill,
            text="●   LOGGED OUT OF XENOAX STUDIO",
            font=ctk.CTkFont("Segoe UI", 10, "bold"),
            text_color="#94A3B8",
        ).pack(padx=16, pady=4)

        ctk.CTkLabel(
            center_box,
            text="Your studio session has ended securely.",
            font=ctk.CTkFont("Segoe UI", 12),
            text_color="#CBD5E1",
        ).pack(anchor="center", pady=(0, 22))

        ctk.CTkButton(
            center_box,
            text="⏻   Switch Off - I'm Done Recording",
            width=364,
            height=48,
            corner_radius=12,
            fg_color=CLR_CANDY_RED,
            hover_color=CLR_CANDY_HOVER,
            border_color="#FB7185",
            border_width=1,
            text_color="#FFFFFF",
            font=ctk.CTkFont("Segoe UI", 14, "bold"),
            command=self.on_close,
        ).pack(anchor="center")

        ctk.CTkLabel(
            page,
            text="www.xenoax.com",
            font=ctk.CTkFont("Segoe UI", 11, "bold"),
            text_color="#475569",
        ).pack(side="bottom", pady=12)

    def _build_recorder_page(self, page: ctk.CTkFrame) -> None:
        # TOP BLUE STRIPE RAIL
        self._top_stripe = _make_blue_stripe_bar(self.HOME_W, height=4, stripe_w=7, gap=7)
        ctk.CTkLabel(page, text="", image=self._top_stripe).pack(side="top", fill="x")

        # COMPACT WIDER HEADER
        hdr = ctk.CTkFrame(page, fg_color="transparent")
        hdr.pack(side="top", fill="x", padx=10, pady=(4, 4))

        brand_left = ctk.CTkFrame(hdr, fg_color="transparent")
        brand_left.pack(side="left")

        self.logo_lbl = ctk.CTkLabel(brand_left, text="")
        self.logo_lbl.pack(side="left", padx=(0, 8))
        logo_is_wide = self._load_original_header_logo()

        if not logo_is_wide:
            title_col = ctk.CTkFrame(brand_left, fg_color="transparent")
            title_col.pack(side="left")
            ctk.CTkLabel(
                title_col,
                text="XENOAX",
                font=ctk.CTkFont("Segoe UI", 15, "bold"),
                text_color=T.CLR_WHITE,
            ).pack(anchor="w")
            ctk.CTkLabel(
                title_col,
                text=f"STUDIO v{APP_VERSION}",
                font=ctk.CTkFont("Segoe UI", 8, "bold"),
                text_color=CLR_CYAN,
            ).pack(anchor="w")

        hdr_right = ctk.CTkFrame(hdr, fg_color="transparent")
        hdr_right.pack(side="right")

        top_tools = ctk.CTkFrame(hdr_right, fg_color="transparent")
        top_tools.pack(anchor="e", pady=(0, 3))

        self.settings_btn = ctk.CTkButton(
            top_tools,
            text="⚙",
            width=28,
            height=24,
            corner_radius=7,
            fg_color=T.CLR_CARD,
            hover_color=T.CLR_CARD_ALT,
            border_color=T.CLR_BORDER,
            border_width=1,
            text_color=CLR_CYAN,
            font=ctk.CTkFont("Segoe UI", 13),
            command=self.open_settings_drawer,
        )
        self.settings_btn.pack(side="right")

        self.phone_btn = ctk.CTkButton(
            top_tools,
            text="📱 Phone",
            width=72,
            height=24,
            corner_radius=7,
            fg_color=CLR_BLUE_DARK,
            hover_color=CLR_BLUE,
            border_color=CLR_BLUE,
            border_width=1,
            text_color=T.CLR_SILVER,
            font=ctk.CTkFont("Segoe UI", 10, "bold"),
            command=lambda: open_mobile_qr_companion_dialog(
                self.root, self.mobile_srv, self.show_recorder_var.get()
            ),
        )
        self.phone_btn.pack(side="right", padx=(0, 5))

        self.admin_btn = ctk.CTkButton(
            top_tools,
            text="ADMIN",
            width=48,
            height=24,
            corner_radius=7,
            fg_color=CLR_BLUE_DARK,
            hover_color=CLR_BLUE,
            border_color=CLR_CYAN,
            border_width=1,
            text_color=CLR_CYAN,
            font=ctk.CTkFont("Segoe UI", 8, "bold"),
            command=self.open_creator_admin,
        )

        auth_row = ctk.CTkFrame(hdr_right, fg_color="transparent")
        auth_row.pack(anchor="e")

        self.logout_btn = ctk.CTkButton(
            auth_row,
            text="Log Out",
            width=62,
            height=22,
            corner_radius=99,
            fg_color="#1F1218",
            hover_color=CLR_CANDY_RED,
            border_color=CLR_CANDY_RED,
            border_width=1,
            text_color="#FDA4AF",
            font=ctk.CTkFont("Segoe UI", 9, "bold"),
            command=self.logout_and_show_switchoff_screen,
        )
        self.logout_btn.pack(side="right")

        self.login_status_btn = ctk.CTkButton(
            auth_row,
            text="● Logged In",
            width=86,
            height=22,
            corner_radius=99,
            fg_color="#07261B",
            hover_color="#0A3626",
            border_color=CLR_SAVE_GREEN,
            border_width=1,
            text_color="#34D399",
            font=ctk.CTkFont("Segoe UI", 9, "bold"),
            command=self._on_login_badge_clicked,
        )
        self.login_status_btn.pack(side="right", padx=(0, 5))

        ctk.CTkFrame(page, height=1, fg_color=T.CLR_BORDER).pack(side="top", fill="x")

        # ZONE 2: BIGGER 528 x 297 FULL-BLEED 16:9 LIVE MONITOR
        self.mon_box = tk.Frame(
            page, bg=T.CLR_BG, width=self.VIEW_W, height=self.VIEW_H, highlightthickness=0, bd=0
        )
        self.mon_box.pack(side="top", fill="x", padx=0, pady=0)
        self.mon_box.pack_propagate(False)

        self.viewfinder_lbl = tk.Label(
            self.mon_box,
            bg=T.CLR_BG,
            fg=CLR_CYAN,
            text="Initializing Expanded 16:9 Live Studio Feed...",
            font=("Segoe UI", 10, "bold"),
            bd=0,
            highlightthickness=0,
        )
        self.viewfinder_lbl.pack(fill="both", expand=True)

        ctk.CTkFrame(page, height=1, fg_color=T.CLR_BORDER).pack(side="top", fill="x", pady=(0, 5))

        # ZONE 3: Slim 3-Mode Scene Switcher
        scene_shell = ctk.CTkFrame(
            page,
            fg_color=T.CLR_BG,
            border_color=T.CLR_BORDER,
            border_width=1,
            corner_radius=8,
        )
        scene_shell.pack(side="top", fill="x", padx=10, pady=(0, 5))

        self.scene_seg = ctk.CTkSegmentedButton(
            scene_shell,
            values=["Screen + Cam", "Screen Only", "Camera Only"],
            height=26,
            corner_radius=6,
            fg_color=T.CLR_BG,
            selected_color=CLR_BLUE,
            selected_hover_color=CLR_BLUE_HOVER,
            unselected_color=T.CLR_BG,
            unselected_hover_color=T.CLR_CARD,
            font=ctk.CTkFont("Segoe UI", 11, "bold"),
            command=self._on_scene_segmented,
        )
        self.scene_seg.set("Screen + Cam")
        self.scene_seg.pack(fill="x", padx=2, pady=2)
        self._style_segmented_text_contrast()

        # ZONE 4: SINGLE-ROW WIDE DISPLAY + MIC + ALWAYS-LIVE REAL AUDIO VU DECK
        deck_outer = ctk.CTkFrame(page, fg_color="transparent")
        deck_outer.pack(side="top", padx=10, pady=(0, 5))

        deck_w = self.HOME_W - 20
        deck_h = 46
        self._hatched_deck_img = _make_blue_deck_frame(deck_w, deck_h, radius=10, border_band=3)
        ctk.CTkLabel(deck_outer, text="", image=self._hatched_deck_img).pack()

        deck_inner = ctk.CTkFrame(deck_outer, fg_color="#141A28", corner_radius=6, width=deck_w - 10, height=deck_h - 8)
        deck_inner.place(relx=0.5, rely=0.5, anchor="center")
        deck_inner.pack_propagate(False)

        mon_labels = [m["label"] for m in self.monitors_list] + ["Custom Area..."]
        self.mon_menu = ctk.CTkOptionMenu(
            deck_inner,
            values=mon_labels,
            width=182,
            height=26,
            corner_radius=6,
            fg_color="#0E131F",
            button_color="#1B253B",
            button_hover_color=CLR_BLUE,
            dropdown_fg_color=T.CLR_SURFACE,
            dropdown_hover_color=CLR_BLUE,
            dropdown_text_color=T.CLR_WHITE,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 10, "bold"),
            command=self.on_select_monitor,
        )
        self.mon_menu.pack(side="left", padx=(6, 6), pady=6)

        self.mic_btn = ctk.CTkButton(
            deck_inner,
            text="🎙 Mic Live",
            width=84,
            height=26,
            corner_radius=6,
            fg_color=CLR_BLUE_DARK,
            hover_color=CLR_BLUE,
            border_color=CLR_BLUE,
            border_width=1,
            text_color=CLR_CYAN,
            font=ctk.CTkFont("Segoe UI", 10, "bold"),
            command=self.toggle_mic_switch,
        )
        self.mic_btn.pack(side="left", padx=(0, 6), pady=6)

        self.vu_lbl = tk.Label(deck_inner, bg="#141A28", bd=0, highlightthickness=0)
        self.vu_lbl.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self._vu_photo = _render_blue_vu_pills(208, 22, 0.0, num_pills=18)
        self.vu_lbl.configure(image=self._vu_photo)

        # ZONE 5: Candy-Apple Red Start Recording Dock
        self.dock = ctk.CTkFrame(page, fg_color="transparent")
        self.dock.pack(side="top", fill="x", padx=10, pady=(0, 5))

        self.rec_btn = ctk.CTkButton(
            self.dock,
            text="●   START RECORDING   (F9)",
            height=38,
            corner_radius=9,
            fg_color=CLR_CANDY_RED,
            hover_color=CLR_CANDY_HOVER,
            border_width=0,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 13, "bold"),
            command=self.toggle_recording,
        )
        self.rec_btn.pack(side="left", fill="x", expand=True)

        self.pause_btn = ctk.CTkButton(
            self.dock,
            text="❚❚",
            width=42,
            height=38,
            corner_radius=9,
            fg_color=T.CLR_CARD,
            hover_color=T.CLR_CARD_ALT,
            border_color=T.CLR_BORDER,
            border_width=1,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 13, "bold"),
            command=self.toggle_pause,
        )
        self.pause_btn.pack(side="right", padx=(6, 0))

        # BLUE DIAGONAL STRIPE LINE UNDER START RECORDING
        self._btm_stripe = _make_blue_stripe_bar(self.HOME_W, height=4, stripe_w=7, gap=7)
        ctk.CTkLabel(page, text="", image=self._btm_stripe).pack(side="top", fill="x")

        # ZONE 6: FOOTER WITH 200% BIGGER LOWER LOGO + www.xenoax.com + PLAYBACK
        bottom_deck = ctk.CTkFrame(page, fg_color="#0C0F17", corner_radius=0)
        bottom_deck.pack(side="top", fill="x")

        self.footer_logo_lbl = ctk.CTkLabel(bottom_deck, text="", cursor="hand2")
        self.footer_logo_lbl.pack(anchor="center", pady=(6, 2))
        self.footer_logo_lbl.bind("<Button-1>", lambda _e: webbrowser.open("https://www.xenoax.com"))
        self._load_footer_original_logo()

        footer_bar = ctk.CTkFrame(bottom_deck, fg_color="transparent")
        footer_bar.pack(fill="x", padx=14, pady=(0, 7))

        self.website_lbl = ctk.CTkLabel(
            footer_bar,
            text="www.xenoax.com",
            font=ctk.CTkFont("Segoe UI", 12, "bold"),
            text_color=CLR_CYAN,
            cursor="hand2",
        )
        self.website_lbl.pack(side="left")
        self.website_lbl.bind("<Button-1>", lambda _e: webbrowser.open("https://www.xenoax.com"))

        self.open_playback_btn = ctk.CTkButton(
            footer_bar,
            text="▶  Playback Recent",
            width=152,
            height=26,
            corner_radius=8,
            fg_color=CLR_BLUE,
            hover_color=CLR_BLUE_HOVER,
            border_color=CLR_CYAN,
            border_width=1,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 10, "bold"),
            command=self.show_playback_screen,
        )
        self.open_playback_btn.pack(side="right")

        self.refresh_mode_ui()

    def _on_login_badge_clicked(self) -> None:
        if not self._is_user_logged_in():
            self.open_creator_admin()
        elif not is_admin_logged_in():
            webbrowser.open(PAYFAST_SUBSCRIBE_URL)

    # ------------------------------------------------------------------
    # SCREEN 2: COMPACT, SMALLER PLAYBACK & REVIEW SCREEN (LOCKED BOX — NEVER STRETCHES)
    # ------------------------------------------------------------------
    def _build_playback_page(self, page: ctk.CTkFrame) -> None:
        self._pb_top_stripe = _make_blue_stripe_bar(self.PB_WIN_W, height=4, stripe_w=7, gap=7)
        ctk.CTkLabel(page, text="", image=self._pb_top_stripe).pack(side="top", fill="x")

        pb_hdr = ctk.CTkFrame(page, fg_color="transparent")
        pb_hdr.pack(side="top", fill="x", padx=8, pady=(5, 5))

        ctk.CTkButton(
            pb_hdr,
            text="← Back to Recorder",
            width=124,
            height=24,
            corner_radius=7,
            fg_color=T.CLR_CARD,
            hover_color=T.CLR_CARD_ALT,
            border_color=T.CLR_BORDER,
            border_width=1,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 10, "bold"),
            command=self.show_recorder_screen,
        ).pack(side="left")

        ctk.CTkButton(
            pb_hdr,
            text="Log Out",
            width=58,
            height=23,
            corner_radius=99,
            fg_color="#1F1218",
            hover_color=CLR_CANDY_RED,
            border_color=CLR_CANDY_RED,
            border_width=1,
            text_color="#FDA4AF",
            font=ctk.CTkFont("Segoe UI", 9, "bold"),
            command=self.logout_and_show_switchoff_screen,
        ).pack(side="right")

        ctk.CTkLabel(
            pb_hdr,
            text="PLAYBACK & REVIEW",
            font=ctk.CTkFont("Segoe UI", 11, "bold"),
            text_color=CLR_CYAN,
        ).pack(side="right", padx=8)

        ctk.CTkFrame(page, height=1, fg_color=T.CLR_BORDER).pack(side="top", fill="x")

        pb_stage_wrap = ctk.CTkFrame(
            page,
            fg_color=T.CLR_BG,
            border_color=T.CLR_BORDER,
            border_width=1,
            corner_radius=10,
        )
        pb_stage_wrap.pack(side="top", padx=7, pady=(6, 6))

        self.pb_video_box = tk.Frame(
            pb_stage_wrap,
            bg=T.CLR_BG,
            width=self.PB_VIEW_W,
            height=self.PB_VIEW_H,
            highlightthickness=0,
            bd=0,
        )
        self.pb_video_box.pack(padx=1, pady=1)
        self.pb_video_box.pack_propagate(False)

        self.pb_video_lbl = tk.Label(
            self.pb_video_box,
            bg=T.CLR_BG,
            fg=CLR_CYAN,
            text="Loading recent recording...",
            font=("Segoe UI", 10, "bold"),
            bd=0,
            highlightthickness=0,
        )
        self.pb_video_lbl.pack(fill="both", expand=True)

        transport = ctk.CTkFrame(
            page,
            fg_color=T.CLR_CARD,
            border_color=T.CLR_BORDER,
            border_width=1,
            corner_radius=10,
        )
        transport.pack(side="top", fill="x", padx=8, pady=(0, 6))

        self.pb_slider = ctk.CTkSlider(
            transport,
            from_=0.0,
            to=100.0,
            height=14,
            number_of_steps=300,
            button_color=T.CLR_WHITE,
            progress_color=CLR_CYAN,
            command=self._on_playback_scrub,
        )
        self.pb_slider.set(0.0)
        self.pb_slider.pack(fill="x", padx=10, pady=(6, 3))

        btns_row = ctk.CTkFrame(transport, fg_color="transparent")
        btns_row.pack(fill="x", padx=10, pady=(0, 6))

        self.pb_play_btn = ctk.CTkButton(
            btns_row,
            text="▶  Play",
            width=86,
            height=26,
            corner_radius=7,
            fg_color=CLR_BLUE,
            hover_color=CLR_BLUE_HOVER,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 11, "bold"),
            command=self.toggle_playback_play_pause,
        )
        self.pb_play_btn.pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            btns_row,
            text="↺ Replay",
            width=74,
            height=26,
            corner_radius=7,
            fg_color=T.CLR_CARD_ALT,
            hover_color=T.CLR_BORDER,
            text_color=T.CLR_SILVER,
            font=ctk.CTkFont("Segoe UI", 10, "bold"),
            command=self.replay_from_start,
        ).pack(side="left")

        self.pb_time_lbl = ctk.CTkLabel(
            btns_row,
            text="00:00 / 00:00",
            font=ctk.CTkFont("Consolas", 11, "bold"),
            text_color=T.CLR_WHITE,
        )
        self.pb_time_lbl.pack(side="right", padx=4)

        save_dock = ctk.CTkFrame(page, fg_color="transparent")
        save_dock.pack(side="top", fill="x", padx=8, pady=(0, 6))

        self.pb_discard_btn = ctk.CTkButton(
            save_dock,
            text="🗑  New Take",
            width=104,
            height=36,
            corner_radius=9,
            fg_color=T.CLR_CARD,
            hover_color=CLR_CANDY_RED,
            border_color=T.CLR_BORDER,
            border_width=1,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 11, "bold"),
            command=self._discard_and_retake,
        )
        self.pb_discard_btn.pack(side="left", padx=(0, 8))

        self.pb_save_btn = ctk.CTkButton(
            save_dock,
            text="💾   SAVE RECORDING AS...",
            height=36,
            corner_radius=9,
            fg_color=CLR_SAVE_GREEN,
            hover_color=CLR_SAVE_HOVER,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 12, "bold"),
            command=self._save_reviewed_recording_as,
        )
        self.pb_save_btn.pack(side="left", fill="x", expand=True)

        self._pb_btm_stripe = _make_blue_stripe_bar(self.PB_WIN_W, height=4, stripe_w=7, gap=7)
        ctk.CTkLabel(page, text="", image=self._pb_btm_stripe).pack(side="top", fill="x")

        pb_footer = ctk.CTkFrame(page, fg_color="#0C0F17", corner_radius=0)
        pb_footer.pack(side="top", fill="x")
        ctk.CTkLabel(
            pb_footer,
            text="Review take above · Click Save Recording As... when happy · www.xenoax.com",
            font=ctk.CTkFont("Segoe UI", 9, "bold"),
            text_color=CLR_CYAN,
        ).pack(pady=5)

    # ------------------------------------------------------------------
    # PLAYBACK & REVIEW ENGINE
    # ------------------------------------------------------------------
    def _refresh_recent_playback_button(self) -> None:
        has_recent = os.path.exists(self.recent_preview_mp4) and os.path.getsize(self.recent_preview_mp4) > 1024
        if has_recent:
            self.open_playback_btn.configure(
                state="normal",
                text="▶  Playback Recent",
                fg_color=CLR_BLUE,
                text_color=T.CLR_WHITE,
            )
        else:
            self.open_playback_btn.configure(
                state="disabled",
                text="▶  No Recent Clip",
                fg_color=T.CLR_CARD,
                text_color=T.CLR_DIM,
            )

    def show_playback_screen(self, auto_play: bool = False) -> None:
        if self.is_recording or self._active_screen == "LOGGED_OUT":
            return
        if not (os.path.exists(self.recent_preview_mp4) and os.path.getsize(self.recent_preview_mp4) > 1024):
            messagebox.showinfo("No Recent Recording", "Record a clip first, then review and save it here.")
            return

        self._active_screen = "PLAYBACK"
        self.recorder_page.pack_forget()
        self.playback_page.pack(fill="both", expand=True)
        self.root.update_idletasks()
        pb_h = self.playback_page.winfo_reqheight()
        self._resize_window_preserving_anchor(self.PB_WIN_W, pb_h)

        self._open_playback_capture()
        if auto_play:
            self.replay_from_start()
        else:
            self._seek_and_render_playback_frame(0.0)

    def show_recorder_screen(self) -> None:
        if self._active_screen == "LOGGED_OUT":
            return
        self._stop_playback()
        self._release_playback_capture()
        self._active_screen = "RECORDER"
        self.playback_page.pack_forget()
        self.recorder_page.pack(fill="both", expand=True)
        self.root.update_idletasks()
        home_h = self.recorder_page.winfo_reqheight()
        self._resize_window_preserving_anchor(self.HOME_W, home_h)
        self._refresh_recent_playback_button()
        self._start_live_mic_monitor()

    def _open_playback_capture(self) -> None:
        self._release_playback_capture()
        cap = cv2.VideoCapture(self.recent_preview_mp4)
        if not cap or not cap.isOpened():
            return
        self._pb_cap = cap
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        self._pb_fps = fps if 5.0 <= fps <= 120.0 else 30.0
        self._pb_total_frames = max(1, int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 1))
        self._pb_duration = max(0.2, self._pb_total_frames / self._pb_fps)
        self._pb_cur_sec = 0.0
        self.pb_slider.set(0.0)
        self._update_playback_time_label(0.0)

    def _release_playback_capture(self) -> None:
        if self._pb_cap is not None:
            try:
                self._pb_cap.release()
            except Exception:
                pass
            self._pb_cap = None

    def _start_playback_audio(self, start_sec: float = 0.0) -> None:
        self._stop_playback_audio()
        if self._ffplay_exe and os.path.exists(self.recent_preview_mp4):
            try:
                creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                cmd = [
                    self._ffplay_exe,
                    "-nodisp",
                    "-autoexit",
                    "-loglevel",
                    "quiet",
                    "-ss",
                    f"{max(0.0, start_sec):.2f}",
                    self.recent_preview_mp4,
                ]
                self._pb_audio_proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=creation_flags,
                )
                return
            except Exception:
                self._pb_audio_proc = None

        if start_sec <= 0.15 and os.path.exists(self.recent_preview_wav):
            try:
                import winsound
                winsound.PlaySound(self.recent_preview_wav, winsound.SND_FILENAME | winsound.SND_ASYNC)
            except Exception:
                pass

    def _stop_playback_audio(self) -> None:
        if self._pb_audio_proc is not None:
            try:
                self._pb_audio_proc.terminate()
            except Exception:
                pass
            self._pb_audio_proc = None
        try:
            import winsound
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            pass

    def toggle_playback_play_pause(self) -> None:
        if self._pb_cap is None:
            self._open_playback_capture()
        if self._pb_cap is None:
            return

        if self._pb_playing:
            self._stop_playback()
        else:
            if self._pb_cur_sec >= self._pb_duration - 0.1:
                self._pb_cur_sec = 0.0
            self._pb_playing = True
            self._pb_start_offset = self._pb_cur_sec
            self._pb_play_t0 = time.perf_counter()
            self.pb_play_btn.configure(text="❚❚  Pause", fg_color=CLR_CANDY_RED, hover_color=CLR_CANDY_HOVER)
            self._start_playback_audio(self._pb_start_offset)
            self._playback_tick_loop()

    def replay_from_start(self) -> None:
        self._stop_playback()
        self._pb_cur_sec = 0.0
        self.pb_slider.set(0.0)
        self._seek_and_render_playback_frame(0.0)
        self.toggle_playback_play_pause()

    def _stop_playback(self) -> None:
        self._pb_playing = False
        self._stop_playback_audio()
        if hasattr(self, "pb_play_btn"):
            self.pb_play_btn.configure(text="▶  Play", fg_color=CLR_BLUE, hover_color=CLR_BLUE_HOVER)

    def _on_playback_scrub(self, pct_val: float) -> None:
        if self._pb_cap is None or self._pb_duration <= 0:
            return
        if self._pb_playing:
            self._stop_playback()
        target_sec = (float(pct_val) / 100.0) * self._pb_duration
        self._seek_and_render_playback_frame(target_sec)

    def _seek_and_render_playback_frame(self, sec: float) -> None:
        if self._pb_cap is None:
            return
        sec = max(0.0, min(self._pb_duration, sec))
        self._pb_cur_sec = sec
        target_frame = min(self._pb_total_frames - 1, max(0, int(round(sec * self._pb_fps))))
        self._pb_cap.set(cv2.CAP_PROP_POS_FRAMES, target_frame)
        ok, frm = self._pb_cap.read()
        if ok and frm is not None:
            self._display_bgr_on_playback_stage(frm)
        self._update_playback_time_label(sec)

    def _display_bgr_on_playback_stage(self, bgr: np.ndarray) -> None:
        fitted = _fit_uncropped_bgr(bgr, self.PB_VIEW_W, self.PB_VIEW_H)
        rgb = cv2.cvtColor(fitted, cv2.COLOR_BGR2RGB)
        self._pb_photo = ImageTk.PhotoImage(Image.fromarray(rgb))
        self.pb_video_lbl.configure(image=self._pb_photo, text="")

    def _update_playback_time_label(self, cur_sec: float) -> None:
        c_m, c_s = divmod(int(round(cur_sec)), 60)
        t_m, t_s = divmod(int(round(self._pb_duration)), 60)
        self.pb_time_lbl.configure(text=f"{c_m:02d}:{c_s:02d} / {t_m:02d}:{t_s:02d}")

    def _playback_tick_loop(self) -> None:
        if not self._ui_alive or not self._pb_playing or self._active_screen != "PLAYBACK" or self._pb_cap is None:
            return

        elapsed = self._pb_start_offset + (time.perf_counter() - self._pb_play_t0)
        if elapsed >= self._pb_duration:
            self._seek_and_render_playback_frame(self._pb_duration)
            self.pb_slider.set(100.0)
            self._stop_playback()
            return

        target_idx = min(self._pb_total_frames - 1, int(elapsed * self._pb_fps))
        cur_pos = int(self._pb_cap.get(cv2.CAP_PROP_POS_FRAMES) or 0)
        if abs(target_idx - cur_pos) > 3:
            self._pb_cap.set(cv2.CAP_PROP_POS_FRAMES, target_idx)

        ok, frm = self._pb_cap.read()
        if not ok or frm is None:
            self._stop_playback()
            return

        self._pb_cur_sec = elapsed
        self._display_bgr_on_playback_stage(frm)
        self.pb_slider.set(min(100.0, (elapsed / max(0.1, self._pb_duration)) * 100.0))
        self._update_playback_time_label(elapsed)
        self.root.after(28, self._playback_tick_loop)

    def _save_reviewed_recording_as(self) -> None:
        self._stop_playback()
        if not os.path.exists(self.recent_preview_mp4):
            messagebox.showwarning("Missing Recording", "No recent recording file was found to save.")
            return

        timestamp = time.strftime("%Y-%m-%d_%H-%M-%S")
        dest_path = filedialog.asksaveasfilename(
            title="Save Recording To Designated Folder",
            defaultextension=".mp4",
            filetypes=[("MP4 Video", "*.mp4")],
            initialfile=f"Xenoax_Recording_{timestamp}.mp4",
        )
        if not dest_path:
            return

        try:
            shutil.copy2(self.recent_preview_mp4, dest_path)
            messagebox.showinfo("Recording Saved", f"Your recording has been saved to:\n{dest_path}")
        except Exception as exc:
            messagebox.showerror("Save Error", f"Could not save recording:\n{exc}")

    def _discard_and_retake(self) -> None:
        self._stop_playback()
        self._release_playback_capture()
        for f in (self.recent_preview_mp4, self.recent_preview_wav):
            if os.path.exists(f):
                try:
                    os.remove(f)
                except Exception:
                    pass
        self.show_recorder_screen()

    # ------------------------------------------------------------------
    # WINDOWS CAMERA DIAGNOSTIC & DIRECTSHOW AUTO-RECOVERY ENGINE
    # ------------------------------------------------------------------
    def _get_resilient_camera_frame(self):
        frame = None
        try:
            frame = self._orig_cam_get_frame()
        except Exception:
            frame = None

        if frame is not None and getattr(frame, "size", 0) > 0:
            if np.mean(frame[::8, ::8]) > 2.0:
                return frame

        with self._fallback_lock:
            if self._fallback_frame is not None:
                return self._fallback_frame.copy()
        return frame

    def _stop_fallback_camera(self) -> None:
        self._fallback_running = False
        with self._fallback_lock:
            if self._fallback_cap is not None:
                try:
                    self._fallback_cap.release()
                except Exception:
                    pass
                self._fallback_cap = None
            self._fallback_frame = None

    def _start_fallback_camera_loop(self, cap: cv2.VideoCapture) -> None:
        self._stop_fallback_camera()
        self._fallback_cap = cap
        self._fallback_running = True

        def _reader():
            while self._ui_alive and self._fallback_running and self._fallback_cap is not None:
                try:
                    ok, frm = self._fallback_cap.read()
                    if ok and frm is not None and frm.size > 0:
                        frm = cv2.flip(frm, 1)
                        with self._fallback_lock:
                            self._fallback_frame = frm
                    else:
                        time.sleep(0.03)
                except Exception:
                    time.sleep(0.05)

        threading.Thread(target=_reader, daemon=True).start()

    def auto_verify_and_fix_camera(self, silent: bool = False) -> None:
        if self._cam_diag_busy or self._active_screen == "LOGGED_OUT":
            return
        cur = self._get_resilient_camera_frame()
        if silent and cur is not None and getattr(cur, "size", 0) > 0 and np.mean(cur[::8, ::8]) > 4.0:
            self._cam_status_note = ""
            return

        self._cam_diag_busy = True
        if not silent:
            self._hud_status_text = "PROBING CAMERA..."

        def _probe():
            candidates = []
            if cur is None or np.mean(cur[::8, ::8]) <= 4.0:
                try:
                    self.camera_mgr.stop()
                    time.sleep(0.25)
                except Exception:
                    pass

            backends = [
                ("DirectShow", getattr(cv2, "CAP_DSHOW", 700)),
                ("MediaFoundation", getattr(cv2, "CAP_MSMF", 1400)),
            ]
            for idx in range(3):
                for b_name, b_api in backends:
                    cap = None
                    try:
                        cap = cv2.VideoCapture(idx, b_api)
                        if not cap or not cap.isOpened():
                            if cap:
                                cap.release()
                            continue
                        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
                        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
                        best_frm = None
                        best_lum = -1.0
                        for _ in range(10):
                            ok, frm = cap.read()
                            if ok and frm is not None and frm.size > 0:
                                lum = float(np.mean(frm[::8, ::8]))
                                color_spread = float(
                                    np.mean(
                                        np.abs(
                                            frm[::8, ::8, 0].astype(np.int16)
                                            - frm[::8, ::8, 2].astype(np.int16)
                                        )
                                    )
                                )
                                score = lum + (color_spread * 2.5)
                                if score > best_lum:
                                    best_lum = score
                                    best_frm = frm
                            time.sleep(0.035)
                        cap.release()
                        if best_frm is not None and best_lum > 2.0:
                            candidates.append((best_lum, idx, b_name, b_api, best_frm))
                            break
                    except Exception:
                        if cap:
                            try:
                                cap.release()
                            except Exception:
                                pass

            chosen = None
            if candidates:
                candidates.sort(key=lambda item: item[0], reverse=True)
                _, best_idx, best_bname, best_api, sample_frm = candidates[0]
                try:
                    live_cap = cv2.VideoCapture(best_idx, best_api)
                    live_cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
                    live_cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
                    if live_cap.isOpened():
                        with self._fallback_lock:
                            self._fallback_frame = cv2.flip(sample_frm, 1)
                        chosen = (best_idx, best_bname, live_cap, sample_frm.shape[1], sample_frm.shape[0])
                except Exception:
                    chosen = None

            def _finish():
                self._cam_diag_busy = False
                if self._active_screen == "LOGGED_OUT":
                    self._stop_fallback_camera()
                    return
                if chosen:
                    idx, b_name, live_cap, w, h = chosen
                    self._start_fallback_camera_loop(live_cap)
                    self._cam_status_note = f"Cam #{idx}"
                    self.refresh_mode_ui()
                    if not silent:
                        messagebox.showinfo(
                            "Camera Connected",
                            f"Locked onto active RGB camera:\n\n"
                            f"• Device: Camera #{idx}\n"
                            f"• Driver: Windows {b_name}\n"
                            f"• Resolution: {w}×{h}",
                        )
                else:
                    try:
                        self.camera_mgr.start()
                    except Exception:
                        pass
                    self._cam_status_note = "No Webcam Signal"
                    self.refresh_mode_ui()
                    if not silent:
                        messagebox.showwarning(
                            "Camera Not Accessible",
                            "Windows could not read a live video signal.\n\n"
                            "1. Slide open any physical camera shutter above your screen.\n"
                            "2. Win + I → Privacy & security → Camera → Enable desktop app access.\n"
                            "3. Close Teams, Zoom, OBS, or browser tabs using the camera.",
                        )

            self.root.after(0, _finish)

        threading.Thread(target=_probe, daemon=True).start()

    # ------------------------------------------------------------------
    # FLOATING LIVE ON-SCREEN RECTANGLE CAMERA OVERLAY DURING RECORDING
    # ------------------------------------------------------------------
    def _get_active_capture_bounds(self) -> tuple[int, int, int, int]:
        reg = getattr(self.screen_rec, "custom_region", None)
        if isinstance(reg, dict) and all(k in reg for k in ("left", "top", "width", "height")):
            return int(reg["left"]), int(reg["top"]), int(reg["width"]), int(reg["height"])

        target_idx = getattr(self.screen_rec, "monitor_index", None)
        for m in self.monitors_list:
            if target_idx is None or m.get("index") == target_idx:
                if all(k in m for k in ("left", "top", "width", "height")):
                    return int(m["left"]), int(m["top"]), int(m["width"]), int(m["height"])
                for sub_key in ("rect", "bounds", "monitor"):
                    sub = m.get(sub_key)
                    if isinstance(sub, dict) and all(k in sub for k in ("left", "top", "width", "height")):
                        return int(sub["left"]), int(sub["top"]), int(sub["width"]), int(sub["height"])

        return 0, 0, int(self.root.winfo_screenwidth()), int(self.root.winfo_screenheight())

    def _compute_live_cam_geometry(self) -> str:
        left, top, width, height = self._get_active_capture_bounds()
        cw = max(180, min(320, int(round(width * 0.17))))
        ch = int(round(cw * 9 / 16))
        pad_x = 24
        pad_y_top = 24
        pad_y_btm = 58

        corner = getattr(self.camera_mgr, "pip_corner", "BR")
        if corner == "TL":
            x, y = left + pad_x, top + pad_y_top
        elif corner == "TR":
            x, y = left + width - cw - pad_x, top + pad_y_top
        elif corner == "BL":
            x, y = left + pad_x, top + height - ch - pad_y_btm
        else:
            x, y = left + width - cw - pad_x, top + height - ch - pad_y_btm

        self.LIVE_CAM_W, self.LIVE_CAM_H = cw, ch
        return f"{cw}x{ch}+{x}+{y}"

    def _ensure_live_cam_window(self) -> None:
        if self._live_cam_win is not None and self._live_cam_win.winfo_exists():
            return

        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=CLR_CYAN, highlightthickness=2, highlightbackground=CLR_BLUE)

        lbl = tk.Label(win, bg="#0B0D13", bd=0, highlightthickness=0)
        lbl.pack(fill="both", expand=True, padx=1, pady=1)

        self._live_cam_win = win
        self._live_cam_lbl = lbl
        self._live_cam_last_geom = None

        win.update_idletasks()
        set_window_capture_visibility(win, False)

    def _hide_live_cam_window(self) -> None:
        if self._live_cam_win is not None and self._live_cam_win.winfo_exists():
            try:
                self._live_cam_win.withdraw()
            except Exception:
                pass
        self._live_cam_last_geom = None

    def _destroy_live_cam_window(self) -> None:
        if self._live_cam_win is not None and self._live_cam_win.winfo_exists():
            try:
                self._live_cam_win.destroy()
            except Exception:
                pass
        self._live_cam_win = None
        self._live_cam_lbl = None
        self._live_cam_last_geom = None

    def _sync_floating_cam_overlay(self, cam_bgr) -> None:
        should_show = self.is_recording and self.camera_mode == "PIP" and cam_bgr is not None
        if not should_show:
            self._hide_live_cam_window()
            return

        self._ensure_live_cam_window()
        geom = self._compute_live_cam_geometry()
        if geom != self._live_cam_last_geom:
            self._live_cam_win.geometry(geom)
            self._live_cam_last_geom = geom
        if self._live_cam_win.state() == "withdrawn":
            self._live_cam_win.deiconify()
            self._live_cam_win.lift()
            set_window_capture_visibility(self._live_cam_win, False)

        inner_w = max(64, self.LIVE_CAM_W - 4)
        inner_h = max(36, self.LIVE_CAM_H - 4)
        resized = cv2.resize(cam_bgr, (inner_w, inner_h), interpolation=cv2.INTER_LINEAR)
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        self._live_cam_photo = ImageTk.PhotoImage(Image.fromarray(rgb))
        self._live_cam_lbl.configure(image=self._live_cam_photo)

    def set_camera_corner(self, corner_code: str) -> None:
        if corner_code not in CORNER_CODE_TO_LABEL:
            corner_code = "BR"
        self.camera_mgr.set_pip_style(shape="RECT", corner=corner_code)
        self._live_cam_last_geom = None
        self._refresh_corner_buttons_ui()
        self._hud_status_text = f"CAM · {CORNER_CODE_TO_LABEL[corner_code].upper()}"

    def _refresh_corner_buttons_ui(self) -> None:
        active = getattr(self.camera_mgr, "pip_corner", "BR")
        for code, btn in list(self._corner_buttons.items()):
            try:
                if not btn.winfo_exists():
                    continue
                if code == active:
                    btn.configure(
                        fg_color=CLR_BLUE,
                        hover_color=CLR_BLUE_HOVER,
                        border_color=CLR_CYAN,
                        text_color=T.CLR_WHITE,
                    )
                else:
                    btn.configure(
                        fg_color=T.CLR_BG,
                        hover_color=T.CLR_CARD_ALT,
                        border_color=T.CLR_BORDER,
                        text_color=T.CLR_SILVER,
                    )
            except Exception:
                pass

    # ------------------------------------------------------------------
    # ORIGINAL LOGOS (TOP HEADER + 200% BIGGER LOWER LOGO + GIANT LOGOUT SCREEN)
    # ------------------------------------------------------------------
    def _load_original_header_logo(self) -> bool:
        if self.logo_path and os.path.exists(self.logo_path):
            try:
                pil = self._load_original_logo_pil(self.logo_path)
                w, h = pil.size
                aspect = w / max(1, h)
                target_h = 56
                target_w = min(285, max(56, int(round(target_h * aspect))))
                if target_w == 285:
                    target_h = max(42, int(round(target_w / aspect)))
                hi_res = pil.resize((target_w * 2, target_h * 2), Image.LANCZOS)
                self.header_ctk_logo = ctk.CTkImage(
                    light_image=hi_res, dark_image=hi_res, size=(target_w, target_h)
                )
                self.logo_lbl.configure(image=self.header_ctk_logo, text="")
                return aspect >= 1.45
            except Exception:
                pass

        img = Image.new("RGBA", (112, 112), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.line([18, 18, 94, 94], fill=(37, 99, 235, 255), width=15)
        d.line([94, 18, 18, 94], fill=(56, 189, 248, 255), width=12)
        self.header_ctk_logo = ctk.CTkImage(light_image=img, dark_image=img, size=(56, 56))
        self.logo_lbl.configure(image=self.header_ctk_logo, text="")
        return False

    def _load_footer_original_logo(self) -> None:
        """200% BIGGER lower logo (3x previous 68px height -> up to 204px tall & 504px full-bleed width)."""
        if self.logo_path and os.path.exists(self.logo_path):
            try:
                pil = self._load_original_logo_pil(self.logo_path)
                w, h = pil.size
                aspect = w / max(1, h)
                max_h = 204
                max_w = self.HOME_W - 24
                target_h = max_h
                target_w = int(round(target_h * aspect))
                if target_w > max_w:
                    target_w = max_w
                    target_h = max(72, int(round(target_w / aspect)))

                hi_res = pil.resize((target_w * 2, target_h * 2), Image.LANCZOS)
                self.footer_ctk_logo = ctk.CTkImage(
                    light_image=hi_res, dark_image=hi_res, size=(target_w, target_h)
                )
                self.footer_logo_lbl.configure(image=self.footer_ctk_logo, text="")
                return
            except Exception:
                pass

        self.footer_logo_lbl.configure(
            text="XENOAX",
            font=ctk.CTkFont("Segoe UI", 54, "bold"),
            text_color=T.CLR_WHITE,
        )

    def _load_giant_logout_logo(self) -> None:
        if self.logo_path and os.path.exists(self.logo_path):
            try:
                pil = self._load_original_logo_pil(self.logo_path)
                w, h = pil.size
                aspect = w / max(1, h)
                max_h = 150
                max_w = 410
                target_h = max_h
                target_w = int(round(target_h * aspect))
                if target_w > max_w:
                    target_w = max_w
                    target_h = max(66, int(round(target_w / aspect)))

                hi_res = pil.resize((target_w * 2, target_h * 2), Image.LANCZOS)
                self.logout_ctk_logo = ctk.CTkImage(
                    light_image=hi_res, dark_image=hi_res, size=(target_w, target_h)
                )
                self.logout_logo_lbl.configure(image=self.logout_ctk_logo, text="")
                return
            except Exception:
                pass

        self.logout_logo_lbl.configure(
            text="XENOAX",
            font=ctk.CTkFont("Segoe UI", 46, "bold"),
            text_color="#FFFFFF",
        )

    def _style_segmented_text_contrast(self) -> None:
        try:
            current = self.scene_seg.get()
            for val, btn in self.scene_seg._buttons_dict.items():
                btn.configure(text_color=T.CLR_WHITE if val == current else T.CLR_SILVER)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # FLOATING TRANSLUCENT TIMER PILL INSIDE LARGER 528x297 LIVE SCREEN
    # ------------------------------------------------------------------
    def _composite_floating_hud_on_preview(self, pil_rgb: Image.Image) -> Image.Image:
        mw, mh = pil_rgb.size
        rgba = pil_rgb.convert("RGBA")
        overlay = Image.new("RGBA", (mw, mh), (0, 0, 0, 0))
        d = ImageDraw.Draw(overlay)

        pill_w = 216
        pill_h = 44
        px0 = (mw - pill_w) // 2
        py0 = mh - pill_h - 10
        px1 = px0 + pill_w
        py1 = py0 + pill_h

        d.rounded_rectangle([px0, py0 + 2, px1, py1 + 2], radius=22, fill=(0, 0, 0, 145))
        d.rounded_rectangle(
            [px0, py0, px1, py1],
            radius=22,
            fill=(13, 18, 29, 230),
            outline=(56, 189, 248, 215),
            width=2,
        )

        dot_r = 5
        dot_cx = px0 + 56
        dot_cy = py0 + 15
        if self.is_recording and not self.is_paused:
            dot_clr = (225, 29, 56, 255) if self._pulse_on else (56, 189, 248, 255)
        elif self.is_paused:
            dot_clr = (56, 189, 248, 255)
        else:
            dot_clr = (225, 29, 56, 255)
        d.ellipse([dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r], fill=dot_clr)
        d.text((dot_cx + 11, py0 + 6), self._elapsed_str, font=self._font_clock, fill=(255, 255, 255, 255))

        status_clr = (210, 225, 245, 255) if self.is_recording else (125, 211, 252, 255)
        try:
            tb = d.textbbox((0, 0), self._hud_status_text, font=self._font_hud)
            tw = tb[2] - tb[0]
        except Exception:
            tw = len(self._hud_status_text) * 6
        tx = px0 + max(10, (pill_w - tw) // 2)
        d.text((tx, py0 + 27), self._hud_status_text, font=self._font_hud, fill=status_clr)

        merged = Image.alpha_composite(rgba, overlay)
        return merged.convert("RGB")

    # ------------------------------------------------------------------
    # SETTINGS DRAWER
    # ------------------------------------------------------------------
    def open_settings_drawer(self) -> None:
        if self._settings_win is not None and self._settings_win.winfo_exists():
            self._settings_win.lift()
            return

        win = ctk.CTkToplevel(self.root)
        self._settings_win = win
        win.title("Xenoax Studio Preferences")
        win.configure(fg_color=T.CLR_BG)
        win.resizable(False, False)
        win.attributes("-topmost", True)
        self._enable_windows_dark_titlebar(win)
        win.after(40, lambda: set_window_capture_visibility(win, self.show_recorder_var.get()))

        card = ctk.CTkFrame(
            win, fg_color=T.CLR_SURFACE, border_color=T.CLR_BORDER, border_width=1, corner_radius=15
        )
        card.pack(fill="both", expand=True, padx=6, pady=6)

        s_bar = _make_blue_stripe_bar(368, height=4, stripe_w=7, gap=7)
        win._s_bar = s_bar
        ctk.CTkLabel(card, text="", image=s_bar).pack(fill="x", padx=4, pady=(4, 7))

        hdr_row = ctk.CTkFrame(card, fg_color="transparent")
        hdr_row.pack(fill="x", padx=14, pady=(2, 8))
        ctk.CTkLabel(
            hdr_row, text="STUDIO SETTINGS", font=ctk.CTkFont("Segoe UI", 14, "bold"), text_color=T.CLR_WHITE
        ).pack(side="left")
        ctk.CTkLabel(
            hdr_row, text="F7 MUTE · F9 REC · F10 PAUSE", font=ctk.CTkFont("Segoe UI", 9, "bold"), text_color=CLR_CYAN
        ).pack(side="right")

        hw_box = ctk.CTkFrame(card, fg_color=T.CLR_CARD, border_color=T.CLR_BORDER, border_width=1, corner_radius=11)
        hw_box.pack(fill="x", padx=14, pady=(0, 8))

        ctk.CTkLabel(
            hw_box, text="AUDIO & CAMERA HARDWARE", font=ctk.CTkFont("Segoe UI", 9, "bold"), text_color=CLR_CYAN
        ).pack(anchor="w", padx=12, pady=(8, 4))

        mic_labels = [m["label"] for m in self.mics_list]
        mic_menu = ctk.CTkOptionMenu(
            hw_box,
            values=mic_labels,
            height=28,
            corner_radius=7,
            fg_color=T.CLR_BG,
            button_color=CLR_BLUE,
            button_hover_color=CLR_BLUE_HOVER,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 11),
            command=self.on_select_mic,
        )
        mic_menu.pack(fill="x", padx=12, pady=(0, 7))

        cam_row = ctk.CTkFrame(hw_box, fg_color="transparent")
        cam_row.pack(fill="x", padx=12, pady=(0, 9))
        ctk.CTkButton(
            cam_row,
            text="Test & Fix Camera",
            height=28,
            corner_radius=7,
            fg_color=CLR_BLUE,
            hover_color=CLR_BLUE_HOVER,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 11, "bold"),
            command=lambda: self.auto_verify_and_fix_camera(silent=False),
        ).pack(side="left", fill="x", expand=True, padx=(0, 6))

        ctk.CTkButton(
            cam_row,
            text="Switch Lens",
            width=92,
            height=28,
            corner_radius=7,
            fg_color=T.CLR_CARD_ALT,
            hover_color=T.CLR_BORDER,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 11, "bold"),
            command=self.on_switch_camera,
        ).pack(side="right")

        pip_box = ctk.CTkFrame(card, fg_color=T.CLR_CARD, border_color=T.CLR_BORDER, border_width=1, corner_radius=11)
        pip_box.pack(fill="x", padx=14, pady=(0, 8))
        ctk.CTkLabel(
            pip_box, text="CAMERA BUBBLE & FPS", font=ctk.CTkFont("Segoe UI", 9, "bold"), text_color=CLR_CYAN
        ).pack(anchor="w", padx=12, pady=(8, 5))

        shape_fps_row = ctk.CTkFrame(pip_box, fg_color="transparent")
        shape_fps_row.pack(fill="x", padx=12, pady=(0, 7))

        ctk.CTkButton(
            shape_fps_row,
            text="Rectangle",
            height=28,
            corner_radius=7,
            fg_color=CLR_BLUE,
            hover_color=CLR_BLUE_HOVER,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 11, "bold"),
            command=lambda: self.camera_mgr.set_pip_style(shape="RECT"),
        ).pack(side="left", fill="x", expand=True, padx=(0, 8))

        f_seg = ctk.CTkSegmentedButton(
            shape_fps_row,
            values=["30 FPS", "60 FPS"],
            height=28,
            fg_color=T.CLR_BG,
            selected_color=CLR_BLUE,
            selected_hover_color=CLR_BLUE_HOVER,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 10, "bold"),
            command=self.on_select_fps,
        )
        f_seg.set(f"{self.screen_rec.target_fps} FPS")
        f_seg.pack(side="right")

        ctk.CTkLabel(
            pip_box,
            text="CAMERA POSITION ON SCREEN",
            font=ctk.CTkFont("Segoe UI", 9, "bold"),
            text_color=T.CLR_SILVER,
        ).pack(anchor="w", padx=12, pady=(0, 4))

        pos_grid = ctk.CTkFrame(pip_box, fg_color="transparent")
        pos_grid.pack(fill="x", padx=12, pady=(0, 9))
        pos_grid.columnconfigure((0, 1), weight=1)

        self._corner_buttons.clear()
        grid_layout = [
            ("TL", "Top Left", 0, 0, (0, 4)),
            ("TR", "Top Right", 0, 1, (4, 0)),
            ("BL", "Bottom Left", 1, 0, (0, 4)),
            ("BR", "Bottom Right", 1, 1, (4, 0)),
        ]
        for code, text_lbl, r_idx, c_idx, pad_x in grid_layout:
            b = ctk.CTkButton(
                pos_grid,
                text=text_lbl,
                height=28,
                corner_radius=7,
                border_width=1,
                font=ctk.CTkFont("Segoe UI", 11, "bold"),
                command=lambda c=code: self.set_camera_corner(c),
            )
            b.grid(row=r_idx, column=c_idx, sticky="ew", padx=pad_x, pady=3)
            self._corner_buttons[code] = b
        self._refresh_corner_buttons_ui()

        vol_box = ctk.CTkFrame(card, fg_color=T.CLR_CARD, border_color=T.CLR_BORDER, border_width=1, corner_radius=11)
        vol_box.pack(fill="x", padx=14, pady=(0, 8))
        v_top = ctk.CTkFrame(vol_box, fg_color="transparent")
        v_top.pack(fill="x", padx=12, pady=(7, 2))
        ctk.CTkLabel(v_top, text="SPEAKER MONITOR", font=ctk.CTkFont("Segoe UI", 9, "bold"), text_color=CLR_CYAN).pack(side="left")
        v_pct = ctk.CTkLabel(v_top, text=f"{self.master_vol_var.get()}%", font=ctk.CTkFont("Consolas", 11, "bold"), text_color=T.CLR_WHITE)
        v_pct.pack(side="right")

        def _slide(val):
            self.on_volume_slider(val)
            v_pct.configure(text=f"{int(round(val))}%")

        v_slider = ctk.CTkSlider(
            vol_box,
            from_=0,
            to=100,
            number_of_steps=100,
            button_color=T.CLR_WHITE,
            progress_color=CLR_CYAN,
            command=_slide,
        )
        v_slider.set(self.master_vol_var.get())
        v_slider.pack(fill="x", padx=12, pady=(0, 8))

        fx_box = ctk.CTkFrame(card, fg_color=T.CLR_CARD, border_color=T.CLR_BORDER, border_width=1, corner_radius=11)
        fx_box.pack(fill="x", padx=14, pady=(0, 10))
        fx_grid = ctk.CTkFrame(fx_box, fg_color="transparent")
        fx_grid.pack(fill="x", padx=12, pady=8)
        fx_grid.columnconfigure((0, 1), weight=1)

        cb_kw = {
            "font": ctk.CTkFont("Segoe UI", 10),
            "text_color": T.CLR_WHITE,
            "fg_color": CLR_BLUE,
            "hover_color": CLR_BLUE_HOVER,
            "checkmark_color": T.CLR_WHITE,
            "checkbox_width": 16,
            "checkbox_height": 16,
        }
        ctk.CTkCheckBox(fx_grid, text="Karaoke Captions", variable=self.show_captions_var, **cb_kw).grid(row=0, column=0, sticky="w", pady=3)
        ctk.CTkCheckBox(fx_grid, text="Hide Taskbar", variable=self.hide_taskbar_var, **cb_kw).grid(row=0, column=1, sticky="w", pady=3)
        ctk.CTkCheckBox(fx_grid, text="Cursor Highlights", variable=self.cursor_fx_var, **cb_kw).grid(row=1, column=0, sticky="w", pady=3)
        ctk.CTkCheckBox(fx_grid, text="Xenoax Watermark", variable=self.watermark_var, **cb_kw).grid(row=1, column=1, sticky="w", pady=3)
        ctk.CTkCheckBox(fx_grid, text="Show App in Video", variable=self.show_recorder_var, command=self.apply_ghost_mode, **cb_kw).grid(row=2, column=0, sticky="w", pady=3)
        ctk.CTkCheckBox(fx_grid, text="8s Silence Stop", variable=self.auto_stop_silence_var, **cb_kw).grid(row=2, column=1, sticky="w", pady=3)
        ctk.CTkCheckBox(fx_grid, text="Prompt Stop Timer Before Recording", variable=self.use_stop_timer_var, **cb_kw).grid(row=3, column=0, columnspan=2, sticky="w", pady=3)

        btm = ctk.CTkFrame(card, fg_color="transparent")
        btm.pack(fill="x", padx=14, pady=(0, 12))
        ctk.CTkButton(
            btm,
            text="Check for Updates",
            height=28,
            corner_radius=7,
            fg_color=T.CLR_CARD_ALT,
            hover_color=T.CLR_BORDER,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 10, "bold"),
            command=self.on_check_updates,
        ).pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(
            btm,
            text="Log Out",
            width=86,
            height=28,
            corner_radius=7,
            fg_color=CLR_CANDY_RED,
            hover_color=CLR_CANDY_HOVER,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 10, "bold"),
            command=self.logout_and_show_switchoff_screen,
        ).pack(side="right")

        win.update_idletasks()
        w, h = 386, win.winfo_reqheight()
        rx, ry = self.root.winfo_x(), self.root.winfo_y()
        win.geometry(f"{w}x{h}+{max(10, rx - w - 10)}+{max(10, ry)}")

    # ------------------------------------------------------------------
    # CONTROLS & HARDWARE SELECTORS
    # ------------------------------------------------------------------
    def _on_scene_segmented(self, label: str) -> None:
        self._style_segmented_text_contrast()
        mode = SCENE_LABEL_TO_MODE.get(label, "PIP")
        self.set_recording_mode(mode)
        if mode != "SCREEN_ONLY":
            self.auto_verify_and_fix_camera(silent=True)

    def on_select_monitor(self, choice: str) -> None:
        if choice.startswith("Custom"):
            reg = select_custom_screen_region(self.root)
            if reg:
                self.screen_rec.custom_region = reg
                self._hud_status_text = f"AREA {reg['width']}×{reg['height']}"
            else:
                self.screen_rec.custom_region = None
                self.mon_menu.set(self.monitors_list[0]["label"])
            self._live_cam_last_geom = None
            return
        self.screen_rec.custom_region = None
        for m in self.monitors_list:
            if m["label"] == choice:
                self.screen_rec.monitor_index = m["index"]
                break
        self._live_cam_last_geom = None

    def on_select_mic(self, choice: str) -> None:
        for m in self.mics_list:
            if m["label"] == choice:
                self.audio_eng.selected_mic_index = m["index"]
                break
        self._restart_live_mic_monitor()

    def on_select_fps(self, choice: str) -> None:
        self.screen_rec.target_fps = 60 if "60" in choice else 30

    def on_switch_camera(self) -> None:
        self._stop_fallback_camera()
        try:
            self.camera_mgr.start()
            idx = self.camera_mgr.switch_local_camera()
            self._hud_status_text = f"CAMERA #{idx} ACTIVE"
        except Exception:
            pass
        self.root.after(900, lambda: self.auto_verify_and_fix_camera(silent=True))

    def on_volume_slider(self, val: float) -> None:
        pct = int(round(val))
        self.master_vol_var.set(pct)
        self.speaker_ctrl.set_user_base_volume(pct)

    def set_recording_mode(self, mode: str) -> None:
        self.camera_mode = mode
        lbl = MODE_TO_SCENE_LABEL.get(mode, "Screen + Cam")
        if self.scene_seg.get() != lbl:
            self.scene_seg.set(lbl)
        self._style_segmented_text_contrast()
        if self.is_recording and mode != "SCREEN_ONLY":
            self.camera_used_in_session = True
        if mode != "PIP":
            self._hide_live_cam_window()
        self.set_mic_state(False if mode == "SCREEN_ONLY" else True)
        self.refresh_mode_ui()

    def set_mic_state(self, enabled: bool) -> None:
        self.mic_var.set(bool(enabled))
        if enabled:
            self.audio_eng.mic_ever_active = True
            self.mic_btn.configure(
                text="🎙 Mic Live",
                fg_color=CLR_BLUE_DARK,
                border_color=CLR_BLUE,
                text_color=CLR_CYAN,
            )
            if not self.is_recording:
                self._start_live_mic_monitor()
            elif not self.is_paused:
                self.speaker_ctrl.set_speakers_ducked_to_25pct(True, immediate=True)
        else:
            self.mic_btn.configure(
                text="🔇 Muted",
                fg_color="#0E131F",
                border_color=T.CLR_BORDER,
                text_color=T.CLR_DIM,
            )
            self._live_mic_rms = 0.0
            self._smoothed_vu_pct = 0.0
            if self.is_recording:
                self.speaker_ctrl.set_speakers_ducked_to_25pct(False, immediate=False)
        self._last_vu_bucket = -1

    def toggle_mic_switch(self) -> None:
        self.set_mic_state(not self.mic_var.get())
        self.refresh_mode_ui()

    def apply_ghost_mode(self) -> None:
        vis = bool(self.show_recorder_var.get())
        set_window_capture_visibility(self.root, vis)
        if self._live_cam_win is not None and self._live_cam_win.winfo_exists():
            set_window_capture_visibility(self._live_cam_win, False)

    def refresh_mode_ui(self) -> None:
        if not self.is_recording:
            self._hud_status_text = (
                "READY · PRESS F9 TO RECORD" if self.mic_var.get() else "MIC MUTED · F9 TO RECORD"
            )

        if self._is_user_logged_in():
            self.login_status_btn.configure(
                text="● Logged In",
                fg_color="#07261B",
                border_color=CLR_SAVE_GREEN,
                text_color="#34D399",
            )
            self.logout_btn.pack(side="right")
            self.login_status_btn.pack(side="right", padx=(0, 5))
        else:
            self.logout_btn.pack_forget()
            self.login_status_btn.configure(
                text="Sign In",
                fg_color=CLR_BLUE,
                border_color=CLR_CYAN,
                text_color=T.CLR_WHITE,
            )
            self.login_status_btn.pack(side="right")

    # ------------------------------------------------------------------
    # MOBILE COMPANION BRIDGE & ASYNC UPDATE CHECKER
    # ------------------------------------------------------------------
    def _on_mobile_remote_command(self, action: str, value: str) -> None:
        def _exec():
            if self._active_screen == "LOGGED_OUT":
                return
            if action == "toggle_record" and self.rec_btn.cget("state") != "disabled":
                self.toggle_recording()
            elif action == "toggle_pause" and self.is_recording:
                self.toggle_pause()
            elif action == "toggle_mic":
                self.toggle_mic_switch()
            elif action == "set_scene" and value in ("SCREEN_ONLY", "PIP", "FULL_CAM"):
                self.set_recording_mode(value)
            elif action == "cycle_pip_shape":
                nxt_corner = {"BR": "BL", "BL": "TL", "TL": "TR", "TR": "BR"}.get(
                    getattr(self.camera_mgr, "pip_corner", "BR"), "BR"
                )
                self.set_camera_corner(nxt_corner)

        self.root.after(0, _exec)

    def _get_mobile_telemetry_state(self) -> dict:
        return {
            "is_recording": self.is_recording,
            "is_paused": self.is_paused,
            "mic_enabled": bool(self.mic_var.get()),
            "camera_mode": self.camera_mode,
            "pip_shape": "RECT",
            "pip_corner": self.camera_mgr.pip_corner,
            "elapsed": self._elapsed_str,
        }

    def on_check_updates(self) -> None:
        self._hud_status_text = "CHECKING UPDATES..."

        def _done(res: dict):
            def _ui():
                self.refresh_mode_ui()
                if res["has_update"]:
                    notes = f"\n\n{res['notes']}" if res["notes"] else ""
                    if messagebox.askyesno(
                        "Update Available",
                        f"Xenoax Studio {res['latest_version']} is ready.{notes}\n\nDownload from xenoax.com?",
                    ):
                        webbrowser.open(res["download_url"])
                else:
                    messagebox.showinfo("Up to Date", f"Xenoax Studio {APP_VERSION} is up to date.")

            self.root.after(0, _ui)

        check_for_updates_async(_done)

    # ------------------------------------------------------------------
    # LIVE LOOPS: VIEWFINDER + REAL-TIME PERMANENT MIC VU METER
    # ------------------------------------------------------------------
    def _grab_fresh_desktop_bgr(self, mw: int, mh: int) -> np.ndarray:
        try:
            import mss
            if self._preview_sct is None:
                self._preview_sct = mss.mss()

            sct = self._preview_sct
            reg = getattr(self.screen_rec, "custom_region", None)
            if isinstance(reg, dict) and all(k in reg for k in ("left", "top", "width", "height")):
                box = {
                    "left": int(reg["left"]),
                    "top": int(reg["top"]),
                    "width": max(64, int(reg["width"])),
                    "height": max(64, int(reg["height"])),
                }
            else:
                mons = sct.monitors
                m_idx = int(getattr(self.screen_rec, "monitor_index", 1) or 1)
                if m_idx < 1 or m_idx >= len(mons):
                    m_idx = 1 if len(mons) > 1 else 0
                box = dict(mons[m_idx])
                if self.hide_taskbar_var.get() and box["height"] > 200:
                    box["height"] = box["height"] - 48

            raw = np.asarray(sct.grab(box))
            bgr = raw[:, :, :3]
            return _fit_uncropped_bgr(bgr, mw, mh)
        except Exception:
            self._preview_sct = None
            thumb = self.screen_rec.grab_live_thumbnail(mw, mh, self.is_recording, self.hide_taskbar_var.get())
            return _fit_uncropped_bgr(thumb, mw, mh)

    @staticmethod
    def _draw_blue_pip_on_preview(canvas_bgr: np.ndarray, cam_bgr: np.ndarray, corner: str) -> np.ndarray:
        out = canvas_bgr.copy()
        ch, cw = out.shape[:2]
        pw = max(126, int(round(cw * 0.25)))
        ph = max(71, int(round(pw * 9 / 16)))
        pad = 10

        if corner == "TL":
            x, y = pad, pad
        elif corner == "TR":
            x, y = cw - pw - pad, pad
        elif corner == "BL":
            x, y = pad, ch - ph - pad
        else:
            x, y = cw - pw - pad, ch - ph - pad

        pip_resized = cv2.resize(cam_bgr, (pw, ph), interpolation=cv2.INTER_LINEAR)
        cv2.rectangle(out, (x - 2, y - 2), (x + pw + 1, y + ph + 1), (248, 189, 56), 2)
        out[y:y + ph, x:x + pw] = pip_resized
        return out

    def _update_viewfinder_loop(self) -> None:
        if not self._ui_alive:
            return
        if self._active_screen != "RECORDER":
            self.root.after(140, self._update_viewfinder_loop)
            return
        try:
            if getattr(self.camera_mgr, "pip_shape", "RECT") != "RECT":
                self.camera_mgr.set_pip_style(shape="RECT")

            mw = self.VIEW_W
            mh = self.VIEW_H
            cam_img = self.camera_mgr.get_latest_frame()
            corner = getattr(self.camera_mgr, "pip_corner", "BR")

            if self.camera_mode == "SCREEN_ONLY":
                bgr = self._grab_fresh_desktop_bgr(mw, mh)
            elif self.camera_mode == "PIP":
                bgr = self._grab_fresh_desktop_bgr(mw, mh)
                if cam_img is not None and getattr(cam_img, "size", 0) > 0:
                    bgr = self._draw_blue_pip_on_preview(bgr, cam_img, corner)
            else:
                if cam_img is not None and getattr(cam_img, "size", 0) > 0:
                    bgr = _fit_uncropped_bgr(cam_img, mw, mh)
                else:
                    bgr = np.full((mh, mw, 3), (20, 15, 11), dtype=np.uint8)
                    msg = self._cam_status_note or "Click Gear Icon -> Test & Fix Camera"
                    cv2.putText(
                        bgr, msg, (max(12, mw // 2 - 135), mh // 2 - 10),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.48, (248, 189, 56), 1, cv2.LINE_AA
                    )

            self._sync_floating_cam_overlay(cam_img)

            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            pil_frame = self._composite_floating_hud_on_preview(Image.fromarray(rgb))
            self.monitor_photo = ImageTk.PhotoImage(pil_frame)
            self.viewfinder_lbl.configure(image=self.monitor_photo, text="")
        except Exception as exc:
            print("[Viewfinder Warning]:", exc)
        self.root.after(42, self._update_viewfinder_loop)

    def _update_vu_meters_loop(self) -> None:
        """Continuously drives the VU bar from real microphone sound both BEFORE and DURING recording."""
        if not self._ui_alive:
            return
        if self._active_screen != "RECORDER":
            self.root.after(120, self._update_vu_meters_loop)
            return
        try:
            if not self.mic_var.get():
                target_pct = 0.0
            else:
                if not self.is_recording and not self._mic_mon_running:
                    self._start_live_mic_monitor()

                if self.is_recording and not self.is_paused:
                    rms = max(
                        float(getattr(self.audio_eng, "current_mic_rms", 0.0)),
                        float(getattr(self.audio_eng, "current_sys_rms", 0.0)) * 0.45,
                    )
                else:
                    rms = max(
                        float(self._live_mic_rms),
                        float(getattr(self.audio_eng, "current_mic_rms", 0.0)),
                    )

                if rms < 35.0:
                    target_pct = 0.0
                else:
                    norm = min(1.0, (rms - 35.0) / 2200.0)
                    target_pct = min(1.0, norm ** 0.58)

            if target_pct >= self._smoothed_vu_pct:
                self._smoothed_vu_pct = target_pct
            else:
                self._smoothed_vu_pct = max(0.0, self._smoothed_vu_pct * 0.72)

            bucket = int(round(self._smoothed_vu_pct * 18))
            if bucket != self._last_vu_bucket:
                self._last_vu_bucket = bucket
                self._vu_photo = _render_blue_vu_pills(208, 22, bucket / 18.0, num_pills=18)
                self.vu_lbl.configure(image=self._vu_photo)
        except Exception:
            pass
        self.root.after(45, self._update_vu_meters_loop)

    def _poll_global_hotkeys_loop(self) -> None:
        if not self._ui_alive:
            return
        if self._active_screen == "LOGGED_OUT":
            self.root.after(200, self._poll_global_hotkeys_loop)
            return
        try:
            u32 = ctypes.windll.user32
            f7 = bool(u32.GetAsyncKeyState(0x76) & 0x8000)
            f9 = bool(u32.GetAsyncKeyState(0x78) & 0x8000)
            f10 = bool(u32.GetAsyncKeyState(0x79) & 0x8000)
            if f7 and not self._f7_down and self._active_screen == "RECORDER":
                self.toggle_mic_switch()
            self._f7_down = f7
            if f9 and not self._f9_down and self.rec_btn.cget("state") != "disabled":
                if self._active_screen == "PLAYBACK":
                    self.show_recorder_screen()
                self.toggle_recording()
            self._f9_down = f9
            if f10 and not self._f10_down and self.is_recording:
                self.toggle_pause()
            self._f10_down = f10
        except Exception:
            pass
        self.root.after(75, self._poll_global_hotkeys_loop)

    # ------------------------------------------------------------------
    # RECORDING LIFECYCLE
    # ------------------------------------------------------------------
    def _capture_state_snapshot(self) -> dict:
        return {
            "is_recording": self.is_recording,
            "is_paused": self.is_paused,
            "sync_clock": self.sync_clock,
            "camera_mode": self.camera_mode,
            "mic_enabled": bool(self.mic_var.get()),
            "hide_taskbar": bool(self.hide_taskbar_var.get()),
            "cursor_fx": bool(self.cursor_fx_var.get()),
            "watermark": bool(self.watermark_var.get()),
        }

    def toggle_recording(self) -> None:
        if not self.is_recording:
            self.prepare_and_start_recording()
        else:
            self.stop_recording()

    def toggle_pause(self) -> None:
        if not self.is_recording or self.sync_clock is None:
            return
        with self.pause_lock:
            now = time.perf_counter()
            if not self.is_paused:
                self.is_paused = True
                self.pause_start_time = now
                self.speaker_ctrl.set_speakers_ducked_to_25pct(False, immediate=False)
                self.pause_btn.configure(text="▶", fg_color=CLR_BLUE, text_color=T.CLR_WHITE)
                self._hud_status_text = "PAUSED · PRESS F10 TO RESUME"
            else:
                self.sync_clock += now - self.pause_start_time
                self.audio_eng.last_audio_activity = self.screen_rec.last_video_activity = now
                self.is_paused = False
                self.pause_start_time = None
                if self.mic_var.get():
                    self.speaker_ctrl.set_speakers_ducked_to_25pct(True, immediate=True)
                self.pause_btn.configure(text="❚❚", fg_color=T.CLR_CARD, text_color=T.CLR_WHITE)
                self._hud_status_text = "LIVE · PRESS F9 TO STOP"

    def prepare_and_start_recording(self) -> None:
        self._stop_playback()
        self._release_playback_capture()

        self.target_duration_secs = 0
        if self.use_stop_timer_var.get():
            timer_cfg = ask_stop_timer_dialog(self.root, self.show_recorder_var.get())
            if not timer_cfg["confirmed"]:
                self.refresh_mode_ui()
                return
            self.target_duration_secs = timer_cfg["seconds"]

        def _cd_status(txt: str):
            self._hud_status_text = txt.upper()

        run_studio_countdown(self.root, _cd_status)
        self.start_recording()

    def start_recording(self) -> None:
        self._stop_live_mic_monitor()

        self.camera_mgr.set_pip_style(shape="RECT")
        self.apply_ghost_mode()
        self.is_recording = True
        self.is_paused = False
        self.pause_start_time = None
        self.sync_clock = None
        self.recorded_duration_secs = 1.0
        self.audio_eng.has_audio = self.audio_eng.has_mic = False
        self.audio_eng.mic_ever_active = bool(self.mic_var.get())
        self.camera_used_in_session = self.camera_mode != "SCREEN_ONLY"

        if self.camera_mode == "PIP":
            cam_now = self.camera_mgr.get_latest_frame()
            if cam_now is not None:
                self._sync_floating_cam_overlay(cam_now)

        now = time.perf_counter()
        self.audio_eng.last_audio_activity = self.screen_rec.last_video_activity = now
        self.speaker_ctrl.set_speakers_ducked_to_25pct(bool(self.mic_var.get()), immediate=True)
        self.stt_worker.reset()

        barrier = threading.Barrier(3, timeout=5.0)
        self.rec_btn.configure(
            text="■   STOP & REVIEW   (F9)",
            fg_color=CLR_CANDY_RED,
            hover_color=CLR_CANDY_HOVER,
            text_color=T.CLR_WHITE,
        )
        self.pause_btn.configure(text="❚❚", fg_color=T.CLR_CARD, text_color=T.CLR_WHITE)
        self.root.update()

        def _set_clock(ts):
            self.sync_clock = ts
            self.audio_eng.last_audio_activity = ts

        self.video_thread = threading.Thread(
            target=self.screen_rec.record_loop,
            args=(self.temp_video, self.camera_mgr, self._capture_state_snapshot, _set_clock, barrier),
            daemon=True,
        )
        self.audio_thread = threading.Thread(
            target=self.audio_eng.record_system_audio,
            args=(self.temp_audio, self._capture_state_snapshot, barrier),
            daemon=True,
        )
        self.mic_thread = threading.Thread(
            target=self.audio_eng.record_mic_audio,
            args=(self.temp_mic, self._capture_state_snapshot, self.stt_worker.speech_queue, barrier),
            daemon=True,
        )
        self.video_thread.start()
        self.audio_thread.start()
        self.mic_thread.start()
        self.stt_worker.start(lambda: self.is_recording)

        self._update_recording_timer_loop()

    def _update_recording_timer_loop(self) -> None:
        if not self.is_recording:
            return
        if self.is_paused:
            self.root.after(300, self._update_recording_timer_loop)
            return

        if self.sync_clock is not None:
            now = time.perf_counter()
            elapsed_f = now - self.sync_clock
            elapsed = int(elapsed_f)
            self.recorded_duration_secs = max(1.0, float(elapsed_f))

            if self.target_duration_secs > 0 and elapsed >= self.target_duration_secs:
                self.stop_recording()
                return

            if self.auto_stop_silence_var.get() and elapsed_f > 5.0:
                if (now - self.audio_eng.last_audio_activity) >= 8.0:
                    self.stop_recording()
                    return

            self._elapsed_str = self._fmt_hms(elapsed)
            if self.target_duration_secs > 0:
                rem = self._fmt_hms(max(0, self.target_duration_secs - elapsed))
                self._hud_status_text = f"-{rem} LEFT · F9 STOP"
            else:
                self._hud_status_text = "LIVE · PRESS F9 TO STOP"

        self._pulse_on = not self._pulse_on
        self.root.after(450, self._update_recording_timer_loop)

    def stop_recording(self) -> None:
        if not self.is_recording:
            return
        with self.pause_lock:
            now = time.perf_counter()
            if self.is_paused and self.pause_start_time and self.sync_clock:
                self.sync_clock += now - self.pause_start_time
            self.is_recording = False
            self.is_paused = False

        self._hide_live_cam_window()
        self.speaker_ctrl.set_speakers_ducked_to_25pct(False, immediate=True)
        self.rec_btn.configure(state="disabled")
        self.pause_btn.configure(text="❚❚", fg_color=T.CLR_CARD, text_color=T.CLR_WHITE)
        self._hud_status_text = "PREPARING PLAYBACK..."
        self.root.update()

        for t in (self.video_thread, self.audio_thread, self.mic_thread):
            if t is not None:
                t.join(timeout=5.0)
        self.stt_worker.join(timeout=5.0)
        self.audio_eng.current_mic_rms = 0.0
        self.audio_eng.current_sys_rms = 0.0

        total_dur = max(1.0, self.recorded_duration_secs)
        segs = self.stt_worker.get_segments_copy()
        allow_tts = (not self.camera_used_in_session) and (self.camera_mode == "SCREEN_ONLY")

        post_choice = None
        if allow_tts or segs:
            post_choice = open_universal_post_studio(
                self.root,
                allow_ai_tts=allow_tts,
                mic_ever_active=self.audio_eng.mic_ever_active,
                initial_segments=segs,
                default_captions=self.show_captions_var.get(),
                show_in_video=self.show_recorder_var.get(),
            )

        prog = ctk.CTkToplevel(self.root)
        prog.title("Preparing Playback")
        prog.configure(fg_color=T.CLR_BG)
        prog.resizable(False, False)
        prog.attributes("-topmost", True)
        self._enable_windows_dark_titlebar(prog)
        prog.grab_set()

        p_box = ctk.CTkFrame(prog, fg_color=T.CLR_SURFACE, border_color=CLR_CYAN, border_width=1, corner_radius=14)
        p_box.pack(fill="both", expand=True, padx=10, pady=10)
        p_lbl = ctk.CTkLabel(
            p_box, text="Building preview clip...", font=ctk.CTkFont("Segoe UI", 12, "bold"), text_color=T.CLR_WHITE
        )
        p_lbl.pack(pady=(18, 10), padx=24)
        p_bar = ctk.CTkProgressBar(
            p_box, width=300, height=7, corner_radius=99, fg_color=T.CLR_BG, progress_color=CLR_BLUE
        )
        p_bar.set(0.05)
        p_bar.pack(pady=(0, 18), padx=24)
        prog.update_idletasks()
        pw, ph = 376, 118
        prog.geometry(f"{pw}x{ph}+{(prog.winfo_screenwidth() - pw) // 2}+{(prog.winfo_screenheight() - ph) // 2}")
        prog.update()

        state = {"done": False, "error": None, "pct": 5, "stage": "Preparing audio..."}

        def _worker():
            try:
                sys_ok = self.audio_eng.has_audio and os.path.exists(self.temp_audio) and self.camera_mode != "FULL_CAM"
                mic_ok = self.audio_eng.has_mic and self.audio_eng.mic_ever_active and os.path.exists(self.temp_mic)
                voice_file = self.temp_mic
                want_cap = bool(self.show_captions_var.get())
                words = []

                if post_choice is not None:
                    want_cap = post_choice["captions_enabled"]
                    if post_choice["mode"] == "AI_TTS" and post_choice["script_text"]:
                        state["stage"] = "Generating AI voice-over..."
                        state["pct"] = 15
                        ok_tts, tts_words = build_script_tts_track_and_words(
                            post_choice["script_text"],
                            post_choice["voice_id"],
                            total_dur,
                            self.work_dir,
                            self.temp_post_vo,
                        )
                        if ok_tts:
                            voice_file = self.temp_post_vo
                            mic_ok = True
                            words = tts_words
                            if sys_ok:
                                duck_sys_wav_where_voice_speaks(self.temp_audio, voice_file)
                    elif mic_ok and want_cap:
                        words = build_word_timeline_from_segments(post_choice["edited_segments"])
                elif mic_ok and want_cap:
                    words = build_word_timeline_from_segments(segs)

                if want_cap and words:
                    state["stage"] = "Rendering captions..."
                    render_karaoke_captions_into_video(
                        self.temp_video,
                        words,
                        self.work_dir,
                        self.screen_rec.video_encoder_args,
                        progress_cb=lambda p: state.update({"pct": max(15, p)}),
                    )

                if mic_ok and os.path.exists(voice_file):
                    try:
                        shutil.copy2(voice_file, self.recent_preview_wav)
                    except Exception:
                        pass
                elif sys_ok and os.path.exists(self.temp_audio):
                    try:
                        shutil.copy2(self.temp_audio, self.recent_preview_wav)
                    except Exception:
                        pass

                state["stage"] = "Finalizing playback master..."
                state["pct"] = 95
                if os.path.exists(self.recent_preview_mp4):
                    try:
                        os.remove(self.recent_preview_mp4)
                    except Exception:
                        pass
                ok_mux, err_or_path = export_final_mp4(
                    self.temp_video, self.temp_audio, voice_file, sys_ok, mic_ok, self.recent_preview_mp4
                )
                if not ok_mux:
                    state["error"] = err_or_path
                state["pct"] = 100
            except Exception as exc:
                state["error"] = str(exc)
            finally:
                state["done"] = True

        threading.Thread(target=_worker, daemon=True).start()
        while not state["done"]:
            p_lbl.configure(text=f"{state['stage']}  {state['pct']}%")
            p_bar.set(state["pct"] / 100.0)
            prog.update()
            time.sleep(0.05)
        prog.destroy()

        for f in (self.temp_video, self.temp_audio, self.temp_mic, self.temp_post_vo):
            if os.path.exists(f):
                try:
                    os.remove(f)
                except Exception:
                    pass

        self._elapsed_str = "00:00:00"
        self.rec_btn.configure(
            text="●   START RECORDING   (F9)",
            fg_color=CLR_CANDY_RED,
            hover_color=CLR_CANDY_HOVER,
            text_color=T.CLR_WHITE,
            state="normal",
        )
        self.refresh_mode_ui()
        self._refresh_recent_playback_button()

        if state["error"]:
            self._start_live_mic_monitor()
            messagebox.showerror("Render Error", state["error"])
        else:
            self.show_playback_screen(auto_play=True)

    # ------------------------------------------------------------------
    # CREATOR ADMIN & SHUTDOWN
    # ------------------------------------------------------------------
    def refresh_admin_badge(self) -> None:
        if is_admin_logged_in() and not self._session_logged_out:
            self.admin_btn.pack(side="right", padx=(0, 5))
        else:
            self.admin_btn.pack_forget()

    def open_creator_admin(self, event=None) -> None:
        if not is_admin_logged_in() or self._session_logged_out:
            if self._admin_oauth_busy:
                return
            self._admin_oauth_busy = True
            self._hud_status_text = "COMPLETE GOOGLE SIGN-IN..."

            def _login():
                ok, msg = google_admin_oauth_login()

                def _done():
                    self._admin_oauth_busy = False
                    if ok:
                        self._session_logged_out = False
                        self.refresh_admin_badge()
                        self.refresh_mode_ui()
                        messagebox.showinfo("Creator Admin", msg)
                        open_admin_qa_console(self.root, self)
                    else:
                        self.refresh_mode_ui()
                        messagebox.showwarning("Creator Sign-In", msg)

                self.root.after(0, _done)

            threading.Thread(target=_login, daemon=True).start()
            return

        open_admin_qa_console(self.root, self)

    @staticmethod
    def _fmt_hms(total_seconds: int) -> str:
        hrs, rem = divmod(int(total_seconds), 3600)
        mins, secs = divmod(rem, 60)
        return f"{hrs:02d}:{mins:02d}:{secs:02d}"

    def on_close(self) -> None:
        self._ui_alive = False
        self._stop_live_mic_monitor()
        self._stop_playback()
        self._release_playback_capture()
        self._stop_fallback_camera()
        self._destroy_live_cam_window()
        if self._preview_sct is not None:
            try:
                self._preview_sct.close()
            except Exception:
                pass
            self._preview_sct = None
        try:
            self.mobile_srv.stop()
            self.speaker_ctrl.shutdown()
            self.camera_mgr.stop()
        except Exception:
            pass
        self.root.destroy()