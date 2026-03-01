"""
ResearchAgent — Auto-discovers topics and plans diverse video queue items.

Runs when queue is empty or below threshold.
Uses recent video history, DuckDuckGo trending search, and LLM to plan
2-4 videos with mixed modes (AI vs clip), varied niches and backgrounds.
"""
import json
import logging
from agents.base_agent import BaseAgent
from services.gemini_client import generate_text
from services.search_service import research_topic, search_trending_topics, search_trending_youtube_urls
from database import get_sync_db, get_setting_sync, add_to_queue, get_queue_sync, QUEUE_MAX_SIZE

logger = logging.getLogger("agents.research")


class ResearchAgent(BaseAgent):
    name = "research_agent"
    max_retries = 2
    retry_delay = 5.0

    NICHE_POOL = ["technology", "science", "psychology", "history", "finance", "health"]
    BACKGROUND_POOL = ["subway_surfers", "minecraft", "temple_run"]

    def execute(self, context: dict) -> dict:
        current_count = len(get_queue_sync())
        slots = max(0, QUEUE_MAX_SIZE - current_count)
        if slots < 1:
            self._log("skipped", "Queue full or nearly full")
            return context

        recent = self._get_recent_history()
        best_min, best_max = self._get_best_durations(recent)
        trending_topics = search_trending_topics(self.NICHE_POOL[:4], max_results_per_niche=2)
        clip_urls = search_trending_youtube_urls(max_results=3)

        plan = self._get_llm_plan(recent, trending_topics, clip_urls, slots, best_min, best_max)
        if not plan or not plan.get("videos"):
            self._log("running", "LLM returned no valid plan")
            return context

        added = 0
        for item in plan["videos"][:slots]:
            qid = add_to_queue(
                mode=item.get("mode", "ai"),
                title=item.get("title", ""),
                topic=item.get("topic", ""),
                source_url=item.get("source_url", ""),
                niche=item.get("niche", ""),
                background_template=item.get("background_template", ""),
                duration_seconds=int(item.get("duration_seconds", 60)),
                add_captions=True,
                priority=10,
                research_reasoning=item.get("reasoning", plan.get("overall_reasoning", "")),
            )
            if qid:
                added += 1
                self._log("running", f"Queued: {item.get('mode')} — {item.get('title', item.get('topic', ''))[:50]}")

        context["research_added"] = added
        return context

    def _get_recent_history(self) -> list[dict]:
        conn = get_sync_db()
        cursor = conn.execute(
            """SELECT mode, niche, background_template, topic, title, source_url, duration_seconds
               FROM videos WHERE status IN ('rendered','uploaded') ORDER BY created_at DESC LIMIT 10"""
        )
        rows = cursor.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def _get_best_durations(self, recent: list[dict]) -> tuple[int, int]:
        """Return (min_sec, max_sec) from recent video durations for history-based targeting."""
        durations = [int(r.get("duration_seconds") or 60) for r in recent if r.get("duration_seconds")]
        if not durations:
            return (55, 65)
        avg = sum(durations) / len(durations)
        return (max(45, int(avg - 5)), min(90, int(avg + 5)))

    def _get_llm_plan(self, recent: list, trending: dict, clip_urls: list, slots: int,
                      best_min: int = 55, best_max: int = 65) -> dict | None:
        recent_summary = json.dumps([{k: v for k, v in r.items() if v} for r in recent], default=str) if recent else "[]"
        trending_summary = json.dumps({k: v[:500] for k, v in trending.items()}, default=str) if trending else "{}"

        prompt = f"""You are planning the next YouTube Shorts for an autonomous AI pipeline.

RECENT VIDEOS (last 10):
{recent_summary}

TRENDING TOPICS (per niche):
{trending_summary}

AVAILABLE CLIP URLS (use for clip mode, pick the most promising):
{json.dumps(clip_urls[:5])}

AVAILABLE BACKGROUNDS: subway_surfers, minecraft, temple_run

DIVERSITY RULES:
1. Mix modes: if recent videos were mostly AI, plan some clips; vice versa
2. Vary backgrounds: avoid repeating the same background as the last 2 videos
3. Vary niches: don't use the same niche consecutively
4. Use trending topics for AI mode when available
5. For clip mode, pick a URL from the list and suggest a title based on the video
6. For duration_seconds: prefer {best_min}-{best_max} based on recent successful video lengths

Plan between 2 and {min(slots, 4)} videos. Return ONLY valid JSON:
{{
    "overall_reasoning": "One sentence explaining the plan",
    "videos": [
        {{
            "mode": "ai" or "clip",
            "title": "Short title for the video",
            "topic": "topic for AI mode (empty for clip)",
            "source_url": "YouTube URL for clip mode (empty for AI)",
            "niche": "technology|science|psychology|history|finance|health",
            "background_template": "subway_surfers|minecraft|temple_run",
            "duration_seconds": {best_min},
            "reasoning": "Why this video"
        }}
    ]
}}

For clip mode, source_url MUST be one of the URLs from the list. For AI mode, topic should come from trending or be a timely topic."""

        try:
            response = generate_text(prompt, max_tokens=800)
            start = response.find("{")
            end = response.rfind("}") + 1
            if start >= 0 and end > start:
                return json.loads(response[start:end])
        except (json.JSONDecodeError, ValueError) as e:
            self._log("running", f"Plan parse error: {e}")
        return None
