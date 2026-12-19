"""Flagship WebView2 (HTML5/CSS3) Billion-Dollar Studio UI for Xenoax Studio v2.0."""
import base64
import ctypes
import os
import threading
import time
import tkinter as tk
from tkinter import filedialog
import webbrowser
import cv2
import numpy as np
import webview

from xenoax.version import (
    APP_VERSION,
    TRIAL_DAYS,
    PAYFAST_SUBSCRIBE_URL,
    PRODUCT_LANDING_URL,
    get_appdata_dir,
    resolve_asset_path,
)
from xenoax.licensing import is_admin_logged_in, logout_admin_session, get_hardware_id
from xenoax.licensing.subscription import get_license_status_info
from xenoax.capture import (
    WindowsWasapiSpeakerController,
    StudioAudioEngine,
    StudioCameraManager,
    StudioScreenRecorder,
    list_capture_monitors,
)
from xenoax.studio import (
    check_for_updates_async,
    SpeechTranscriptionWorker,
     STUDIO_TTS_VOICES,
    build_script_tts_track_and_words,
    duck_sys_wav_where_voice_speaks,
    build_word_timeline_from_segments,
    render_karaoke_captions_into_video,
    export_final_mp4,
)
from xenoax.mobile import MobileCompanionServer


STUDIO_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Xenoax Studio</title>
<style>
  :root {
    --bg: #09090B;
    --surface: #111216;
    --card: #181920;
    --card-hover: #21232C;
    --border: rgba(255, 255, 255, 0.08);
    --border-strong: rgba(255, 255, 255, 0.16);
    --text: #FAFAFA;
    --text-sec: #A1A1AA;
    --text-muted: #71717A;
    --accent: #3B82F6;
    --accent-glow: rgba(59, 130, 246, 0.28);
    --danger: #EF4444;
    --danger-glow: rgba(239, 68, 68, 0.30);
    --success: #22C55E;
  }
  * { box-sizing: border-box; user-select: none; margin: 0; padding: 0; }
  body {
    background: radial-gradient(120% 80% at 50% 0%, #161926 0%, var(--bg) 62%);
    color: var(--text);
    font-family: "Segoe UI Variable Display", "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    height: 100vh;
    overflow: hidden;
    display: flex;
    flex-direction: column;
    padding: 16px;
    gap: 12px;
  }

  /* Top Header */
  .topbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }
  .brand {
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .logo-mark {
    width: 28px; height: 28px;
    border-radius: 8px;
    background: linear-gradient(135deg, #3B82F6 0%, #1D4ED8 100%);
    box-shadow: 0 4px 14px var(--accent-glow);
    display: flex; align-items: center; justify-content: center;
    font-weight: 800; font-size: 14px; color: #FFF;
  }
  .brand-title {
    font-size: 15px; font-weight: 700; letter-spacing: -0.3px; color: var(--text);
  }
  .brand-ver {
    font-size: 11px; font-weight: 600; color: var(--text-muted); margin-left: 4px;
  }
  .top-actions {
    display: flex; align-items: center; gap: 8px;
  }
  .pill-badge {
    font-size: 11px; font-weight: 600;
    padding: 5px 11px; border-radius: 99px;
    background: rgba(59, 130, 246, 0.14);
    border: 1px solid rgba(59, 130, 246, 0.35);
    color: #93C5FD;
    cursor: pointer;
    transition: all 0.16s ease;
  }
  .pill-badge:hover { background: rgba(59, 130, 246, 0.24); }
  .pill-badge.pro {
    background: rgba(34, 197, 94, 0.14);
    border-color: rgba(34, 197, 94, 0.35);
    color: #86EFAC;
  }
  .icon-btn {
    height: 30px; padding: 0 11px;
    border-radius: 8px;
    background: var(--card);
    border: 1px solid var(--border);
    color: var(--text-sec);
    font-size: 12px; font-weight: 600;
    display: flex; align-items: center; gap: 6px;
    cursor: pointer;
    transition: all 0.15s ease;
  }
  .icon-btn:hover {
    background: var(--card-hover);
    border-color: var(--border-strong);
    color: var(--text);
  }

  /* Cinema Viewfinder */
  .viewfinder-card {
    position: relative;
    width: 100%;
    height: 232px;
    border-radius: 14px;
    background: #050507;
    border: 1px solid var(--border);
    overflow: hidden;
    box-shadow: 0 14px 34px rgba(0, 0, 0, 0.55);
    display: flex; align-items: center; justify-content: center;
  }
  #previewImg {
    width: 100%; height: 100%; object-fit: cover; display: none;
  }
  .vf-placeholder {
    font-size: 12px; color: var(--text-muted); font-weight: 500;
  }
  .vf-hud {
    position: absolute;
    bottom: 10px; left: 10px; right: 10px;
    display: flex; justify-content: space-between; align-items: center;
    pointer-events: none;
  }
  .hud-pill {
    padding: 5px 11px;
    border-radius: 99px;
    background: rgba(9, 9, 11, 0.78);
    backdrop-filter: blur(10px);
    border: 1px solid rgba(255, 255, 255, 0.12);
    font-size: 11.5px; font-weight: 600; color: var(--text);
    display: flex; align-items: center; gap: 7px;
  }
  .clock-text {
    font-family: "Cascadia Code", "Consolas", ui-monospace, monospace;
    font-size: 12.5px; font-weight: 700; letter-spacing: 0.4px;
  }
  .dot {
    width: 7px; height: 7px; border-radius: 50%; background: var(--success);
  }
  .dot.rec {
    background: var(--danger);
    box-shadow: 0 0 8px var(--danger);
    animation: pulse 1.1s infinite;
  }
  @keyframes pulse {
    0%, 100% { opacity: 1; }
    50% { opacity: 0.35; }
  }

  /* Modern Segmented Control (High Contrast!) */
  .segmented {
    display: grid;
    grid-template-columns: 1fr 1fr 1fr;
    background: var(--surface);
    border: 1px solid var(--border);
    padding: 4px;
    border-radius: 11px;
    gap: 4px;
  }
  .seg-btn {
    border: none;
    background: transparent;
    color: var(--text-sec);
    font-size: 12px; font-weight: 600;
    padding: 8px 6px;
    border-radius: 8px;
    cursor: pointer;
    transition: all 0.15s ease;
  }
  .seg-btn:hover { color: var(--text); }
  .seg-btn.active {
    background: var(--card-hover);
    color: #FFFFFF;
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.35);
    border: 1px solid var(--border-strong);
  }

  /* Source & Mic Card */
  .control-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 11px 12px;
    display: flex;
    flex-direction: column;
    gap: 9px;
  }
  .row-split {
    display: flex; gap: 8px; align-items: center;
  }
  select {
    flex: 1;
    height: 34px;
    background: var(--card);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 0 10px;
    font-size: 12px; font-weight: 500;
    outline: none;
    cursor: pointer;
  }
  select:hover { border-color: var(--border-strong); }
  .mic-toggle {
    height: 34px; padding: 0 13px;
    border-radius: 8px;
    background: rgba(59, 130, 246, 0.14);
    border: 1px solid rgba(59, 130, 246, 0.40);
    color: #EFF6FF;
    font-size: 12px; font-weight: 600;
    cursor: pointer;
    transition: all 0.15s ease;
    white-space: nowrap;
  }
  .mic-toggle.muted {
    background: var(--card);
    border-color: var(--border);
    color: var(--text-muted);
  }
  .vu-track {
    width: 100%; height: 4px;
    background: rgba(255, 255, 255, 0.06);
    border-radius: 99px;
    overflow: hidden;
  }
  .vu-fill {
    height: 100%; width: 0%;
    background: linear-gradient(90deg, #3B82F6, #60A5FA);
    border-radius: 99px;
    transition: width 0.08s linear;
  }

  /* Primary Hero Record Dock */
  .dock {
    margin-top: auto;
    display: flex;
    gap: 8px;
  }
  .rec-cta {
    flex: 1;
    height: 46px;
    border-radius: 12px;
    border: none;
    background: #FFFFFF;
    color: #09090B;
    font-size: 14px; font-weight: 700;
    letter-spacing: -0.2px;
    cursor: pointer;
    display: flex; align-items: center; justify-content: center; gap: 9px;
    box-shadow: 0 8px 24px rgba(255, 255, 255, 0.14);
    transition: transform 0.1s ease, background 0.15s ease;
  }
  .rec-cta:hover { background: #E4E4E7; }
  .rec-cta:active { transform: scale(0.985); }
  .rec-cta.recording {
    background: var(--danger);
    color: #FFFFFF;
    box-shadow: 0 8px 24px var(--danger-glow);
  }
  .rec-cta:disabled { opacity: 0.5; cursor: wait; }
  .rec-dot {
    width: 10px; height: 10px; border-radius: 50%; background: var(--danger);
  }
  .rec-cta.recording .rec-dot {
    border-radius: 2px; background: #FFFFFF;
  }
  .pause-cta {
    width: 50px; height: 46px;
    border-radius: 12px;
    background: var(--card);
    border: 1px solid var(--border-strong);
    color: var(--text);
    font-size: 13px; font-weight: 700;
    cursor: pointer;
    display: none;
    align-items: center; justify-content: center;
  }
  .pause-cta:hover { background: var(--card-hover); }

  /* Slide-Over Modals (Settings, Phone QR, Post-Studio) */
  .modal-backdrop {
    position: fixed; inset: 0;
    background: rgba(5, 5, 8, 0.78);
    backdrop-filter: blur(12px);
    display: none;
    align-items: center; justify-content: center;
    padding: 16px;
    z-index: 50;
  }
  .modal-backdrop.open { display: flex; }
  .modal {
    width: 100%; max-height: 94vh;
    overflow-y: auto;
    background: var(--surface);
    border: 1px solid var(--border-strong);
    border-radius: 16px;
    padding: 18px;
    box-shadow: 0 24px 48px rgba(0,0,0,0.65);
    display: flex; flex-direction: column; gap: 12px;
  }
  .modal-hdr {
    display: flex; justify-content: space-between; align-items: center;
  }
  .modal-title { font-size: 15px; font-weight: 700; }
  .close-x {
    background: var(--card); border: 1px solid var(--border);
    color: var(--text-sec); width: 28px; height: 28px;
    border-radius: 7px; cursor: pointer; font-weight: 700;
  }
  .close-x:hover { color: var(--text); }
  .group-label {
    font-size: 11px; font-weight: 700; color: var(--text-muted);
    text-transform: uppercase; letter-spacing: 0.6px; margin-bottom: 4px;
  }
  .check-grid {
    display: grid; grid-template-columns: 1fr 1fr; gap: 8px;
  }
  .chk-item {
    display: flex; align-items: center; gap: 8px;
    font-size: 12px; color: var(--text-sec); cursor: pointer;
    background: var(--card); padding: 8px 10px; border-radius: 8px;
    border: 1px solid var(--border);
  }
  .chk-item input { accent-color: var(--accent); width: 14px; height: 14px; }
  textarea {
    width: 100%; height: 92px;
    background: var(--bg); color: var(--text);
    border: 1px solid var(--border-strong); border-radius: 10px;
    padding: 10px; font-size: 12.5px; font-family: inherit; resize: none;
    outline: none;
  }
  .qr-box {
    display: flex; flex-direction: column; align-items: center; gap: 8px;
    background: var(--bg); padding: 14px; border-radius: 12px; border: 1px solid var(--border);
  }
  .qr-box img { width: 185px; height: 185px; border-radius: 8px; }
  .url-chip {
    font-family: ui-monospace, Consolas, monospace; font-size: 10.5px;
    color: var(--text-sec); background: var(--card); padding: 6px 10px;
    border-radius: 6px; width: 100%; text-align: center; user-select: all;
  }
</style>
</head>
<body>

  <!-- 1. TOP BAR -->
  <div class="topbar">
    <div class="brand">
      <div class="logo-mark">X</div>
      <div>
        <span class="brand-title">Xenoax Studio</span>
        <span class="brand-ver" id="verTxt">2.0</span>
      </div>
    </div>
    <div class="top-actions">
      <div class="pill-badge" id="licBadge" onclick="pywebview.api.open_upgrade()">30d Free</div>
      <button class="icon-btn" onclick="openPhoneModal()">📱 Phone</button>
      <button class="icon-btn" onclick="openSettings()">⚙</button>
    </div>
  </div>

  <!-- 2. CINEMA VIEWFINDER -->
  <div class="viewfinder-card">
    <img id="previewImg" alt="Live Preview">
    <div class="vf-placeholder" id="vfPlaceholder">Initializing studio preview...</div>
    <div class="vf-hud">
      <div class="hud-pill">
        <span class="dot" id="recDot"></span>
        <span class="clock-text" id="clockTxt">00:00:00</span>
      </div>
      <div class="hud-pill" id="statusTxt">Ready · F9</div>
    </div>
  </div>

  <!-- 3. HIGH-CONTRAST SCENE SWITCHER -->
  <div class="segmented">
    <button class="seg-btn active" id="sc_PIP" onclick="setScene('PIP')">Screen + Cam</button>
    <button class="seg-btn" id="sc_SCREEN_ONLY" onclick="setScene('SCREEN_ONLY')">Screen Only</button>
    <button class="seg-btn" id="sc_FULL_CAM" onclick="setScene('FULL_CAM')">Camera Only</button>
  </div>

  <!-- 4. SOURCE & AUDIO STRIP -->
  <div class="control-card">
    <div class="row-split">
      <select id="monSelect" onchange="pywebview.api.select_monitor(this.value)"></select>
      <button class="mic-toggle" id="micBtn" onclick="pywebview.api.toggle_mic()">🎙 Mic On</button>
    </div>
    <div class="vu-track"><div class="vu-fill" id="vuFill"></div></div>
  </div>

  <!-- 5. HERO RECORD BUTTON -->
  <div class="dock">
    <button class="rec-cta" id="recBtn" onclick="pywebview.api.toggle_record()">
      <span class="rec-dot"></span>
      <span id="recBtnLbl">Start Recording</span>
    </button>
    <button class="pause-cta" id="pauseBtn" onclick="pywebview.api.toggle_pause()">❚❚</button>
  </div>

  <!-- SETTINGS MODAL -->
  <div class="modal-backdrop" id="settingsModal">
    <div class="modal">
      <div class="modal-hdr">
        <span class="modal-title">Studio Settings</span>
        <button class="close-x" onclick="closeModal('settingsModal')">✕</button>
      </div>

      <div>
        <div class="group-label">Microphone & Camera</div>
        <div class="row-split" style="margin-bottom:6px;">
          <select id="micSelect" onchange="pywebview.api.select_mic(this.value)"></select>
        </div>
        <div class="row-split">
          <button class="icon-btn" style="flex:1;justify-content:center;" onclick="pywebview.api.switch_camera()">Switch Camera</button>
          <button class="icon-btn" style="flex:1;justify-content:center;" onclick="pywebview.api.reset_camera()">Reset Lens</button>
        </div>
      </div>

      <div>
        <div class="group-label">Camera Bubble & Frame Rate</div>
        <div class="row-split">
          <select id="shapeSelect" onchange="pywebview.api.set_pip_shape(this.value)">
            <option value="CIRCLE">Circle Bubble</option>
            <option value="ROUNDED">Rounded Card</option>
            <option value="RECT">Sharp Frame</option>
          </select>
          <select id="cornerSelect" onchange="pywebview.api.set_pip_corner(this.value)">
            <option value="BR">Bottom Right</option>
            <option value="BL">Bottom Left</option>
            <option value="TR">Top Right</option>
            <option value="TL">Top Left</option>
          </select>
          <select id="fpsSelect" onchange="pywebview.api.set_fps(this.value)">
            <option value="30">30 FPS</option>
            <option value="60">60 FPS</option>
          </select>
        </div>
      </div>

      <div>
        <div class="group-label">Studio Preferences</div>
        <div class="check-grid">
          <label class="chk-item"><input type="checkbox" id="chkCaptions" checked onchange="syncPrefs()"> Karaoke Captions</label>
          <label class="chk-item"><input type="checkbox" id="chkTaskbar" checked onchange="syncPrefs()"> Hide Taskbar</label>
          <label class="chk-item"><input type="checkbox" id="chkCursor" checked onchange="syncPrefs()"> Cursor Ripples</label>
          <label class="chk-item"><input type="checkbox" id="chkBadge" checked onchange="syncPrefs()"> Corner Badge</label>
          <label class="chk-item"><input type="checkbox" id="chkShowApp" onchange="syncPrefs()"> Visible in Screenshots</label>
          <label class="chk-item"><input type="checkbox" id="chkSilence" onchange="syncPrefs()"> 8s Silence Auto-Stop</label>
        </div>
      </div>

      <div class="row-split">
        <button class="icon-btn" style="flex:1;justify-content:center;" onclick="pywebview.api.check_updates()">Check for Updates</button>
        <button class="icon-btn" style="flex:1;justify-content:center;color:#93C5FD;" onclick="pywebview.api.open_website()">xenoax.com ↗</button>
      </div>
    </div>
  </div>

  <!-- PHONE QR MODAL -->
  <div class="modal-backdrop" id="phoneModal">
    <div class="modal">
      <div class="modal-hdr">
        <span class="modal-title">📱 Phone Remote & Teleprompter</span>
        <button class="close-x" onclick="closeModal('phoneModal')">✕</button>
      </div>
      <div class="qr-box">
        <img id="qrImg" alt="Scan QR Code">
        <div class="url-chip" id="qrUrl">Starting Wi-Fi link...</div>
        <div style="font-size:11.5px;color:#86EFAC;font-weight:600;" id="phoneCountTxt">Scan with your phone camera on the same Wi-Fi</div>
      </div>
      <div>
        <div class="group-label">Live Teleprompter Script</div>
        <textarea id="prompterInput" placeholder="Paste talking points here to read comfortably on your phone..."></textarea>
      </div>
      <button class="rec-cta" style="height:38px;font-size:12.5px;" onclick="syncPrompter()">Sync Script to Phone</button>
    </div>
  </div>

  <!-- EXPORT PROGRESS MODAL -->
  <div class="modal-backdrop" id="exportModal">
    <div class="modal" style="text-align:center;padding:26px 20px;">
      <div class="modal-title" id="expStage">Rendering Master MP4...</div>
      <div class="vu-track" style="height:8px;margin-top:8px;">
        <div class="vu-fill" id="expBar" style="width:10%;"></div>
      </div>
      <div style="font-size:12px;color:var(--text-sec);" id="expPct">10%</div>
    </div>
  </div>

<script>
  function setScene(mode) {
    ['PIP', 'SCREEN_ONLY', 'FULL_CAM'].forEach(m => {
      document.getElementById('sc_' + m).classList.toggle('active', m === mode);
    });
    pywebview.api.set_scene(mode);
  }

  function openSettings() { document.getElementById('settingsModal').classList.add('open'); }
  function closeModal(id) { document.getElementById(id).classList.remove('open'); }

  async function openPhoneModal() {
    document.getElementById('phoneModal').classList.add('open');
    const info = await pywebview.api.get_phone_qr();
    if (info) {
      document.getElementById('qrImg').src = 'data:image/png;base64,' + info.qr_b64;
      document.getElementById('qrUrl').textContent = info.url;
    }
  }

  function syncPrompter() {
    const txt = document.getElementById('prompterInput').value;
    pywebview.api.set_prompter_text(txt);
  }

  function syncPrefs() {
    pywebview.api.update_prefs({
      captions: document.getElementById('chkCaptions').checked,
      hide_taskbar: document.getElementById('chkTaskbar').checked,
      cursor_fx: document.getElementById('chkCursor').checked,
      watermark: document.getElementById('chkBadge').checked,
      show_app: document.getElementById('chkShowApp').checked,
      silence_stop: document.getElementById('chkSilence').checked,
    });
  }

  // Called from Python
  window.applyInitData = function(d) {
    document.getElementById('verTxt').textContent = 'v' + d.version;
    const badge = document.getElementById('licBadge');
    badge.textContent = d.badge_text;
    badge.classList.toggle('pro', d.is_pro);

    const monSel = document.getElementById('monSelect');
    monSel.innerHTML = '';
    d.monitors.forEach(m => {
      const opt = document.createElement('option');
      opt.value = m; opt.textContent = m;
      monSel.appendChild(opt);
    });

    const micSel = document.getElementById('micSelect');
    micSel.innerHTML = '';
    d.mics.forEach(m => {
      const opt = document.createElement('option');
      opt.value = m; opt.textContent = m;
      micSel.appendChild(opt);
    });
  };

  window.pushLiveFrame = function(b64, state) {
    const img = document.getElementById('previewImg');
    if (b64) {
      img.src = 'data:image/jpeg;base64,' + b64;
      img.style.display = 'block';
      document.getElementById('vfPlaceholder').style.display = 'none';
    }
    document.getElementById('clockTxt').textContent = state.clock;
    document.getElementById('statusTxt').textContent = state.status;
    document.getElementById('vuFill').style.width = state.vu_pct + '%';

    const dot = document.getElementById('recDot');
    const recBtn = document.getElementById('recBtn');
    const recLbl = document.getElementById('recBtnLbl');
    const pauseBtn = document.getElementById('pauseBtn');

    dot.classList.toggle('rec', state.is_recording && !state.is_paused);
    recBtn.classList.toggle('recording', state.is_recording);
    recLbl.textContent = state.is_recording ? 'Stop & Save' : 'Start Recording';
    pauseBtn.style.display = state.is_recording ? 'flex' : 'none';
    pauseBtn.textContent = state.is_paused ? '▶' : '❚❚';

    const micBtn = document.getElementById('micBtn');
    micBtn.textContent = state.mic_on ? '🎙 Mic On' : '🔇 Muted';
    micBtn.classList.toggle('muted', !state.mic_on);

    ['PIP', 'SCREEN_ONLY', 'FULL_CAM'].forEach(m => {
      document.getElementById('sc_' + m).classList.toggle('active', m === state.scene);
    });

    if (state.phones > 0) {
      document.getElementById('phoneCountTxt').textContent = '● ' + state.phones + ' phone connected live';
    }
  };

  window.updateExportProgress = function(open, stage, pct) {
    const m = document.getElementById('exportModal');
    m.classList.toggle('open', open);
    if (open) {
      document.getElementById('expStage').textContent = stage;
      document.getElementById('expBar').style.width = pct + '%';
      document.getElementById('expPct').textContent = pct + '%';
    }
  };

  window.addEventListener('pywebviewready', () => {
    pywebview.api.ui_ready();
  });
</script>
</body>
</html>
"""


class StudioBridgeAPI:
    """JS <-> Python Bridge exposed to pywebview."""

    def __init__(self, controller):
        self._c = controller

    def ui_ready(self):
        self._c.on_ui_ready()

    def set_scene(self, mode: str):
        self._c.set_scene(mode)

    def toggle_mic(self):
        self._c.toggle_mic()

    def toggle_record(self):
        self._c.toggle_recording()

    def toggle_pause(self):
        self._c.toggle_pause()

    def select_monitor(self, label: str):
        self._c.select_monitor(label)

    def select_mic(self, label: str):
        self._c.select_mic(label)

    def switch_camera(self):
        self._c.camera_mgr.switch_local_camera()

    def reset_camera(self):
        self._c.camera_mgr.reset_camera()

    def set_pip_shape(self, shape: str):
        self._c.camera_mgr.set_pip_style(shape=shape)

    def set_pip_corner(self, corner: str):
        self._c.camera_mgr.set_pip_style(corner=corner)

    def set_fps(self, fps_str: str):
        self._c.screen_rec.target_fps = 60 if "60" in str(fps_str) else 30

    def update_prefs(self, prefs: dict):
        self._c.update_prefs(prefs)

    def get_phone_qr(self):
        return self._c.get_phone_qr_payload()

    def set_prompter_text(self, txt: str):
        self._c.mobile_srv.prompter_text = str(txt or "").strip()

    def open_upgrade(self):
        webbrowser.open(PAYFAST_SUBSCRIBE_URL)

    def open_website(self):
        webbrowser.open(PRODUCT_LANDING_URL)

    def check_updates(self):
        self._c.check_updates()


class XenoaxWebViewStudio:
    """Modern Edge WebView2 Desktop Controller for Xenoax Studio v2.0."""

    def __init__(self):
        self.work_dir = get_appdata_dir()
        self.logo_path = resolve_asset_path("xenoax_logo.png")
        self.temp_video = os.path.join(self.work_dir, "xenoax_temp_video.mp4")
        self.temp_audio = os.path.join(self.work_dir, "xenoax_temp_audio.wav")
        self.temp_mic = os.path.join(self.work_dir, "xenoax_temp_mic.wav")
        self.temp_post_vo = os.path.join(self.work_dir, "xenoax_temp_post_vo.wav")

        self.speaker_ctrl = WindowsWasapiSpeakerController()
        self.audio_eng = StudioAudioEngine(self.speaker_ctrl)
        self.camera_mgr = StudioCameraManager()
        self.screen_rec = StudioScreenRecorder(self.logo_path)
        self.stt_worker = SpeechTranscriptionWorker()
        self.mobile_srv = MobileCompanionServer(
            self.camera_mgr,
            command_callback=self._on_mobile_cmd,
            state_provider=self._get_mobile_state,
        )

        self.monitors_list = list_capture_monitors()
        self.mics_list = StudioAudioEngine.list_input_microphones()

        self.is_recording = False
        self.is_paused = False
        self.pause_start_time = None
        self.pause_lock = threading.Lock()
        self.sync_clock = None
        self.recorded_duration_secs = 1.0
        self.target_save_path = None
        self.camera_mode = "PIP"
        self.camera_used_in_session = True
        self.mic_enabled = True

        # Preferences (Notice: show_app defaults to True while testing so you can take screenshots!)
        self.pref_captions = True
        self.pref_hide_taskbar = True
        self.pref_cursor_fx = True
        self.pref_watermark = True
        self.pref_show_app = True
        self.pref_silence_stop = False

        self._alive = True
        self._elapsed_str = "00:00:00"
        self._status_str = "Ready · F9"
        self._f7 = self._f9 = self._f10 = False
        self.video_thread = self.audio_thread = self.mic_thread = None
        self.window = None

    def launch(self) -> None:
        api = StudioBridgeAPI(self)
        self.window = webview.create_window(
            f"Xenoax Studio {APP_VERSION}",
            html=STUDIO_HTML,
            js_api=api,
            width=485,
            height=615,
            resizable=False,
            on_top=True,
            background_color="#09090B",
        )
        self.window.events.closed += self._on_closed
        self.camera_mgr.start()
        webview.start(debug=False)

    def on_ui_ready(self) -> None:
        import json

        lic = get_license_status_info()
        if is_admin_logged_in():
            badge_txt, is_pro = "Creator", True
        elif lic["active"] and lic["mode"] == "trial":
            badge_txt, is_pro = f"Trial · {lic['days_left']}d left", False
        elif lic["active"]:
            badge_txt, is_pro = "Pro Active", True
        else:
            badge_txt, is_pro = f"{TRIAL_DAYS}d Free", False

        payload = {
            "version": APP_VERSION,
            "badge_text": badge_txt,
            "is_pro": is_pro,
            "monitors": [m["label"] for m in self.monitors_list],
            "mics": [m["label"] for m in self.mics_list],
        }
        self.window.evaluate_js(f"window.applyInitData({json.dumps(payload)});")
        self._apply_window_capture_affinity()
        threading.Thread(target=self._live_stream_loop, daemon=True).start()

    def _apply_window_capture_affinity(self) -> None:
        """Applies Windows Ghost Mode only when 'Visible in Screenshots' is unchecked."""
        try:
            hwnd = ctypes.windll.user32.FindWindowW(None, f"Xenoax Studio {APP_VERSION}")
            if hwnd:
                flag = 0x00000000 if self.pref_show_app else 0x00000011
                ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, flag)
        except Exception:
            pass

    def update_prefs(self, prefs: dict) -> None:
        self.pref_captions = bool(prefs.get("captions", True))
        self.pref_hide_taskbar = bool(prefs.get("hide_taskbar", True))
        self.pref_cursor_fx = bool(prefs.get("cursor_fx", True))
        self.pref_watermark = bool(prefs.get("watermark", True))
        self.pref_show_app = bool(prefs.get("show_app", False))
        self.pref_silence_stop = bool(prefs.get("silence_stop", False))
        self._apply_window_capture_affinity()

    def set_scene(self, mode: str) -> None:
        if mode not in ("PIP", "SCREEN_ONLY", "FULL_CAM"):
            return
        self.camera_mode = mode
        if self.is_recording and mode != "SCREEN_ONLY":
            self.camera_used_in_session = True
        self.mic_enabled = False if mode == "SCREEN_ONLY" else True
        if self.mic_enabled:
            self.audio_eng.mic_ever_active = True

    def toggle_mic(self) -> None:
        self.mic_enabled = not self.mic_enabled
        if self.mic_enabled:
            self.audio_eng.mic_ever_active = True
            if self.is_recording and not self.is_paused:
                self.speaker_ctrl.set_speakers_ducked_to_25pct(True, immediate=True)
        elif self.is_recording:
            self.speaker_ctrl.set_speakers_ducked_to_25pct(False, immediate=False)

    def select_monitor(self, label: str) -> None:
        for m in self.monitors_list:
            if m["label"] == label:
                self.screen_rec.monitor_index = m["index"]
                break

    def select_mic(self, label: str) -> None:
        for m in self.mics_list:
            if m["label"] == label:
                self.audio_eng.selected_mic_index = m["index"]
                break

    def get_phone_qr_payload(self) -> dict:
        import io

        url = self.mobile_srv.start()
        pil = self.mobile_srv.generate_qr_pil_image(210)
        buf = io.BytesIO()
        pil.save(buf, format="PNG")
        return {"url": url, "qr_b64": base64.b64encode(buf.getvalue()).decode("ascii")}

    def check_updates(self) -> None:
        self._status_str = "Checking xenoax.com..."

        def _done(res: dict):
            if res["has_update"]:
                webbrowser.open(res["download_url"])
                self._status_str = f"Update v{res['latest_version']} opened"
            else:
                self._status_str = f"Up to date (v{APP_VERSION})"

        check_for_updates_async(_done)

    def _on_mobile_cmd(self, action: str, value: str) -> None:
        if action == "toggle_record":
            threading.Thread(target=self.toggle_recording, daemon=True).start()
        elif action == "toggle_pause" and self.is_recording:
            self.toggle_pause()
        elif action == "toggle_mic":
            self.toggle_mic()
        elif action == "set_scene":
            self.set_scene(value)
        elif action == "cycle_pip_shape":
            nxt = {"CIRCLE": "ROUNDED", "ROUNDED": "RECT", "RECT": "CIRCLE"}.get(self.camera_mgr.pip_shape, "CIRCLE")
            self.camera_mgr.set_pip_style(shape=nxt)

    def _get_mobile_state(self) -> dict:
        return {
            "is_recording": self.is_recording,
            "is_paused": self.is_paused,
            "mic_enabled": self.mic_enabled,
            "camera_mode": self.camera_mode,
            "pip_shape": self.camera_mgr.pip_shape,
            "pip_corner": self.camera_mgr.pip_corner,
            "elapsed": self._elapsed_str,
        }

    def _capture_snapshot(self) -> dict:
        return {
            "is_recording": self.is_recording,
            "is_paused": self.is_paused,
            "sync_clock": self.sync_clock,
            "camera_mode": self.camera_mode,
            "mic_enabled": self.mic_enabled,
            "hide_taskbar": self.pref_hide_taskbar,
            "cursor_fx": self.pref_cursor_fx,
            "watermark": self.pref_watermark,
        }

    def _ask_save_mp4_path(self) -> str:
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.asksaveasfilename(
            parent=root,
            title="Save Master MP4 Recording",
            defaultextension=".mp4",
            filetypes=[("MP4 Video", "*.mp4")],
            initialfile="Xenoax_Studio.mp4",
        )
        root.destroy()
        return path or ""

    def toggle_recording(self) -> None:
        if not self.is_recording:
            save_path = self._ask_save_mp4_path()
            if not save_path:
                return
            self.target_save_path = save_path
            for count in (3, 2, 1):
                self._status_str = f"Starting in {count}..."
                time.sleep(0.75)
            self._start_recording()
        else:
            self._stop_recording()

    def _start_recording(self) -> None:
        # Automatically hide recorder from captured video unless user explicitly ticked 'Visible in Screenshots'
        self._apply_window_capture_affinity()
        self.is_recording = True
        self.is_paused = False
        self.pause_start_time = None
        self.sync_clock = None
        self.recorded_duration_secs = 1.0
        self.audio_eng.has_audio = self.audio_eng.has_mic = False
        self.audio_eng.mic_ever_active = self.mic_enabled
        self.camera_used_in_session = self.camera_mode != "SCREEN_ONLY"

        now = time.perf_counter()
        self.audio_eng.last_audio_activity = self.screen_rec.last_video_activity = now
        self.speaker_ctrl.set_speakers_ducked_to_25pct(self.mic_enabled, immediate=True)
        self.stt_worker.reset()

        barrier = threading.Barrier(3, timeout=5.0)

        def _set_clock(ts):
            self.sync_clock = ts
            self.audio_eng.last_audio_activity = ts

        self.video_thread = threading.Thread(
            target=self.screen_rec.record_loop,
            args=(self.temp_video, self.camera_mgr, self._capture_snapshot, _set_clock, barrier),
            daemon=True,
        )
        self.audio_thread = threading.Thread(
            target=self.audio_eng.record_system_audio,
            args=(self.temp_audio, self._capture_snapshot, barrier),
            daemon=True,
        )
        self.mic_thread = threading.Thread(
            target=self.audio_eng.record_mic_audio,
            args=(self.temp_mic, self._capture_snapshot, self.stt_worker.speech_queue, barrier),
            daemon=True,
        )
        self.video_thread.start()
        self.audio_thread.start()
        self.mic_thread.start()
        self.stt_worker.start(lambda: self.is_recording)

    def toggle_pause(self) -> None:
        if not self.is_recording or self.sync_clock is None:
            return
        with self.pause_lock:
            now = time.perf_counter()
            if not self.is_paused:
                self.is_paused = True
                self.pause_start_time = now
                self.speaker_ctrl.set_speakers_ducked_to_25pct(False, immediate=False)
                self._status_str = "Paused · F10"
            else:
                self.sync_clock += now - self.pause_start_time
                self.audio_eng.last_audio_activity = now
                self.is_paused = False
                self.pause_start_time = None
                if self.mic_enabled:
                    self.speaker_ctrl.set_speakers_ducked_to_25pct(True, immediate=True)

    def _stop_recording(self) -> None:
        if not self.is_recording:
            return
        with self.pause_lock:
            now = time.perf_counter()
            if self.is_paused and self.pause_start_time and self.sync_clock:
                self.sync_clock += now - self.pause_start_time
            self.is_recording = False
            self.is_paused = False

        self.speaker_ctrl.set_speakers_ducked_to_25pct(False, immediate=True)
        self._status_str = "Finalizing..."

        for t in (self.video_thread, self.audio_thread, self.mic_thread):
            if t is not None:
                t.join(timeout=5.0)
        self.stt_worker.join(timeout=5.0)

        save_path = self.target_save_path
        segs = self.stt_worker.get_segments_copy()

        def _push_prog(open_flag: bool, stage: str, pct: int):
            import json
            try:
                self.window.evaluate_js(
                    f"window.updateExportProgress({'true' if open_flag else 'false'}, {json.dumps(stage)}, {int(pct)});"
                )
            except Exception:
                pass

        _push_prog(True, "Preparing master audio & captions...", 12)
        try:
            sys_ok = self.audio_eng.has_audio and os.path.exists(self.temp_audio) and self.camera_mode != "FULL_CAM"
            mic_ok = self.audio_eng.has_mic and self.audio_eng.mic_ever_active and os.path.exists(self.temp_mic)
            words = build_word_timeline_from_segments(segs) if (mic_ok and self.pref_captions) else []

            if self.pref_captions and words:
                render_karaoke_captions_into_video(
                    self.temp_video,
                    words,
                    self.work_dir,
                    self.screen_rec.video_encoder_args,
                    progress_cb=lambda p: _push_prog(True, "Rendering Karaoke Captions...", max(15, p)),
                )

            _push_prog(True, "Muxing 320kbps Master MP4...", 94)
            export_final_mp4(self.temp_video, self.temp_audio, self.temp_mic, sys_ok, mic_ok, save_path)
            _push_prog(True, "Saved!", 100)
            time.sleep(0.35)
        finally:
            _push_prog(False, "", 0)
            for f in (self.temp_video, self.temp_audio, self.temp_mic, self.temp_post_vo):
                if os.path.exists(f):
                    try:
                        os.remove(f)
                    except Exception:
                        pass

        self._elapsed_str = "00:00:00"
        self._status_str = "Saved MP4 · Ready"

    def _live_stream_loop(self) -> None:
        import json

        while self._alive:
            try:
                # Poll global F7 / F9 / F10 hotkeys
                u32 = ctypes.windll.user32
                f7 = bool(u32.GetAsyncKeyState(0x76) & 0x8000)
                f9 = bool(u32.GetAsyncKeyState(0x78) & 0x8000)
                f10 = bool(u32.GetAsyncKeyState(0x79) & 0x8000)
                if f7 and not self._f7:
                    self.toggle_mic()
                self._f7 = f7
                if f9 and not self._f9:
                    threading.Thread(target=self.toggle_recording, daemon=True).start()
                self._f9 = f9
                if f10 and not self._f10 and self.is_recording:
                    self.toggle_pause()
                self._f10 = f10

                # Update elapsed timer & 8s silence auto-stop
                if self.is_recording and not self.is_paused and self.sync_clock is not None:
                    now = time.perf_counter()
                    el_f = now - self.sync_clock
                    self.recorded_duration_secs = max(1.0, el_f)
                    hrs, rem = divmod(int(el_f), 3600)
                    mins, secs = divmod(rem, 60)
                    self._elapsed_str = f"{hrs:02d}:{mins:02d}:{secs:02d}"
                    self._status_str = "Recording · F9 Stop"
                    if self.pref_silence_stop and el_f > 5.0 and (now - self.audio_eng.last_audio_activity) >= 8.0:
                        threading.Thread(target=self._stop_recording, daemon=True).start()
                elif not self.is_recording and "Starting" not in self._status_str and "Saved" not in self._status_str:
                    self._status_str = "Ready · F9" if self.mic_enabled else "Muted · F9"

                # Build crisp 16:9 preview frame
                mw, mh = 450, 232
                if self.camera_mode == "SCREEN_ONLY":
                    bgr = self.screen_rec.grab_live_thumbnail(mw, mh, self.is_recording, self.pref_hide_taskbar)
                elif self.camera_mode == "PIP":
                    bgr = self.screen_rec.grab_live_thumbnail(mw, mh, self.is_recording, self.pref_hide_taskbar)
                    cam_img = self.camera_mgr.get_latest_frame()
                    if cam_img is not None:
                        bgr = self.camera_mgr.overlay_pip_on_canvas(bgr.copy(), cam_img)
                else:
                    cam_img = self.camera_mgr.get_latest_frame()
                    if cam_img is not None:
                        bgr = cv2.resize(cam_img, (mw, mh), interpolation=cv2.INTER_LINEAR)
                    else:
                        bgr = np.full((mh, mw, 3), (18, 19, 25), dtype=np.uint8)

                ok_jpg, jpg_buf = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                b64_str = base64.b64encode(jpg_buf).decode("ascii") if ok_jpg else ""

                vu = 0
                if self.is_recording and not self.is_paused:
                    raw = self.audio_eng.current_mic_rms / 3000.0 if self.mic_enabled else self.audio_eng.current_sys_rms / 4500.0
                    vu = min(100, int(raw * 100))

                state_obj = {
                    "clock": self._elapsed_str,
                    "status": self._status_str,
                    "vu_pct": vu,
                    "is_recording": self.is_recording,
                    "is_paused": self.is_paused,
                    "mic_on": self.mic_enabled,
                    "scene": self.camera_mode,
                    "phones": self.mobile_srv.connected_count,
                }
                self.window.evaluate_js(f"window.pushLiveFrame('{b64_str}', {json.dumps(state_obj)});")
            except Exception:
                pass
            time.sleep(0.06)

    def _on_closed(self) -> None:
        self._alive = False
        self.mobile_srv.stop()
        self.speaker_ctrl.shutdown()
        self.camera_mgr.stop()