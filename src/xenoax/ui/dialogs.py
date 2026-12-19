"""Studio Modal Dialogs: Region Selector, Stop Timer, Countdown, QR Phone Link, Voice/Caption Studio & Admin Console."""
import os
import time
import tkinter as tk
from tkinter import messagebox
import customtkinter as ctk
from PIL import ImageTk

from xenoax.version import APP_VERSION
from xenoax.capture.screen import set_window_capture_visibility
from xenoax.studio.tts import STUDIO_TTS_VOICES
from xenoax.licensing import (
    is_admin_logged_in,
    logout_admin_session,
    get_hardware_id,
    is_running_as_msix_store_app,
)
from xenoax.ui import theme as T


def select_custom_screen_region(parent) -> dict | None:
    """Full-screen translucent overlay allowing the user to click-and-drag a custom recording region."""
    overlay = tk.Toplevel(parent)
    overlay.attributes("-fullscreen", True)
    overlay.attributes("-alpha", 0.32)
    overlay.attributes("-topmost", True)
    overlay.configure(bg="#050608", cursor="crosshair")

    canvas = tk.Canvas(overlay, bg="#050608", highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    canvas.create_text(
        overlay.winfo_screenwidth() // 2,
        48,
        text="CLICK & DRAG TO SELECT RECORDING REGION  •  ESC TO CANCEL",
        fill="#FFFFFF",
        font=("Segoe UI", 16, "bold"),
    )

    state = {"x0": 0, "y0": 0, "rect_id": None, "result": None}

    def on_press(ev):
        state["x0"], state["y0"] = ev.x_root, ev.y_root
        if state["rect_id"]:
            canvas.delete(state["rect_id"])
        state["rect_id"] = canvas.create_rectangle(
            ev.x, ev.y, ev.x, ev.y, outline="#3B82F6", width=3
        )

    def on_drag(ev):
        if state["rect_id"]:
            canvas.coords(state["rect_id"], state["x0"], state["y0"], ev.x_root, ev.y_root)

    def on_release(ev):
        x1, x2 = sorted((state["x0"], ev.x_root))
        y1, y2 = sorted((state["y0"], ev.y_root))
        w = (x2 - x1) - ((x2 - x1) % 2)
        h = (y2 - y1) - ((y2 - y1) % 2)
        if w >= 160 and h >= 120:
            state["result"] = {"left": int(x1), "top": int(y1), "width": int(w), "height": int(h)}
        overlay.destroy()

    canvas.bind("<ButtonPress-1>", on_press)
    canvas.bind("<B1-Motion>", on_drag)
    canvas.bind("<ButtonRelease-1>", on_release)
    overlay.bind("<Escape>", lambda e: overlay.destroy())
    parent.wait_window(overlay)
    return state["result"]


def ask_stop_timer_dialog(parent, show_in_video: bool) -> dict:
    dlg = ctk.CTkToplevel(parent)
    dlg.title("Stop Timer")
    dlg.configure(fg_color=T.CLR_BG)
    dlg.resizable(False, False)
    dlg.attributes("-topmost", True)
    dlg.grab_set()
    dlg.after(40, lambda: set_window_capture_visibility(dlg, show_in_video))

    result = {"confirmed": False, "seconds": 0}

    box = ctk.CTkFrame(dlg, fg_color=T.CLR_CARD, border_color=T.CLR_KINGS_BLUE, border_width=2, corner_radius=14)
    box.pack(fill="both", expand=True, padx=12, pady=12)

    ctk.CTkLabel(
        box, text="AUTO-STOP TIMER (OPTIONAL)",
        font=ctk.CTkFont("Segoe UI", 15, "bold"), text_color=T.CLR_WHITE
    ).pack(pady=(16, 2), padx=24)
    ctk.CTkLabel(
        box, text="Leave 00 : 00 : 00 for manual stop (F9)",
        font=ctk.CTkFont("Segoe UI", 11, "bold"), text_color=T.CLR_DIM
    ).pack(pady=(0, 12), padx=24)

    row = ctk.CTkFrame(box, fg_color="transparent")
    row.pack(pady=4)

    entries = []
    for i in range(3):
        ent = ctk.CTkEntry(
            row, width=64, height=44, justify="center",
            fg_color=T.CLR_BG, border_color=T.CLR_BORDER, text_color=T.CLR_WHITE,
            font=ctk.CTkFont("Consolas", 22, "bold"),
        )
        ent.insert(0, "00")
        ent.pack(side="left", padx=4)
        entries.append(ent)
        if i < 2:
            ctk.CTkLabel(row, text=":", font=ctk.CTkFont("Consolas", 22, "bold"), text_color=T.CLR_SILVER).pack(side="left")

    def on_confirm(event=None):
        vals = [int(e.get().strip()) if e.get().strip().isdigit() else 0 for e in entries]
        result["seconds"] = vals[0] * 3600 + vals[1] * 60 + vals[2]
        result["confirmed"] = True
        dlg.destroy()

    btns = ctk.CTkFrame(box, fg_color="transparent")
    btns.pack(pady=(16, 16), padx=20, fill="x")
    ctk.CTkButton(
        btns, text="✓ START (3s COUNTDOWN)", height=40, corner_radius=10,
        fg_color=T.CLR_WHITE, hover_color="#E2E8F0", text_color=T.CLR_BG,
        font=ctk.CTkFont("Segoe UI", 13, "bold"), command=on_confirm
    ).pack(side="left", expand=True, fill="x", padx=(0, 6))
    ctk.CTkButton(
        btns, text="CANCEL", width=95, height=40, corner_radius=10,
        fg_color=T.CLR_CARD_ALT, hover_color=T.CLR_BORDER, text_color=T.CLR_WHITE,
        font=ctk.CTkFont("Segoe UI", 12, "bold"), command=dlg.destroy
    ).pack(side="right")

    dlg.update_idletasks()
    w, h = 420, 235
    dlg.geometry(f"{w}x{h}+{(dlg.winfo_screenwidth() - w) // 2}+{(dlg.winfo_screenheight() - h) // 2}")
    dlg.bind("<Return>", on_confirm)
    parent.wait_window(dlg)
    return result


def run_studio_countdown(parent, status_cb) -> None:
    cd = tk.Toplevel(parent)
    cd.overrideredirect(True)
    cd.attributes("-topmost", True)
    cd.configure(bg=T.CLR_BG, highlightbackground=T.CLR_KINGS_BLUE, highlightthickness=3)
    cd.after(15, lambda: set_window_capture_visibility(cd, False))
    w, h = 290, 175
    cd.geometry(f"{w}x{h}+{(parent.winfo_screenwidth() - w) // 2}+{(parent.winfo_screenheight() - h) // 2}")
    tk.Label(cd, text="RECORDING IN", font=("Segoe UI", 11, "bold"), fg=T.CLR_KINGS_BRIGHT, bg=T.CLR_BG).pack(pady=(16, 0))
    num_lbl = tk.Label(cd, text="3", font=("Consolas", 56, "bold"), fg=T.CLR_WHITE, bg=T.CLR_BG)
    num_lbl.pack(expand=True)
    for val in (3, 2, 1):
        num_lbl.config(text=str(val))
        status_cb(f"STARTING IN {val}...")
        cd.update()
        parent.update()
        try:
            import winsound
            winsound.Beep(760 if val > 1 else 1060, 105)
        except Exception:
            pass
        time.sleep(0.86)
    cd.destroy()
    parent.update()


def open_mobile_qr_companion_dialog(parent, mobile_srv, show_in_video: bool) -> None:
    url = mobile_srv.start()
    dlg = ctk.CTkToplevel(parent)
    dlg.title(f"Xenoax Mobile Deck & Wireless Cam v{APP_VERSION}")
    dlg.configure(fg_color=T.CLR_BG)
    dlg.resizable(False, False)
    dlg.attributes("-topmost", True)
    dlg.after(40, lambda: set_window_capture_visibility(dlg, show_in_video))

    card = ctk.CTkFrame(dlg, fg_color=T.CLR_CARD, border_color=T.CLR_KINGS_BLUE, border_width=2, corner_radius=16)
    card.pack(fill="both", expand=True, padx=14, pady=14)

    ctk.CTkLabel(
        card, text="📱 SCAN WITH PHONE CAMERA (SAME WI-FI)",
        font=ctk.CTkFont("Segoe UI", 15, "bold"), text_color=T.CLR_WHITE
    ).pack(pady=(16, 2), padx=20)
    ctk.CTkLabel(
        card, text="Instant Touch Stream-Deck • Live Teleprompter • Wireless Cam",
        font=ctk.CTkFont("Segoe UI", 11, "bold"), text_color=T.CLR_KINGS_BRIGHT
    ).pack(pady=(0, 10), padx=20)

    qr_pil = mobile_srv.generate_qr_pil_image(220)
    qr_photo = ImageTk.PhotoImage(qr_pil)
    qr_lbl = tk.Label(card, image=qr_photo, bg=T.CLR_BG, bd=2, relief="solid")
    qr_lbl.image = qr_photo
    qr_lbl.pack(pady=6)

    url_entry = ctk.CTkEntry(
        card, height=32, fg_color=T.CLR_BG, border_color=T.CLR_BORDER,
        text_color=T.CLR_SILVER, font=ctk.CTkFont("Consolas", 11, "bold"), justify="center"
    )
    url_entry.pack(fill="x", padx=22, pady=(6, 4))
    url_entry.insert(0, url)
    url_entry.configure(state="readonly")

    conn_lbl = ctk.CTkLabel(
        card, text="Connected Phones: 0",
        font=ctk.CTkFont("Segoe UI", 12, "bold"), text_color=T.CLR_SILVER
    )
    conn_lbl.pack(pady=(2, 8))

    ctk.CTkLabel(
        card, text="TELEPROMPTER SCRIPT (SYNCS LIVE TO PHONE SCREEN):",
        font=ctk.CTkFont("Segoe UI", 11, "bold"), text_color=T.CLR_DIM, anchor="w"
    ).pack(fill="x", padx=22)

    prompter_txt = ctk.CTkTextbox(
        card, height=90, fg_color=T.CLR_BG, border_color=T.CLR_BORDER, border_width=1,
        text_color=T.CLR_WHITE, font=ctk.CTkFont("Segoe UI", 12, "bold")
    )
    prompter_txt.pack(fill="x", padx=22, pady=(4, 10))
    if mobile_srv.prompter_text:
        prompter_txt.insert("1.0", mobile_srv.prompter_text)

    def sync_prompter():
        mobile_srv.prompter_text = prompter_txt.get("1.0", "end").strip()

    btn_row = ctk.CTkFrame(card, fg_color="transparent")
    btn_row.pack(fill="x", padx=22, pady=(0, 16))
    ctk.CTkButton(
        btn_row, text="📤 SYNC SCRIPT TO PHONE", height=38, corner_radius=10,
        fg_color=T.CLR_KINGS_BLUE, hover_color=T.CLR_KINGS_BRIGHT,
        font=ctk.CTkFont("Segoe UI", 12, "bold"), command=sync_prompter
    ).pack(side="left", expand=True, fill="x", padx=(0, 6))
    ctk.CTkButton(
        btn_row, text="DONE", width=90, height=38, corner_radius=10,
        fg_color=T.CLR_CARD_ALT, hover_color=T.CLR_BORDER,
        font=ctk.CTkFont("Segoe UI", 12, "bold"), command=dlg.destroy
    ).pack(side="right")

    def _poll_clients():
        if not dlg.winfo_exists():
            return
        cnt = mobile_srv.connected_count
        conn_lbl.configure(
            text=f"● Connected Phones: {cnt} (Active)" if cnt else "Waiting for phone scan...",
            text_color="#4ADE80" if cnt else T.CLR_DIM,
        )
        dlg.after(600, _poll_clients)

    _poll_clients()
    dlg.update_idletasks()
    w, h = 470, 565
    dlg.geometry(f"{w}x{h}+{(dlg.winfo_screenwidth() - w) // 2}+{(dlg.winfo_screenheight() - h) // 2}")


def open_universal_post_studio(
    parent,
    allow_ai_tts: bool,
    mic_ever_active: bool,
    initial_segments: list[dict],
    default_captions: bool,
    show_in_video: bool,
) -> dict:
    """
    Universal Post-Recording Studio:
    - In SCREEN_ONLY mode: allows keeping Original Audio OR replacing with Neural Edge-TTS AI Voice-Over + editing script.
    - In PIP / FULL_CAM mode: allows reviewing & fixing caption typos before burning karaoke captions!
    """
    ed = ctk.CTkToplevel(parent)
    ed.title(f"Xenoax Voice & Caption Studio v{APP_VERSION}")
    ed.configure(fg_color=T.CLR_BG)
    ed.attributes("-topmost", True)
    ed.grab_set()
    ed.after(40, lambda: set_window_capture_visibility(ed, show_in_video))

    init_txt = ". ".join(s["text"].rstrip(".") for s in initial_segments if s.get("text"))
    if init_txt:
        init_txt += "."

    default_mode = "AI_TTS" if (allow_ai_tts and mic_ever_active and init_txt) else "ORIGINAL"
    result = {
        "mode": default_mode,
        "voice_id": "en-US-AndrewMultilingualNeural",
        "script_text": init_txt,
        "captions_enabled": bool(default_captions),
        "edited_segments": list(initial_segments),
    }

    outer = ctk.CTkFrame(ed, fg_color=T.CLR_CARD, border_color=T.CLR_KINGS_BLUE, border_width=2, corner_radius=16)
    outer.pack(fill="both", expand=True, padx=14, pady=14)

    ctk.CTkLabel(
        outer, text="VOICE-OVER & KARAOKE CAPTION STUDIO",
        font=ctk.CTkFont("Segoe UI", 17, "bold"), text_color=T.CLR_WHITE
    ).pack(anchor="w", padx=22, pady=(16, 4))

    mode_var = tk.StringVar(value=default_mode)
    voice_var = tk.StringVar(value=list(STUDIO_TTS_VOICES.keys())[0])
    cap_var = tk.BooleanVar(value=bool(default_captions))

    modes_box = ctk.CTkFrame(outer, fg_color=T.CLR_SURFACE, border_color=T.CLR_BORDER, border_width=1, corner_radius=10)
    modes_box.pack(fill="x", padx=22, pady=6)

    ctk.CTkRadioButton(
        modes_box, text="Keep Original Recorded Audio (Edit Recognized Captions Below)",
        variable=mode_var, value="ORIGINAL",
        font=ctk.CTkFont("Segoe UI", 12, "bold"), text_color=T.CLR_WHITE, fg_color=T.CLR_KINGS_BLUE
    ).pack(anchor="w", padx=14, pady=(10, 6))

    tts_rb = ctk.CTkRadioButton(
        modes_box,
        text="AI Studio Voice-Over (Neural Edge-TTS Script Replacement)"
        if allow_ai_tts
        else "AI Studio Voice-Over (Available in SCREEN ONLY mode so camera lip-sync stays natural)",
        variable=mode_var, value="AI_TTS",
        font=ctk.CTkFont("Segoe UI", 12, "bold"),
        text_color=T.CLR_WHITE if allow_ai_tts else T.CLR_DIM,
        fg_color=T.CLR_KINGS_BLUE,
        state="normal" if allow_ai_tts else "disabled",
    )
    tts_rb.pack(anchor="w", padx=14, pady=(2, 10))

    if allow_ai_tts:
        v_row = ctk.CTkFrame(outer, fg_color="transparent")
        v_row.pack(fill="x", padx=22, pady=(4, 4))
        ctk.CTkLabel(v_row, text="AI STUDIO VOICE:", font=ctk.CTkFont("Segoe UI", 12, "bold"), text_color=T.CLR_SILVER).pack(side="left", padx=(0, 10))
        ctk.CTkOptionMenu(
            v_row, variable=voice_var, values=list(STUDIO_TTS_VOICES.keys()),
            fg_color=T.CLR_CARD_ALT, button_color=T.CLR_KINGS_BLUE,
            font=ctk.CTkFont("Segoe UI", 12, "bold"), width=320
        ).pack(side="right", fill="x", expand=True)

    ctk.CTkLabel(
        outer, text="SCRIPT / RECOGNIZED CAPTIONS (EDIT TYPOS FREELY):",
        font=ctk.CTkFont("Segoe UI", 11, "bold"), text_color=T.CLR_DIM, anchor="w"
    ).pack(fill="x", padx=22, pady=(6, 2))

    script_box = ctk.CTkTextbox(
        outer, height=130, fg_color=T.CLR_BG, border_color=T.CLR_BORDER, border_width=1,
        text_color=T.CLR_WHITE, font=ctk.CTkFont("Segoe UI", 13, "bold")
    )
    script_box.pack(fill="both", expand=True, padx=22, pady=4)
    if init_txt:
        script_box.insert("1.0", init_txt)

    ctk.CTkCheckBox(
        outer, text="Burn Word-Highlight Karaoke Captions onto Final MP4",
        variable=cap_var, font=ctk.CTkFont("Segoe UI", 12, "bold"),
        text_color=T.CLR_WHITE, fg_color=T.CLR_KINGS_BLUE
    ).pack(anchor="w", padx=22, pady=(6, 10))

    def on_finalize():
        edited_text = script_box.get("1.0", "end").strip()
        result["mode"] = mode_var.get() if allow_ai_tts else "ORIGINAL"
        result["voice_id"] = STUDIO_TTS_VOICES.get(voice_var.get(), "en-US-AndrewMultilingualNeural")
        result["script_text"] = edited_text
        result["captions_enabled"] = bool(cap_var.get())
        if result["mode"] == "ORIGINAL" and edited_text and initial_segments:
            t_start = initial_segments[0]["start"]
            t_end = initial_segments[-1]["end"]
            result["edited_segments"] = [{"start": t_start, "end": t_end, "text": edited_text}]
        ed.destroy()

    ctk.CTkButton(
        outer, text="✓  RENDER & SAVE MASTER MP4", height=44, corner_radius=10,
        fg_color=T.CLR_WHITE, hover_color="#E2E8F0", text_color=T.CLR_BG,
        font=ctk.CTkFont("Segoe UI", 14, "bold"), command=on_finalize
    ).pack(fill="x", padx=22, pady=(4, 18))

    ed.update_idletasks()
    w, h = 560, 490 if allow_ai_tts else 445
    ed.geometry(f"{w}x{h}+{(ed.winfo_screenwidth() - w) // 2}+{(ed.winfo_screenheight() - h) // 2}")
    parent.wait_window(ed)
    return result


def open_admin_qa_console(parent, app_ref) -> None:
    win = ctk.CTkToplevel(parent)
    win.title(f"Xenoax Creator Admin & QA Console v{APP_VERSION}")
    win.configure(fg_color=T.CLR_BG)
    win.resizable(False, False)
    win.attributes("-topmost", True)
    win.after(40, lambda: set_window_capture_visibility(win, app_ref.show_recorder_var.get()))

    outer = ctk.CTkFrame(win, fg_color=T.CLR_CARD, border_color=T.CLR_KINGS_BLUE, border_width=2, corner_radius=16)
    outer.pack(fill="both", expand=True, padx=14, pady=14)

    ctk.CTkLabel(
        outer, text="★ CREATOR ADMIN & QA TELEMETRY",
        font=ctk.CTkFont("Segoe UI", 16, "bold"), text_color=T.CLR_WHITE
    ).pack(anchor="w", padx=20, pady=(16, 8))

    tele_box = ctk.CTkFrame(outer, fg_color=T.CLR_BG, border_color=T.CLR_BORDER, border_width=1, corner_radius=10)
    tele_box.pack(fill="x", padx=20, pady=4)
    info_lbl = ctk.CTkLabel(
        tele_box, text="", justify="left", anchor="w",
        font=ctk.CTkFont("Consolas", 12, "bold"), text_color=T.CLR_SILVER
    )
    info_lbl.pack(fill="x", padx=14, pady=12)

    def _tick():
        if not win.winfo_exists():
            return
        pkg = "Microsoft Store (MSIX)" if is_running_as_msix_store_app() else "Standalone (.exe / Python)"
        lines = [
            "ADMIN AUTH : Verified via Google OAuth 2.0",
            f"BUILD MODE : {pkg}",
            f"HWID       : {get_hardware_id()}",
            f"ENCODER    : {app_ref.screen_rec.encoder_label}",
            f"CAMERA     : {app_ref.camera_mgr.active_cam_label} | {app_ref.camera_mode}",
            f"PIP STYLE  : {app_ref.camera_mgr.pip_shape} ({app_ref.camera_mgr.pip_corner}) | {app_ref.screen_rec.target_fps} FPS",
            f"AUDIO RMS  : PC={app_ref.audio_eng.current_sys_rms:6.1f} | MIC={app_ref.audio_eng.current_mic_rms:6.1f}",
            f"MOBILE QR  : {app_ref.mobile_srv.connected_count} phone(s) linked",
        ]
        info_lbl.configure(text="\n".join(lines))
        win.after(350, _tick)

    _tick()

    btns = ctk.CTkFrame(outer, fg_color="transparent")
    btns.pack(fill="x", padx=20, pady=(10, 16))

    ctk.CTkButton(
        btns, text="📂  OPEN APPDATA WORK FOLDER", height=38, corner_radius=8,
        fg_color=T.CLR_KINGS_BLUE, hover_color=T.CLR_KINGS_BRIGHT,
        font=ctk.CTkFont("Segoe UI", 12, "bold"),
        command=lambda: os.startfile(app_ref.work_dir),
    ).pack(fill="x", pady=(0, 6))

    def _sim_customer():
        if messagebox.askyesno("Simulate New Customer", "Clear Admin & local license cache on this PC and exit to test PayFast activation?"):
            logout_admin_session(clear_customer_sub=True)
            app_ref.on_close()

    ctk.CTkButton(
        btns, text="🧪  SIMULATE NEW CUSTOMER (RESET & EXIT)", height=38, corner_radius=8,
        fg_color=T.CLR_CARD_ALT, hover_color=T.CLR_BORDER,
        font=ctk.CTkFont("Segoe UI", 12, "bold"), command=_sim_customer
    ).pack(fill="x", pady=(0, 6))

    def _logout():
        logout_admin_session(clear_customer_sub=False)
        app_ref.refresh_admin_badge()
        win.destroy()

    ctk.CTkButton(
        btns, text="🔒  LOG OUT OF ADMIN MODE", height=38, corner_radius=8,
        fg_color=T.CLR_DANGER_DARK, hover_color=T.CLR_DANGER,
        font=ctk.CTkFont("Segoe UI", 12, "bold"), command=_logout
    ).pack(fill="x")

    win.update_idletasks()
    w, h = 500, 430
    win.geometry(f"{w}x{h}+{(win.winfo_screenwidth() - w) // 2}+{(win.winfo_screenheight() - h) // 2}")