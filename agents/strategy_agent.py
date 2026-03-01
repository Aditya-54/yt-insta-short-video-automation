"""
StrategyAgent — The "brain" of the learning loop.

Runs every 24 hours after AnalyticsAgent collects data.
Analyzes performance patterns and adjusts generation parameters.

Uses Gemini to reason about what's working and what's not.
Writes changes to generation_settings and strategy_memory tables.
"""
import json
import asyncio
from agents.base_agent import BaseAgent
from services.gemini_client import generate_text
from database import (
    get_sync_db, get_setting_sync, set_setting_sync,
    record_strategy_change
)


class StrategyAgent(BaseAgent):
    name = "strategy_agent"
    max_retries = 1

    def execute(self, context: dict) -> dict:
        analytics = context.get("analytics_results", [])
        if not analytics:
            self._log("running", "No analytics data — keeping current strategy")
            return context

        performance_summary = self._build_performance_summary(analytics)
        current_settings = self._get_current_strategy()
        recommendations = self._get_ai_recommendations(performance_summary, current_settings)

        if recommendations:
            self._apply_recommendations(recommendations, performance_summary)

        context["strategy_updated"] = True
        context["strategy_recommendations"] = recommendations
        return context

    def _build_performance_summary(self, analytics: list) -> dict:
        if not analytics:
            return {}

        total_views = sum(a.get("views", 0) for a in analytics)
        avg_ctr = sum(a.get("ctr", 0) for a in analytics) / len(analytics)
        avg_duration = sum(a.get("avg_view_duration", 0) for a in analytics) / len(analytics)
        avg_retention = sum(a.get("avg_view_percentage", 0) for a in analytics) / len(analytics)

        return {
            "total_videos": len(analytics),
            "total_views": total_views,
            "avg_ctr": round(avg_ctr, 2),
            "avg_view_duration": round(avg_duration, 2),
            "avg_retention_pct": round(avg_retention, 2),
            "top_performers": sorted(analytics, key=lambda x: x.get("views", 0), reverse=True)[:3],
            "worst_performers": sorted(analytics, key=lambda x: x.get("views", 0))[:3],
        }

    def _get_current_strategy(self) -> dict:
        keys = [
            "niche", "hook_style", "caption_style", "background_template",
            "hook_max_words", "script_target_words", "caption_font_size",
        ]
        return {k: get_setting_sync(k) or "" for k in keys}

    def _get_ai_recommendations(self, performance: dict, current: dict) -> dict:
        prompt = f"""You are an AI YouTube Shorts optimization strategist.

CURRENT PERFORMANCE (last 24-48 hours):
{json.dumps(performance, indent=2, default=str)}

CURRENT STRATEGY SETTINGS:
{json.dumps(current, indent=2)}

AVAILABLE OPTIONS:
- hook_style: question, bold_claim, statistic, story_open, controversy
- caption_style: word_highlight, minimal, karaoke, bold_centered
- niche: technology, science, psychology, history, finance, health, philosophy, true_crime
- hook_max_words: 8-15
- script_target_words: 80-160
- caption_font_size: 36-64

Based on the data, recommend adjustments. Consider:
1. Which niches got more views?
2. Is CTR good (>5% is good)?
3. Is retention good (>50% is good)?
4. Should hook style change?
5. Should script be shorter or longer?

Return ONLY valid JSON with this structure:
{{
    "changes": {{
        "setting_key": "new_value"
    }},
    "reasoning": "One paragraph explanation"
}}

If no changes needed, return: {{"changes": {{}}, "reasoning": "Current strategy performing well"}}"""

        response = generate_text(prompt, max_tokens=500)

        try:
            start = response.find("{")
            end = response.rfind("}") + 1
            if start >= 0 and end > start:
                return json.loads(response[start:end])
        except (json.JSONDecodeError, ValueError):
            self._log("running", f"Could not parse strategy response: {response[:200]}")

        return {"changes": {}, "reasoning": "Parse error — keeping current strategy"}

    def _apply_recommendations(self, recommendations: dict, performance: dict):
        changes = recommendations.get("changes", {})
        reasoning = recommendations.get("reasoning", "")

        valid_keys = {
            "niche", "hook_style", "caption_style", "background_template",
            "hook_max_words", "script_target_words", "caption_font_size",
        }

        loop = asyncio.new_event_loop()
        for key, new_value in changes.items():
            if key not in valid_keys:
                continue

            old_value = get_setting_sync(key) or ""
            if str(new_value) == old_value:
                continue

            set_setting_sync(key, str(new_value))
            loop.run_until_complete(record_strategy_change(
                parameter_name=key,
                old_value=old_value,
                new_value=str(new_value),
                reason=reasoning,
                performance_snapshot=performance,
            ))
            self._log("running", f"Strategy: {key} changed from '{old_value}' to '{new_value}'")

        loop.close()
