"""
ComposerAgent — Assembles the final 9:16 short video.

Mode A (clip): Crops source to 9:16, burns SRT captions via FFmpeg.
Mode B (ai): Ported from Workflow2 — background + narration + per-frame PIL captions
             with pink-to-yellow highlight strips, 24fps, skip first 5s of background.
"""
import os
import subprocess
import logging
import numpy as np
from agents.base_agent import BaseAgent
from config import get_settings
from services.caption_renderer import (
    prerender_captions, burn_caption_onto_frame,
    REELS_W, REELS_H,
)

logger = logging.getLogger("agents.composer")


class ComposerAgent(BaseAgent):
    name = "composer_agent"
    max_retries = 1

    def execute(self, context: dict) -> dict:
        mode = context.get("mode")
        settings = get_settings()
        run_id = context.get("run_id", "unknown")
        output_path = os.path.join(settings.output_dir, f"{run_id}_final.mp4")

        if mode == "clip":
            self._compose_clip(context, output_path, settings)
        else:
            self._compose_ai(context, output_path, settings)

        if not os.path.exists(output_path):
            raise FileNotFoundError(f"Composition failed — output not found: {output_path}")

        context["final_video_path"] = output_path
        context["output_path"] = output_path
        return context

    # ── Mode A: Clip ──

    def _compose_clip(self, context: dict, output_path: str, settings):
        """Clip mode: slice source video, crop 9:16, burn SRT captions via FFmpeg."""
        from moviepy import VideoFileClip

        source = context.get("source_video_path")
        start = context.get("selected_start", 0)
        end = context.get("selected_end", start + 40)
        from services.video_utils import get_video_duration
        total_dur = get_video_duration(source)
        end = min(end, total_dur)

        clip = VideoFileClip(source).subclipped(start, end)
        clip = self._crop_to_9_16(clip, settings.target_width, settings.target_height)

        temp_path = output_path.replace("_final.mp4", "_nocaptions.mp4")
        clip.write_videofile(
            temp_path,
            codec="libx264",
            audio_codec="aac",
            fps=settings.target_fps,
            preset="ultrafast",
            logger=None,
        )
        clip.close()

        srt_path = context.get("srt_path")
        if srt_path and os.path.exists(srt_path):
            self._burn_captions_ffmpeg(temp_path, srt_path, output_path, context)
            if os.path.exists(output_path):
                os.remove(temp_path)
            else:
                os.rename(temp_path, output_path)
        else:
            os.rename(temp_path, output_path)

    # ── Mode B: AI (Workflow2 style) ──

    def _compose_ai(self, context: dict, output_path: str, settings):
        """
        AI mode — exact Workflow2 composition:
        - Skip first 5s of background video
        - Crop to 9:16 (1080x1920)
        - Overlay narration audio
        - Per-frame PIL caption rendering (pink → yellow highlights)
        - Green-screen outro/subscribe template synced with narration outro line
        - 24fps, ultrafast preset
        """
        from moviepy import VideoFileClip, AudioFileClip
        from moviepy import concatenate_videoclips, concatenate_audioclips
        from PIL import Image

        bg_path = context.get("background_video_path")
        narration_path = context.get("narration_path")
        narration_duration = context.get("narration_duration", 60)
        word_timings = context.get("word_timings", [])
        game_template = context.get("background_template", "")
        outro_template_path = context.get("outro_template_path")

        audio = AudioFileClip(narration_path)
        target_dur = max(float(narration_duration), audio.duration) + 0.5
        logger.info(f"Narration: {audio.duration:.1f}s, initial video target: {target_dur:.1f}s")

        # Compute outro overlay timing BEFORE loading background
        outro_clip = None
        overlay_start = target_dur
        outro_narration_start = context.get("outro_narration_start", target_dur)
        if outro_template_path and os.path.exists(outro_template_path):
            try:
                outro_clip = VideoFileClip(outro_template_path)
                overlay_dur = outro_clip.duration / 2.0
                overlay_start = outro_narration_start
                target_dur = max(target_dur, overlay_start + overlay_dur + 0.5)
                # Cap to avoid stretched video: never exceed narration + 8s
                max_dur = float(narration_duration) + 8.0
                target_dur = min(target_dur, max_dur)

                # Use TTS outro only — do NOT mix template audio to avoid voice duplication
                # (LLM sometimes adds "subscribe" in middle; template + TTS = repeated dialogue)
                # The overlay is visual only; TTS says the outro line.

                logger.info(f"Subscribe overlay: {outro_clip.duration:.1f}s template -> "
                           f"{overlay_dur:.1f}s at 2x, synced at {overlay_start:.1f}s "
                           f"| final video: {target_dur:.1f}s")
            except Exception as e:
                logger.warning(f"Failed to load outro template: {e}")
                outro_clip = None

        # Load background with final target_dur, skip first 5s, loop if needed
        bg = VideoFileClip(bg_path)
        skip = min(5, bg.duration * 0.1)
        if bg.duration > skip + target_dur:
            bg = bg.subclipped(skip, skip + target_dur)
        elif bg.duration > skip:
            bg = bg.subclipped(skip)
        if bg.duration < target_dur:
            clips = [bg]
            while sum(c.duration for c in clips) < target_dur:
                clips.append(bg)
            bg = concatenate_videoclips(clips).subclipped(0, target_dur)
        else:
            bg = bg.subclipped(0, target_dur)

        bg = self._crop_to_9_16(bg, REELS_W, REELS_H)

        run_id = context.get("run_id", "unknown")
        audio = self._fit_audio_to_duration(audio, target_dur, os.path.dirname(output_path), run_id)
        bg = bg.with_audio(audio).with_fps(24)

        # Pre-render caption overlays
        prerendered = []
        if word_timings:
            try:
                prerendered = prerender_captions(
                    word_timings, REELS_W, REELS_H,
                    game_template=game_template,
                )
                logger.info(f"Captions ready: {len(prerendered)} segments")
            except Exception as e:
                logger.warning(f"Caption pre-render failed: {e}")

        if prerendered or outro_clip is not None:
            _outro = outro_clip
            _ov_start = overlay_start
            _caps = prerendered
            _w, _h = REELS_W, REELS_H

            def _apply_effects(get_frame, t):
                frame = get_frame(t)
                if _outro is not None and t >= _ov_start:
                    t_in_template = (t - _ov_start) * 2.0
                    ov = self._get_outro_overlay_frame(_outro, t_in_template, _w, _h)
                    if ov is not None:
                        frame = self._composite_green_screen(frame, ov)
                if _caps:
                    frame = burn_caption_onto_frame(frame, t, _caps)
                return frame

            bg = bg.transform(_apply_effects)

        bg.write_videofile(
            output_path,
            codec="libx264",
            audio_codec="aac",
            fps=24,
            preset="ultrafast",
            threads=os.cpu_count() or 4,
            logger=None,
        )
        audio.close()
        bg.close()
        if outro_clip is not None:
            outro_clip.close()

    # ── Shared helpers ──

    def _crop_to_9_16(self, clip, target_w: int, target_h: int):
        """Crop and resize to 9:16 aspect ratio."""
        w, h = clip.size
        target_ratio = 9 / 16
        current_ratio = w / h

        if current_ratio > target_ratio:
            new_w = int(h * target_ratio)
            x_center = w // 2
            clip = clip.cropped(x1=x_center - new_w // 2, x2=x_center + new_w // 2)
        elif current_ratio < target_ratio:
            new_h = int(w / target_ratio)
            y_center = h // 2
            clip = clip.cropped(y1=y_center - new_h // 2, y2=y_center + new_h // 2)

        return clip.resized((target_w, target_h))

    def _fit_audio_to_duration(self, audio, target: float, work_dir: str, run_id: str = "unknown"):
        """Pad with silence if short, trim if long — matches Workflow2 behavior. Uses run_id for unique temp path."""
        from moviepy import AudioClip, concatenate_audioclips

        if abs(audio.duration - target) < 0.5:
            return audio
        if audio.duration > target:
            return audio.subclipped(0, target)

        silence_dur = target - audio.duration
        silence = AudioClip(lambda t: [0, 0], duration=silence_dur, fps=44100)
        combined = concatenate_audioclips([audio, silence])
        padded_path = os.path.join(work_dir, f"{run_id}_padded_audio.mp3")
        combined.write_audiofile(padded_path, logger=None)
        combined.close()
        silence.close()
        from moviepy import AudioFileClip
        return AudioFileClip(padded_path)

    def _composite_green_screen(self, bg_frame: np.ndarray, overlay_frame: np.ndarray,
                                 threshold: float = 80.0) -> np.ndarray:
        """Composite overlay onto background, treating green pixels as transparent."""
        r = overlay_frame[:, :, 0].astype(np.float32)
        g = overlay_frame[:, :, 1].astype(np.float32)
        b = overlay_frame[:, :, 2].astype(np.float32)
        greenness = g - np.maximum(r, b)
        alpha = np.clip(1.0 - greenness / threshold, 0.0, 1.0)[:, :, np.newaxis]
        result = overlay_frame.astype(np.float32) * alpha + bg_frame.astype(np.float32) * (1.0 - alpha)
        return np.clip(result, 0, 255).astype(np.uint8)

    def _get_outro_overlay_frame(self, template_clip, t_in_template: float,
                                  target_w: int, target_h: int) -> np.ndarray | None:
        """Get a frame from the outro template, resized and centered on green for keying."""
        from PIL import Image
        if t_in_template < 0 or t_in_template >= template_clip.duration:
            return None
        frame = template_clip.get_frame(t_in_template)
        th, tw = frame.shape[:2]
        scale = target_w / tw
        new_h = int(th * scale)
        pil_img = Image.fromarray(frame).resize((target_w, new_h), Image.LANCZOS)
        full = Image.new("RGB", (target_w, target_h), (0, 255, 0))
        full.paste(pil_img, (0, (target_h - new_h) // 2))
        return np.array(full)

    def _burn_captions_ffmpeg(self, video_path: str, srt_path: str,
                               output_path: str, context: dict):
        """Burn SRT captions via FFmpeg (clip mode only)."""
        font_size = context.get("caption_font_size", 24)
        style = (
            f"FontName=Arial,FontSize={font_size},PrimaryColour=&H00FFFFFF,"
            f"OutlineColour=&H00000000,BackColour=&H80000000,"
            f"Bold=1,Outline=2,Shadow=1,MarginV=80,Alignment=2"
        )
        srt_escaped = srt_path.replace("\\", "/").replace(":", "\\:")

        cmd = [
            "ffmpeg", "-y",
            "-i", video_path,
            "-vf", f"subtitles='{srt_escaped}':force_style='{style}'",
            "-c:a", "copy",
            "-preset", "ultrafast",
            output_path,
        ]

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if result.returncode != 0:
            raise RuntimeError(f"FFmpeg caption burn failed: {result.stderr[:500]}")
