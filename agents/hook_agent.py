"""
HookAgent — Optimizes the hook (first 3 seconds) for maximum retention.

Mode A (clip): Scores transcript segments using Markov + Zipf and picks best hooks.
Mode B (ai): Rewrites the script hook using Gemini for maximum impact.
"""
import re
import math
from collections import Counter
from agents.base_agent import BaseAgent
from services.gemini_client import generate_text
from database import get_setting_sync


class HookAgent(BaseAgent):
    name = "hook_agent"

    def execute(self, context: dict) -> dict:
        mode = context.get("mode")

        if mode == "clip":
            return self._optimize_clip_hook(context)
        else:
            return self._optimize_ai_hook(context)

    CLIP_TARGET_DURATION = 40

    def _optimize_clip_hook(self, context: dict) -> dict:
        """Score transcript segments by hook potential and extend to target clip duration."""
        transcript = context.get("transcript", [])
        if not transcript:
            raise ValueError("No transcript available for hook optimization")

        total_video_end = max(
            (seg.get("end", 0) for seg in transcript), default=0
        )

        words = [seg["text"].lower() for seg in transcript if "text" in seg]
        word_freq = Counter(words)
        total = len(words)

        scored_segments = []
        window_size = 15

        for i in range(0, len(transcript) - window_size, 5):
            window = transcript[i:i + window_size]
            text = " ".join(s.get("text", "") for s in window)

            zipf_score = sum(
                1.0 / math.log2(word_freq.get(w.lower(), total) + 2)
                for w in text.split()
            )

            has_question = "?" in text
            has_number = bool(re.search(r'\d+', text))
            hook_bonus = (1.5 if has_question else 1.0) * (1.3 if has_number else 1.0)

            score = zipf_score * hook_bonus
            seg_start = window[0].get("start", 0)
            seg_end = min(seg_start + self.CLIP_TARGET_DURATION, total_video_end)

            if seg_end - seg_start < 15:
                continue

            scored_segments.append({
                "start": seg_start,
                "end": seg_end,
                "text": text,
                "score": score,
            })

        scored_segments.sort(key=lambda x: x["score"], reverse=True)
        top_hooks = scored_segments[:5]

        context["candidate_hooks"] = top_hooks
        if top_hooks:
            context["hook_text"] = top_hooks[0]["text"]
            context["selected_start"] = top_hooks[0]["start"]
            context["selected_end"] = top_hooks[0]["end"]

        return context

    def _optimize_ai_hook(self, context: dict) -> dict:
        """Rewrite the script's opening hook for maximum impact."""
        script = context.get("script", "")
        if not script:
            raise ValueError("No script available for hook optimization")

        hook_style = get_setting_sync("hook_style") or "question"
        max_words = int(get_setting_sync("hook_max_words") or "12")

        prompt = f"""Rewrite ONLY the opening hook of this YouTube Shorts script.

CURRENT SCRIPT:
{script}

REQUIREMENTS:
- Style: {hook_style}
- Maximum {max_words} words for the hook
- Must create instant curiosity or shock
- Must make viewer stop scrolling

Return the FULL script with only the hook rewritten. Nothing else."""

        improved = generate_text(prompt, max_tokens=500)
        if improved and len(improved.split()) > 20:
            context["script"] = improved
            context["hook_text"] = improved.split(".")[0].strip()

        return context
