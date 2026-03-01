"""
Clip Pipeline (Mode A)
Long video → download → transcribe → hook selection → crop 9:16 → captions → upload

Agent sequence:
1. [Pre-step] Download source video via video_utils
2. [Pre-step] Transcribe full video via Whisper
3. HookAgent — score and select best segment
4. [Pre-step] LLM segment selection via Gemini (refine hook choice)
5. CaptionAgent — transcribe the selected clip
6. ComposerAgent — crop, resize, burn captions
7. UploadAgent — upload to YouTube
"""
import os
import logging
from database import generate_run_id, create_video, update_video
from services.video_utils import download_video
from services.whisper_service import transcribe_audio
from services.gemini_client import generate_text
from config import get_settings
from agents.hook_agent import HookAgent
from agents.caption_agent import CaptionAgent
from agents.composer_agent import ComposerAgent
from agents.upload_agent import UploadAgent
import asyncio
import json

logger = logging.getLogger("pipelines.clip")


def run_clip_pipeline(source_url: str, title: str = "") -> dict:
    """Execute the full clip pipeline. Returns context dict with results."""
    settings = get_settings()
    run_id = generate_run_id()
    context = {
        "run_id": run_id,
        "mode": "clip",
        "source_url": source_url,
        "title": title or f"Clip from {source_url[:50]}",
    }

    loop = asyncio.new_event_loop()
    video_id = loop.run_until_complete(create_video(
        mode="clip", title=context["title"],
        source_url=source_url, status="processing",
    ))
    loop.close()
    context["video_id"] = video_id

    try:
        # Step 1: Download
        logger.info(f"[{run_id}] Downloading source video...")
        source_path = download_video(source_url, settings.output_dir, filename=f"{run_id}_source")
        context["source_video_path"] = source_path

        # Step 2: Full transcription
        logger.info(f"[{run_id}] Transcribing with Whisper...")
        transcript = transcribe_audio(source_path, model_name=settings.whisper_model)
        context["transcript"] = transcript

        # Step 3: Hook optimization
        hook_agent = HookAgent()
        context = hook_agent.run(context)

        # Step 4: LLM segment refinement
        context = _llm_refine_segment(context, settings)

        CLIP_TARGET = 40
        if "selected_start" not in context or "selected_end" not in context:
            logger.warning(f"[{run_id}] No segment selected by hook/LLM — defaulting to first {CLIP_TARGET}s")
            context["selected_start"] = 0
            from services.video_utils import get_video_duration
            total_dur = get_video_duration(source_path)
            context["selected_end"] = min(total_dur, CLIP_TARGET)

        logger.info(f"[{run_id}] Selected segment: {context['selected_start']:.1f}s → {context['selected_end']:.1f}s")

        # Step 5: Captions for selected segment (from existing transcript)
        caption_agent = CaptionAgent()
        context = caption_agent.run(context)

        # Step 6: Compose final video (slice, crop 9:16, burn captions)
        composer_agent = ComposerAgent()
        context = composer_agent.run(context)

        # Step 7: Upload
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
            duration_seconds=context.get("selected_end", 0) - context.get("selected_start", 0),
        ))
        loop.close()

        context["status"] = status
        return context

    except Exception as e:
        logger.error(f"[{run_id}] Clip pipeline failed: {e}")
        loop = asyncio.new_event_loop()
        loop.run_until_complete(update_video(video_id, status="failed", error_message=str(e)[:500]))
        loop.close()
        context["status"] = "failed"
        context["error"] = str(e)
        raise


def _llm_refine_segment(context: dict, settings) -> dict:
    """Use LLM to pick the best ~40s segment from top hook candidates."""
    hooks = context.get("candidate_hooks", [])

    if not hooks:
        return context

    hooks_text = "\n".join(
        f"Option {i+1} (score={h['score']:.1f}): [{h['start']:.1f}s-{h['end']:.1f}s] {h['text'][:100]}"
        for i, h in enumerate(hooks[:5])
    )

    prompt = f"""You are selecting the best 30-40 second segment for a YouTube Short from a long video.

Each option below shows a hook (opening words) and the time range of the full segment.

TOP HOOK CANDIDATES:
{hooks_text}

Pick the segment most likely to go viral as a standalone Short.
Consider: curiosity, emotional impact, completeness of the thought.

Reply with ONLY the option number (1-5)."""

    try:
        response = generate_text(prompt, max_tokens=10)
        choice = int("".join(c for c in response if c.isdigit())[:1]) - 1
        if 0 <= choice < len(hooks):
            selected = hooks[choice]
            context["selected_start"] = selected["start"]
            context["selected_end"] = selected["end"]
            context["hook_text"] = selected["text"]
    except (ValueError, IndexError):
        pass

    return context
