from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}


@dataclass(frozen=True)
class Config:
    gemini_api_key: str
    gemini_model: str
    youtube_client_secrets_file: Path
    youtube_token_file: Path
    youtube_privacy_status: str
    youtube_category_id: str
    hook_duration_seconds: float
    hook_position: str
    clips_dir: Path
    ready_dir: Path
    uploaded_dir: Path
    logs_dir: Path
    lock_file: Path
    poll_interval_seconds: float

    @classmethod
    def load(cls) -> "Config":
        def resolve_path(env_key: str, default: str) -> Path:
            raw = os.getenv(env_key, default).strip()
            p = Path(raw)
            return p if p.is_absolute() else (BASE_DIR / p)

        privacy = os.getenv("YOUTUBE_PRIVACY_STATUS", "private").strip().lower()
        if privacy not in {"private", "unlisted", "public"}:
            privacy = "private"

        try:
            hook_duration = float(os.getenv("HOOK_DURATION_SECONDS", "0").strip())
        except ValueError:
            hook_duration = 0.0

        position = os.getenv("HOOK_POSITION", "top").strip().lower()
        if position not in {"top", "center", "bottom"}:
            position = "top"

        try:
            poll_interval = float(os.getenv("POLL_INTERVAL_SECONDS", "15").strip())
        except ValueError:
            poll_interval = 15.0

        return cls(
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
            youtube_client_secrets_file=resolve_path(
                "YOUTUBE_CLIENT_SECRETS_FILE", "client_secrets.json"
            ),
            youtube_token_file=resolve_path("YOUTUBE_TOKEN_FILE", "token.json"),
            youtube_privacy_status=privacy,
            youtube_category_id=os.getenv("YOUTUBE_CATEGORY_ID", "22").strip(),
            hook_duration_seconds=max(0.0, hook_duration),
            hook_position=position,
            clips_dir=resolve_path("CLIPS_DIR", "clips"),
            ready_dir=resolve_path("READY_DIR", "ready"),
            uploaded_dir=resolve_path("UPLOADED_DIR", "uploaded"),
            logs_dir=BASE_DIR / "logs",
            lock_file=BASE_DIR / "automation.lock",
            poll_interval_seconds=max(2.0, poll_interval),
        )

    def ensure_directories(self) -> None:
        self.clips_dir.mkdir(parents=True, exist_ok=True)
        self.ready_dir.mkdir(parents=True, exist_ok=True)
        self.uploaded_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
