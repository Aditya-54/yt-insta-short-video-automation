"""
AI Pipeline (Mode B)
Topic → script → fit to duration → voice → captions → background → compose → upload

Ported from Workflow2:
- Script targets exact word count for selected duration (2.2 words/sec)
- "For more such Real-World insights, Subscribe." appended as outro line
- Script is trimmed sentence-by-sentence if TTS audio exceeds target duration
- Outro subscribe template (green-screen) overlaid at end of video

Agent sequence:
1. ScriptAgent — generate AI script targeting duration
2. HookAgent — optimize the opening hook
3. [Pipeline step] Fit script to duration (TTS + trim loop)
4. VoiceAgent — generate final TTS with timings
5. CaptionAgent — validate caption data
6. BackgroundAgent — select game footage template
7. ComposerAgent — compose with per-frame captions + outro overlay
8. UploadAgent — upload to YouTube
"""
import re
import logging
import asyncio
from pathlib import Path
from database import generate_run_id, create_video, update_video, get_setting_sync
from config import get_settings, BASE_DIR
from agents.script_agent import ScriptAgent
from agents.hook_agent import HookAgent
from agents.voice_agent import VoiceAgent
from agents.caption_agent import CaptionAgent
from agents.background_agent import BackgroundAgent
from agents.composer_agent import ComposerAgent
from agents.upload_agent import UploadAgent

logger = logging.getLogger("pipelines.ai")

OUTRO_LINE = "For more such Real-World insights, Subscribe."
WORDS_PER_SECOND = 2.8
OUTRO_KEYWORDS = ["follow for more", "subscribe", "real-world insights"]

# Phrases to strip from main script (CTAs belong only in the outro)
CTA_PHRASES = [
    r"\b(follow|subscribe|like and subscribe|smash that like|hit the bell|turn on notifications)\b",
    r"\b(comment below|share this|drop a comment)\b",
    r"\b(for more|stay tuned|see you next)\s+(such|in the next)\b",
    r"subscribe\s+for\s+more",
    r"follow\s+(for\s+)?more",
    r"don't forget to (subscribe|like|follow)",
]


def _strip_ctas(script: str) -> str:
    """Remove CTA phrases from script body; outro handles subscribe. Returns cleaned script."""
    import re
    text = script
    for pat in CTA_PHRASES:
        text = re.sub(pat, "", text, flags=re.IGNORECASE)
    # Collapse multiple spaces, clean punctuation
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s*[,.]\s*\.", ".", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text


def _dedupe_sentences(sentences: list[str]) -> list[str]:
    """Remove consecutive duplicate sentences to avoid dialogue repetition."""
    if not sentences:
        return []
    out = [sentences[0]]
    for s in sentences[1:]:
        s_norm = s.strip().lower()
        if s_norm and s_norm != (out[-1].strip().lower() if out else ""):
            out.append(s)
    return out

OUTRO_TEMPLATE_CANDIDATES = [
    BASE_DIR / "follow for more.mp4",
    BASE_DIR / "follow_for_more.mp4",
    BASE_DIR / "background_videos" / "follow for more.mp4",
    BASE_DIR / "background_videos" / "follow_for_more.mp4",
    BASE_DIR.parent / "Workflow2" / "follow for more.mp4",
]


def _find_outro_template() -> str | None:
    for p in OUTRO_TEMPLATE_CANDIDATES:
        if p.is_file():
            return str(p)
    return None


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r'(?<=[.!?])\s+', text.strip())
    return [p.strip() for p in parts if p.strip()]


def _get_outro_overlay_dur(template_path: str | None) -> float:
    """Get the outro template's effective duration when played at 2x speed."""
    if not template_path:
        return 0.0
    try:
        from moviepy import VideoFileClip
        tc = VideoFileClip(template_path)
        dur = tc.duration / 2.0
        tc.close()
        return dur
    except Exception:
        return 0.0


def _fit_script_to_duration(script: str, content_target: float,
                             output_dir: str, run_id: str,
                             voice: str) -> tuple[str, float]:
    """
    Fit the CONTENT portion of the script to content_target seconds.

    If content audio < 85% of target → expand via LLM.
    If content audio > 110% of target → trim sentences.
    After fitting, appends OUTRO_LINE.
    Returns (full_script_with_outro, total_audio_duration).
    """
    from services.tts_service import generate_speech
    from moviepy import AudioFileClip

    clean = script
    if OUTRO_LINE in clean:
        clean = clean.replace(OUTRO_LINE, "").strip()

    sentences = _split_sentences(clean)
    audio_path = f"{output_dir}/{run_id}_fit_test.mp3"
    MIN_FILL = 0.85

    for attempt in range(6):
        content_text = " ".join(sentences)

        generate_speech(content_text, voice, audio_path)
        audio = AudioFileClip(audio_path)
        content_dur = audio.duration
        audio.close()

        logger.info(f"Fit attempt {attempt + 1}: {len(sentences)} sentences, "
                     f"{content_dur:.1f}s content audio, target {content_target:.0f}s")

        if content_dur >= content_target * MIN_FILL and content_dur <= content_target * 1.10:
            break

        if content_dur < content_target * MIN_FILL:
            needed_secs = content_target - content_dur
            extra_words = int(needed_secs * 2.8)
            try:
                from services.gemini_client import generate_text
                expand_prompt = (
                    f"Expand this script by adding approximately {extra_words} more words "
                    f"of interesting content on the same topic.\n"
                    f"Keep the same tone and style. Add new facts, insights, or examples.\n"
                    f"Do NOT add conclusions, calls to action, or 'subscribe' lines.\n\n"
                    f"SCRIPT:\n{content_text}\n\n"
                    f"Return ONLY the expanded script text, nothing else."
                )
                expanded = generate_text(expand_prompt, max_tokens=800)
                if expanded and len(expanded.split()) > len(content_text.split()) + 5:
                    sentences = _split_sentences(expanded)
                    continue
            except Exception as e:
                logger.warning(f"Script expansion failed: {e}")
            break

        overshoot = content_dur - content_target
        ratio = overshoot / content_dur
        sentences_to_cut = max(1, int(len(sentences) * ratio) + 1)
        if len(sentences) <= 2:
            break
        sentences = sentences[:-sentences_to_cut]

    content_text = " ".join(sentences)
    full_script = content_text.rstrip() + " " + OUTRO_LINE

    generate_speech(full_script, voice, audio_path)
    audio = AudioFileClip(audio_path)
    total_dur = audio.duration
    audio.close()

    logger.info(f"Final fitted script: {len(sentences)} sentences, "
                f"{total_dur:.1f}s total (content+outro)")
    return full_script, total_dur


def _find_outro_narration_start(word_timings: list[dict]) -> float | None:
    """Find when the outro line begins in the word timings."""
    for seg in word_timings:
        text = (seg.get("text") or "").lower()
        if any(kw in text for kw in OUTRO_KEYWORDS):
            return float(seg.get("start", 0))
    return None


def run_ai_pipeline(topic: str, niche: str = "", title: str = "",
                    background_template: str = "", caption_style: str = "",
                    duration_seconds: int = 60, add_captions: bool = True) -> dict:
    """Execute the full AI pipeline with duration targeting."""
    settings = get_settings()
    run_id = generate_run_id()

    niche = niche or get_setting_sync("niche") or "technology"
    background_template = background_template or get_setting_sync("background_template") or "subway_surfers"
    caption_style = caption_style or get_setting_sync("caption_style") or "word_highlight"

    outro_path = _find_outro_template()
    outro_overlay_dur = _get_outro_overlay_dur(outro_path)

    content_target = float(duration_seconds) - outro_overlay_dur
    content_target = max(content_target, float(duration_seconds) * 0.75)
    word_target = int(content_target * WORDS_PER_SECOND)

    if outro_path:
        logger.info(f"[{run_id}] Outro template found: {outro_path} "
                     f"({outro_overlay_dur:.1f}s at 2x)")
    else:
        logger.warning(f"[{run_id}] Outro subscribe template NOT found")

    logger.info(f"[{run_id}] Duration: {duration_seconds}s total, "
                f"content target: {content_target:.1f}s, word target: {word_target}")

    context = {
        "run_id": run_id,
        "mode": "ai",
        "topic": topic,
        "niche": niche,
        "title": title or topic[:100],
        "background_template": background_template,
        "caption_style": caption_style,
        "duration_seconds": duration_seconds,
        "content_target": content_target,
        "word_target": word_target,
        "add_captions": add_captions,
        "outro_template_path": outro_path,
        "outro_overlay_dur": outro_overlay_dur,
    }

    loop = asyncio.new_event_loop()
    video_id = loop.run_until_complete(create_video(
        mode="ai", title=context["title"],
        topic=topic, niche=niche, status="processing",
        background_template=background_template,
        caption_style=caption_style,
    ))
    loop.close()
    context["video_id"] = video_id

    try:
        # 1. Generate script targeting content_target (not full duration)
        logger.info(f"[{run_id}] Generating script for {content_target:.0f}s content ({word_target} words)...")
        script_agent = ScriptAgent()
        context = script_agent.run(context)

        # 2. Optimize hook
        hook_agent = HookAgent()
        context = hook_agent.run(context)

        # 3. Strip CTAs from script body (outro handles subscribe) and dedupe
        script = _strip_ctas(context["script"])
        sentences = _split_sentences(script)
        script = " ".join(_dedupe_sentences(sentences))
        context["script"] = script
        logger.info(f"[{run_id}] Fitting script to {content_target:.0f}s content...")
        script, narration_dur = _fit_script_to_duration(
            context["script"],
            content_target,
            settings.output_dir,
            run_id,
            settings.tts_voice,
        )
        context["script"] = script
        context["narration_duration"] = narration_dur
        logger.info(f"[{run_id}] Final narration: {narration_dur:.1f}s "
                     f"(content {content_target:.0f}s + outro line)")

        # 4. Generate final TTS with word timings for captions
        voice_agent = VoiceAgent()
        context = voice_agent.run(context)

        # 5. Find where the outro narration starts (to sync overlay)
        outro_start = None
        if context.get("word_timings"):
            outro_start = _find_outro_narration_start(context["word_timings"])
        if outro_start is not None:
            context["outro_narration_start"] = outro_start
            logger.info(f"[{run_id}] Outro narration starts at {outro_start:.1f}s")
        else:
            context["outro_narration_start"] = content_target
            logger.info(f"[{run_id}] Outro narration start not found in timings, "
                         f"using content_target={content_target:.1f}s")

        # 6. Set video duration = narration duration (no silent padding)
        context["duration_seconds"] = max(
            duration_seconds,
            int(context.get("narration_duration", duration_seconds)) + 1,
        )

        # 7. Validate captions (or skip if disabled)
        if not add_captions:
            context["word_timings"] = []
        caption_agent = CaptionAgent()
        context = caption_agent.run(context)

        # 8. Select background
        background_agent = BackgroundAgent()
        context = background_agent.run(context)

        # 9. Compose final video
        composer_agent = ComposerAgent()
        context = composer_agent.run(context)

        # 10. Upload
        upload_agent = UploadAgent()
        context = upload_agent.run(context)

        status = "uploaded" if not context.get("upload_skipped") else "rendered"
        loop = asyncio.new_event_loop()
        loop.run_until_complete(update_video(
            video_id,
            status=status,
            output_path=context.get("final_video_path", ""),
            youtube_video_id=context.get("youtube_video_id", ""),
            youtube_url=context.get("youtube_url", ""),
            hook_text=context.get("hook_text", ""),
            script_text=context.get("script", ""),
            niche=niche,
            duration_seconds=context.get("narration_duration", 0),
        ))
        loop.close()

        context["status"] = status
        return context

    except Exception as e:
        logger.error(f"[{run_id}] AI pipeline failed: {e}")
        loop = asyncio.new_event_loop()
        loop.run_until_complete(update_video(video_id, status="failed", error_message=str(e)[:500]))
        loop.close()
        context["status"] = "failed"
        context["error"] = str(e)
        raise
