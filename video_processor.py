from __future__ import annotations

import json
import logging
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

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


def _find_font_file() -> Path | None:
    """Locate a clean bold sans-serif font on Windows (or common POSIX paths)."""
    candidates = [
        Path("C:/Windows/Fonts/segoeuib.ttf"),
        Path("C:/Windows/Fonts/arialbd.ttf"),
        Path("C:/Windows/Fonts/calibrib.ttf"),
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
    if info.height >= info.width and info.width < 1080:
        filters.append("scale=1080:1920:flags=lanczos")
    elif info.width > info.height and info.height < 1080:
        filters.append("scale=1920:1080:flags=lanczos")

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


def _wrap_text_to_pixel_width(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_text_width: int,
) -> list[str]:
    """Wrap words cleanly using actual measured pixel widths."""
    words = text.strip().split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if (bbox[2] - bbox[0]) <= max_text_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _render_hook_pill_png(
    hook_text: str,
    video_width: int,
    video_height: int,
    output_png: Path,
) -> Path:
    """Render a crisp, rounded white pill banner with bold black text as a transparent PNG."""
    scale = 2  # 2x supersampling for smooth rounded corners and crisp text
    min_dim = min(video_width, video_height)
    font_path = _find_font_file()

    dummy = Image.new("RGBA", (10, 10))
    dummy_draw = ImageDraw.Draw(dummy)

    # Start at ~4.4% of min dimension (~48px on 1080p); step down slightly if needed to fit <= 2 lines
    selected_font_size = max(24, int(min_dim * 0.044))
    selected_lines: list[str] = [hook_text.strip()]
    selected_font: ImageFont.FreeTypeFont | ImageFont.ImageFont = ImageFont.load_default()

    for ratio in (0.044, 0.040, 0.036):
        candidate_size = max(22, int(min_dim * ratio))
        if font_path is not None:
            font = ImageFont.truetype(str(font_path), candidate_size * scale)
        else:
            font = ImageFont.load_default()
        max_text_w = int(video_width * 0.78) * scale
        lines = _wrap_text_to_pixel_width(dummy_draw, hook_text, font, max_text_w)
        selected_font_size = candidate_size
        selected_lines = lines
        selected_font = font
        if len(lines) <= 2:
            break

    wrapped = "\n".join(selected_lines)
    spacing = int(selected_font_size * 0.25) * scale
    text_bbox = dummy_draw.multiline_textbbox(
        (0, 0), wrapped, font=selected_font, spacing=spacing, align="center"
    )
    text_w = text_bbox[2] - text_bbox[0]
    text_h = text_bbox[3] - text_bbox[1]

    pad_x = int(selected_font_size * 0.80) * scale
    pad_y = int(selected_font_size * 0.48) * scale
    box_w = text_w + pad_x * 2
    box_h = text_h + pad_y * 2
    radius = min(int(box_h * 0.28), 26 * scale)

    shadow_pad = 16 * scale
    canvas_w = box_w + shadow_pad * 2
    canvas_h = box_h + shadow_pad * 2

    # Soft drop shadow layer
    shadow = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_offset_y = 4 * scale
    shadow_draw.rounded_rectangle(
        [
            shadow_pad,
            shadow_pad + shadow_offset_y,
            shadow_pad + box_w,
            shadow_pad + box_h + shadow_offset_y,
        ],
        radius=radius,
        fill=(0, 0, 0, 95),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=6 * scale))

    # Rounded white pill + bold black text
    pill = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    pill_draw = ImageDraw.Draw(pill)
    pill_draw.rounded_rectangle(
        [shadow_pad, shadow_pad, shadow_pad + box_w, shadow_pad + box_h],
        radius=radius,
        fill=(255, 255, 255, 248),
    )

    text_x = shadow_pad + (box_w - text_w) // 2 - text_bbox[0]
    text_y = shadow_pad + (box_h - text_h) // 2 - text_bbox[1]
    pill_draw.multiline_text(
        (text_x, text_y),
        wrapped,
        font=selected_font,
        fill=(15, 15, 15, 255),
        spacing=spacing,
        align="center",
    )

    combined = Image.alpha_composite(shadow, pill)
    final_img = combined.resize(
        (canvas_w // scale, canvas_h // scale),
        resample=Image.Resampling.LANCZOS,
    )
    final_img.save(output_png, format="PNG")
    return output_png


def _overlay_y_expression(position: str) -> str:
    if position == "center":
        return "(H-h)/2"
    if position == "bottom":
        return "H*0.80"
    # Top safe zone: below phone/Shorts top icons, well above creator's face / center clip
    return "H*0.065"


def add_hook_to_video(
    input_path: Path,
    output_path: Path,
    hook_text: str,
    hook_duration_seconds: float = 0.0,
    position: str = "top",
    crf: int = 15,
) -> Path:
    """Burn a rounded white pill hook banner onto a video clip using FFmpeg."""
    if not hook_text.strip():
        raise ValueError("hook_text cannot be empty")

    info = probe_video(input_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    y_expr = _overlay_y_expression(position)

    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        pill_png = Path(tmp.name)

    try:
        _render_hook_pill_png(hook_text, info.width, info.height, pill_png)

        overlay_expr = f"overlay=(W-w)/2:{y_expr}"
        if hook_duration_seconds > 0:
            effective_duration = (
                min(hook_duration_seconds, info.duration)
                if info.duration > 0
                else hook_duration_seconds
            )
            overlay_expr += f":enable='between(t,0,{effective_duration:.2f})'"

        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(input_path),
            "-i",
            str(pill_png),
            "-filter_complex",
            f"[0:v][1:v]{overlay_expr}",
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
        pill_png.unlink(missing_ok=True)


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
