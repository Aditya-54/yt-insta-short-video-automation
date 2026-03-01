"""
AnalyticsAgent — Collects YouTube performance data for uploaded videos.

Runs on 24-hour cycle. Fetches views, CTR, avg view duration, likes.
Uses YouTube Analytics API when available, falls back to Data API v3 basic stats.

Stores all data in the analytics table for the Strategy Agent.
"""
import json
import asyncio
from agents.base_agent import BaseAgent
from services.youtube_analytics import fetch_video_analytics
from database import get_sync_db, insert_analytics


class AnalyticsAgent(BaseAgent):
    name = "analytics_agent"
    max_retries = 1

    def execute(self, context: dict) -> dict:
        conn = get_sync_db()
        cursor = conn.execute(
            "SELECT id, youtube_video_id FROM videos "
            "WHERE youtube_video_id != '' AND status = 'uploaded' "
            "ORDER BY created_at DESC LIMIT 50"
        )
        videos = cursor.fetchall()
        conn.close()

        if not videos:
            self._log("running", "No uploaded videos to analyze")
            context["analytics_results"] = []
            return context

        results = []
        errors = []

        for video in videos:
            vid_id = video["id"]
            yt_id = video["youtube_video_id"]

            try:
                stats = fetch_video_analytics(yt_id)
                if stats:
                    loop = asyncio.new_event_loop()
                    loop.run_until_complete(insert_analytics(
                        video_id=vid_id,
                        views=stats.get("views", 0),
                        likes=stats.get("likes", 0),
                        comments=stats.get("comments", 0),
                        ctr=stats.get("ctr", 0),
                        avg_view_duration=stats.get("avg_view_duration", 0),
                        avg_view_percentage=stats.get("avg_view_percentage", 0),
                        retention_curve=json.dumps(stats.get("retention_curve", [])),
                    ))
                    loop.close()
                    results.append({"video_id": vid_id, "yt_id": yt_id, **stats})
            except Exception as e:
                errors.append({"video_id": vid_id, "error": str(e)})

        self._log("running", f"Analyzed {len(results)} videos, {len(errors)} errors")
        context["analytics_results"] = results
        context["analytics_errors"] = errors
        return context
