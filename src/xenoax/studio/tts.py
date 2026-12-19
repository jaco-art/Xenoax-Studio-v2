"""Neural Edge-TTS Studio Voice-Over Generator & Smart Post-Audio Ducking."""
import asyncio
import os
import subprocess
import wave
import imageio_ffmpeg
import numpy as np

try:
    import edge_tts
    HAS_EDGE_TTS = True
except ImportError:
    HAS_EDGE_TTS = False

PC_DUCK_GAIN = 0.25
FADE_UP_DURATION_SECS = 3.0

STUDIO_TTS_VOICES = {
    "STUDIO MALE — ANDREW HD (US)": "en-US-AndrewMultilingualNeural",
    "STUDIO FEMALE — AVA HD (US)": "en-US-AvaMultilingualNeural",
    "STUDIO BRITISH — RYAN HD (UK)": "en-GB-RyanNeural",
    "STUDIO SOUTH AFRICAN — LUKE HD (ZA)": "en-ZA-LukeNeural",
    "STUDIO SOUTH AFRICAN — LEAH HD (ZA)": "en-ZA-LeahNeural",
    "STUDIO FEMALE — SONIA HD (UK)": "en-GB-SoniaNeural",
}


def estimate_word_timings(text: str, seg_start: float, seg_end: float) -> list[dict]:
    words = [w for w in str(text).split() if w.strip()]
    if not words:
        return []
    total_dur = max(0.18 * len(words), float(seg_end) - float(seg_start))
    weights = [max(2.2, float(len(w)) ** 0.85) for w in words]
    total_w = float(sum(weights))
    out, cur = [], float(seg_start)
    for w, wt in zip(words, weights):
        w_dur = total_dur * (wt / total_w)
        out.append({"word": w, "start": cur, "end": cur + w_dur})
        cur += w_dur
    return out


def build_script_tts_track_and_words(
    script_text: str,
    voice_id: str,
    total_duration_secs: float,
    work_dir: str,
    out_wav_path: str,
) -> tuple[bool, list[dict]]:
    """Generates a 48kHz stereo WAV voice-over + exact word timeline from script_text."""
    clean_script = " ".join(str(script_text).split())
    if not clean_script or not HAS_EDGE_TTS:
        return False, []

    target_rate = 48000
    seg_mp3 = os.path.join(work_dir, "xenoax_script_tts.mp3")
    seg_wav = os.path.join(work_dir, "xenoax_script_tts.wav")
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    word_bounds = []

    try:
        async def _run():
            comm = edge_tts.Communicate(clean_script, voice_id, rate="+2%")
            audio_bytes = bytearray()
            async for chunk in comm.stream():
                if chunk["type"] == "audio":
                    audio_bytes.extend(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    w_off = float(chunk.get("offset", 0)) / 10_000_000.0
                    w_dur = max(0.10, float(chunk.get("duration", 1_500_000)) / 10_000_000.0)
                    w_txt = str(chunk.get("text", "")).strip()
                    if w_txt:
                        word_bounds.append((w_txt, w_off, w_dur))
            if audio_bytes:
                with open(seg_mp3, "wb") as f_out:
                    f_out.write(audio_bytes)

        asyncio.run(_run())

        if os.path.exists(seg_mp3):
            subprocess.run(
                [ffmpeg_exe, "-y", "-i", seg_mp3, "-ar", str(target_rate), "-ac", "2", seg_wav],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        if not os.path.exists(seg_wav):
            return False, []

        with wave.open(seg_wav, "rb") as rf:
            samples = np.frombuffer(rf.readframes(rf.getnframes()), dtype=np.int16).astype(np.float32).reshape(-1, 2)

        start_sample = int(0.25 * target_rate)
        total_samples = max(len(samples) + start_sample, int(total_duration_secs * target_rate))
        master_track = np.zeros((total_samples, 2), dtype=np.float32)
        master_track[start_sample:start_sample + len(samples)] = samples

        with wave.open(out_wav_path, "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(target_rate)
            wf.writeframes(np.clip(master_track, -32767.0, 32767.0).astype(np.int16).tobytes())

        if word_bounds:
            words = [{"word": w, "start": 0.25 + o, "end": 0.25 + o + d} for w, o, d in word_bounds]
        else:
            words = estimate_word_timings(clean_script, 0.25, 0.25 + len(samples) / target_rate)
        return True, words
    except Exception:
        return False, []
    finally:
        for f in (seg_mp3, seg_wav):
            if os.path.exists(f):
                try:
                    os.remove(f)
                except Exception:
                    pass


def duck_sys_wav_where_voice_speaks(sys_wav_path: str, voice_wav_path: str) -> None:
    """Smoothly attenuates recorded PC audio to 25% wherever voice_wav_path has active speech."""
    if not os.path.exists(sys_wav_path) or not os.path.exists(voice_wav_path):
        return
    try:
        with wave.open(voice_wav_path, "rb") as vf:
            v_rate, v_ch, v_frames = vf.getframerate(), vf.getnchannels(), vf.getnframes()
            if v_frames < 100:
                return
            v_raw = np.frombuffer(vf.readframes(v_frames), dtype=np.int16).astype(np.float32)

        v_mono = v_raw[::v_ch] if v_ch == 2 else v_raw
        if float(np.max(np.abs(v_mono))) < 120.0:
            return

        win_sec = 0.02
        v_win = max(1, int(v_rate * win_sec))
        n_wins = len(v_mono) // v_win
        if n_wins < 4:
            return

        v_rms = np.sqrt(np.mean(v_mono[:n_wins * v_win].reshape(n_wins, v_win) ** 2, axis=1))
        voice_active = v_rms >= max(110.0, float(np.percentile(v_rms, 20)) * 1.55)
        fade_up_step = (1.0 - PC_DUCK_GAIN) / (FADE_UP_DURATION_SECS / win_sec)
        win_gains = np.ones(n_wins, dtype=np.float32)
        cur_g, hold_cnt = 1.0, 0

        for i in range(n_wins):
            if voice_active[i]:
                hold_cnt, cur_g = 20, PC_DUCK_GAIN
            elif hold_cnt > 0:
                hold_cnt -= 1
                cur_g = PC_DUCK_GAIN
            else:
                cur_g = min(1.0, cur_g + fade_up_step)
            win_gains[i] = cur_g

        with wave.open(sys_wav_path, "rb") as sf:
            s_rate, s_ch, s_width, s_frames = sf.getframerate(), sf.getnchannels(), sf.getsampwidth(), sf.getnframes()
            s_raw = np.frombuffer(sf.readframes(s_frames), dtype=np.int16).astype(np.float32)

        s_samples = s_raw.reshape(-1, s_ch)
        s_times = np.linspace(0.0, float(len(s_samples)) / s_rate, num=len(s_samples), endpoint=False, dtype=np.float32)
        sample_gains = np.interp(
            s_times, np.arange(n_wins, dtype=np.float32) * win_sec, win_gains
        ).astype(np.float32).reshape(-1, 1)

        with wave.open(sys_wav_path, "wb") as wf_out:
            wf_out.setnchannels(s_ch)
            wf_out.setsampwidth(s_width)
            wf_out.setframerate(s_rate)
            wf_out.writeframes(np.clip(s_samples * sample_gains, -32767.0, 32767.0).astype(np.int16).tobytes())
    except Exception:
        pass