"""Stylish Jet-Black, Yellow-Striped & Crisp White Xenoax Studio v2.0 UI."""
import ctypes
import os
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox
import webbrowser
import customtkinter as ctk
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageTk

from xenoax.version import (
    APP_VERSION,
    TRIAL_DAYS,
    PAYFAST_SUBSCRIBE_URL,
    PRODUCT_LANDING_URL,
    get_appdata_dir,
    resolve_asset_path,
)
from xenoax.licensing import is_admin_logged_in, google_admin_oauth_login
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

CLR_YELLOW = getattr(T, "CLR_YELLOW", "#FACC15")
CLR_YELLOW_HOVER = getattr(T, "CLR_YELLOW_HOVER", "#EAB308")
CLR_DARK_INK = getattr(T, "CLR_DARK_INK", "#090A0C")

SCENE_LABEL_TO_MODE = {
    "Screen + Cam": "PIP",
    "Screen Only": "SCREEN_ONLY",
    "Camera Only": "FULL_CAM",
}
MODE_TO_SCENE_LABEL = {v: k for k, v in SCENE_LABEL_TO_MODE.items()}


def _find_company_logo_path() -> str:
    """Locates xenoax_logo.png across assets/, root, or bundled PyInstaller dir."""
    candidates = [
        resolve_asset_path("xenoax_logo.png"),
        resolve_asset_path(os.path.join("assets", "xenoax_logo.png")),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "assets", "xenoax_logo.png")),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "xenoax_logo.png")),
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return candidates[0]


def _make_diagonal_stripe_image(
    width: int,
    height: int,
    bg_rgb=(12, 13, 16),
    stripe_rgba=(250, 204, 21, 255),
    stripe_w: int = 12,
    gap: int = 12,
    radius: int = 0,
    hollow_inset: int = 0,
    inner_rgb=(22, 24, 29),
) -> ctk.CTkImage:
    """Renders razor-sharp 2x supersampled 45-degree yellow/black stripes."""
    scale = 2
    W, H = width * scale, height * scale
    img = Image.new("RGBA", (W, H), (*bg_rgb, 255))
    draw = ImageDraw.Draw(img)

    step = (stripe_w + gap) * scale
    sw = stripe_w * scale
    for x in range(-H * 2, W + H * 2, step):
        pts = [(x, H), (x + sw, H), (x + sw + H, 0), (x + H, 0)]
        draw.polygon(pts, fill=stripe_rgba)

    if hollow_inset > 0:
        ins = hollow_inset * scale
        ir = max(4, (radius - hollow_inset) * scale)
        draw.rounded_rectangle(
            [ins, ins, W - ins - 1, H - ins - 1],
            radius=ir,
            fill=(*inner_rgb, 255),
            outline=(42, 46, 55, 255),
            width=scale,
        )

    if radius > 0:
        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, W - 1, H - 1], radius=radius * scale, fill=255)
        out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        out.paste(img, (0, 0), mask)
        img = out

    return ctk.CTkImage(light_image=img, dark_image=img, size=(width, height))


class XenoaxStudioApp:
    """Black, Yellow-Striped & Crisp White Studio Controller."""

    def __init__(self, root: ctk.CTk):
        self.root = root
        self.root.title(f"Xenoax Studio v{APP_VERSION} Recorder")
        self.root.configure(fg_color=T.CLR_BG)
        self.root.attributes("-topmost", True)
        self._enable_windows_dark_titlebar(self.root)

        self.work_dir = get_appdata_dir()
        self.logo_path = _find_company_logo_path()
        icon_path = resolve_asset_path("xenoax_icon.ico")
        if os.path.exists(icon_path):
            try:
                self.root.iconbitmap(icon_path)
            except Exception:
                pass
        elif os.path.exists(self.logo_path):
            try:
                ico_pil = self._prepare_clean_logo_pil(self.logo_path).resize((64, 64), Image.LANCZOS)
                self._window_icon_photo = ImageTk.PhotoImage(ico_pil)
                self.root.wm_iconphoto(True, self._window_icon_photo)
            except Exception:
                pass

        self.temp_video = os.path.join(self.work_dir, "xenoax_temp_video.mp4")
        self.temp_audio = os.path.join(self.work_dir, "xenoax_temp_audio.wav")
        self.temp_mic = os.path.join(self.work_dir, "xenoax_temp_mic.wav")
        self.temp_post_vo = os.path.join(self.work_dir, "xenoax_temp_post_vo.wav")

        # Core Engines
        self.speaker_ctrl = WindowsWasapiSpeakerController()
        self.audio_eng = StudioAudioEngine(self.speaker_ctrl)
        self.camera_mgr = StudioCameraManager()
        self.screen_rec = StudioScreenRecorder(self.logo_path)
        self.stt_worker = SpeechTranscriptionWorker()
        self.mobile_srv = MobileCompanionServer(
            self.camera_mgr,
            command_callback=self._on_mobile_remote_command,
            state_provider=self._get_mobile_telemetry_state,
        )

        # Session State
        self.is_recording = False
        self.is_paused = False
        self.pause_start_time = None
        self.pause_lock = threading.Lock()
        self.sync_clock = None
        self.recorded_duration_secs = 1.0
        self.target_duration_secs = 0
        self.target_save_path = None
        self.camera_mode = "PIP"
        self.camera_used_in_session = True
        self._admin_oauth_busy = False
        self._f7_down = self._f9_down = self._f10_down = False
        self._ui_alive = True
        self._elapsed_str = "00:00:00"
        self._settings_win = None
        self._pulse_on = False

        self.video_thread = self.audio_thread = self.mic_thread = None
        self.monitor_photo = None
        self.header_ctk_logo = None
        self._led_bars = []

        # Hardware Lists
        self.monitors_list = list_capture_monitors()
        self.mics_list = StudioAudioEngine.list_input_microphones()

        # Studio Preferences
        self.mic_var = tk.BooleanVar(value=True)
        self.show_captions_var = tk.BooleanVar(value=True)
        self.hide_taskbar_var = tk.BooleanVar(value=True)
        self.cursor_fx_var = tk.BooleanVar(value=True)
        self.watermark_var = tk.BooleanVar(value=True)
        self.show_recorder_var = tk.BooleanVar(value=False)
        self.auto_stop_silence_var = tk.BooleanVar(value=False)
        self.use_stop_timer_var = tk.BooleanVar(value=False)
        self.master_vol_var = tk.IntVar(value=int(round(self.speaker_ctrl.get_initial_hw_vol() * 100)))

        self._build_stylish_yellow_black_ui()

        self.root.update_idletasks()
        req_w = 504
        req_h = max(600, self.root.winfo_reqheight() + 6)
        scr_w, scr_h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{req_w}x{req_h}+{max(16, scr_w - req_w - 28)}+{max(16, (scr_h - req_h) // 2)}")
        self.root.resizable(False, False)

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.bind("<Control-Shift-A>", self.open_creator_admin)
        self.root.bind("<Control-Shift-a>", self.open_creator_admin)
        self.refresh_admin_badge()

        self.camera_mgr.start()
        self.root.after(200, self.apply_ghost_mode)
        self.root.after(200, self._update_viewfinder_loop)
        self.root.after(80, self._update_vu_meters_loop)
        self.root.after(110, self._poll_global_hotkeys_loop)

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
    def _prepare_clean_logo_pil(path: str) -> Image.Image:
        """Loads logo PNG/JPG and cleanly knocks out flat white background if present."""
        pil = Image.open(path).convert("RGBA")
        arr = np.array(pil)
        # Check corners: if the logo has a solid white background, make white pixels transparent
        corners = [arr[0, 0], arr[0, -1], arr[-1, 0], arr[-1, -1]]
        if all(c[3] > 240 and c[0] > 238 and c[1] > 238 and c[2] > 238 for c in corners):
            lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
            sat = np.max(arr[:, :, :3], axis=2) - np.min(arr[:, :, :3], axis=2)
            white_mask = (lum > 235) & (sat < 18)
            arr[white_mask, 3] = 0
            # Soften anti-aliased edge halo
            edge_mask = (lum > 210) & (lum <= 235) & (sat < 22)
            arr[edge_mask, 3] = ((235 - lum[edge_mask]) / 25.0 * 255).astype(np.uint8)
            pil = Image.fromarray(arr)

        bbox = pil.getbbox()
        if bbox:
            pil = pil.crop(bbox)
        return pil

    # ------------------------------------------------------------------
    # JET-BLACK, YELLOW STRIPES & WHITE STUDIO LAYOUT
    # ------------------------------------------------------------------
    def _build_stylish_yellow_black_ui(self) -> None:
        shell = ctk.CTkFrame(
            self.root,
            fg_color=T.CLR_SURFACE,
            border_color=T.CLR_BORDER,
            border_width=1,
            corner_radius=16,
        )
        shell.pack(fill="both", expand=True, padx=8, pady=8)

        # TOP SIGNATURE YELLOW & BLACK DIAGONAL STRIPE RAIL
        self._top_stripe_img = _make_diagonal_stripe_image(
            484, 9, bg_rgb=(10, 11, 14), stripe_rgba=(250, 204, 21, 255), stripe_w=11, gap=11, radius=4
        )
        ctk.CTkLabel(shell, text="", image=self._top_stripe_img).pack(fill="x", padx=2, pady=(2, 6))

        # ZONE 1: Brand Header (Company Logo + Crisp White Title + Gold Pill Badge)
        hdr = ctk.CTkFrame(shell, fg_color="transparent")
        hdr.pack(fill="x", padx=18, pady=(4, 10))

        brand_left = ctk.CTkFrame(hdr, fg_color="transparent")
        brand_left.pack(side="left")

        self.logo_lbl = ctk.CTkLabel(brand_left, text="")
        self.logo_lbl.pack(side="left", padx=(0, 12))
        logo_is_wide = self._load_header_logo()

        title_col = ctk.CTkFrame(brand_left, fg_color="transparent")
        title_col.pack(side="left")
        if not logo_is_wide:
            ctk.CTkLabel(
                title_col,
                text="XENOAX",
                font=ctk.CTkFont("Segoe UI", 18, "bold"),
                text_color=T.CLR_WHITE,
            ).pack(anchor="w")
        ctk.CTkLabel(
            title_col,
            text=f"STUDIO RECORDER v{APP_VERSION}",
            font=ctk.CTkFont("Segoe UI", 10, "bold"),
            text_color=CLR_YELLOW,
        ).pack(anchor="w")

        # Right Header Stack (Top: Phone Companion + Gear | Bottom: Gold Trial Pill)
        hdr_right = ctk.CTkFrame(hdr, fg_color="transparent")
        hdr_right.pack(side="right")

        top_btns = ctk.CTkFrame(hdr_right, fg_color="transparent")
        top_btns.pack(anchor="e")

        self.settings_btn = ctk.CTkButton(
            top_btns,
            text="⚙",
            width=32,
            height=30,
            corner_radius=8,
            fg_color=T.CLR_CARD,
            hover_color=T.CLR_CARD_ALT,
            border_color=T.CLR_BORDER,
            border_width=1,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 14),
            command=self.open_settings_drawer,
        )
        self.settings_btn.pack(side="left", padx=(0, 6))

        self.phone_btn = ctk.CTkButton(
            top_btns,
            text="📱 Phone Companion",
            width=136,
            height=30,
            corner_radius=8,
            fg_color=T.CLR_CARD,
            hover_color=T.CLR_CARD_ALT,
            border_color=T.CLR_BORDER,
            border_width=1,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 11, "bold"),
            command=lambda: open_mobile_qr_companion_dialog(
                self.root, self.mobile_srv, self.show_recorder_var.get()
            ),
        )
        self.phone_btn.pack(side="left")

        btm_badges = ctk.CTkFrame(hdr_right, fg_color="transparent")
        btm_badges.pack(anchor="e", pady=(6, 0))

        self.admin_btn = ctk.CTkButton(
            btm_badges,
            text="ADMIN",
            width=58,
            height=24,
            corner_radius=99,
            fg_color=T.CLR_CARD,
            hover_color=CLR_YELLOW,
            border_color=CLR_YELLOW,
            border_width=1,
            text_color=CLR_YELLOW,
            font=ctk.CTkFont("Segoe UI", 9, "bold"),
            command=self.open_creator_admin,
        )

        self.trial_badge_btn = ctk.CTkButton(
            btm_badges,
            text="",
            width=136,
            height=24,
            corner_radius=99,
            fg_color="#1A1708",
            hover_color="#2B250B",
            border_color=CLR_YELLOW,
            border_width=1,
            text_color=CLR_YELLOW,
            font=ctk.CTkFont("Segoe UI", 9, "bold"),
            command=lambda: webbrowser.open(PAYFAST_SUBSCRIBE_URL),
        )
        self.trial_badge_btn.pack(side="right")

        # Subtle Hairline Divider
        ctk.CTkFrame(shell, height=1, fg_color=T.CLR_BORDER).pack(fill="x", padx=18, pady=(0, 12))

        # ZONE 2: 16:9 Cinema Stage + Gold-Bordered Telemetry Pill
        vf_card = ctk.CTkFrame(
            shell,
            fg_color=T.CLR_BG,
            border_color=T.CLR_BORDER,
            border_width=1,
            corner_radius=14,
        )
        vf_card.pack(fill="x", padx=18, pady=(0, 12))

        self.mon_box = tk.Frame(vf_card, bg=T.CLR_BG, width=440, height=232, highlightthickness=0, bd=0)
        self.mon_box.pack(padx=6, pady=(6, 4))
        self.mon_box.pack_propagate(False)

        self.viewfinder_lbl = tk.Label(
            self.mon_box,
            bg=T.CLR_BG,
            fg=T.CLR_SILVER,
            text="Preparing Live Studio Feed...",
            font=("Segoe UI", 11),
            bd=0,
        )
        self.viewfinder_lbl.pack(fill="both", expand=True)

        # Floating-style Yellow-Outlined Timer Pill Bar
        hud_pill = ctk.CTkFrame(
            vf_card,
            fg_color=T.CLR_CARD,
            border_color="#66530A",
            border_width=1,
            corner_radius=99,
            height=34,
        )
        hud_pill.pack(fill="x", padx=28, pady=(2, 10))

        left_timer = ctk.CTkFrame(hud_pill, fg_color="transparent")
        left_timer.pack(side="left", padx=(14, 8), pady=4)

        self.rec_dot_lbl = ctk.CTkLabel(
            left_timer,
            text="●",
            font=ctk.CTkFont("Segoe UI", 13, "bold"),
            text_color=CLR_YELLOW,
        )
        self.rec_dot_lbl.pack(side="left", padx=(0, 6))

        self.clock_lbl = ctk.CTkLabel(
            left_timer,
            text="00:00:00",
            font=ctk.CTkFont("Consolas", 14, "bold"),
            text_color=T.CLR_WHITE,
        )
        self.clock_lbl.pack(side="left")

        self.status_lbl = ctk.CTkLabel(
            hud_pill,
            text="READY · PRESS F9 TO RECORD",
            font=ctk.CTkFont("Segoe UI", 10, "bold"),
            text_color=CLR_YELLOW,
        )
        self.status_lbl.pack(side="right", padx=(6, 14))

        # ZONE 3: Pill Scene Switcher (Yellow Selected Pill with Crisp Black Text, White Unselected)
        scene_shell = ctk.CTkFrame(
            shell,
            fg_color=T.CLR_BG,
            border_color=T.CLR_BORDER,
            border_width=1,
            corner_radius=99,
        )
        scene_shell.pack(fill="x", padx=18, pady=(0, 12))

        self.scene_seg = ctk.CTkSegmentedButton(
            scene_shell,
            values=["Screen + Cam", "Screen Only", "Camera Only"],
            height=36,
            corner_radius=99,
            fg_color=T.CLR_BG,
            selected_color=CLR_YELLOW,
            selected_hover_color=CLR_YELLOW_HOVER,
            unselected_color=T.CLR_BG,
            unselected_hover_color=T.CLR_CARD_ALT,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 12, "bold"),
            command=self._on_scene_segmented,
        )
        self.scene_seg.set("Screen + Cam")
        self.scene_seg.pack(fill="x", padx=4, pady=4)
        self._style_segmented_text_contrast()

        # ZONE 4: Diagonal-Striped Technical Audio & Display Deck
        deck_outer = ctk.CTkFrame(shell, fg_color="transparent")
        deck_outer.pack(fill="x", padx=18, pady=(0, 14))

        self._deck_stripe_bg = _make_diagonal_stripe_image(
            452,
            116,
            bg_rgb=(16, 18, 22),
            stripe_rgba=(250, 204, 21, 58),
            stripe_w=7,
            gap=8,
            radius=14,
            hollow_inset=6,
            inner_rgb=(22, 24, 29),
        )
        deck_bg_lbl = ctk.CTkLabel(deck_outer, text="", image=self._deck_stripe_bg)
        deck_bg_lbl.pack()

        ctrl_card = ctk.CTkFrame(deck_outer, fg_color=T.CLR_CARD, corner_radius=8, width=426, height=94)
        ctrl_card.place(relx=0.5, rely=0.5, anchor="center")
        ctrl_card.pack_propagate(False)

        mon_labels = [m["label"] for m in self.monitors_list] + ["Custom Area..."]
        self.mon_menu = ctk.CTkOptionMenu(
            ctrl_card,
            values=mon_labels,
            height=32,
            corner_radius=8,
            fg_color=T.CLR_BG,
            button_color=T.CLR_CARD_ALT,
            button_hover_color=CLR_YELLOW_HOVER,
            dropdown_fg_color=T.CLR_SURFACE,
            dropdown_hover_color=T.CLR_CARD_ALT,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 11, "bold"),
            command=self.on_select_monitor,
        )
        self.mon_menu.pack(fill="x", padx=10, pady=(8, 8))

        mic_vu_row = ctk.CTkFrame(ctrl_card, fg_color="transparent")
        mic_vu_row.pack(fill="x", padx=10, pady=(0, 4))

        self.mic_btn = ctk.CTkButton(
            mic_vu_row,
            text="🎙 Mic Live",
            width=106,
            height=30,
            corner_radius=8,
            fg_color="#1A1708",
            hover_color="#2B250B",
            border_color=CLR_YELLOW,
            border_width=1,
            text_color=CLR_YELLOW,
            font=ctk.CTkFont("Segoe UI", 11, "bold"),
            command=self.toggle_mic_switch,
        )
        self.mic_btn.pack(side="left", padx=(0, 10))

        # 24-Segment Vertical LED VU Meter (Yellow -> Orange -> Crisp White Peak)
        led_strip = ctk.CTkFrame(mic_vu_row, fg_color="transparent")
        led_strip.pack(side="left", fill="x", expand=True)
        self._led_bars.clear()
        for _ in range(24):
            seg = ctk.CTkFrame(led_strip, width=7, height=18, corner_radius=3, fg_color="#272A33")
            seg.pack(side="left", padx=2, pady=4)
            self._led_bars.append(seg)

        # ZONE 5: Hero Yellow Primary Action Button + Gold-Bordered Pause Button
        self.dock = ctk.CTkFrame(shell, fg_color="transparent")
        self.dock.pack(fill="x", padx=18, pady=(0, 10))

        self.rec_btn = ctk.CTkButton(
            self.dock,
            text="●   START RECORDING",
            height=50,
            corner_radius=12,
            fg_color=CLR_YELLOW,
            hover_color=CLR_YELLOW_HOVER,
            text_color=CLR_DARK_INK,
            font=ctk.CTkFont("Segoe UI", 14, "bold"),
            command=self.toggle_recording,
        )
        self.rec_btn.pack(side="left", fill="x", expand=True)

        self.pause_btn = ctk.CTkButton(
            self.dock,
            text="❚❚",
            width=52,
            height=50,
            corner_radius=12,
            fg_color=T.CLR_BG,
            hover_color=T.CLR_CARD_ALT,
            border_color=CLR_YELLOW,
            border_width=2,
            text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 14, "bold"),
            command=self.toggle_pause,
        )

        # BOTTOM SIGNATURE YELLOW & BLACK DIAGONAL STRIPE RAIL
        self._btm_stripe_img = _make_diagonal_stripe_image(
            484, 9, bg_rgb=(10, 11, 14), stripe_rgba=(250, 204, 21, 255), stripe_w=11, gap=11, radius=4
        )
        ctk.CTkLabel(shell, text="", image=self._btm_stripe_img).pack(fill="x", padx=2, pady=(2, 2))

        self.refresh_mode_ui()

    def _style_segmented_text_contrast(self) -> None:
        """Ensures active yellow pill shows jet-black text while inactive tabs stay crisp white."""
        try:
            current = self.scene_seg.get()
            for val, btn in self.scene_seg._buttons_dict.items():
                if val == current:
                    btn.configure(text_color=CLR_DARK_INK)
                else:
                    btn.configure(text_color=T.CLR_WHITE)
        except Exception:
            pass

    def _load_header_logo(self) -> bool:
        """Loads assets/xenoax_logo.png cleanly on dark black header."""
        if self.logo_path and os.path.exists(self.logo_path):
            try:
                pil = self._prepare_clean_logo_pil(self.logo_path)
                w, h = pil.size
                aspect = w / max(1, h)
                target_h = 40
                target_w = min(145, max(40, int(round(target_h * aspect))))
                hi_res = pil.resize((target_w * 2, target_h * 2), Image.LANCZOS)
                self.header_ctk_logo = ctk.CTkImage(
                    light_image=hi_res, dark_image=hi_res, size=(target_w, target_h)
                )
                self.logo_lbl.configure(image=self.header_ctk_logo, text="")
                return aspect >= 1.9
            except Exception:
                pass

        # Stylish Yellow & White X Monogram fallback
        img = Image.new("RGBA", (80, 80), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.line([14, 14, 66, 66], fill=(250, 204, 21, 255), width=11)
        d.line([66, 14, 14, 66], fill=(255, 255, 255, 255), width=9)
        self.header_ctk_logo = ctk.CTkImage(light_image=img, dark_image=img, size=(40, 40))
        self.logo_lbl.configure(image=self.header_ctk_logo, text="")
        return False

    # ------------------------------------------------------------------
    # BLACK & YELLOW SETTINGS DRAWER
    # ------------------------------------------------------------------
    def open_settings_drawer(self) -> None:
        if self._settings_win is not None and self._settings_win.winfo_exists():
            self._settings_win.lift()
            return

        win = ctk.CTkToplevel(self.root)
        self._settings_win = win
        win.title("Xenoax Studio Settings")
        win.configure(fg_color=T.CLR_BG)
        win.resizable(False, False)
        win.attributes("-topmost", True)
        self._enable_windows_dark_titlebar(win)
        win.after(40, lambda: set_window_capture_visibility(win, self.show_recorder_var.get()))

        card = ctk.CTkFrame(
            win, fg_color=T.CLR_SURFACE, border_color=T.CLR_BORDER, border_width=1, corner_radius=16
        )
        card.pack(fill="both", expand=True, padx=10, pady=10)

        stripe = _make_diagonal_stripe_image(380, 7, stripe_w=10, gap=10, radius=3)
        win._stripe_ref = stripe
        ctk.CTkLabel(card, text="", image=stripe).pack(fill="x", padx=4, pady=(4, 8))

        hdr_row = ctk.CTkFrame(card, fg_color="transparent")
        hdr_row.pack(fill="x", padx=18, pady=(4, 10))
        ctk.CTkLabel(
            hdr_row, text="STUDIO SETTINGS", font=ctk.CTkFont("Segoe UI", 15, "bold"), text_color=T.CLR_WHITE
        ).pack(side="left")
        ctk.CTkLabel(
            hdr_row, text="F7 MUTE · F9 REC · F10 PAUSE", font=ctk.CTkFont("Segoe UI", 9, "bold"), text_color=CLR_YELLOW
        ).pack(side="right")

        # Hardware Box
        hw_box = ctk.CTkFrame(card, fg_color=T.CLR_CARD, border_color=T.CLR_BORDER, border_width=1, corner_radius=10)
        hw_box.pack(fill="x", padx=18, pady=(0, 10))

        ctk.CTkLabel(hw_box, text="MICROPHONE & CAMERA", font=ctk.CTkFont("Segoe UI", 10, "bold"), text_color=CLR_YELLOW).pack(anchor="w", padx=12, pady=(10, 4))
        mic_labels = [m["label"] for m in self.mics_list]
        mic_menu = ctk.CTkOptionMenu(
            hw_box, values=mic_labels, height=30, corner_radius=8,
            fg_color=T.CLR_BG, button_color=T.CLR_CARD_ALT, text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 11), command=self.on_select_mic
        )
        mic_menu.pack(fill="x", padx=12, pady=(0, 8))

        cam_row = ctk.CTkFrame(hw_box, fg_color="transparent")
        cam_row.pack(fill="x", padx=12, pady=(0, 10))
        ctk.CTkButton(
            cam_row, text="Switch Camera", height=28, corner_radius=8,
            fg_color=CLR_YELLOW, hover_color=CLR_YELLOW_HOVER, text_color=CLR_DARK_INK,
            font=ctk.CTkFont("Segoe UI", 11, "bold"), command=self.on_switch_camera
        ).pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(
            cam_row, text="Reset Lens", width=96, height=28, corner_radius=8,
            fg_color=T.CLR_CARD_ALT, hover_color=T.CLR_BORDER, text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 11), command=self.on_reset_camera
        ).pack(side="right")

        # PiP Style & FPS
        pip_box = ctk.CTkFrame(card, fg_color=T.CLR_CARD, border_color=T.CLR_BORDER, border_width=1, corner_radius=10)
        pip_box.pack(fill="x", padx=18, pady=(0, 10))

        ctk.CTkLabel(pip_box, text="CAMERA BUBBLE & FPS", font=ctk.CTkFont("Segoe UI", 10, "bold"), text_color=CLR_YELLOW).pack(anchor="w", padx=12, pady=(10, 6))

        s_seg = ctk.CTkSegmentedButton(
            pip_box, values=["CIRCLE", "ROUNDED", "RECT"], height=28,
            fg_color=T.CLR_BG, selected_color=CLR_YELLOW, selected_hover_color=CLR_YELLOW_HOVER,
            text_color=T.CLR_WHITE, font=ctk.CTkFont("Segoe UI", 10, "bold"),
            command=lambda v: self.camera_mgr.set_pip_style(shape=v)
        )
        s_seg.set(self.camera_mgr.pip_shape)
        s_seg.pack(fill="x", padx=12, pady=(0, 6))

        sub_pip = ctk.CTkFrame(pip_box, fg_color="transparent")
        sub_pip.pack(fill="x", padx=12, pady=(0, 10))
        c_seg = ctk.CTkSegmentedButton(
            sub_pip, values=["BR", "BL", "TR", "TL"], height=28,
            fg_color=T.CLR_BG, selected_color=CLR_YELLOW, selected_hover_color=CLR_YELLOW_HOVER,
            text_color=T.CLR_WHITE, font=ctk.CTkFont("Segoe UI", 10, "bold"),
            command=lambda v: self.camera_mgr.set_pip_style(corner=v)
        )
        c_seg.set(self.camera_mgr.pip_corner)
        c_seg.pack(side="left", fill="x", expand=True, padx=(0, 6))

        f_seg = ctk.CTkSegmentedButton(
            sub_pip, values=["30 FPS", "60 FPS"], height=28,
            fg_color=T.CLR_BG, selected_color=CLR_YELLOW, selected_hover_color=CLR_YELLOW_HOVER,
            text_color=T.CLR_WHITE, font=ctk.CTkFont("Segoe UI", 10, "bold"),
            command=self.on_select_fps
        )
        f_seg.set(f"{self.screen_rec.target_fps} FPS")
        f_seg.pack(side="right")

        # Speaker Monitor Volume
        vol_box = ctk.CTkFrame(card, fg_color=T.CLR_CARD, border_color=T.CLR_BORDER, border_width=1, corner_radius=10)
        vol_box.pack(fill="x", padx=18, pady=(0, 10))
        v_top = ctk.CTkFrame(vol_box, fg_color="transparent")
        v_top.pack(fill="x", padx=12, pady=(8, 2))
        ctk.CTkLabel(v_top, text="SPEAKER MONITOR LEVEL", font=ctk.CTkFont("Segoe UI", 10, "bold"), text_color=CLR_YELLOW).pack(side="left")
        v_pct = ctk.CTkLabel(v_top, text=f"{self.master_vol_var.get()}%", font=ctk.CTkFont("Consolas", 11, "bold"), text_color=T.CLR_WHITE)
        v_pct.pack(side="right")

        def _slide(val):
            self.on_volume_slider(val)
            v_pct.configure(text=f"{int(round(val))}%")

        v_slider = ctk.CTkSlider(
            vol_box, from_=0, to=100, number_of_steps=100,
            button_color=T.CLR_WHITE, progress_color=CLR_YELLOW, command=_slide
        )
        v_slider.set(self.master_vol_var.get())
        v_slider.pack(fill="x", padx=12, pady=(0, 10))

        # Studio Checkboxes
        fx_box = ctk.CTkFrame(card, fg_color=T.CLR_CARD, border_color=T.CLR_BORDER, border_width=1, corner_radius=10)
        fx_box.pack(fill="x", padx=18, pady=(0, 12))
        fx_grid = ctk.CTkFrame(fx_box, fg_color="transparent")
        fx_grid.pack(fill="x", padx=12, pady=10)
        fx_grid.columnconfigure((0, 1), weight=1)

        cb_kw = {
            "font": ctk.CTkFont("Segoe UI", 11),
            "text_color": T.CLR_WHITE,
            "fg_color": CLR_YELLOW,
            "hover_color": CLR_YELLOW_HOVER,
            "checkmark_color": CLR_DARK_INK,
            "checkbox_width": 18,
            "checkbox_height": 18,
        }
        ctk.CTkCheckBox(fx_grid, text="Karaoke Captions", variable=self.show_captions_var, **cb_kw).grid(row=0, column=0, sticky="w", pady=4)
        ctk.CTkCheckBox(fx_grid, text="Hide Taskbar", variable=self.hide_taskbar_var, **cb_kw).grid(row=0, column=1, sticky="w", pady=4)
        ctk.CTkCheckBox(fx_grid, text="Cursor Highlights", variable=self.cursor_fx_var, **cb_kw).grid(row=1, column=0, sticky="w", pady=4)
        ctk.CTkCheckBox(fx_grid, text="Xenoax Badge", variable=self.watermark_var, **cb_kw).grid(row=1, column=1, sticky="w", pady=4)
        ctk.CTkCheckBox(fx_grid, text="Show App in Video", variable=self.show_recorder_var, command=self.apply_ghost_mode, **cb_kw).grid(row=2, column=0, sticky="w", pady=4)
        ctk.CTkCheckBox(fx_grid, text="8s Silence Stop", variable=self.auto_stop_silence_var, **cb_kw).grid(row=2, column=1, sticky="w", pady=4)
        ctk.CTkCheckBox(fx_grid, text="Ask for Stop Timer Before Recording", variable=self.use_stop_timer_var, **cb_kw).grid(row=3, column=0, columnspan=2, sticky="w", pady=4)

        btm = ctk.CTkFrame(card, fg_color="transparent")
        btm.pack(fill="x", padx=18, pady=(0, 14))
        ctk.CTkButton(
            btm, text="Check for Updates", height=32, corner_radius=8,
            fg_color=T.CLR_CARD_ALT, hover_color=T.CLR_BORDER, text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Segoe UI", 11, "bold"), command=self.on_check_updates
        ).pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(
            btm, text="xenoax.com ↗", width=114, height=32, corner_radius=8,
            fg_color=CLR_YELLOW, hover_color=CLR_YELLOW_HOVER, text_color=CLR_DARK_INK,
            font=ctk.CTkFont("Segoe UI", 11, "bold"),
            command=lambda: webbrowser.open(PRODUCT_LANDING_URL)
        ).pack(side="right")

        win.update_idletasks()
        w, h = 404, max(535, win.winfo_reqheight() + 8)
        rx, ry = self.root.winfo_x(), self.root.winfo_y()
        win.geometry(f"{w}x{h}+{max(12, rx - w - 12)}+{max(12, ry)}")

    # ------------------------------------------------------------------
    # CONTROLS & HARDWARE SELECTORS
    # ------------------------------------------------------------------
    def _on_scene_segmented(self, label: str) -> None:
        self._style_segmented_text_contrast()
        mode = SCENE_LABEL_TO_MODE.get(label, "PIP")
        self.set_recording_mode(mode)

    def on_select_monitor(self, choice: str) -> None:
        if choice.startswith("Custom"):
            reg = select_custom_screen_region(self.root)
            if reg:
                self.screen_rec.custom_region = reg
                self.status_lbl.configure(text=f"AREA {reg['width']}×{reg['height']}")
            else:
                self.screen_rec.custom_region = None
                self.mon_menu.set(self.monitors_list[0]["label"])
            return
        self.screen_rec.custom_region = None
        for m in self.monitors_list:
            if m["label"] == choice:
                self.screen_rec.monitor_index = m["index"]
                break

    def on_select_mic(self, choice: str) -> None:
        for m in self.mics_list:
            if m["label"] == choice:
                self.audio_eng.selected_mic_index = m["index"]
                break

    def on_select_fps(self, choice: str) -> None:
        self.screen_rec.target_fps = 60 if "60" in choice else 30

    def on_switch_camera(self) -> None:
        idx = self.camera_mgr.switch_local_camera()
        self.status_lbl.configure(text=f"CAMERA #{idx}")

    def on_reset_camera(self) -> None:
        self.camera_mgr.reset_camera()
        self.status_lbl.configure(text="RESETTING CAMERA...")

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
        self.set_mic_state(False if mode == "SCREEN_ONLY" else True)
        self.refresh_mode_ui()

    def set_mic_state(self, enabled: bool) -> None:
        self.mic_var.set(bool(enabled))
        if enabled:
            self.audio_eng.mic_ever_active = True
            self.mic_btn.configure(
                text="🎙 Mic Live",
                fg_color="#1A1708",
                border_color=CLR_YELLOW,
                text_color=CLR_YELLOW,
            )
            if self.is_recording and not self.is_paused:
                self.speaker_ctrl.set_speakers_ducked_to_25pct(True, immediate=True)
        else:
            self.mic_btn.configure(
                text="🔇 Muted",
                fg_color=T.CLR_BG,
                border_color=T.CLR_BORDER,
                text_color=T.CLR_DIM,
            )
            if self.is_recording:
                self.speaker_ctrl.set_speakers_ducked_to_25pct(False, immediate=False)

    def toggle_mic_switch(self) -> None:
        self.set_mic_state(not self.mic_var.get())
        self.refresh_mode_ui()

    def apply_ghost_mode(self) -> None:
        vis = bool(self.show_recorder_var.get())
        set_window_capture_visibility(self.root, vis)

    def refresh_mode_ui(self) -> None:
        if not self.is_recording:
            self.rec_dot_lbl.configure(text_color=CLR_YELLOW if self.mic_var.get() else T.CLR_DIM)
            self.status_lbl.configure(
                text="READY · PRESS F9 TO RECORD" if self.mic_var.get() else "MIC MUTED · F9 TO RECORD",
                text_color=CLR_YELLOW if self.mic_var.get() else T.CLR_SILVER,
            )

        lic = get_license_status_info()
        if is_admin_logged_in():
            self.trial_badge_btn.configure(text="✦ CREATOR EDITION", text_color=CLR_YELLOW, border_color=CLR_YELLOW)
        elif lic["active"] and lic["mode"] == "trial":
            self.trial_badge_btn.configure(
                text=f"TRIAL · {lic['days_left']} DAYS LEFT",
                text_color=CLR_YELLOW,
                border_color=CLR_YELLOW,
            )
        elif lic["active"]:
            self.trial_badge_btn.configure(text="✦ PRO LICENSED", text_color=T.CLR_WHITE, border_color=CLR_YELLOW)
        else:
            self.trial_badge_btn.configure(text=f"TRIAL · {TRIAL_DAYS} DAYS FREE", text_color=CLR_YELLOW)

    # ------------------------------------------------------------------
    # MOBILE COMPANION BRIDGE & ASYNC UPDATE CHECKER
    # ------------------------------------------------------------------
    def _on_mobile_remote_command(self, action: str, value: str) -> None:
        def _exec():
            if action == "toggle_record" and self.rec_btn.cget("state") != "disabled":
                self.toggle_recording()
            elif action == "toggle_pause" and self.is_recording:
                self.toggle_pause()
            elif action == "toggle_mic":
                self.toggle_mic_switch()
            elif action == "set_scene" and value in ("SCREEN_ONLY", "PIP", "FULL_CAM"):
                self.set_recording_mode(value)
            elif action == "cycle_pip_shape":
                nxt = {"CIRCLE": "ROUNDED", "ROUNDED": "RECT", "RECT": "CIRCLE"}.get(self.camera_mgr.pip_shape, "CIRCLE")
                self.camera_mgr.set_pip_style(shape=nxt)

        self.root.after(0, _exec)

    def _get_mobile_telemetry_state(self) -> dict:
        return {
            "is_recording": self.is_recording,
            "is_paused": self.is_paused,
            "mic_enabled": bool(self.mic_var.get()),
            "camera_mode": self.camera_mode,
            "pip_shape": self.camera_mgr.pip_shape,
            "pip_corner": self.camera_mgr.pip_corner,
            "elapsed": self._elapsed_str,
        }

    def on_check_updates(self) -> None:
        self.status_lbl.configure(text="CHECKING XENOAX.COM...")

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
    # LIVE LOOPS: ROUNDED VIEWFINDER, 24-LED VU METER & GLOBAL HOTKEYS
    # ------------------------------------------------------------------
    def _update_viewfinder_loop(self) -> None:
        if not self._ui_alive:
            return
        try:
            mw, mh = 440, 232
            if self.camera_mode == "SCREEN_ONLY":
                bgr = self.screen_rec.grab_live_thumbnail(mw, mh, self.is_recording, self.hide_taskbar_var.get())
            elif self.camera_mode == "PIP":
                bgr = self.screen_rec.grab_live_thumbnail(mw, mh, self.is_recording, self.hide_taskbar_var.get())
                cam_img = self.camera_mgr.get_latest_frame()
                if cam_img is not None:
                    bgr = self.camera_mgr.overlay_pip_on_canvas(bgr.copy(), cam_img)
            else:
                cam_img = self.camera_mgr.get_latest_frame()
                if cam_img is not None:
                    bgr = cv2.resize(cam_img, (mw, mh), interpolation=cv2.INTER_LINEAR)
                else:
                    bgr = np.full((mh, mw, 3), (10, 11, 14), dtype=np.uint8)
                    cv2.putText(
                        bgr, "CAMERA READY", (158, mh // 2),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.54, (250, 204, 21), 1, cv2.LINE_AA
                    )

            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            pil_frame = Image.fromarray(rgb)

            if not hasattr(self, "_vf_mask") or self._vf_mask.size != (mw, mh):
                mask = Image.new("L", (mw, mh), 0)
                ImageDraw.Draw(mask).rounded_rectangle([0, 0, mw - 1, mh - 1], radius=10, fill=255)
                self._vf_mask = mask
                self._vf_bg = Image.new("RGB", (mw, mh), (8, 9, 11))

            composed = Image.composite(pil_frame, self._vf_bg, self._vf_mask)
            self.monitor_photo = ImageTk.PhotoImage(composed)
            self.viewfinder_lbl.config(image=self.monitor_photo, text="")
        except Exception:
            pass
        self.root.after(45, self._update_viewfinder_loop)

    def _update_vu_meters_loop(self) -> None:
        if not self._ui_alive:
            return
        try:
            if self.is_recording and not self.is_paused and self.mic_var.get():
                m_pct = min(1.0, self.audio_eng.current_mic_rms / 3000.0)
            elif self.is_recording and not self.is_paused:
                m_pct = min(1.0, self.audio_eng.current_sys_rms / 4500.0)
            else:
                m_pct = 0.08 if self.mic_var.get() else 0.0

            n_bars = len(self._led_bars)
            lit = int(round(m_pct * n_bars))
            for idx, bar in enumerate(self._led_bars):
                if idx < lit:
                    if idx >= int(n_bars * 0.82):
                        clr = "#FFFFFF"  # Crisp white peak LEDs
                    elif idx >= int(n_bars * 0.58):
                        clr = "#F97316"  # Warm studio amber-orange
                    else:
                        clr = CLR_YELLOW  # Signature studio yellow
                else:
                    clr = "#272A33"
                bar.configure(fg_color=clr)
        except Exception:
            pass
        self.root.after(65, self._update_vu_meters_loop)

    def _poll_global_hotkeys_loop(self) -> None:
        if not self._ui_alive:
            return
        try:
            u32 = ctypes.windll.user32
            f7 = bool(u32.GetAsyncKeyState(0x76) & 0x8000)
            f9 = bool(u32.GetAsyncKeyState(0x78) & 0x8000)
            f10 = bool(u32.GetAsyncKeyState(0x79) & 0x8000)
            if f7 and not self._f7_down:
                self.toggle_mic_switch()
            self._f7_down = f7
            if f9 and not self._f9_down and self.rec_btn.cget("state") != "disabled":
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
                self.pause_btn.configure(text="▶", fg_color=CLR_YELLOW, text_color=CLR_DARK_INK)
                self.rec_dot_lbl.configure(text_color=CLR_YELLOW)
                self.status_lbl.configure(text="PAUSED · F10 RESUME", text_color=CLR_YELLOW)
            else:
                self.sync_clock += now - self.pause_start_time
                self.audio_eng.last_audio_activity = self.screen_rec.last_video_activity = now
                self.is_paused = False
                self.pause_start_time = None
                if self.mic_var.get():
                    self.speaker_ctrl.set_speakers_ducked_to_25pct(True, immediate=True)
                self.pause_btn.configure(text="❚❚", fg_color=T.CLR_BG, text_color=T.CLR_WHITE)
                self.rec_dot_lbl.configure(text_color=T.CLR_DANGER)
                self.status_lbl.configure(text="RECORDING · F9 STOP", text_color=T.CLR_WHITE)

    def prepare_and_start_recording(self) -> None:
        save_path = filedialog.asksaveasfilename(
            title="Save Recording As",
            defaultextension=".mp4",
            filetypes=[("MP4 Video", "*.mp4")],
            initialfile="Xenoax_Recording.mp4",
        )
        if not save_path:
            return
        self.target_save_path = save_path

        self.target_duration_secs = 0
        if self.use_stop_timer_var.get():
            timer_cfg = ask_stop_timer_dialog(self.root, self.show_recorder_var.get())
            if not timer_cfg["confirmed"]:
                self.refresh_mode_ui()
                return
            self.target_duration_secs = timer_cfg["seconds"]

        run_studio_countdown(self.root, lambda txt: self.status_lbl.configure(text=txt))
        self.start_recording()

    def start_recording(self) -> None:
        self.apply_ghost_mode()
        self.is_recording = True
        self.is_paused = False
        self.pause_start_time = None
        self.sync_clock = None
        self.recorded_duration_secs = 1.0
        self.audio_eng.has_audio = self.audio_eng.has_mic = False
        self.audio_eng.mic_ever_active = bool(self.mic_var.get())
        self.camera_used_in_session = self.camera_mode != "SCREEN_ONLY"

        now = time.perf_counter()
        self.audio_eng.last_audio_activity = self.screen_rec.last_video_activity = now
        self.speaker_ctrl.set_speakers_ducked_to_25pct(bool(self.mic_var.get()), immediate=True)
        self.stt_worker.reset()

        barrier = threading.Barrier(3, timeout=5.0)
        self.rec_btn.configure(
            text="■   STOP & SAVE MP4",
            fg_color=T.CLR_WHITE,
            hover_color="#E4E4E7",
            text_color=CLR_DARK_INK,
        )
        self.pause_btn.configure(text="❚❚", fg_color=T.CLR_BG, text_color=T.CLR_WHITE)
        self.pause_btn.pack(side="right", padx=(10, 0))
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
                self.clock_lbl.configure(text=f"{self._elapsed_str} / -{rem}")
            else:
                self.clock_lbl.configure(text=self._elapsed_str)

        self._pulse_on = not self._pulse_on
        self.rec_dot_lbl.configure(text_color=T.CLR_DANGER if self._pulse_on else CLR_YELLOW)
        self.status_lbl.configure(text="LIVE · PRESS F9 TO STOP", text_color=T.CLR_WHITE)
        self.root.after(420, self._update_recording_timer_loop)

    def stop_recording(self) -> None:
        if not self.is_recording:
            return
        with self.pause_lock:
            now = time.perf_counter()
            if self.is_paused and self.pause_start_time and self.sync_clock:
                self.sync_clock += now - self.pause_start_time
            self.is_recording = False
            self.is_paused = False

        self.speaker_ctrl.set_speakers_ducked_to_25pct(False, immediate=True)
        self.rec_btn.configure(state="disabled")
        self.pause_btn.pack_forget()
        self.status_lbl.configure(text="FINALIZING MASTER...", text_color=CLR_YELLOW)
        self.root.update()

        for t in (self.video_thread, self.audio_thread, self.mic_thread):
            if t is not None:
                t.join(timeout=5.0)
        self.stt_worker.join(timeout=5.0)

        save_path = self.target_save_path
        total_dur = max(1.0, self.recorded_duration_secs)
        segs = self.stt_worker.get_segments_copy()
        allow_tts = (not self.camera_used_in_session) and (self.camera_mode == "SCREEN_ONLY")

        post_choice = None
        if save_path and (allow_tts or segs):
            post_choice = open_universal_post_studio(
                self.root,
                allow_ai_tts=allow_tts,
                mic_ever_active=self.audio_eng.mic_ever_active,
                initial_segments=segs,
                default_captions=self.show_captions_var.get(),
                show_in_video=self.show_recorder_var.get(),
            )

        prog = ctk.CTkToplevel(self.root)
        prog.title("Exporting MP4")
        prog.configure(fg_color=T.CLR_BG)
        prog.resizable(False, False)
        prog.attributes("-topmost", True)
        self._enable_windows_dark_titlebar(prog)
        prog.grab_set()

        p_box = ctk.CTkFrame(prog, fg_color=T.CLR_SURFACE, border_color=CLR_YELLOW, border_width=1, corner_radius=14)
        p_box.pack(fill="both", expand=True, padx=12, pady=12)
        p_lbl = ctk.CTkLabel(
            p_box, text="Preparing master export...", font=ctk.CTkFont("Segoe UI", 12, "bold"), text_color=T.CLR_WHITE
        )
        p_lbl.pack(pady=(18, 10), padx=24)
        p_bar = ctk.CTkProgressBar(
            p_box, width=320, height=8, corner_radius=99, fg_color=T.CLR_BG, progress_color=CLR_YELLOW
        )
        p_bar.set(0.05)
        p_bar.pack(pady=(0, 18), padx=24)
        prog.update_idletasks()
        pw, ph = 396, 122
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

                state["stage"] = "Saving MP4..."
                state["pct"] = 95
                ok_mux, err_or_path = export_final_mp4(
                    self.temp_video, self.temp_audio, voice_file, sys_ok, mic_ok, save_path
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
        self.clock_lbl.configure(text="00:00:00")
        self.rec_btn.configure(
            text="●   START RECORDING",
            fg_color=CLR_YELLOW,
            hover_color=CLR_YELLOW_HOVER,
            text_color=CLR_DARK_INK,
            state="normal",
        )
        self.refresh_mode_ui()

        if state["error"]:
            messagebox.showerror("Export Error", state["error"])
        elif save_path:
            messagebox.showinfo("Saved", f"Video exported to:\n{save_path}")

    # ------------------------------------------------------------------
    # CREATOR ADMIN & SHUTDOWN
    # ------------------------------------------------------------------
    def refresh_admin_badge(self) -> None:
        if is_admin_logged_in():
            self.admin_btn.pack(side="left", padx=(0, 6))
        else:
            self.admin_btn.pack_forget()

    def open_creator_admin(self, event=None) -> None:
        if not is_admin_logged_in():
            if self._admin_oauth_busy:
                return
            self._admin_oauth_busy = True
            self.status_lbl.configure(text="GOOGLE SIGN-IN...")

            def _login():
                ok, msg = google_admin_oauth_login()

                def _done():
                    self._admin_oauth_busy = False
                    self.refresh_mode_ui()
                    if ok:
                        self.refresh_admin_badge()
                        messagebox.showinfo("Creator Admin", msg)
                        open_admin_qa_console(self.root, self)
                    else:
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
        self.mobile_srv.stop()
        self.speaker_ctrl.shutdown()
        self.camera_mgr.stop()
        self.root.destroy()