from __future__ import annotations

import json
import os
import subprocess
import tempfile
import textwrap
from dataclasses import dataclass
from pathlib import Path

_SUBPROCESS_KWARGS: dict = (
    {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
)


@dataclass(frozen=True)
class VideoInfo:
    width: int
    height: int
    duration: float


def _escape_ffmpeg_path(path: Path) -> str:
    """Escape a filesystem path for FFmpeg filter options on Windows/POSIX."""
    resolved = path.resolve().as_posix()
    # Escape colon in Windows drive letters like C:/... -> C\:/...
    return resolved.replace(":", r"\:")


def _find_font_file() -> Path | None:
    """Locate a bold sans-serif font on Windows (or common POSIX paths)."""
    candidates = [
        Path("C:/Windows/Fonts/arialbd.ttf"),
        Path("C:/Windows/Fonts/impact.ttf"),
        Path("C:/Windows/Fonts/calibrib.ttf"),
        Path("C:/Windows/Fonts/segoeuib.ttf"),
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def probe_video(video_path: Path) -> VideoInfo:
    """Read video width, height, and duration using ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_streams",
        "-show_format",
        str(video_path),
    ]
    result = subprocess.run(
        cmd, capture_output=True, text=True, check=True, **_SUBPROCESS_KWARGS
    )
    data = json.loads(result.stdout)

    video_stream = next(
        (s for s in data.get("streams", []) if s.get("codec_type") == "video"),
        None,
    )
    if not video_stream:
        raise RuntimeError(f"No video stream found in {video_path}")

    width = int(video_stream["width"])
    height = int(video_stream["height"])
    duration_raw = video_stream.get("duration") or data.get("format", {}).get("duration") or 0
    duration = float(duration_raw)
    return VideoInfo(width=width, height=height, duration=duration)


def _wrap_hook_text(text: str, width: int, font_size: int) -> str:
    """Wrap hook text so it fits comfortably within 86% of the video width."""
    usable_px = width * 0.86
    avg_char_px = font_size * 0.54
    max_chars = max(16, int(usable_px / avg_char_px))
    return textwrap.fill(text.strip(), width=max_chars)


def _y_expression(position: str) -> str:
    if position == "center":
        return "(h-text_h)/2"
    if position == "bottom":
        return "h*0.82"
    return "h*0.025"


def add_hook_to_video(
    input_path: Path,
    output_path: Path,
    hook_text: str,
    hook_duration_seconds: float = 0.0,
    position: str = "top",
) -> Path:
    """Burn a bold hook banner overlay onto a video clip using FFmpeg."""
    if not hook_text.strip():
        raise ValueError("hook_text cannot be empty")

    info = probe_video(input_path)
    font_size = max(22, int(min(info.width, info.height) * 0.040))
    wrapped_text = _wrap_hook_text(hook_text, info.width, font_size)
    y_expr = _y_expression(position)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    font_file = _find_font_file()

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".txt", encoding="utf-8", delete=False
    ) as tmp:
        tmp.write(wrapped_text)
        textfile_path = Path(tmp.name)

    try:
        drawtext_parts = [
            f"textfile='{_escape_ffmpeg_path(textfile_path)}'",
            f"fontsize={font_size}",
            "fontcolor=white",
            "borderw=4",
            "bordercolor=black",
            "shadowcolor=black@0.85",
            "shadowx=2",
            "shadowy=2",
            "text_align=C",
            "line_spacing=6",
            "x=(w-text_w)/2",
            f"y={y_expr}",
        ]
        if font_file is not None:
            drawtext_parts.insert(0, f"fontfile='{_escape_ffmpeg_path(font_file)}'")

        if hook_duration_seconds > 0:
            effective_duration = (
                min(hook_duration_seconds, info.duration)
                if info.duration > 0
                else hook_duration_seconds
            )
            drawtext_parts.append(f"enable='between(t,0,{effective_duration:.2f})'")

        vf_filter = "drawtext=" + ":".join(drawtext_parts)

        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(input_path),
            "-vf",
            vf_filter,
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
        result = subprocess.run(
            cmd, capture_output=True, text=True, **_SUBPROCESS_KWARGS
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"FFmpeg failed for {input_path.name}:\n{result.stderr}"
            )
        return output_path
    finally:
        textfile_path.unlink(missing_ok=True)
