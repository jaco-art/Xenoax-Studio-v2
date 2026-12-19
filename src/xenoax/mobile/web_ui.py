"""Embedded Glass-Obsidian Mobile Web App (Stream-Deck, Teleprompter & Wireless HD Camera)."""


def build_mobile_companion_html(session_token: str, app_version: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">
<title>Xenoax Mobile Deck v{app_version}</title>
<style>
  :root {{
    --bg: #050608;
    --card: #0C0F17;
    --card2: #131824;
    --blue: #2563EB;
    --blue-bright: #3B82F6;
    --border: #1E293B;
    --text: #FFFFFF;
    --dim: #94A3B8;
    --red: #DC2626;
    --green: #16A34A;
  }}
  * {{ box-sizing: border-box; -webkit-tap-highlight-color: transparent; }}
  body {{
    margin: 0; padding: 12px; background: var(--bg); color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  }}
  .header {{
    display: flex; justify-content: space-between; align-items: center;
    padding: 10px 14px; background: var(--card); border: 1px solid var(--blue);
    border-radius: 14px; margin-bottom: 10px;
  }}
  .brand {{ font-weight: 800; font-size: 15px; letter-spacing: 0.5px; }}
  .brand span {{ color: var(--blue-bright); }}
  .badge {{
    font-size: 11px; font-weight: 700; padding: 4px 10px; border-radius: 99px;
    background: var(--card2); border: 1px solid var(--border);
  }}
  .badge.rec {{ background: rgba(220,38,38,0.22); border-color: var(--red); color: #FCA5A5; }}
  .timer-card {{
    background: var(--card); border: 1px solid var(--border); border-radius: 14px;
    padding: 12px; text-align: center; margin-bottom: 10px;
  }}
  .clock {{ font-family: ui-monospace, Consolas, monospace; font-size: 30px; font-weight: 800; }}
  .sub-status {{ font-size: 12px; color: var(--dim); margin-top: 4px; font-weight: 600; }}
  .grid-2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 10px; }}
  .grid-3 {{ display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 8px; margin-bottom: 10px; }}
  button {{
    background: var(--card2); color: var(--text); border: 1px solid var(--border);
    border-radius: 12px; padding: 13px 8px; font-size: 13px; font-weight: 700;
    cursor: pointer; transition: transform 0.08s ease, background 0.15s;
  }}
  button:active {{ transform: scale(0.97); }}
  button.primary {{ background: #FFFFFF; color: #050608; border: none; font-size: 15px; padding: 15px; }}
  button.stop {{ background: var(--red); color: #FFFFFF; border: none; font-size: 15px; padding: 15px; }}
  button.active {{ background: var(--blue); border-color: var(--blue-bright); color: #FFFFFF; }}
  .prompter-card {{
    background: var(--card); border: 1px solid var(--border); border-radius: 14px;
    padding: 12px; margin-bottom: 10px;
  }}
  .section-lbl {{ font-size: 11px; font-weight: 800; color: var(--blue-bright); margin-bottom: 8px; letter-spacing: 0.6px; }}
  #prompterBox {{
    width: 100%; height: 135px; overflow-y: auto; background: #050608;
    border: 1px solid var(--border); border-radius: 10px; padding: 12px;
    font-size: 20px; line-height: 1.5; font-weight: 700; color: #F8FAFC;
  }}
  .cam-card {{
    background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 12px;
  }}
  video {{
    width: 100%; max-height: 180px; border-radius: 10px; background: #000;
    display: none; object-fit: cover; margin-top: 8px; border: 1px solid var(--blue);
  }}
  .hint {{ font-size: 11px; color: var(--dim); margin-top: 6px; line-height: 1.4; }}
</style>
</head>
<body>

<div class="header">
  <div class="brand">XENOAX <span>MOBILE DECK</span></div>
  <div id="connBadge" class="badge">CONNECTED</div>
</div>

<div class="timer-card">
  <div id="clockTxt" class="clock">00:00:00</div>
  <div id="subTxt" class="sub-status">READY ON DESKTOP</div>
</div>

<div class="grid-2">
  <button id="recBtn" class="primary" onclick="sendCmd('toggle_record')">● START REC</button>
  <button id="pauseBtn" onclick="sendCmd('toggle_pause')">❚❚ PAUSE</button>
</div>

<div class="grid-2">
  <button id="micBtn" class="active" onclick="sendCmd('toggle_mic')">🎙 MIC: ON</button>
  <button id="shapeBtn" onclick="sendCmd('cycle_pip_shape')">◯ PIP SHAPE</button>
</div>

<div class="section-lbl">SCENE SWITCHER</div>
<div class="grid-3">
  <button id="scScreen" onclick="sendCmd('set_scene', 'SCREEN_ONLY')">SCREEN</button>
  <button id="scPip" class="active" onclick="sendCmd('set_scene', 'PIP')">SCR + CAM</button>
  <button id="scCam" onclick="sendCmd('set_scene', 'FULL_CAM')">CAM ONLY</button>
</div>

<div class="prompter-card">
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
    <div class="section-lbl" style="margin:0;">LIVE TELEPROMPTER (LOOK AT LENS)</div>
    <button style="padding:5px 10px;font-size:11px;" onclick="toggleAutoScroll()" id="scrollBtn">▶ AUTO-SCROLL</button>
  </div>
  <div id="prompterBox" contenteditable="true">Type or sync your script on PC — hold your phone right by your monitor or stream your phone camera below!</div>
</div>

<div class="cam-card">
  <div class="section-lbl">WIRELESS PHONE HD WEBCAM</div>
  <div class="grid-2" style="margin-bottom:0;">
    <button id="camToggleBtn" onclick="togglePhoneCam()">📷 STREAM CAMERA</button>
    <button onclick="flipFacing()">🔄 FLIP LENS</button>
  </div>
  <video id="camPreview" autoplay playsinline muted></video>
  <canvas id="camCanvas" style="display:none;"></canvas>
  <div id="camHint" class="hint">Streams live Wi-Fi video straight into Xenoax Studio PiP / Full-Cam on your PC.</div>
</div>

<script>
const TOKEN = "{session_token}";
let ws = null;
let camStream = null;
let camTimer = null;
let facingMode = "user";
let scrollTimer = null;

function connectWS() {{
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  ws = new WebSocket(proto + "//" + location.host + "/ws?token=" + TOKEN);
  ws.onopen = () => {{
    document.getElementById("connBadge").textContent = "LIVE LINK";
  }};
  ws.onmessage = (ev) => {{
    try {{
      const st = JSON.parse(ev.data);
      if (st.type === "state") updateUI(st);
    }} catch (e) {{}}
  }};
  ws.onclose = () => {{
    document.getElementById("connBadge").textContent = "RECONNECTING...";
    setTimeout(connectWS, 1500);
  }};
}}

function updateUI(st) {{
  document.getElementById("clockTxt").textContent = st.elapsed || "00:00:00";
  const badge = document.getElementById("connBadge");
  const recBtn = document.getElementById("recBtn");
  if (st.is_recording) {{
    badge.textContent = st.is_paused ? "PAUSED" : "● ON AIR";
    badge.className = "badge rec";
    recBtn.textContent = "■ STOP & SAVE";
    recBtn.className = "stop";
  }} else {{
    badge.textContent = "LIVE LINK";
    badge.className = "badge";
    recBtn.textContent = "● START REC";
    recBtn.className = "primary";
  }}
  document.getElementById("pauseBtn").textContent = st.is_paused ? "▶ RESUME" : "❚❚ PAUSE";
  const micBtn = document.getElementById("micBtn");
  micBtn.textContent = st.mic_enabled ? "🎙 MIC: ON" : "🔇 MIC: OFF";
  micBtn.className = st.mic_enabled ? "active" : "";
  document.getElementById("subTxt").textContent =
    "SCENE: " + st.camera_mode + "  •  PIP: " + st.pip_shape + " (" + st.pip_corner + ")";

  document.getElementById("scScreen").className = st.camera_mode === "SCREEN_ONLY" ? "active" : "";
  document.getElementById("scPip").className = st.camera_mode === "PIP" ? "active" : "";
  document.getElementById("scCam").className = st.camera_mode === "FULL_CAM" ? "active" : "";

  if (st.prompter_text && document.activeElement.id !== "prompterBox") {{
    document.getElementById("prompterBox").textContent = st.prompter_text;
  }}
}}

async function sendCmd(action, value="") {{
  try {{
    await fetch("/api/cmd?token=" + TOKEN, {{
      method: "POST",
      headers: {{"Content-Type": "application/json"}},
      body: JSON.stringify({{action, value}})
    }});
  }} catch (e) {{}}
}}

function toggleAutoScroll() {{
  const box = document.getElementById("prompterBox");
  const btn = document.getElementById("scrollBtn");
  if (scrollTimer) {{
    clearInterval(scrollTimer); scrollTimer = null;
    btn.textContent = "▶ AUTO-SCROLL";
  }} else {{
    scrollTimer = setInterval(() => {{ box.scrollTop += 1; }}, 45);
    btn.textContent = "❚❚ STOP SCROLL";
  }}
}}

async function togglePhoneCam() {{
  if (camStream) {{
    stopPhoneCam();
    return;
  }}
  const hint = document.getElementById("camHint");
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {{
    hint.textContent = "Note: Mobile browsers require HTTPS for live camera access. Remote Deck & Teleprompter remain 100% active!";
    return;
  }}
  try {{
    camStream = await navigator.mediaDevices.getUserMedia({{
      video: {{ facingMode: facingMode, width: {{ ideal: 960 }}, height: {{ ideal: 540 }} }},
      audio: false
    }});
    const vid = document.getElementById("camPreview");
    vid.srcObject = camStream;
    vid.style.display = "block";
    document.getElementById("camToggleBtn").textContent = "⏹ STOP CAMERA";
    document.getElementById("camToggleBtn").className = "stop";
    hint.textContent = "Streaming live HD frames to Xenoax Studio on PC!";

    const canvas = document.getElementById("camCanvas");
    const ctx = canvas.getContext("2d");
    camTimer = setInterval(() => {{
      if (!ws || ws.readyState !== 1 || vid.videoWidth < 10) return;
      canvas.width = 640;
      canvas.height = Math.round(640 * (vid.videoHeight / vid.videoWidth)) || 360;
      ctx.drawImage(vid, 0, 0, canvas.width, canvas.height);
      canvas.toBlob((blob) => {{
        if (blob && ws && ws.readyState === 1) ws.send(blob);
      }}, "image/jpeg", 0.72);
    }}, 55);
  }} catch (err) {{
    hint.textContent = "Camera permission denied or HTTPS required: " + err.message;
  }}
}}

function stopPhoneCam() {{
  if (camTimer) {{ clearInterval(camTimer); camTimer = null; }}
  if (camStream) {{ camStream.getTracks().forEach(t => t.stop()); camStream = null; }}
  document.getElementById("camPreview").style.display = "none";
  const btn = document.getElementById("camToggleBtn");
  btn.textContent = "📷 STREAM CAMERA";
  btn.className = "";
}}

function flipFacing() {{
  facingMode = (facingMode === "user") ? "environment" : "user";
  if (camStream) {{ stopPhoneCam(); togglePhoneCam(); }}
}}

connectWS();
</script>
</body>
</html>"""