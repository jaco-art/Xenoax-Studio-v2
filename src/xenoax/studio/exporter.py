"""Final Master MP4 Muxer (48kHz 320kbps AAC + Highpass + Brickwall Limiter)."""
import os
import subprocess
import imageio_ffmpeg


def export_final_mp4(
    temp_video_path: str,
    temp_sys_wav: str,
    voice_wav: str,
    sys_ok: bool,
    mic_ok: bool,
    save_path: str,
) -> tuple[bool, str]:
    if not os.path.exists(temp_video_path):
        return False, "Temporary video stream was not created."

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    mic_flt = "aresample=48000,aformat=channel_layouts=stereo,highpass=f=60,volume=1.35"

    if sys_ok and mic_ok and os.path.exists(temp_sys_wav) and os.path.exists(voice_wav):
        fc = (
            f"[1:a]aresample=48000,aformat=channel_layouts=stereo,volume=1.0[s];"
            f"[2:a]{mic_flt}[m];"
            f"[s][m]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0,"
            f"alimiter=limit=0.98:level=false[aout]"
        )
        cmd = [
            ffmpeg_exe, "-y",
            "-i", temp_video_path,
            "-i", temp_sys_wav,
            "-i", voice_wav,
            "-filter_complex", fc,
            "-map", "0:v:0", "-map", "[aout]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "320k", "-ar", "48000",
            "-movflags", "+faststart", save_path,
        ]
    elif mic_ok and os.path.exists(voice_wav):
        cmd = [
            ffmpeg_exe, "-y",
            "-i", temp_video_path,
            "-i", voice_wav,
            "-c:v", "copy", "-c:a", "aac", "-b:a", "320k", "-ar", "48000",
            "-af", mic_flt,
            "-movflags", "+faststart", save_path,
        ]
    elif sys_ok and os.path.exists(temp_sys_wav):
        cmd = [
            ffmpeg_exe, "-y",
            "-i", temp_video_path,
            "-i", temp_sys_wav,
            "-c:v", "copy", "-c:a", "aac", "-b:a", "320k", "-ar", "48000",
            "-movflags", "+faststart", save_path,
        ]
    else:
        cmd = [
            ffmpeg_exe, "-y",
            "-i", temp_video_path,
            "-c:v", "copy",
            "-movflags", "+faststart", save_path,
        ]

    res = subprocess.run(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if res.returncode != 0:
        return False, f"FFmpeg muxing failed (exit code {res.returncode})."
    return True, save_path