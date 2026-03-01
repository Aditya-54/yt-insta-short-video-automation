"""
Centralized configuration for the AI Shorts Engine.
All environment variables and defaults in one place.
"""
import os
from pathlib import Path
from pydantic_settings import BaseSettings
from dotenv import load_dotenv

load_dotenv(override=True)

BASE_DIR = Path(__file__).parent.resolve()


class Settings(BaseSettings):
    # --- API Keys ---
    gemini_api_key: str = ""
    groq_api_key: str = ""
    youtube_client_secrets: str = str(BASE_DIR / "credentials" / "client_secrets.json")
    youtube_token_path: str = str(BASE_DIR / "credentials" / "youtube_token.json")

    # --- Paths ---
    output_dir: str = str(BASE_DIR / "output")
    background_videos_dir: str = str(BASE_DIR / "background_videos")
    database_path: str = str(BASE_DIR / "data" / "engine.db")

    # --- TTS (Workflow2 defaults) ---
    tts_voice: str = "en-US-GuyNeural"
    tts_rate: str = "+5%"
    tts_volume: str = "+0%"
    tts_pitch: str = "+0Hz"

    # --- Whisper ---
    whisper_model: str = "base"

    # --- Video Defaults ---
    target_width: int = 1080
    target_height: int = 1920
    max_short_duration: int = 59
    min_short_duration: int = 15
    target_fps: int = 30

    # --- Scheduler ---
    shuffle_interval_hours: int = 4
    strategy_interval_hours: int = 24
    queue_interval_minutes: int = 10

    # --- Server ---
    host: str = "0.0.0.0"
    port: int = 8000
    debug: bool = True

    class Config:
        env_file = ".env"
        extra = "ignore"


_settings = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def get_youtube_client_secrets_path() -> str:
    """Return path to YouTube OAuth client secrets file.
    Tries client_secrets.json first, then client_secret.json (Google often names the download client_secret*.json)."""
    creds_dir = BASE_DIR / "credentials"
    for name in ("client_secrets.json", "client_secret.json"):
        path = creds_dir / name
        if path.is_file():
            return str(path)
    return str(creds_dir / "client_secrets.json")


def ensure_dirs():
    s = get_settings()
    for d in [s.output_dir, s.background_videos_dir, os.path.dirname(s.database_path)]:
        os.makedirs(d, exist_ok=True)
