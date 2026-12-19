"""Xenoax Studio v2.0 Post-Production, AI Voice, Karaoke Captions & Updater."""
from xenoax.studio.updater import check_for_updates_async, is_newer_version
from xenoax.studio.stt import SpeechTranscriptionWorker
from xenoax.studio.tts import (
    STUDIO_TTS_VOICES,
    build_script_tts_track_and_words,
    duck_sys_wav_where_voice_speaks,
    estimate_word_timings,
)
from xenoax.studio.captions import (
    build_word_timeline_from_segments,
    write_ass_karaoke_file,
    render_karaoke_captions_into_video,
)
from xenoax.studio.exporter import export_final_mp4

__all__ = [
    "check_for_updates_async",
    "is_newer_version",
    "SpeechTranscriptionWorker",
    "STUDIO_TTS_VOICES",
    "build_script_tts_track_and_words",
    "duck_sys_wav_where_voice_speaks",
    "estimate_word_timings",
    "build_word_timeline_from_segments",
    "write_ass_karaoke_file",
    "render_karaoke_captions_into_video",
    "export_final_mp4",
]