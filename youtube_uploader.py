from __future__ import annotations

import logging
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from ai_generator import ClipMetadata

logger = logging.getLogger(__name__)
YOUTUBE_UPLOAD_SCOPE = ["https://www.googleapis.com/auth/youtube.upload"]


def get_authenticated_youtube_service(
    client_secrets_file: Path,
    token_file: Path,
):
    """Authenticate with YouTube Data API v3 using OAuth2 and cache token.json."""
    if not client_secrets_file.exists():
        raise FileNotFoundError(
            f"YouTube client secrets file not found: {client_secrets_file}\n"
            "Download OAuth 2.0 Desktop Client JSON from Google Cloud Console and save it there."
        )

    creds: Credentials | None = None
    if token_file.exists():
        creds = Credentials.from_authorized_user_file(str(token_file), YOUTUBE_UPLOAD_SCOPE)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(
                str(client_secrets_file),
                YOUTUBE_UPLOAD_SCOPE,
            )
            creds = flow.run_local_server(port=0)

        token_file.parent.mkdir(parents=True, exist_ok=True)
        token_file.write_text(creds.to_json(), encoding="utf-8")

    return build("youtube", "v3", credentials=creds)


def upload_video(
    video_path: Path,
    metadata: ClipMetadata,
    client_secrets_file: Path,
    token_file: Path,
    privacy_status: str = "private",
    category_id: str = "22",
) -> str:
    """Upload a video to YouTube with title, description, tags, and privacy status."""
    youtube = get_authenticated_youtube_service(client_secrets_file, token_file)

    body = {
        "snippet": {
            "title": metadata.title[:100],
            "description": metadata.description,
            "tags": metadata.tags,
            "categoryId": category_id,
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(
        str(video_path),
        mimetype="video/mp4",
        chunksize=8 * 1024 * 1024,
        resumable=True,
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
            pct = int(status.progress() * 100)
            logger.info("Upload progress: %d%%", pct)

    video_id = response["id"]
    logger.info("Uploaded! https://www.youtube.com/watch?v=%s", video_id)
    return video_id
