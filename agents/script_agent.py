"""
ScriptAgent — Generates AI scripts for Mode B (AI mode).
Skipped in Mode A (clip mode) since the content comes from the source video.

Ported from Workflow2:
- Word count targets duration (2.2 words/sec)
- No calls to action in script (outro is appended separately by pipeline)
- DuckDuckGo research + LLM for script
"""
from agents.base_agent import BaseAgent
from services.gemini_client import generate_text
from services.search_service import research_topic
from database import get_setting_sync

WORDS_PER_SECOND = 2.8
MIN_FILL_RATIO = 0.90


class ScriptAgent(BaseAgent):
    name = "script_agent"
    max_retries = 3
    retry_delay = 15.0

    def execute(self, context: dict) -> dict:
        mode = context.get("mode")
        if mode == "clip":
            return self.skip(context, "Clip mode — no script generation needed")

        topic = context.get("topic", "")
        niche = context.get("niche", get_setting_sync("niche") or "technology")
        hook_style = get_setting_sync("hook_style") or "question"
        content_target = context.get("content_target", context.get("duration_seconds", 60))

        word_target = context.get("word_target") or int(content_target * WORDS_PER_SECOND)
        word_min = int(word_target * MIN_FILL_RATIO)

        research = research_topic(topic, max_results=5)

        prompt = f"""You are writing the script for an Instagram Reel / YouTube Short.
It must be engaging, punchy, and hook the viewer from the very first sentence.

TOPIC: {topic}
NICHE: {niche}
HOOK STYLE: {hook_style} (use this style for the opening line)
TARGET LENGTH: {word_target} words (for {content_target:.0f} seconds of spoken content)

RESEARCH CONTEXT:
{research}

RULES:
1. Start with a strong hook — a surprising fact, question, or bold claim ({hook_style} style)
2. Use short, punchy sentences. Be conversational and energetic.
3. No intros like "Hey guys" or "Today we will". No bullet points or lists.
4. NEVER include any calls to action (subscribe, like, follow, comment, share, hit the bell) — the outro is added automatically at the end.
5. NEVER mention the channel, page, or platform.
6. Do NOT write a conclusion or ending line. Just end with the last interesting fact. No "For more" or "Stay tuned" — the system adds the subscribe outro automatically.
7. Give real, interesting, detailed information. Include specific facts, numbers, examples.
8. Keep talking about the topic for the FULL duration. Do not cut short.
9. Write EXACTLY between {word_min} and {word_target} words. Aim for {word_target} words.
10. Output ONLY the spoken script text, nothing else. No labels, no stage directions.

CRITICAL: The script MUST be at least {word_min} words to fill {content_target:.0f} seconds of video.
Write more rather than less — it is much better to overshoot than undershoot."""

        script = generate_text(prompt, max_tokens=1200)

        if not script or len(script.split()) < 20:
            raise ValueError(f"Script too short: {len(script.split()) if script else 0} words")

        word_count = len(script.split())
        self._log("running", f"Generated script: {word_count} words "
                             f"(target {word_min}-{word_target} for {content_target:.0f}s content)")

        context["script"] = script
        context["hook_text"] = script.split(".")[0].strip()
        context["niche"] = niche
        return context
