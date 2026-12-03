from __future__ import annotations

import json
import logging
import os
import subprocess
import tempfile
import textwrap
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

_SUBPROCESS_KWARGS: dict = (
    {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
)


@dataclass(frozen=True)
class VideoInfo:
    width: int
    height: int
    duration: float
    fps: float
    bit_rate: int


def _escape_ffmpeg_path(path: Path) -> str:
    """Escape a filesystem path for FFmpeg filter options on Windows/POSIX."""
    resolved = path.resolve().as_posix()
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


def _parse_fps(rate_str: str | None) -> float:
    if not rate_str or rate_str == "0/0":
        return 30.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        den_f = float(den)
        return float(num) / den_f if den_f > 0 else 30.0
    return float(rate_str)


def probe_video(video_path: Path) -> VideoInfo:
    """Read video width, height, duration, fps, and bitrate using ffprobe."""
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
    duration_raw = (
        video_stream.get("duration") or data.get("format", {}).get("duration") or 0
    )
    duration = float(duration_raw)
    fps = _parse_fps(
        video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate")
    )
    bit_rate_raw = (
        video_stream.get("bit_rate") or data.get("format", {}).get("bit_rate") or 0
    )
    bit_rate = int(bit_rate_raw)
    return VideoInfo(
        width=width,
        height=height,
        duration=duration,
        fps=fps,
        bit_rate=bit_rate,
    )


def enhance_video(input_path: Path, output_path: Path) -> Path:
    """Enhance clip sharpness, contrast, and compression cleanup before hook generation."""
    info = probe_video(input_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    filters: list[str] = []
    # Upscale sub-1080p clips cleanly using Lanczos
    if info.height >= info.width and info.width < 1080:
        filters.append("scale=1080:1920:flags=lanczos")
    elif info.width > info.height and info.height < 1080:
        filters.append("scale=1920:1080:flags=lanczos")

    # Light denoise + crisp sharpening + subtle color/contrast boost
    filters.extend(
        [
            "hqdn3d=1.5:1.5:6:6",
            "unsharp=5:5:0.85:3:3:0.35",
            "eq=contrast=1.05:saturation=1.10",
        ]
    )

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(input_path),
        "-vf",
        ",".join(filters),
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "14",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    result = subprocess.run(
        cmd, capture_output=True, text=True, **_SUBPROCESS_KWARGS
    )
    if result.returncode != 0:
        raise RuntimeError(f"FFmpeg enhance failed for {input_path.name}:\n{result.stderr}")
    return output_path


def _wrap_hook_text(text: str, width: int, font_size: int) -> str:
    """Wrap hook text so it fits comfortably within 88% of the video width."""
    usable_px = width * 0.88
    avg_char_px = font_size * 0.54
    max_chars = max(14, int(usable_px / avg_char_px))
    return textwrap.fill(text.strip(), width=max_chars)


def _y_expression(position: str) -> str:
    if position == "center":
        return "(h-text_h)/2"
    if position == "bottom":
        return "h*0.82"
    # Placed high in the top margin so it stays above the creator's face
    return "h*0.018"


def add_hook_to_video(
    input_path: Path,
    output_path: Path,
    hook_text: str,
    hook_duration_seconds: float = 0.0,
    position: str = "top",
    crf: int = 15,
) -> Path:
    """Burn a bold hook banner overlay onto a video clip using FFmpeg."""
    if not hook_text.strip():
        raise ValueError("hook_text cannot be empty")

    info = probe_video(input_path)
    # Slightly larger hook text (~52px on 1080x1920) while staying high above facecam
    font_size = max(26, int(min(info.width, info.height) * 0.048))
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
            str(crf),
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


def verify_video_quality(
    original_path: Path,
    final_path: Path,
    min_bitrate_ratio: float = 0.70,
    min_absolute_bitrate: int = 3_000_000,
) -> tuple[bool, str]:
    """Check that the final video has no resolution, fps, duration, or bitrate drop."""
    orig = probe_video(original_path)
    final = probe_video(final_path)

    issues: list[str] = []
    if final.width < orig.width or final.height < orig.height:
        issues.append(
            f"resolution dropped ({orig.width}x{orig.height} -> {final.width}x{final.height})"
        )
    if orig.duration > 0 and abs(final.duration - orig.duration) > 1.5:
        issues.append(
            f"duration mismatch ({orig.duration:.1f}s -> {final.duration:.1f}s)"
        )
    if final.fps + 0.5 < orig.fps:
        issues.append(f"fps dropped ({orig.fps:.1f} -> {final.fps:.1f})")

    required_bitrate = (
        max(min_absolute_bitrate, int(orig.bit_rate * min_bitrate_ratio))
        if orig.bit_rate > 0
        else min_absolute_bitrate
    )
    # Only enforce bitrate floor on clips longer than 2s (short synthetic clips vary)
    if final.duration > 2.0 and final.bit_rate > 0 and final.bit_rate < required_bitrate:
        issues.append(
            f"bitrate dropped ({final.bit_rate // 1000} kbps < {required_bitrate // 1000} kbps)"
        )

    summary = (
        f"{final.width}x{final.height}, {final.fps:.1f}fps, "
        f"{final.bit_rate // 1000}kbps, {final.duration:.1f}s"
    )
    if issues:
        return False, f"Quality check failed ({summary}): " + "; ".join(issues)
    return True, f"Quality check passed ({summary})"
