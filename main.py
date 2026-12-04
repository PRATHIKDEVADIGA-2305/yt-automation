from __future__ import annotations

import argparse
import ctypes
import logging
from logging.handlers import RotatingFileHandler
import os
import shutil
import signal
import sys
import time
from pathlib import Path

from ai_generator import (
    ClipMetadata,
    generate_metadata_with_gemini,
    load_sidecar_metadata,
    save_metadata,
)
from config import VIDEO_EXTENSIONS, Config
from video_processor import (
    add_hook_to_video,
    enhance_video,
    probe_video,
    verify_video_quality,
)
from youtube_uploader import get_authenticated_youtube_service, upload_video

logger = logging.getLogger("yt_automation")


def setup_logging(logs_dir: Path) -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "automation.log"

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()

    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    # Under pythonw.exe on Windows, sys.stdout may be None
    if sys.stdout is not None:
        stream_handler = logging.StreamHandler(sys.stdout)
        stream_handler.setFormatter(formatter)
        root.addHandler(stream_handler)


def _is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, pid
        )
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def acquire_lock(lock_file: Path) -> bool:
    if lock_file.exists():
        try:
            existing_pid = int(lock_file.read_text(encoding="utf-8").strip())
            if _is_pid_running(existing_pid):
                logger.warning(
                    "Watcher already running with PID %d (lock: %s). Exiting.",
                    existing_pid,
                    lock_file,
                )
                return False
        except (ValueError, OSError):
            pass
    lock_file.write_text(str(os.getpid()), encoding="utf-8")
    return True


def release_lock(lock_file: Path) -> None:
    try:
        if lock_file.exists():
            content = lock_file.read_text(encoding="utf-8").strip()
            if content == str(os.getpid()):
                lock_file.unlink(missing_ok=True)
    except OSError:
        pass


def list_videos(directory: Path, recursive: bool = False) -> list[Path]:
    if not directory.exists():
        return []
    iterator = directory.rglob("*") if recursive else directory.iterdir()
    videos: list[Path] = []
    for p in iterator:
        if not p.is_file() or p.suffix.lower() not in VIDEO_EXTENSIONS:
            continue
        if recursive:
            rel_parts = p.relative_to(directory).parts[:-1]
            if any(part.lower() == "source" or part.startswith((".", "_")) for part in rel_parts):
                continue
        videos.append(p)
    return sorted(videos)


def is_file_stable(file_path: Path, wait_seconds: float = 3.0) -> bool:
    """Ensure a file is not still being written/copied before processing."""
    try:
        size_1 = file_path.stat().st_size
        if size_1 == 0:
            return False
        time.sleep(wait_seconds)
        if not file_path.exists():
            return False
        size_2 = file_path.stat().st_size
        return size_1 == size_2
    except OSError:
        return False


def archive_file(src: Path, dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    if dest.exists():
        stem = src.stem
        suffix = src.suffix
        counter = 1
        while (dest_dir / f"{stem}_{counter}{suffix}").exists():
            counter += 1
        dest = dest_dir / f"{stem}_{counter}{suffix}"
    shutil.move(str(src), str(dest))
    return dest


def process_clip(
    clip_path: Path,
    cfg: Config,
    hook_duration: float,
    hook_position: str,
) -> tuple[Path, Path, ClipMetadata]:
    """Enhance clip quality, generate hook + metadata, burn hook, and verify quality."""
    logger.info("[1/3] Enhancing quality of %s...", clip_path.name)

    rel_parent = clip_path.relative_to(cfg.clips_dir).parent
    prefix = "__".join(rel_parent.parts) + "__" if rel_parent.parts else ""
    enhanced_video = cfg.ready_dir / f"{prefix}{clip_path.stem}_enhanced.mp4"
    ready_video = cfg.ready_dir / f"{prefix}{clip_path.stem}_hooked.mp4"
    ready_json = ready_video.with_suffix(".json")

    enhance_video(input_path=clip_path, output_path=enhanced_video)

    try:
        logger.info("[2/3] Generating hook, title & description...")
        metadata = load_sidecar_metadata(clip_path)
        if metadata is not None:
            logger.info("Loaded metadata from sidecar JSON.")
        else:
            logger.info("Using %s...", cfg.gemini_model)
            metadata = generate_metadata_with_gemini(
                video_path=clip_path,
                api_key=cfg.gemini_api_key,
                model=cfg.gemini_model,
            )

        logger.info("Hook:  %s", metadata.hook_text)
        logger.info("Title: %s", metadata.title)

        logger.info("Burning hook overlay into %s...", ready_video.name)
        add_hook_to_video(
            input_path=enhanced_video,
            output_path=ready_video,
            hook_text=metadata.hook_text,
            hook_duration_seconds=hook_duration,
            position=hook_position,
            crf=15,
        )

        ok, quality_msg = verify_video_quality(clip_path, ready_video)
        if not ok:
            logger.warning("%s — re-rendering at crf=12...", quality_msg)
            add_hook_to_video(
                input_path=enhanced_video,
                output_path=ready_video,
                hook_text=metadata.hook_text,
                hook_duration_seconds=hook_duration,
                position=hook_position,
                crf=12,
            )
            ok, quality_msg = verify_video_quality(clip_path, ready_video)
            if not ok:
                raise RuntimeError(quality_msg)

        logger.info("%s", quality_msg)
        save_metadata(metadata, ready_json)
        logger.info("Ready for upload: %s", ready_video)
        return ready_video, ready_json, metadata
    finally:
        enhanced_video.unlink(missing_ok=True)


def upload_ready_video(
    ready_video: Path,
    ready_json: Path,
    metadata: ClipMetadata,
    cfg: Config,
    privacy: str,
) -> str:
    info = probe_video(ready_video)
    if info.width < 720 and info.height < 720:
        raise RuntimeError(
            f"Quality check failed before upload: {ready_video.name} is {info.width}x{info.height}"
        )
    logger.info(
        "[3/3] Uploading %s (%dx%d, %.1ffps, %dkbps) as '%s'...",
        ready_video.name,
        info.width,
        info.height,
        info.fps,
        info.bit_rate // 1000,
        privacy,
    )
    video_id = upload_video(
        video_path=ready_video,
        metadata=metadata,
        client_secrets_file=cfg.youtube_client_secrets_file,
        token_file=cfg.youtube_token_file,
        privacy_status=privacy,
        category_id=cfg.youtube_category_id,
    )
    archive_file(ready_video, cfg.uploaded_dir)
    if ready_json.exists():
        archive_file(ready_json, cfg.uploaded_dir)
    return video_id


def run_once(
    cfg: Config,
    privacy: str,
    hook_duration: float,
    hook_position: str,
    dry_run: bool = False,
    upload_only: bool = False,
    check_stability: bool = False,
    failed_counts: dict[Path, int] | None = None,
) -> int:
    if upload_only:
        ready_videos = list_videos(cfg.ready_dir)
        if not ready_videos:
            logger.info("No videos found in %s", cfg.ready_dir)
            return 0

        for ready_video in ready_videos:
            metadata = load_sidecar_metadata(ready_video)
            if metadata is None:
                logger.warning(
                    "Skipping %s: missing sidecar %s",
                    ready_video.name,
                    ready_video.with_suffix(".json").name,
                )
                continue
            upload_ready_video(
                ready_video=ready_video,
                ready_json=ready_video.with_suffix(".json"),
                metadata=metadata,
                cfg=cfg,
                privacy=privacy,
            )
        return 0

    clips = list_videos(cfg.clips_dir, recursive=True)
    if not clips:
        if not check_stability:
            logger.info("No video clips found in %s. Add clips and run again.", cfg.clips_dir)
        return 0

    processed = 0
    for clip in clips:
        if failed_counts is not None and failed_counts.get(clip, 0) >= 3:
            continue

        if check_stability and not is_file_stable(clip):
            logger.info("Skipping %s for now (still being written).", clip.name)
            continue

        try:
            ready_video, ready_json, metadata = process_clip(
                clip_path=clip,
                cfg=cfg,
                hook_duration=hook_duration,
                hook_position=hook_position,
            )

            if dry_run:
                logger.info("Dry-run enabled: skipping YouTube upload.")
                processed += 1
                continue

            upload_ready_video(
                ready_video=ready_video,
                ready_json=ready_json,
                metadata=metadata,
                cfg=cfg,
                privacy=privacy,
            )

            rel_parent = clip.relative_to(cfg.clips_dir).parent
            originals_dir = cfg.uploaded_dir / "originals" / rel_parent
            archive_file(clip, originals_dir)
            sidecar = clip.with_suffix(".json")
            if sidecar.exists():
                archive_file(sidecar, originals_dir)

            if failed_counts is not None:
                failed_counts.pop(clip, None)
            processed += 1
        except Exception as exc:
            logger.exception("Failed processing %s: %s", clip.name, exc)
            if failed_counts is not None:
                failed_counts[clip] = failed_counts.get(clip, 0) + 1

    return processed


def watch_loop(
    cfg: Config,
    privacy: str,
    hook_duration: float,
    hook_position: str,
    dry_run: bool = False,
) -> int:
    if not acquire_lock(cfg.lock_file):
        return 1

    running = True

    def _handle_stop(signum, _frame):
        nonlocal running
        logger.info("Received signal %s, shutting down watcher...", signum)
        running = False

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    logger.info(
        "Background watcher started (PID %d). Watching: %s (poll every %.0fs)",
        os.getpid(),
        cfg.clips_dir,
        cfg.poll_interval_seconds,
    )

    failed_counts: dict[Path, int] = {}
    try:
        while running:
            run_once(
                cfg=cfg,
                privacy=privacy,
                hook_duration=hook_duration,
                hook_position=hook_position,
                dry_run=dry_run,
                upload_only=False,
                check_stability=True,
                failed_counts=failed_counts,
            )
            remaining = cfg.poll_interval_seconds
            while running and remaining > 0:
                step = min(1.0, remaining)
                time.sleep(step)
                remaining -= step
    finally:
        release_lock(cfg.lock_file)
        logger.info("Background watcher stopped.")

    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Automate adding AI hooks to video clips and uploading them to YouTube."
    )
    parser.add_argument(
        "--auth-only",
        action="store_true",
        help="Sign in to YouTube in the browser and save token.json, then exit.",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Run continuously in the background, watching CLIPS_DIR for new clips.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate hooks/metadata and render hooked videos to ready/, without uploading.",
    )
    parser.add_argument(
        "--upload-only",
        action="store_true",
        help="Upload already-processed videos in ready/ using their sidecar .json metadata.",
    )
    parser.add_argument(
        "--privacy",
        choices=["private", "unlisted", "public"],
        default=None,
        help="Override YouTube privacy status (default from .env, usually private).",
    )
    parser.add_argument(
        "--hook-duration",
        type=float,
        default=None,
        help="Hook overlay duration in seconds (0 = full video).",
    )
    parser.add_argument(
        "--hook-position",
        choices=["top", "center", "bottom"],
        default=None,
        help="Vertical position of the hook text banner.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    cfg = Config.load()
    cfg.ensure_directories()
    setup_logging(cfg.logs_dir)

    privacy = args.privacy or cfg.youtube_privacy_status
    hook_duration = (
        args.hook_duration if args.hook_duration is not None else cfg.hook_duration_seconds
    )
    hook_position = args.hook_position or cfg.hook_position

    if args.auth_only:
        logger.info("Opening browser for YouTube OAuth sign-in...")
        get_authenticated_youtube_service(
            cfg.youtube_client_secrets_file, cfg.youtube_token_file
        )
        logger.info("YouTube authentication complete. Saved token to %s", cfg.youtube_token_file)
        return 0

    if not args.dry_run and not cfg.youtube_token_file.exists() and not args.watch:
        logger.info("No token.json found — opening browser for YouTube OAuth sign-in first...")
        get_authenticated_youtube_service(
            cfg.youtube_client_secrets_file, cfg.youtube_token_file
        )

    if args.watch:
        return watch_loop(
            cfg=cfg,
            privacy=privacy,
            hook_duration=hook_duration,
            hook_position=hook_position,
            dry_run=args.dry_run,
        )

    if not acquire_lock(cfg.lock_file):
        return 1

    try:
        logger.info(
            "Batch run started (PID %d). Processing clips in: %s",
            os.getpid(),
            cfg.clips_dir,
        )
        run_once(
            cfg=cfg,
            privacy=privacy,
            hook_duration=hook_duration,
            hook_position=hook_position,
            dry_run=args.dry_run,
            upload_only=args.upload_only,
            check_stability=False,
        )
        logger.info("All clips finished. Background process exiting.")
    finally:
        release_lock(cfg.lock_file)
    return 0


if __name__ == "__main__":
    sys.exit(main())
