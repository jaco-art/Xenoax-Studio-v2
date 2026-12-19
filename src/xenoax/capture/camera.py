"""Persistent Local Webcam + Wireless Phone Camera Receiver + Circle/Rounded PiP Compositor."""
import threading
import time
import cv2
import numpy as np


class StudioCameraManager:
    """
    Manages local USB/integrated cameras AND wireless phone camera streams,
    pre-building alpha-masked PiP overlays (CIRCLE, ROUNDED, RECT) for zero-lag compositing.
    """

    PIP_SHAPES = ("CIRCLE", "ROUNDED", "RECT")
    PIP_CORNERS = ("BR", "BL", "TR", "TL")

    def __init__(self):
        self.selected_cam_index = 0
        self.active_cam_label = "CAM #0"
        self.use_phone_camera = False
        self._phone_last_frame_ts = 0.0

        self.pip_shape = "CIRCLE"
        self.pip_corner = "BR"
        self.target_pip_size = (260, 260)

        self._lock = threading.Lock()
        self._active = False
        self._switch_flag = False
        self._thread = None

        self.latest_frame_bgr = None
        self.latest_pip_bgra = None
        self.latest_pip_mask = None
        self._mask_cache_key = None
        self._cached_alpha_mask = None
        self._cached_border_overlay = None

    def start(self) -> None:
        if self._active:
            return
        self._active = True
        self._thread = threading.Thread(target=self._webcam_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._active = False

    def switch_local_camera(self) -> int:
        self.use_phone_camera = False
        self.selected_cam_index = (self.selected_cam_index + 1) % 3
        with self._lock:
            self.latest_frame_bgr = None
        self._switch_flag = True
        return self.selected_cam_index

    def reset_camera(self) -> None:
        with self._lock:
            self.latest_frame_bgr = None
        self._switch_flag = True

    def push_wireless_phone_frame(self, bgr_frame: np.ndarray) -> None:
        """Called by the QR Mobile Companion server when the user's phone streams a camera frame."""
        if bgr_frame is None or bgr_frame.size == 0:
            return
        self.use_phone_camera = True
        self._phone_last_frame_ts = time.perf_counter()
        self.active_cam_label = "📱 PHONE HD"
        pip_bgra, pip_mask = self._build_pip_overlay(bgr_frame)
        with self._lock:
            self.latest_frame_bgr = bgr_frame
            self.latest_pip_bgra = pip_bgra
            self.latest_pip_mask = pip_mask

    def get_latest_frame(self):
        with self._lock:
            return self.latest_frame_bgr.copy() if self.latest_frame_bgr is not None else None

    def get_latest_pip_package(self):
        with self._lock:
            return self.latest_pip_bgra, self.latest_pip_mask, self.pip_corner

    def set_pip_style(self, shape: str = None, corner: str = None) -> None:
        if shape in self.PIP_SHAPES:
            self.pip_shape = shape
        if corner in self.PIP_CORNERS:
            self.pip_corner = corner
        with self._lock:
            frame = self.latest_frame_bgr.copy() if self.latest_frame_bgr is not None else None
        if frame is not None:
            pip_bgra, pip_mask = self._build_pip_overlay(frame)
            with self._lock:
                self.latest_pip_bgra = pip_bgra
                self.latest_pip_mask = pip_mask

    def _ensure_mask_cache(self, w: int, h: int, shape: str):
        key = (w, h, shape)
        if self._mask_cache_key == key:
            return self._cached_alpha_mask, self._cached_border_overlay

        mask = np.zeros((h, w), dtype=np.uint8)
        border = np.zeros((h, w, 4), dtype=np.uint8)
        # King's Blue in BGRA = (235, 99, 37, 255)
        kings_blue = (235, 99, 37, 255)
        white = (255, 255, 255, 255)

        if shape == "CIRCLE":
            r = min(w, h) // 2 - 3
            cx, cy = w // 2, h // 2
            cv2.circle(mask, (cx, cy), r, 255, -1, cv2.LINE_AA)
            cv2.circle(border, (cx, cy), r, kings_blue, 4, cv2.LINE_AA)
            cv2.circle(border, (cx, cy), max(2, r - 3), white, 1, cv2.LINE_AA)
        elif shape == "ROUNDED":
            rad = max(16, min(w, h) // 6)
            cv2.rectangle(mask, (rad, 2), (w - rad - 2, h - 3), 255, -1)
            cv2.rectangle(mask, (2, rad), (w - 3, h - rad - 2), 255, -1)
            for cx, cy in ((rad, rad), (w - rad - 2, rad), (rad, h - rad - 2), (w - rad - 2, h - rad - 2)):
                cv2.circle(mask, (cx, cy), rad - 2, 255, -1, cv2.LINE_AA)
            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            cv2.drawContours(border, contours, -1, kings_blue, 3, cv2.LINE_AA)
        else:
            mask[:, :] = 255
            cv2.rectangle(border, (1, 1), (w - 2, h - 2), kings_blue, 3)
            cv2.rectangle(border, (4, 4), (w - 5, h - 5), white, 1)

        bool_mask = mask > 127
        self._mask_cache_key = key
        self._cached_alpha_mask = bool_mask
        self._cached_border_overlay = border
        return bool_mask, border

    def _build_pip_overlay(self, frame_bgr: np.ndarray):
        shape = self.pip_shape
        base_w, base_h = self.target_pip_size
        if shape == "CIRCLE":
            side = min(base_w, base_h)
            pw = ph = side - (side % 2)
        else:
            pw, ph = base_w, base_h

        fh, fw = frame_bgr.shape[:2]
        # Center-crop to target aspect ratio so faces are never squished
        target_ratio = pw / float(ph)
        src_ratio = fw / float(fh)
        if src_ratio > target_ratio:
            new_w = int(fh * target_ratio)
            x0 = (fw - new_w) // 2
            cropped = frame_bgr[:, x0:x0 + new_w]
        else:
            new_h = int(fw / target_ratio)
            y0 = (fh - new_h) // 2
            cropped = frame_bgr[y0:y0 + new_h, :]

        resized = cv2.resize(cropped, (pw, ph), interpolation=cv2.INTER_LINEAR)
        bgra = cv2.cvtColor(resized, cv2.COLOR_BGR2BGRA)
        bool_mask, border = self._ensure_mask_cache(pw, ph, shape)
        b_mask = border[:, :, 3] > 30
        bgra[b_mask] = border[b_mask]
        return bgra, bool_mask

    def stamp_pip_onto_frame(self, frame_bgra: np.ndarray) -> None:
        pip_bgra, pip_mask, corner = self.get_latest_pip_package()
        if pip_bgra is None or pip_mask is None:
            return
        fh, fw = frame_bgra.shape[:2]
        ph, pw = pip_bgra.shape[:2]
        margin = 26
        if fw <= pw + margin * 2 or fh <= ph + margin * 2:
            return

        if corner == "BR":
            x1, y1 = fw - pw - margin, fh - ph - margin
        elif corner == "BL":
            x1, y1 = margin, fh - ph - margin
        elif corner == "TR":
            x1, y1 = fw - pw - margin, margin
        else:  # TL
            x1, y1 = margin, margin

        roi = frame_bgra[y1:y1 + ph, x1:x1 + pw]
        roi[pip_mask] = pip_bgra[pip_mask]

    @staticmethod
    def render_full_camera_frame_bgra(cam_frame: np.ndarray, target_w: int, target_h: int) -> np.ndarray:
        canvas = np.full((target_h, target_w, 4), (8, 8, 10, 255), dtype=np.uint8)
        ch, cw = cam_frame.shape[:2]
        scale = min((target_w - 40) / cw, (target_h - 40) / ch)
        nw, nh = max(2, int(cw * scale)), max(2, int(ch * scale))
        resized_bgra = cv2.cvtColor(
            cv2.resize(cam_frame, (nw, nh), interpolation=cv2.INTER_LINEAR),
            cv2.COLOR_BGR2BGRA,
        )
        x1, y1 = (target_w - nw) // 2, (target_h - nh) // 2
        canvas[y1:y1 + nh, x1:x1 + nw] = resized_bgra
        cv2.rectangle(canvas, (x1 - 3, y1 - 3), (x1 + nw + 2, y1 + nh + 2), (235, 99, 37, 255), 3)
        return canvas

    def _open_working_camera(self, preferred_index: int = 0):
        indices_to_try = [preferred_index] + [i for i in (0, 1, 2) if i != preferred_index]
        for idx in indices_to_try:
            for backend in (cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY):
                cap = None
                try:
                    cap = cv2.VideoCapture(idx, backend)
                    if cap is not None and cap.isOpened():
                        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
                        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
                        for _ in range(12):
                            ret, test_frame = cap.read()
                            if ret and test_frame is not None and test_frame.size > 0:
                                self.selected_cam_index = idx
                                self.active_cam_label = f"CAM #{idx}"
                                return cap
                            time.sleep(0.025)
                    if cap is not None:
                        cap.release()
                except Exception:
                    if cap is not None:
                        try:
                            cap.release()
                        except Exception:
                            pass
        return None

    def _webcam_loop(self) -> None:
        cap = None
        while self._active:
            # Yield cleanly while wireless phone camera is actively streaming (< 2.5s timeout)
            if self.use_phone_camera:
                if (time.perf_counter() - self._phone_last_frame_ts) < 2.5:
                    time.sleep(0.08)
                    continue
                else:
                    self.use_phone_camera = False
                    self.active_cam_label = f"CAM #{self.selected_cam_index}"

            if cap is None or self._switch_flag:
                self._switch_flag = False
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass
                cap = self._open_working_camera(self.selected_cam_index)
                if cap is None:
                    time.sleep(0.6)
                    continue

            ret, frame = cap.read()
            if ret and frame is not None and frame.size > 0:
                if not self.use_phone_camera:
                    frame = cv2.flip(frame, 1)
                    pip_bgra, pip_mask = self._build_pip_overlay(frame)
                    with self._lock:
                        self.latest_frame_bgr = frame
                        self.latest_pip_bgra = pip_bgra
                        self.latest_pip_mask = pip_mask
            else:
                time.sleep(0.02)

        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass