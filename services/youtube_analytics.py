"""
YouTube analytics fetching service.
Uses YouTube Data API v3 for basic stats (views, likes, comments).
YouTube Analytics API integration can be added for CTR and retention.
"""
import os
import logging
from googleapiclient.discovery import build
from google.oauth2.credentials import Credentials
from config import get_settings

logger = logging.getLogger("services.youtube_analytics")

SCOPES = [
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]


def fetch_video_analytics(youtube_video_id: str) -> dict:
    """
    Fetch analytics for a single video.
    Returns dict with views, likes, comments, and estimated CTR/retention.
    """
    settings = get_settings()
    token_path = settings.youtube_token_path

    if not os.path.exists(token_path):
        logger.warning("No YouTube token — cannot fetch analytics")
        return {}

    try:
        creds = Credentials.from_authorized_user_file(token_path)
        youtube = build("youtube", "v3", credentials=creds)

        response = youtube.videos().list(
            part="statistics,contentDetails",
            id=youtube_video_id,
        ).execute()

        items = response.get("items", [])
        if not items:
            return {}

        stats = items[0].get("statistics", {})

        return {
            "views": int(stats.get("viewCount", 0)),
            "likes": int(stats.get("likeCount", 0)),
            "comments": int(stats.get("commentCount", 0)),
            "ctr": 0.0,
            "avg_view_duration": 0.0,
            "avg_view_percentage": 0.0,
            "retention_curve": [],
        }

    except Exception as e:
        logger.error(f"Failed to fetch analytics for {youtube_video_id}: {e}")
        return {}
