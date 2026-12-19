"""Background Speech-to-Text worker for live recording segments."""
import queue
import threading

try:
    import speech_recognition as sr
    HAS_SR = True
except ImportError:
    HAS_SR = False


class SpeechTranscriptionWorker:
    """Consumes audio phrase chunks from speech_queue and builds timestamped segments."""

    def __init__(self):
        self.speech_queue = queue.Queue()
        self.spoken_segments = []
        self.lock = threading.Lock()
        self._thread = None

    @property
    def available(self) -> bool:
        return HAS_SR

    def reset(self) -> None:
        with self.lock:
            self.spoken_segments.clear()
        while not self.speech_queue.empty():
            try:
                self.speech_queue.get_nowait()
            except Exception:
                break

    def start(self, is_recording_fn) -> None:
        self._thread = threading.Thread(
            target=self._run_loop, args=(is_recording_fn,), daemon=True
        )
        self._thread.start()

    def join(self, timeout: float = 5.0) -> None:
        if self._thread is not None:
            self._thread.join(timeout=timeout)

    def get_segments_copy(self) -> list[dict]:
        with self.lock:
            return list(self.spoken_segments)

    def _run_loop(self, is_recording_fn) -> None:
        if not HAS_SR:
            return
        recognizer = sr.Recognizer()
        while is_recording_fn() or not self.speech_queue.empty():
            try:
                item = self.speech_queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if item is None:
                break
            raw_bytes, rate, sample_width, seg_start, seg_end = item
            try:
                audio_data = sr.AudioData(raw_bytes, rate, sample_width)
                text = recognizer.recognize_google(audio_data, language="en-US")
                if text and text.strip():
                    c_txt = text.strip()
                    c_txt = c_txt[0].upper() + c_txt[1:]
                    with self.lock:
                        self.spoken_segments.append({
                            "start": float(seg_start),
                            "end": float(seg_end),
                            "text": c_txt,
                        })
            except Exception:
                pass