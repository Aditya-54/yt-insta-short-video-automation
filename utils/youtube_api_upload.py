"""
Upload Shorts via YouTube Data API v3 (OAuth 2.0).
Uses your default browser for one-time sign-in — no "browser may not be secure" block.
Free tier: 10,000 quota units/day; upload costs 1600 units (~6 uploads/day).
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

logger = logging.getLogger("shorts_pipeline.youtube_api")

# OAuth scopes for uploading to YouTube
SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube"]
# Fixed port so redirect_uri is predictable — must match Google Cloud Console (see RUN_FULL_AUTOMATION.md)
# Avoid 8080 on Windows (often in use or reserved); 8765 is usually free. Override with env OAUTH_REDIRECT_PORT.
OAUTH_REDIRECT_PORT = int(os.environ.get("OAUTH_REDIRECT_PORT", "8765"))
# Category 22 = People & Blogs; 15 = Pets & Animals; 28 = Science & Technology
DEFAULT_CATEGORY_ID = "22"
# Shorts are auto-detected by YouTube when video is vertical and under 60s


def _get_credentials(client_secrets_path: str, token_path: str):
    """Load saved token or run OAuth flow (opens default browser for sign-in)."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    creds = None
    if os.path.exists(token_path):
        creds = Credentials.from_authorized_user_file(token_path, SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(client_secrets_path):
                raise FileNotFoundError(
                    f"Missing {client_secrets_path}. Download OAuth client credentials from "
                    "Google Cloud Console (APIs & Services → Credentials → Create OAuth 2.0 Client ID → Desktop app)."
                )
            flow = InstalledAppFlow.from_client_secrets_file(client_secrets_path, SCOPES)
            # Fixed port so redirect_uri = http://localhost:8765/ — add this in Google Cloud Console
            creds = flow.run_local_server(port=OAUTH_REDIRECT_PORT)
        with open(token_path, "w") as f:
            f.write(creds.to_json())
    return creds


def upload_video(
    video_path: str,
    title: str = "Short",
    description: str = "",
    privacy: str = "private",
    client_secrets_path: str | None = None,
    token_path: str | None = None,
) -> str | None:
    """
    Upload a video (Short) via YouTube Data API v3.
    Returns the uploaded video ID, or None on failure.
    One-time: run with valid client_secrets_path; browser opens for Google sign-in; token saved.
    """
    try:
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload
        from googleapiclient.errors import HttpError
    except ImportError:
        logger.warning("google-api-python-client not installed; pip install google-api-python-client google-auth-oauthlib google-auth-httplib2")
        return None

    video_path = Path(video_path)
    if not video_path.is_file():
        logger.error("Video file not found: %s", video_path)
        return None

    base_dir = Path(__file__).resolve().parent.parent
    client_secrets_path = client_secrets_path or os.environ.get("YOUTUBE_CLIENT_SECRETS", str(base_dir / "client_secrets.json"))
    token_path = token_path or os.environ.get("YOUTUBE_TOKEN_FILE", str(base_dir / "youtube_token.json"))

    try:
        creds = _get_credentials(client_secrets_path, token_path)
        youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)

        body = {
            "snippet": {
                "title": title[:100],
                "description": description[:5000] or "Created by Fantasia Shorts pipeline.",
                "categoryId": DEFAULT_CATEGORY_ID,
                "tags": ["shorts", "short"],
            },
            "status": {
                "privacyStatus": privacy,
                "selfDeclaredMadeForKids": False,
            },
        }

        media = MediaFileUpload(
            str(video_path),
            mimetype="video/mp4",
            resumable=True,
            chunksize=1024 * 1024,
        )

        request = youtube.videos().insert(
            part="snippet,status",
            body=body,
            media_body=media,
        )
        response = request.execute()
        video_id = response.get("id")
        logger.info("Uploaded to YouTube: video ID %s", video_id)
        return video_id
    except HttpError as e:
        logger.exception("YouTube API error: %s", e)
        return None
    except Exception as e:
        logger.exception("Upload failed: %s", e)
        return None


def run_one_time_auth(
    client_secrets_path: str | None = None,
    token_path: str | None = None,
) -> bool:
    """
    Run the OAuth flow once: opens your default browser for Google sign-in, saves token.
    Call this once before using upload_video. Uses client_secrets.json in project root by default.
    """
    base_dir = Path(__file__).resolve().parent.parent / "credentials"
    client_secrets_path = client_secrets_path or os.environ.get("YOUTUBE_CLIENT_SECRETS", str(base_dir / "client_secrets.json"))
    token_path = token_path or os.environ.get("YOUTUBE_TOKEN_FILE", str(base_dir / "youtube_token.json"))

    if not os.path.exists(client_secrets_path):
        print(f"Place your OAuth client secrets file at: {client_secrets_path}")
        print("Get it from: https://console.cloud.google.com/apis/credentials → Create OAuth 2.0 Client ID → Desktop app → Download JSON")
        return False
    try:
        _get_credentials(client_secrets_path, token_path)
        print(f"Success. Token saved to {token_path}. You can now run the pipeline to upload.")
        return True
    except Exception as e:
        print(f"Auth failed: {e}")
        return False
