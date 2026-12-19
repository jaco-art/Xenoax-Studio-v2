"""Minimalist Flagship Account, 30-Day Free Trial & Subscription Gate (xenoax.com)."""
import sys
import threading
import time
import webbrowser
from tkinter import messagebox
import customtkinter as ctk

from xenoax.version import (
    APP_VERSION,
    TRIAL_DAYS,
    PRICE_MONTHLY_USD,
    PRICE_YEARLY_USD,
    PAYFAST_SUBSCRIBE_URL,
    PRODUCT_LANDING_URL,
)
from xenoax.licensing.hwid import is_running_as_msix_store_app
from xenoax.licensing.admin_oauth import is_admin_logged_in, google_admin_oauth_login
from xenoax.licensing.subscription import (
    get_license_status_info,
    request_trial_email_code,
    verify_trial_email_code,
    login_account,
    request_password_reset,
    save_local_subscription,
)
from xenoax.ui import theme as T


def require_license_or_exit() -> bool:
    if is_admin_logged_in() or is_running_as_msix_store_app():
        return True

    info = get_license_status_info()
    if info["active"]:
        return True

    ctk.set_appearance_mode("dark")
    root = ctk.CTk()
    root.title(f"Xenoax Studio {APP_VERSION}")
    root.configure(fg_color=T.CLR_BG)
    root.resizable(False, False)
    root.attributes("-topmost", True)

    state = {"activated": False, "busy": False}

    shell = ctk.CTkFrame(
        root, fg_color=T.CLR_SURFACE, border_color=T.CLR_BORDER, border_width=1, corner_radius=16
    )
    shell.pack(fill="both", expand=True, padx=14, pady=14)

    # Brand Header
    hdr = ctk.CTkFrame(shell, fg_color="transparent")
    hdr.pack(fill="x", padx=28, pady=(24, 14))
    ctk.CTkLabel(
        hdr, text="Xenoax Studio",
        font=ctk.CTkFont("Segoe UI", 22, "bold"), text_color=T.CLR_WHITE,
    ).pack(anchor="w")
    ctk.CTkLabel(
        hdr,
        text=f"Use {TRIAL_DAYS} days free (no card)  ·  Then ${PRICE_MONTHLY_USD}/mo or ${PRICE_YEARLY_USD}/yr",
        font=ctk.CTkFont("Segoe UI", 12), text_color=T.CLR_DIM,
    ).pack(anchor="w", pady=(2, 0))

    # Mode Switcher
    tabs = ctk.CTkSegmentedButton(
        shell,
        values=["Use 30 Days Free", "Sign In"],
        height=34,
        corner_radius=8,
        fg_color=T.CLR_CARD,
        selected_color=T.CLR_CARD_ALT,
        selected_hover_color=T.CLR_BORDER,
        unselected_color=T.CLR_CARD,
        unselected_hover_color=T.CLR_CARD_ALT,
        text_color=T.CLR_WHITE,
        font=ctk.CTkFont("Segoe UI", 12, "bold"),
    )
    tabs.set("Use 30 Days Free")
    tabs.pack(fill="x", padx=28, pady=(0, 12))

    # Clean Form Card
    form = ctk.CTkFrame(
        shell, fg_color=T.CLR_CARD, border_color=T.CLR_BORDER, border_width=1, corner_radius=12
    )
    form.pack(fill="x", padx=28, pady=2)

    ctk.CTkLabel(
        form, text="Email (Username)", font=ctk.CTkFont("Segoe UI", 11, "bold"),
        text_color=T.CLR_SILVER, anchor="w",
    ).pack(fill="x", padx=16, pady=(14, 4))
    email_entry = ctk.CTkEntry(
        form, placeholder_text="name@company.com", height=38, corner_radius=8,
        fg_color=T.CLR_BG, border_color=T.CLR_BORDER, text_color=T.CLR_WHITE,
        font=ctk.CTkFont("Segoe UI", 13),
    )
    email_entry.pack(fill="x", padx=16, pady=(0, 10))

    ctk.CTkLabel(
        form, text="Password", font=ctk.CTkFont("Segoe UI", 11, "bold"),
        text_color=T.CLR_SILVER, anchor="w",
    ).pack(fill="x", padx=16, pady=(0, 4))
    pass_entry = ctk.CTkEntry(
        form, placeholder_text="Minimum 6 characters", show="•", height=38, corner_radius=8,
        fg_color=T.CLR_BG, border_color=T.CLR_BORDER, text_color=T.CLR_WHITE,
        font=ctk.CTkFont("Segoe UI", 13),
    )
    pass_entry.pack(fill="x", padx=16, pady=(0, 10))

    code_lbl = ctk.CTkLabel(
        form, text="Email Verification Code", font=ctk.CTkFont("Segoe UI", 11, "bold"),
        text_color=T.CLR_SILVER, anchor="w",
    )
    code_entry = ctk.CTkEntry(
        form, placeholder_text="Enter 6-digit code after requesting", height=38, corner_radius=8,
        fg_color=T.CLR_BG, border_color=T.CLR_BORDER, text_color=T.CLR_WHITE,
        font=ctk.CTkFont("Consolas", 13, "bold"),
    )

    status_lbl = ctk.CTkLabel(
        form, text=info["message"], font=ctk.CTkFont("Segoe UI", 11),
        text_color=T.CLR_DIM, wraplength=380, justify="left", anchor="w",
    )
    status_lbl.pack(fill="x", padx=16, pady=(4, 14))

    def set_busy(busy: bool, msg: str = "", color: str = T.CLR_KINGS_BRIGHT):
        state["busy"] = busy
        primary_btn.configure(state="disabled" if busy else "normal")
        if msg:
            status_lbl.configure(text=msg, text_color=color)

    def sync_tab_ui(tab_val: str):
        if tab_val == "Use 30 Days Free":
            code_lbl.pack(fill="x", padx=16, pady=(0, 4), before=status_lbl)
            code_entry.pack(fill="x", padx=16, pady=(0, 6), before=status_lbl)
            primary_btn.configure(text="Use 30 Days Free — Send Email Code")
        else:
            code_lbl.pack_forget()
            code_entry.pack_forget()
            primary_btn.configure(text="Sign In to Studio")

    def on_code_typed(event=None):
        if tabs.get() == "Use 30 Days Free":
            has_code = bool(code_entry.get().strip())
            primary_btn.configure(
                text="Verify Code & Open Studio" if has_code else "Use 30 Days Free — Send Email Code"
            )

    code_entry.bind("<KeyRelease>", on_code_typed)
    tabs.configure(command=sync_tab_ui)

    def on_primary():
        if state["busy"]:
            return
        em = email_entry.get().strip().lower()
        pw = pass_entry.get()
        if not em or "@" not in em:
            set_busy(False, "Enter a valid email address.", "#F87171")
            return

        if tabs.get() == "Sign In":
            if not pw:
                set_busy(False, "Enter your password.", "#F87171")
                return
            set_busy(True, "Signing in to xenoax.com...")

            def _login_worker():
                res = login_account(em, pw)

                def _done():
                    if res.get("ok") or res.get("valid") is True:
                        exp = int(res.get("expires_timestamp", int(time.time()) + TRIAL_DAYS * 86400))
                        mode = "paid" if res.get("mode") == "paid" else "trial"
                        save_local_subscription(em, str(res.get("key", "")), exp, mode=mode)
                        state["activated"] = True
                        root.destroy()
                    else:
                        set_busy(False, res.get("message", "Could not sign in. Check your email & password."), "#F87171")

                root.after(0, _done)

            threading.Thread(target=_login_worker, daemon=True).start()
            return

        code = code_entry.get().strip()
        if not code:
            if len(pw) < 6:
                set_busy(False, "Choose a password (6+ characters) before requesting your code.", "#F87171")
                return
            set_busy(True, "Sending 6-digit code to your email...")

            def _send_worker():
                res = request_trial_email_code(em, pw)

                def _done():
                    if res.get("ok"):
                        set_busy(False, "Verification code sent! Paste it above to start your 30-day trial.", "#4ADE80")
                    else:
                        set_busy(False, res.get("message", "Unable to reach xenoax.com right now."), "#F87171")

                root.after(0, _done)

            threading.Thread(target=_send_worker, daemon=True).start()
        else:
            set_busy(True, "Verifying code & unlocking 30-day trial...")

            def _verify_worker():
                res = verify_trial_email_code(em, code)

                def _done():
                    if res.get("ok") or res.get("valid") is True:
                        exp = int(res.get("expires_timestamp", int(time.time()) + TRIAL_DAYS * 86400))
                        save_local_subscription(em, str(res.get("key", "")), exp, mode="trial")
                        state["activated"] = True
                        root.destroy()
                    else:
                        set_busy(False, res.get("message", "Invalid or expired code."), "#F87171")

                root.after(0, _done)

            threading.Thread(target=_verify_worker, daemon=True).start()

    def on_forgot_password():
        if state["busy"]:
            return
        em = email_entry.get().strip().lower()
        if not em or "@" not in em:
            set_busy(False, "Type your email above first, then click Forgot Password.", "#F87171")
            return
        set_busy(True, "Sending password reset link...")

        def _reset_worker():
            res = request_password_reset(em)

            def _done():
                if res.get("ok"):
                    set_busy(False, "Password reset link sent to your email.", "#4ADE80")
                else:
                    set_busy(False, res.get("message", "Could not send reset email right now."), "#F87171")

            root.after(0, _done)

        threading.Thread(target=_reset_worker, daemon=True).start()

    def on_hidden_creator_login(event=None):
        if state["busy"]:
            return
        set_busy(True, "Complete Creator Admin Google Sign-In in browser...")

        def _adm_worker():
            ok_adm, adm_msg = google_admin_oauth_login()

            def _done():
                if ok_adm:
                    state["activated"] = True
                    messagebox.showinfo("Creator Admin", adm_msg)
                    root.destroy()
                else:
                    set_busy(False, adm_msg, "#F87171")

            root.after(0, _done)

        threading.Thread(target=_adm_worker, daemon=True).start()

    # Primary CTA
    primary_btn = ctk.CTkButton(
        shell, text="Use 30 Days Free — Send Email Code", height=42, corner_radius=10,
        fg_color=T.CLR_WHITE, hover_color="#E4E4E7", text_color=T.CLR_BG,
        font=ctk.CTkFont("Segoe UI", 13, "bold"), command=on_primary,
    )
    primary_btn.pack(fill="x", padx=28, pady=(14, 10))

    # Minimal Footer Links
    footer = ctk.CTkFrame(shell, fg_color="transparent")
    footer.pack(fill="x", padx=28, pady=(0, 20))

    ctk.CTkButton(
        footer, text="Forgot password?", width=110, height=28, corner_radius=6,
        fg_color="transparent", hover_color=T.CLR_CARD_ALT, text_color=T.CLR_DIM,
        font=ctk.CTkFont("Segoe UI", 11), command=on_forgot_password,
    ).pack(side="left")

    ctk.CTkButton(
        footer, text=f"${PRICE_YEARLY_USD}/yr", width=68, height=28, corner_radius=6,
        fg_color=T.CLR_CARD_ALT, hover_color=T.CLR_BORDER, text_color=T.CLR_SILVER,
        font=ctk.CTkFont("Segoe UI", 11, "bold"),
        command=lambda: webbrowser.open(f"{PAYFAST_SUBSCRIBE_URL}&plan=yearly"),
    ).pack(side="right", padx=(4, 0))

    ctk.CTkButton(
        footer, text=f"${PRICE_MONTHLY_USD}/mo", width=68, height=28, corner_radius=6,
        fg_color=T.CLR_CARD_ALT, hover_color=T.CLR_BORDER, text_color=T.CLR_SILVER,
        font=ctk.CTkFont("Segoe UI", 11, "bold"),
        command=lambda: webbrowser.open(f"{PAYFAST_SUBSCRIBE_URL}&plan=monthly"),
    ).pack(side="right", padx=4)

    ctk.CTkButton(
        footer, text="xenoax.com", width=80, height=28, corner_radius=6,
        fg_color="transparent", hover_color=T.CLR_CARD_ALT, text_color=T.CLR_KINGS_BRIGHT,
        font=ctk.CTkFont("Segoe UI", 11),
        command=lambda: webbrowser.open(PRODUCT_LANDING_URL),
    ).pack(side="right")

    sync_tab_ui("Use 30 Days Free")
    root.update_idletasks()
    w, h = 470, max(515, root.winfo_reqheight() + 10)
    root.geometry(f"{w}x{h}+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 2}")

    root.bind("<Control-Shift-A>", on_hidden_creator_login)
    root.bind("<Control-Shift-a>", on_hidden_creator_login)
    root.protocol("WM_DELETE_WINDOW", lambda: sys.exit(0))
    root.mainloop()

    if not state["activated"]:
        sys.exit(0)
    return True