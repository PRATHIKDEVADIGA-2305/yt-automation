from __future__ import annotations

import json
import logging
import time
from pathlib import Path

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class ClipMetadata(BaseModel):
    hook_text: str = Field(
        description=(
            "A short, punchy on-screen hook (3 to 8 words, plain text, no emojis) "
            "tailored to the specific moment to stop viewers from scrolling in the first 3 seconds."
        )
    )
    title: str = Field(
        description=(
            "Compelling, specific YouTube Shorts title under 95 characters describing the "
            "exact moment, ending with 1 to 2 fitting emojis (e.g. 'BeastBoyShub Accidentally Taunted a Cop in GTA 6 🎉😵‍💫')."
        )
    )
    description: str = Field(
        description=(
            "1 to 2 punchy sentences summarizing what happens in this specific clip, "
            "followed by a blank line and 10 to 12 relevant lowercase hashtags "
            "(including creator/game if known, #shorts #viral #trending #fyp #youtubeshorts)."
        )
    )
    tags: list[str] = Field(
        description="8 to 12 concise, relevant YouTube search tags."
    )


SYSTEM_PROMPT = """You are an expert YouTube Shorts & gaming content strategist.
Analyze the provided clip (transcript/video and folder/file context) and generate unique, clip-specific metadata in this exact style:

IMPORTANT ACCURACY & SPELLING RULES:
- The provided .srt transcript comes from automated speech-to-text and often contains phonetic typos or misheard words (e.g., "Lasya" instead of "Lucia", misheard game/creator names, or broken Hinglish). Always infer the true intended words, character names, game names, and creator names from context and fix all spelling mistakes.
- Double-check spelling and grammar across hook_text, title, and description — zero typos allowed.
- Write hook_text, title, and description in clean, natural English.

1. hook_text: A bold, curiosity-driven on-screen hook (3 to 7 words max, plain text, NO emojis) specific to what happens in this clip.
2. title: A catchy, specific YouTube title under 95 characters describing the exact moment, ending with 1-2 fitting emojis.
   Style example: "BeastBoyShub Accidentally Taunted a Cop in GTA 6 🎉😵‍💫"
3. description: 1-2 engaging sentences summarizing the exact moment in the clip, followed by a blank line and a block of 10-12 relevant hashtags (creator, game/topic, #shorts #viral #trending #fyp #youtubeshorts, etc.).
   Style example:
   "Trying to talk to an NPC, BeastBoyShub accidentally taunts a police officer and ends up in a chaotic high-speed chase!

   #beastboyshub #bbs #gta6 #gta6police #funnygaming #shorts #viral #trending #fyp #youtubeshorts #indiangaming #gtavi #comedy"
4. tags: 8 to 12 relevant YouTube search tags.

Never use generic placeholder text; always tailor everything to the actual clip content."""


def load_sidecar_metadata(video_path: Path) -> ClipMetadata | None:
    """Load metadata from a matching <stem>.json file if one exists."""
    sidecar = video_path.with_suffix(".json")
    if not sidecar.exists():
        return None
    data = json.loads(sidecar.read_text(encoding="utf-8-sig"))
    return ClipMetadata.model_validate(data)


def save_metadata(metadata: ClipMetadata, target_json: Path) -> None:
    """Persist ClipMetadata as formatted JSON."""
    target_json.write_text(
        metadata.model_dump_json(indent=2),
        encoding="utf-8",
    )


def _generate_with_retry(
    client: genai.Client,
    primary_model: str,
    contents: list,
    config: types.GenerateContentConfig,
) -> types.GenerateContentResponse:
    """Call Gemini with backoff retries and fallback model on 503/429 spikes."""
    models_to_try = [primary_model]
    for fallback in ("gemini-3.5-flash-lite", "gemini-3.7-flash", "gemini-3.8-flash"):
        if fallback not in models_to_try:
            models_to_try.append(fallback)

    last_exc: Exception | None = None
    for model_name in models_to_try:
        for attempt, delay in enumerate((5, 15, 0), start=1):
            try:
                return client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=config,
                )
            except (genai_errors.ServerError, genai_errors.ClientError) as exc:
                last_exc = exc
                status = getattr(exc, "code", None)
                if status in (429, 500, 502, 503, 504) or isinstance(
                    exc, genai_errors.ServerError
                ):
                    logger.warning(
                        "Gemini %s returned %s (attempt %d/3). %s",
                        model_name,
                        status or type(exc).__name__,
                        attempt,
                        f"Retrying in {delay}s..." if delay else "Switching fallback...",
                    )
                    if delay:
                        time.sleep(delay)
                    continue
                raise
    assert last_exc is not None
    raise last_exc


def generate_metadata_with_gemini(
    video_path: Path,
    api_key: str,
    model: str = "gemini-3.8-flash",
    poll_interval: float = 2.0,
    timeout_seconds: float = 180.0,
) -> ClipMetadata:
    """Upload a video clip to Gemini, generate hook/title/description/tags, and clean up."""
    if not api_key or api_key == "your_gemini_api_key_here":
        raise ValueError(
            "GEMINI_API_KEY is not configured. Add your key to .env before running."
        )

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=25_000),
    )
    context_label = f"Folder: {video_path.parent.name}, Filename: {video_path.stem}"
    gen_config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        response_mime_type="application/json",
        response_schema=ClipMetadata,
        temperature=0.4,
    )
    srt_path = video_path.with_suffix(".srt")
    if srt_path.exists():
        transcript = srt_path.read_text(encoding="utf-8-sig", errors="replace").strip()
        if transcript:
            response = _generate_with_retry(
                client=client,
                primary_model=model,
                contents=[
                    (
                        f"{context_label}\n"
                        f"Clip transcript (SRT):\n{transcript}\n\n"
                        "Generate the hook, title, description, and tags for this clip."
                    )
                ],
                config=gen_config,
            )
            if not response.text:
                raise RuntimeError(f"Gemini returned an empty response for {video_path.name}")
            metadata = ClipMetadata.model_validate_json(response.text)
            metadata.title = metadata.title.strip()[:100]
            metadata.hook_text = metadata.hook_text.strip()
            return metadata

    uploaded_file = client.files.upload(file=str(video_path))

    try:
        deadline = time.monotonic() + timeout_seconds
        while uploaded_file.state and uploaded_file.state.name == "PROCESSING":
            if time.monotonic() > deadline:
                raise TimeoutError(
                    f"Timed out waiting for Gemini to process {video_path.name}"
                )
            time.sleep(poll_interval)
            uploaded_file = client.files.get(name=uploaded_file.name)

        if uploaded_file.state and uploaded_file.state.name != "ACTIVE":
            raise RuntimeError(
                f"Gemini file processing failed for {video_path.name}: {uploaded_file.state.name}"
            )

        response = _generate_with_retry(
            client=client,
            primary_model=model,
            contents=[
                uploaded_file,
                f"Folder: {video_path.parent.name}, Filename: {video_path.stem}. Analyze this clip and generate the hook, title, description, and tags.",
            ],
            config=gen_config,
        )

        if not response.text:
            raise RuntimeError(f"Gemini returned an empty response for {video_path.name}")

        metadata = ClipMetadata.model_validate_json(response.text)
        # Enforce YouTube's 100-character title limit safely
        metadata.title = metadata.title.strip()[:100]
        metadata.hook_text = metadata.hook_text.strip()
        return metadata
    finally:
        try:
            if uploaded_file.name:
                client.files.delete(name=uploaded_file.name)
        except Exception:
            pass
