"""Automated unit tests for Xenoax v2.0 Studio Post-Production & Updater."""
from xenoax.studio.updater import is_newer_version
from xenoax.studio.tts import estimate_word_timings, STUDIO_TTS_VOICES
from xenoax.studio.captions import build_word_timeline_from_segments, write_ass_karaoke_file


def test_semantic_version_comparison():
    assert is_newer_version("2.1", "2.0") is True
    assert is_newer_version("2.0.1", "2.0") is True
    assert is_newer_version("2.0", "2.0") is False
    assert is_newer_version("1.9", "2.0") is False


def test_word_timing_estimation_and_timeline():
    segs = [
        {"start": 0.5, "end": 2.0, "text": "Welcome to Xenoax Studio"},
        {"start": 2.5, "end": 4.0, "text": "Version two is live"},
    ]
    timeline = build_word_timeline_from_segments(segs)
    assert len(timeline) == 8
    assert timeline[0]["word"] == "Welcome"
    assert timeline[-1]["end"] >= 4.0


def test_ass_karaoke_subtitle_generation(tmp_path):
    words = estimate_word_timings("Record like a pro today", 0.2, 2.2)
    ass_file = tmp_path / "test_captions.ass"
    ok = write_ass_karaoke_file(words, str(ass_file))
    assert ok is True
    content = ass_file.read_text(encoding="utf-8")
    assert "XenoaxPill" in content
    assert "Dialogue:" in content
    assert len(STUDIO_TTS_VOICES) >= 5