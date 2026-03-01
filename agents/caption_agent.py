"""
CaptionAgent — Generates captions/subtitles.

Mode A (clip): Extracts captions from the full transcript for the selected time range,
               generates SRT for FFmpeg burning.
Mode B (ai):   Word timings from VoiceAgent are passed through to ComposerAgent
               which does per-frame PIL rendering (Workflow2 style).
               CaptionAgent just validates timings are present.
"""
from agents.base_agent import BaseAgent
from services.caption_renderer import transcript_to_srt
from database import get_setting_sync
from config import get_settings


class CaptionAgent(BaseAgent):
    name = "caption_agent"

    def execute(self, context: dict) -> dict:
        mode = context.get("mode")
        caption_style = context.get("caption_style") or get_setting_sync("caption_style") or "word_highlight"
        settings = get_settings()
        run_id = context.get("run_id", "unknown")

        if mode == "clip":
            return self._caption_from_transcript(context, caption_style, settings, run_id)
        else:
            return self._caption_for_ai_mode(context, caption_style)

    def _caption_from_transcript(self, context, caption_style, settings, run_id):
        """Clip mode: extract captions from the full Whisper transcript for the selected segment."""
        transcript = context.get("transcript", [])
        selected_start = context.get("selected_start", 0)
        selected_end = context.get("selected_end", selected_start + settings.max_short_duration)

        if not transcript:
            raise ValueError("No transcript available — Whisper transcription may have failed")

        clipped_words = []
        for word in transcript:
            word_start = word.get("start", 0)
            word_end = word.get("end", 0)
            if word_start >= selected_start and word_end <= selected_end:
                clipped_words.append({
                    "text": word.get("text", ""),
                    "start": round(word_start - selected_start, 3),
                    "end": round(word_end - selected_start, 3),
                })

        if not clipped_words:
            self._log("running", f"No words in exact range {selected_start:.1f}s-{selected_end:.1f}s, widening")
            for word in transcript:
                ws = word.get("start", 0)
                we = word.get("end", 0)
                if ws >= selected_start - 2 and we <= selected_end + 2:
                    clipped_words.append({
                        "text": word.get("text", ""),
                        "start": round(max(0, ws - selected_start), 3),
                        "end": round(max(0, we - selected_start), 3),
                    })

        srt_path = f"{settings.output_dir}/{run_id}_captions.srt"
        srt_content = transcript_to_srt(clipped_words)

        with open(srt_path, "w", encoding="utf-8") as f:
            f.write(srt_content)

        context["srt_path"] = srt_path
        context["caption_segments"] = clipped_words
        context["caption_style"] = caption_style
        self._log("running", f"Generated SRT: {len(clipped_words)} words for "
                             f"{selected_end - selected_start:.1f}s clip")
        return context

    def _caption_for_ai_mode(self, context, caption_style):
        """
        AI mode: word_timings from VoiceAgent are passed directly to ComposerAgent.
        ComposerAgent does per-frame PIL rendering (pink/yellow highlights).
        We just validate the data is present.
        """
        word_timings = context.get("word_timings", [])

        if not word_timings:
            self._log("running", "No word timings from TTS — video will have no captions")
        else:
            self._log("running", f"Caption data ready: {len(word_timings)} segments for per-frame rendering")

        context["caption_style"] = caption_style
        return context
