"""
VoiceAgent — Generates TTS narration for Mode B.
Skipped in Mode A since audio comes from the source video.

Ported from Workflow2: sentence-by-sentence edge-tts with 3-word caption chunks.
Uses en-US-GuyNeural voice at +5% rate by default.
"""
from agents.base_agent import BaseAgent
from services.tts_service import generate_speech_with_timings
from config import get_settings


class VoiceAgent(BaseAgent):
    name = "voice_agent"

    def execute(self, context: dict) -> dict:
        mode = context.get("mode")
        if mode == "clip":
            return self.skip(context, "Clip mode — audio from source video")

        script = context.get("script", "")
        if not script:
            raise ValueError("No script available for TTS")

        settings = get_settings()
        run_id = context.get("run_id", "unknown")
        output_path = f"{settings.output_dir}/{run_id}_narration.mp3"

        result = generate_speech_with_timings(
            text=script,
            voice=settings.tts_voice,
            output_path=output_path,
        )

        context["narration_path"] = result["audio_path"]
        context["narration_duration"] = result["duration"]
        context["word_timings"] = result["word_timings"]

        self._log("running", f"Narration: {result['duration']:.1f}s, "
                             f"{len(result['word_timings'])} caption chunks")
        return context
