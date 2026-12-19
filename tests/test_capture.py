"""Automated tests for Xenoax v2.0 Pro Capture Engine."""
import numpy as np
from xenoax.capture.audio import StudioAudioEngine, WindowsWasapiSpeakerController
from xenoax.capture.camera import StudioCameraManager
from xenoax.capture.screen import list_capture_monitors, create_xenoax_badge_bgra


def test_monitor_enumeration():
    monitors = list_capture_monitors()
    assert len(monitors) >= 1
    assert monitors[0]["rect"]["width"] >= 200
    assert monitors[0]["rect"]["height"] >= 200


def test_microphone_enumeration():
    mics = StudioAudioEngine.list_input_microphones()
    assert len(mics) >= 1
    assert mics[0]["index"] is None  # Default Microphone entry


def test_pip_shapes_corners_and_wireless_phone_frame():
    cam = StudioCameraManager()
    fake_phone_frame = np.full((720, 1280, 3), (40, 120, 220), dtype=np.uint8)
    cam.push_wireless_phone_frame(fake_phone_frame)
    assert cam.use_phone_camera is True
    assert cam.active_cam_label == "📱 PHONE HD"

    canvas = np.zeros((1080, 1920, 4), dtype=np.uint8)
    for shape in ("CIRCLE", "ROUNDED", "RECT"):
        for corner in ("BR", "BL", "TR", "TL"):
            cam.set_pip_style(shape=shape, corner=corner)
            cam.stamp_pip_onto_frame(canvas)
    # Canvas should now have non-zero pixels stamped in all 4 corners
    assert int(np.sum(canvas)) > 0


def test_badge_and_wasapi_gain_no_double_attenuation():
    badge = create_xenoax_badge_bgra("")
    assert badge.shape == (54, 265, 4)

    ctrl = WindowsWasapiSpeakerController()
    ctrl.user_muted = False
    ctrl.current_multiplier = 0.25
    # Loopback gain should equal 0.25 (not double-multiplied by saved_base_volume)
    assert abs(ctrl.get_recording_gain() - 0.25) < 1e-5