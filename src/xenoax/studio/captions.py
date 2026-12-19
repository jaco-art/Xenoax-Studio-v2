"""Karaoke Word-Highlight Captions (.ASS generator + High-Contrast Monochrome Pill Renderer)."""
import os
import subprocess
import cv2
import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from xenoax.studio.tts import estimate_word_timings


def group_words_into_phrases(words: list[dict], max_words: int = 5, gap_sec: float = 0.50) -> list[list[dict]]:
    groups, cur = [], []
    for w in words:
        if cur and (len(cur) >= max_words or (w["start"] - cur[-1]["end"]) > gap_sec):
            groups.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        groups.append(cur)
    return groups


def build_word_timeline_from_segments(segments: list[dict]) -> list[dict]:
    timeline = []
    for seg in sorted(segments, key=lambda s: s["start"]):
        timeline.extend(estimate_word_timings(seg["text"], seg["start"], seg["end"]))
    return timeline


def _fmt_ass_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int(round((sec - int(sec)) * 100))
    if cs >= 100:
        cs = 99
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def write_ass_karaoke_file(words: list[dict], ass_path: str, width: int = 1920, height: int = 1080) -> bool:
    """Writes a standard .ASS subtitle file with word-by-word active white/blue karaoke tags."""
    if not words:
        return False
    font_sz = max(34, int(width * 0.026))
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: XenoaxPill,Segoe UI,{font_sz},&H00FFFFFF,&H00CBD5E1,&H00080605,&HC80A0706,-1,0,0,0,100,100,1,0,3,14,0,2,40,40,48,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header.strip()]
    groups = group_words_into_phrases(words)
    for grp in groups:
        for active_idx, w_item in enumerate(grp):
            t0 = _fmt_ass_time(w_item["start"])
            t1 = _fmt_ass_time(
                grp[active_idx + 1]["start"] if active_idx + 1 < len(grp) else (w_item["end"] + 0.14)
            )
            parts = []
            for idx, tok in enumerate(grp):
                safe = str(tok["word"]).replace("{", "").replace("}", "")
                if idx == active_idx:
                    parts.append(r"{\c&H00EB6325&\b1}" + safe + r"{\c&H00FFFFFF&}")
                else:
                    parts.append(safe)
            lines.append(f"Dialogue: 0,{t0},{t1},XenoaxPill,,0,0,0,,{' '.join(parts)}")

    with open(ass_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return True


def _build_monochrome_caption_plate(grp: list[dict], active_w_idx: int, fw: int):
    font_px = max(22, min(38, int(fw * 0.019)))
    try:
        font = ImageFont.truetype("segoeuib.ttf", font_px)
    except Exception:
        font = ImageFont.load_default()
    dummy = ImageDraw.Draw(Image.new("RGBA", (16, 16)))
    word_gap = int(font_px * 0.55)
    word_widths = [(w["word"], max(10, int(dummy.textlength(w["word"], font=font)))) for w in grp]
    total_w = sum(w for _, w in word_widths) + word_gap * max(0, len(word_widths) - 1)
    box_w, box_h = min(fw - 80, total_w + 56), font_px + 28
    plate = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(plate)
    draw.rounded_rectangle(
        [0, 0, box_w - 1, box_h - 1],
        radius=box_h // 2,
        fill=(6, 7, 10, 245),
        outline=(37, 99, 235, 255),
        width=2,
    )
    tx = (box_w - total_w) // 2
    for i, (w_str, adv) in enumerate(word_widths):
        if i == active_w_idx:
            draw.rounded_rectangle([tx - 7, 6, tx + adv + 7, box_h - 6], radius=9, fill=(255, 255, 255, 255))
            draw.text((tx, 11), w_str, font=font, fill=(5, 6, 8, 255))
        else:
            draw.text((tx, 11), w_str, font=font, fill=(225, 230, 240, 255))
        tx += adv + word_gap
    rgba = np.array(plate)
    return cv2.cvtColor(rgba[:, :, :3], cv2.COLOR_RGB2BGR), rgba[:, :, 3] > 28


def render_karaoke_captions_into_video(
    temp_video_path: str,
    words: list[dict],
    work_dir: str,
    video_encoder_args: list[str],
    progress_cb=None,
) -> None:
    """Renders crisp pill karaoke captions onto temp_video_path with live 0..100% progress updates."""
    if not words or not os.path.exists(temp_video_path):
        return

    groups = group_words_into_phrases(words)
    cap_in = cv2.VideoCapture(temp_video_path)
    if not cap_in.isOpened():
        return

    fw = int(cap_in.get(cv2.CAP_PROP_FRAME_WIDTH))
    fh = int(cap_in.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap_in.get(cv2.CAP_PROP_FPS) or 30.0
    total_frames = max(1, int(cap_in.get(cv2.CAP_PROP_FRAME_COUNT)))

    plate_cache = {
        (g_i, w_i): _build_monochrome_caption_plate(grp, w_i, fw)
        for g_i, grp in enumerate(groups)
        for w_i in range(len(grp))
    }

    sub_vid = os.path.join(work_dir, "xenoax_temp_subtitled.mp4")
    cmd = (
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-y", "-f", "rawvideo", "-vcodec", "rawvideo",
            "-pix_fmt", "bgr24", "-s", f"{fw}x{fh}", "-r", str(int(round(fps))),
            "-i", "-", "-an",
        ]
        + video_encoder_args
        + ["-pix_fmt", "yuv420p", sub_vid]
    )
    pipe_out = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )

    f_idx = 0
    try:
        while True:
            ret, frame = cap_in.read()
            if not ret or frame is None:
                break
            cur_sec = float(f_idx) / fps
            for g_i, grp in enumerate(groups):
                if grp[0]["start"] - 0.04 <= cur_sec <= grp[-1]["end"] + 0.18:
                    w_i = max([0] + [i for i, w in enumerate(grp) if cur_sec >= w["start"] - 0.02])
                    plate_bgr, mask = plate_cache[(g_i, w_i)]
                    ph, pw = plate_bgr.shape[:2]
                    x1, y1 = max(10, (fw - pw) // 2), max(10, fh - 46 - ph)
                    if y1 + ph <= fh and x1 + pw <= fw:
                        roi = frame[y1:y1 + ph, x1:x1 + pw]
                        roi[mask] = plate_bgr[mask]
                    break
            pipe_out.stdin.write(memoryview(frame))
            f_idx += 1
            if progress_cb and (f_idx % 8 == 0 or f_idx == total_frames):
                progress_cb(min(92, int((f_idx / total_frames) * 90)))
    finally:
        cap_in.release()
        try:
            pipe_out.stdin.close()
            pipe_out.wait(timeout=10.0)
        except Exception:
            pass

    if os.path.exists(sub_vid) and os.path.getsize(sub_vid) > 1000:
        try:
            os.replace(sub_vid, temp_video_path)
        except Exception:
            pass