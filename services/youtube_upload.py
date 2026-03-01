"""
YouTube Data API v3 upload service.
Unified upload logic extracted from Workflow1.
Handles OAuth flow and resumable uploads.
"""
import os
import logging
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

logger = logging.getLogger("services.youtube_upload")

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def get_authenticated_service(client_secrets_path: str, token_path: str):
    """Get authenticated YouTube service, handling token refresh."""
    creds = None

    if os.path.exists(token_path):
        creds = Credentials.from_authorized_user_file(token_path, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(client_secrets_path):
                raise FileNotFoundError(
                    f"YouTube client_secrets.json not found at {client_secrets_path}. "
                    "Download from Google Cloud Console."
                )
            flow = InstalledAppFlow.from_client_secrets_file(client_secrets_path, SCOPES)
            creds = flow.run_local_server(port=0)

        with open(token_path, "w") as f:
            f.write(creds.to_json())

    return build("youtube", "v3", credentials=creds)


def upload_video(
    video_path: str,
    title: str,
    description: str = "",
    tags: list = None,
    privacy_status: str = "public",
    client_secrets_path: str = "",
    token_path: str = "",
) -> dict:
    """Upload a video to YouTube. Returns response dict with video ID."""
    youtube = get_authenticated_service(client_secrets_path, token_path)

    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:5000],
            "tags": tags or [],
            "categoryId": "22",
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(
        video_path,
        mimetype="video/mp4",
        resumable=True,
        chunksize=10 * 1024 * 1024,
    )

    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
    )

    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            logger.info(f"Upload progress: {int(status.progress() * 100)}%")

    video_id = response.get("id", "")
    logger.info(f"Upload complete: https://youtube.com/watch?v={video_id}")
    return response


def run_one_time_auth(client_secrets_path: str, token_path: str):
    """Run OAuth flow once to generate token. Call from CLI."""
    service = get_authenticated_service(client_secrets_path, token_path)
    logger.info("Authentication successful. Token saved.")
    return service
