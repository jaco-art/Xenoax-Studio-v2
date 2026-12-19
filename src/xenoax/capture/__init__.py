"""Xenoax Studio v2.0 Pro Capture Engine (Audio, Camera & Screen)."""
from xenoax.capture.audio import StudioAudioEngine, WindowsWasapiSpeakerController
from xenoax.capture.camera import StudioCameraManager
from xenoax.capture.screen import (
    StudioScreenRecorder,
    list_capture_monitors,
    set_window_capture_visibility,
)

__all__ = [
    "StudioAudioEngine",
    "WindowsWasapiSpeakerController",
    "StudioCameraManager",
    "StudioScreenRecorder",
    "list_capture_monitors",
    "set_window_capture_visibility",
]