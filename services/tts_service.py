"""
Text-to-speech service using edge-tts.
Ported from Workflow2: sentence-by-sentence synthesis with 3-word caption chunks.

Produces:
- Combined narration audio
- Sentence-level timings → 3-word subtitle segments for per-frame caption rendering
"""
import asyncio
import re
import logging
from pathlib import Path

import edge_tts
from moviepy import AudioFileClip, concatenate_audioclips

from config import get_settings

logger = logging.getLogger("services.tts")


async def _synthesize_async(text: str, output_path: Path, voice: str,
                             rate: str = "+5%", volume: str = "+0%",
                             pitch: str = "+0Hz") -> Path:
    communicate = edge_tts.Communicate(text, voice, rate=rate, volume=volume, pitch=pitch)
    await communicate.save(str(output_path))
    return output_path


def _split_sentences(script: str) -> list[str]:
    script = (script or "").strip()
    if not script:
        return []
    parts = re.split(r'(?<=[.!?])\s+', script)
    return [p.strip() for p in parts if p.strip()]


def _sentence_segments_to_word_chunks(sentence_segments: list[dict],
                                       words_per_chunk: int = 3) -> list[dict]:
    """
    Convert sentence-level segments into 3-word subtitle chunks.
    Each chunk gets proportional time based on character count.
    """
    result = []
    for seg in sentence_segments:
        start = float(seg["start"])
        end = float(seg["end"])
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        words = text.split()
        if not words:
            continue
        total_chars = sum(len(w) for w in words)
        if total_chars <= 0:
            result.append({"start": start, "end": end, "text": text})
            continue
        elapsed = start
        for i in range(0, len(words), words_per_chunk):
            chunk_words = words[i:i + words_per_chunk]
            chunk_text = " ".join(chunk_words)
            chunk_chars = sum(len(w) for w in chunk_words)
            chunk_dur = (end - start) * (chunk_chars / total_chars)
            chunk_end = min(elapsed + chunk_dur, end)
            if chunk_end > elapsed and chunk_text:
                result.append({"start": elapsed, "end": chunk_end, "text": chunk_text})
            elapsed = chunk_end
    return result


def generate_speech_with_timings(text: str, voice: str, output_path: str) -> dict:
    """
    Sentence-by-sentence TTS with 3-word caption segments.
    Returns: {"audio_path", "duration", "word_timings" (3-word chunk segments)}
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    settings = get_settings()
    rate = getattr(settings, "tts_rate", "+5%")
    volume = getattr(settings, "tts_volume", "+0%")
    pitch = getattr(settings, "tts_pitch", "+0Hz")

    sentences = _split_sentences(text)
    if not sentences:
        asyncio.run(_synthesize_async(text, output_path, voice, rate, volume, pitch))
        try:
            audio = AudioFileClip(str(output_path))
            dur = audio.duration
            audio.close()
        except Exception:
            dur = 30.0
        return {"audio_path": str(output_path), "duration": dur, "word_timings": []}

    work_dir = output_path.parent
    prefix = output_path.stem.replace("_narration", "") if output_path.suffix else "tts"
    audio_clips = []
    sentence_segments = []
    seg_paths = []
    current_start = 0.0

    for i, sent in enumerate(sentences):
        seg_path = work_dir / f"{prefix}_seg_{i}.mp3"
        asyncio.run(_synthesize_async(sent, seg_path, voice, rate, volume, pitch))
        seg_paths.append(seg_path)

        clip = AudioFileClip(str(seg_path))
        dur = clip.duration
        audio_clips.append(clip)

        sentence_segments.append({
            "start": current_start,
            "end": current_start + dur,
            "text": sent,
        })
        current_start += dur

    if not audio_clips:
        asyncio.run(_synthesize_async(text, output_path, voice, rate, volume, pitch))
        return {"audio_path": str(output_path), "duration": 30.0, "word_timings": []}

    concat = concatenate_audioclips(audio_clips)
    concat.write_audiofile(str(output_path), logger=None)
    total_duration = concat.duration

    for c in audio_clips:
        c.close()
    concat.close()
    for p in seg_paths:
        try:
            p.unlink(missing_ok=True)
        except Exception:
            pass

    word_chunks = _sentence_segments_to_word_chunks(sentence_segments, words_per_chunk=3)

    logger.info(f"TTS: {len(sentences)} sentences → {len(word_chunks)} caption chunks, {total_duration:.1f}s")

    return {
        "audio_path": str(output_path),
        "duration": total_duration,
        "word_timings": word_chunks,
    }


def generate_speech(text: str, voice: str, output_path: str) -> str:
    settings = get_settings()
    rate = getattr(settings, "tts_rate", "+5%")
    asyncio.run(_synthesize_async(text, Path(output_path), voice, rate))
    return output_path
