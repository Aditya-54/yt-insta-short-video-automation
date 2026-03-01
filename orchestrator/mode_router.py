"""
Mode Router — Determines which pipeline to run based on input.
Simple routing: URL → clip mode, topic text → AI mode.
"""
import re


def detect_mode(input_text: str) -> str:
    """Detect whether input is a URL (clip mode) or topic (ai mode)."""
    url_pattern = r'https?://(?:www\.)?(?:youtube\.com|youtu\.be)/\S+'
    if re.match(url_pattern, input_text.strip()):
        return "clip"
    return "ai"


def validate_clip_input(url: str) -> dict:
    url = url.strip()
    yt_pattern = r'https?://(?:www\.)?(?:youtube\.com/watch\?v=|youtu\.be/)[\w-]+'
    if not re.match(yt_pattern, url):
        return {"valid": False, "error": "Invalid YouTube URL"}
    return {"valid": True, "url": url}


def validate_ai_input(topic: str) -> dict:
    topic = topic.strip()
    if len(topic) < 3:
        return {"valid": False, "error": "Topic too short (min 3 characters)"}
    if len(topic) > 500:
        return {"valid": False, "error": "Topic too long (max 500 characters)"}
    return {"valid": True, "topic": topic}
