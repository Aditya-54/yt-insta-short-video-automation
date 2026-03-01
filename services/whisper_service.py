"""
Whisper transcription service.
Used by CaptionAgent in clip mode to transcribe clipped video segments.
"""
import whisper
import subprocess
import tempfile
import os
import logging

logger = logging.getLogger("services.whisper")

_model_cache = {}


def _get_model(model_name: str = "base"):
    if model_name not in _model_cache:
        logger.info(f"Loading Whisper model: {model_name}")
        _model_cache[model_name] = whisper.load_model(model_name)
    return _model_cache[model_name]


def transcribe_audio(video_path: str, model_name: str = "base") -> list:
    """
    Transcribe a video/audio file using Whisper.
    Returns list of word-level segments: [{"text": "word", "start": 0.0, "end": 0.5}, ...]
    """
    wav_path = _extract_audio(video_path)

    try:
        model = _get_model(model_name)
        result = model.transcribe(wav_path, word_timestamps=True, language="en")
        segments = []

        for segment in result.get("segments", []):
            for word_info in segment.get("words", []):
                word = word_info.get("word", "").strip()
                if word:
                    segments.append({
                        "text": word,
                        "start": round(word_info.get("start", 0), 3),
                        "end": round(word_info.get("end", 0), 3),
                    })

        return segments

    finally:
        if os.path.exists(wav_path):
            os.remove(wav_path)


def _extract_audio(video_path: str) -> str:
    wav_fd, wav_path = tempfile.mkstemp(suffix=".wav")
    os.close(wav_fd)

    cmd = [
        "ffmpeg", "-y", "-i", video_path,
        "-ar", "16000", "-ac", "1", "-f", "wav",
        wav_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)

    if result.returncode != 0:
        raise RuntimeError(f"Audio extraction failed: {result.stderr[:300]}")

    return wav_path
