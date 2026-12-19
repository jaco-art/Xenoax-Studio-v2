"""WASAPI Speaker Ducking, Microphone Selector & Synchronized Dual-Track Audio Capture."""
import ctypes
from ctypes import wintypes
import queue
import threading
import time
import wave
import numpy as np
import pyaudiowpatch as pyaudio

LOCKED_MIC_LINEAR_GAIN = 1.35
STT_BOOST_GAIN = 2.6
PC_DUCK_GAIN = 0.25
FADE_UP_DURATION_SECS = 3.0
PYAUDIO_INIT_LOCK = threading.Lock()


class WindowsWasapiSpeakerController:
    """Controls real Windows 10/11 WASAPI master speaker volume via pycaw (with winmm fallback)."""

    def __init__(self, fade_up_seconds: float = FADE_UP_DURATION_SECS):
        self.fade_up_seconds = float(fade_up_seconds)
        self.is_ducked = False
        self.user_muted = False
        self.saved_base_volume = 0.85
        self.current_multiplier = 1.0
        self._fade_token = 0
        self._lock = threading.Lock()
        self._endpoint = None
        self._winmm = getattr(ctypes.windll, "winmm", None)

        self._init_wasapi_endpoint()

    def _init_wasapi_endpoint(self) -> None:
        try:
            import comtypes
            from pycaw.pycaw import AudioUtilities
            comtypes.CoInitialize()
            speakers = AudioUtilities.GetSpeakers()
            self._endpoint = speakers.EndpointVolume
            cur = float(self._endpoint.GetMasterVolumeLevelScalar())
            if cur > 0.03:
                self.saved_base_volume = cur
            return
        except Exception:
            self._endpoint = None

        try:
            if self._winmm is not None:
                vol_dword = wintypes.DWORD(0xDDDDDDDD)
                if self._winmm.waveOutGetVolume(wintypes.HANDLE(0), ctypes.byref(vol_dword)) == 0:
                    v = float(vol_dword.value & 0xFFFF) / 65535.0
                    if v > 0.05:
                        self.saved_base_volume = v
        except Exception:
            pass

    def get_initial_hw_vol(self) -> float:
        return self.saved_base_volume

    def _set_hw_vol(self, scalar_val: float) -> None:
        scalar_val = max(0.0, min(1.0, float(scalar_val)))
        if self._endpoint is not None:
            try:
                self._endpoint.SetMasterVolumeLevelScalar(scalar_val, None)
                return
            except Exception:
                pass
        try:
            if self._winmm is not None:
                w = int(round(scalar_val * 65535.0)) & 0xFFFF
                self._winmm.waveOutSetVolume(wintypes.HANDLE(0), wintypes.DWORD((w << 16) | w))
        except Exception:
            pass

    def set_user_base_volume(self, pct_0_to_100: float) -> None:
        scalar = max(0.0, min(1.0, float(pct_0_to_100) / 100.0))
        self.saved_base_volume = scalar
        self.user_muted = scalar <= 0.005
        self._set_hw_vol(0.0 if self.user_muted else (scalar * self.current_multiplier))

    def toggle_user_mute(self) -> bool:
        self.user_muted = not self.user_muted
        self._set_hw_vol(0.0 if self.user_muted else (self.saved_base_volume * self.current_multiplier))
        return self.user_muted

    def get_recording_gain(self) -> float:
        """Applies clean ducking multiplier without double-attenuating hardware volume."""
        return 0.0 if self.user_muted else float(self.current_multiplier)

    def set_speakers_ducked_to_25pct(self, duck_bool: bool, immediate: bool = False) -> None:
        with self._lock:
            target = bool(duck_bool)
            if self.is_ducked == target and not immediate:
                return
            self.is_ducked = target
            self._fade_token += 1
            tok = self._fade_token
        threading.Thread(target=self._volume_worker, args=(target, tok, immediate), daemon=True).start()

    def _volume_worker(self, duck_bool: bool, my_token: int, immediate: bool) -> None:
        try:
            import comtypes
            comtypes.CoInitialize()
        except Exception:
            pass

        base_vol = 0.0 if self.user_muted else self.saved_base_volume
        if duck_bool:
            self.current_multiplier = PC_DUCK_GAIN
            self._set_hw_vol(base_vol * PC_DUCK_GAIN)
            return

        start_mult = float(self.current_multiplier)
        if immediate or abs(1.0 - start_mult) < 0.01:
            self.current_multiplier = 1.0
            self._set_hw_vol(base_vol)
            return

        steps = 30
        step_sleep = self.fade_up_seconds / float(steps)
        for i in range(1, steps + 1):
            with self._lock:
                if self._fade_token != my_token:
                    return
            cur_m = start_mult + (1.0 - start_mult) * (float(i) / float(steps))
            self.current_multiplier = cur_m
            self._set_hw_vol((0.0 if self.user_muted else self.saved_base_volume) * cur_m)
            time.sleep(step_sleep)

    def shutdown(self) -> None:
        try:
            if self.saved_base_volume is not None and not self.user_muted:
                self._set_hw_vol(self.saved_base_volume)
        except Exception:
            pass


class StudioAudioEngine:
    """Manages microphone enumeration, WASAPI loopback recording, and live mic STT queueing."""

    def __init__(self, speaker_ctrl: WindowsWasapiSpeakerController):
        self.speaker_ctrl = speaker_ctrl
        self.current_sys_rms = 0.0
        self.current_mic_rms = 0.0
        self.has_audio = False
        self.has_mic = False
        self.mic_ever_active = False
        self.last_audio_activity = time.perf_counter()
        self.selected_mic_index = None  # None = Windows Default Input

    @staticmethod
    def list_input_microphones() -> list[dict]:
        """Returns available physical/USB microphones (excluding WASAPI loopback devices)."""
        devices = [{"index": None, "label": "Default Microphone"}]
        seen_names = set()
        with PYAUDIO_INIT_LOCK:
            p = None
            try:
                p = pyaudio.PyAudio()
                for i in range(p.get_device_count()):
                    info = p.get_device_info_by_index(i)
                    if int(info.get("maxInputChannels", 0)) > 0 and not info.get("isLoopbackDevice", False):
                        name = str(info.get("name", f"Mic {i}")).strip()
                        if name not in seen_names:
                            seen_names.add(name)
                            devices.append({"index": int(info["index"]), "label": name[:42]})
            except Exception:
                pass
            finally:
                if p is not None:
                    try:
                        p.terminate()
                    except Exception:
                        pass
        return devices

    def record_system_audio(
        self,
        temp_audio_path: str,
        state_getter,
        start_barrier: threading.Barrier,
    ) -> None:
        """
        state_getter() returns dict:
          is_recording, is_paused, sync_clock, camera_mode
        """
        p = stream = wf = None
        try:
            with PYAUDIO_INIT_LOCK:
                p = pyaudio.PyAudio()
                wasapi_info = p.get_host_api_info_by_type(pyaudio.paWASAPI)
                default_speakers = p.get_device_info_by_index(wasapi_info["defaultOutputDevice"])
                if not default_speakers.get("isLoopbackDevice", False):
                    for lb in p.get_loopback_device_info_generator():
                        if default_speakers["name"] in lb["name"]:
                            default_speakers = lb
                            break
                ch = int(default_speakers["maxInputChannels"])
                rate = int(default_speakers["defaultSampleRate"])
                sw = p.get_sample_size(pyaudio.paInt16)
                bpf = ch * sw
                written = 0
                lock = threading.Lock()

                def callback(in_data, frame_count, time_info, status):
                    nonlocal written
                    st = state_getter()
                    if st["sync_clock"] is None or not st["is_recording"] or st["is_paused"]:
                        return (in_data, pyaudio.paContinue)
                    now = time.perf_counter()
                    if st["camera_mode"] == "FULL_CAM":
                        payload = b"\x00" * len(in_data)
                        self.current_sys_rms = 0.0
                    else:
                        s = np.frombuffer(in_data, dtype=np.int16).astype(np.float32)
                        scaled = np.clip(s * self.speaker_ctrl.get_recording_gain(), -32767.0, 32767.0)
                        self.current_sys_rms = float(np.sqrt(np.mean(scaled * scaled))) if len(scaled) else 0.0
                        if self.current_sys_rms > 40.0:
                            self.last_audio_activity = now
                        payload = scaled.astype(np.int16).tobytes()
                    with lock:
                        gap = (int((now - st["sync_clock"]) * rate) - frame_count) - written
                        if gap > int(rate * 0.02):
                            wf.writeframes(b"\x00" * (gap * bpf))
                            written += gap
                        wf.writeframes(payload)
                        written += frame_count
                    return (in_data, pyaudio.paContinue)

                wf = wave.open(temp_audio_path, "wb")
                wf.setnchannels(ch)
                wf.setsampwidth(sw)
                wf.setframerate(rate)
                stream = p.open(
                    format=pyaudio.paInt16,
                    channels=ch,
                    rate=rate,
                    frames_per_buffer=512,
                    input=True,
                    input_device_index=default_speakers["index"],
                    stream_callback=callback,
                )
            self.has_audio = True
            try:
                start_barrier.wait()
            except Exception:
                pass
            while state_getter()["is_recording"]:
                time.sleep(0.05)
        except Exception:
            self.has_audio = False
            try:
                start_barrier.wait()
            except Exception:
                pass
        finally:
            self.current_sys_rms = 0.0
            with PYAUDIO_INIT_LOCK:
                for obj in (stream, wf, p):
                    if obj is not None:
                        try:
                            obj.close() if hasattr(obj, "close") else obj.terminate()
                        except Exception:
                            pass

    def record_mic_audio(
        self,
        temp_mic_path: str,
        state_getter,
        speech_queue: queue.Queue,
        start_barrier: threading.Barrier,
    ) -> None:
        p = stream = None
        try:
            with PYAUDIO_INIT_LOCK:
                p = pyaudio.PyAudio()
                if self.selected_mic_index is not None:
                    mic_info = p.get_device_info_by_index(int(self.selected_mic_index))
                else:
                    mic_info = p.get_default_input_device_info()
                ch = 1 if int(mic_info.get("maxInputChannels", 1)) == 1 else 2
                rate = int(mic_info.get("defaultSampleRate", 44100))
                sw = p.get_sample_size(pyaudio.paInt16)
                bpf, chunk = ch * sw, 1024
                stream = p.open(
                    format=pyaudio.paInt16,
                    channels=ch,
                    rate=rate,
                    frames_per_buffer=chunk,
                    input=True,
                    input_device_index=int(mic_info["index"]),
                )
            self.has_mic = True
            try:
                start_barrier.wait()
            except Exception:
                pass

            with wave.open(temp_mic_path, "wb") as wf:
                wf.setnchannels(ch)
                wf.setsampwidth(sw)
                wf.setframerate(rate)
                written = 0
                phrase_chunks, phrase_start, silence_cnt = [], None, 0

                while True:
                    st = state_getter()
                    if not st["is_recording"]:
                        break
                    if st["is_paused"] or st["sync_clock"] is None:
                        time.sleep(0.02)
                        continue
                    try:
                        in_data = stream.read(chunk, exception_on_overflow=False)
                    except Exception:
                        continue

                    now = time.perf_counter()
                    elapsed = now - st["sync_clock"]
                    if st["mic_enabled"]:
                        self.mic_ever_active = True
                        raw = np.frombuffer(in_data, dtype=np.int16).astype(np.float32)
                        raw = raw - np.mean(raw)
                        rms = float(np.sqrt(np.mean(raw * raw)))
                        self.current_mic_rms = rms
                        out_bytes = np.clip(raw * LOCKED_MIC_LINEAR_GAIN, -32767.0, 32767.0).astype(np.int16).tobytes()
                        mono_stt = np.clip((raw[::ch] if ch == 2 else raw) * STT_BOOST_GAIN, -32767.0, 32767.0).astype(np.int16).tobytes()

                        if rms >= 165.0:
                            self.last_audio_activity = now
                            if phrase_start is None:
                                phrase_start = elapsed
                            phrase_chunks.append(mono_stt)
                            silence_cnt = 0
                        elif phrase_start is not None:
                            phrase_chunks.append(mono_stt)
                            silence_cnt += 1
                            if silence_cnt >= int((0.7 * rate) / chunk) or (elapsed - phrase_start) >= 6.0:
                                if len(phrase_chunks) >= 6:
                                    speech_queue.put((b"".join(phrase_chunks), rate, 2, phrase_start, elapsed))
                                phrase_chunks.clear()
                                phrase_start = None
                    else:
                        self.current_mic_rms = 0.0
                        out_bytes = b"\x00" * (chunk * bpf)

                    gap = (int(elapsed * rate) - chunk) - written
                    if gap > int(rate * 0.06):
                        wf.writeframes(b"\x00" * (gap * bpf))
                        written += gap
                    wf.writeframes(out_bytes)
                    written += chunk

                speech_queue.put(None)
        except Exception:
            self.has_mic = False
            speech_queue.put(None)
            try:
                start_barrier.wait()
            except Exception:
                pass
        finally:
            self.current_mic_rms = 0.0
            with PYAUDIO_INIT_LOCK:
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
                if p is not None:
                    try:
                        p.terminate()
                    except Exception:
                        pass