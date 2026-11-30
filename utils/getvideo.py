#!/usr/bin/env python3

from dataclasses import dataclass
from datetime import datetime
import json
import re
import os
import random
import logging
import subprocess
from pathlib import Path
from utils.env import load_dailyvid_env
from utils.logging_config import setup_dailyvid_logging

load_dailyvid_env()

VIDEO_DIR = os.getenv("VIDEO_DIR", "")
STATE_FILE = os.getenv("STATE_FILE", "")
OVERRIDE_VIDEO_FILE = os.getenv("OVERRIDE_VIDEO_FILE", os.getenv("OVERIDE_VIDEO_FILE", ""))
MAX_SEGMENT_SECONDS = int(os.getenv("MAX_SEGMENT_SECONDS", "90"))
MAX_SEGMENTS = int(os.getenv("MAX_SEGMENTS", "4"))
LAST_VIDEOS_COUNT = int(os.getenv("LAST_VIDEOS_COUNT", "5"))

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v"}
OVERRIDE_DATE_FORMATS = ("%d/%m/%Y", "%Y-%m-%d")

@dataclass(frozen=True)
class VideoSelection:
    path: Path
    caption_prefix: str | None = None


def load_video_history(state_file: str) -> list[str]:
    state_path = Path(state_file)

    if not state_path.exists():
        return []

    try:
        return [
            line.strip()
            for line in state_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    except Exception:
        return []

def save_video_history(state_file: str, history: list[str], history_count: int) -> None:
    state_path = Path(state_file)

    if history_count > 0:
        history = history[-history_count:]

    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text("\n".join(history) + "\n", encoding="utf-8")

def add_video_to_history(video_path: Path, state_file: str, history_count: int) -> None:
    history = load_video_history(state_file)
    history.append(str(video_path))
    save_video_history(state_file, history, history_count)

def list_videos(video_dir: str) -> list[Path]:
    root = Path(video_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"VIDEO_DIR does not exist or is not a directory: {video_dir}")

    videos = [p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS]
    if not videos:
        raise FileNotFoundError(f"No video files found in: {video_dir}")

    return videos

def get_video_duration_seconds(video_path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(video_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(result.stdout.strip())

def parse_override_date(raw_date: str):
    for date_format in OVERRIDE_DATE_FORMATS:
        try:
            return datetime.strptime(raw_date, date_format).date()
        except ValueError:
            pass

    return None

def parse_override_line(raw_line: str, today) -> VideoSelection | None:
    video_path = raw_line.strip()
    if not video_path or video_path.startswith("#"):
        return None

    if not video_path.startswith("/"):
        raw_date, separator, video_path = video_path.partition(":")
        if not separator:
            logging.warning("Ignoring override line without a date/path separator: %s", raw_line)
            return None

        scheduled_date = parse_override_date(raw_date.strip())
        if scheduled_date is None:
            logging.warning("Ignoring override line with invalid date: %s", raw_line)
            return None
        if scheduled_date != today:
            return None
        video_path = video_path.strip()

    caption = None
    # Require whitespace around the caption separator to preserve colons in paths.
    caption_separator = re.search(r'\s+:\s+(?=")', video_path)
    if caption_separator:
        try:
            caption = json.loads(video_path[caption_separator.end():])
        except json.JSONDecodeError:
            logging.warning("Ignoring override line with invalid quoted caption: %s", raw_line)
            return None
        video_path = video_path[:caption_separator.start()].strip()

    if not video_path:
        logging.warning("Ignoring override line without a video path: %s", raw_line)
        return None

    return VideoSelection(Path(video_path).expanduser(), caption)

def read_first_override_video(override_file: str) -> tuple[VideoSelection, int] | tuple[None, None]:
    if not override_file:
        return None, None


    override_path = Path(override_file)
    if not override_path.is_file():
        return None, None

    try:
        lines = override_path.read_text(encoding="utf-8").splitlines()
    except Exception as e:
        logging.error("Could not read override video file %s: %s", override_path, e)
        return None, None

    if not lines:
        return None, None

    today = datetime.now().date()
    for index, line in enumerate(lines):
        video = parse_override_line(line, today)
        if video is not None:
            return video, index

    return None, None

def remove_override_video(override_file: str, line_index: int) -> None:
    override_path = Path(override_file)

    try:
        lines = override_path.read_text(encoding="utf-8").splitlines()
        remaining = lines[:line_index] + lines[line_index + 1:]
        override_path.write_text(
            "\n".join(remaining) + ("\n" if remaining else ""),
            encoding="utf-8",
        )
    except Exception as e:
        logging.error("Could not update override video file %s: %s", override_path, e)
        raise

def choose_override_video(
    override_file: str,
    state_file: str,
    history_count: int,
    test_mode: bool,
) -> VideoSelection | None:
    selection, line_index = read_first_override_video(override_file)
    if selection is None:
        return None
    video = selection.path

    if not video.is_file():
        logging.warning("Ignoring override video because it is not a file: %s", video)
        return None

    if video.suffix.lower() not in VIDEO_EXTENSIONS:
        logging.warning("Ignoring override video because it has an unsupported extension: %s", video)
        return None

    try:
        duration = get_video_duration_seconds(video)
    except Exception as e:
        logging.error("Ignoring override video because ffprobe could not read it: %s | %s", video, e)
        logging.debug("Override video probe failure details for %s", video, exc_info=True)
        return None

    logging.info("Selected override video: %s (%.2fs)", video, duration)

    if not test_mode:
        add_video_to_history(video, state_file, history_count)
        remove_override_video(override_file, line_index)

    return selection

def choose_random_video(
    videos: list[Path],
    state_file: str,
    history_count: int,
    max_allowed_duration: int,
    test_mode: bool,
    ffmpeg_test_mode: bool
) -> Path:
    history = load_video_history(state_file)
    recent = set(history[-history_count:]) if history_count > 0 else set()

    shuffled = videos[:]
    random.shuffle(shuffled)

    preferred = [v for v in shuffled if str(v) not in recent]
    fallback = [v for v in shuffled if str(v) in recent]

    for group_name, group in (("preferred", preferred), ("fallback", fallback)):
        for video in group:
            try:
                duration = get_video_duration_seconds(video)

                if duration > max_allowed_duration:
                    logging.debug(
                        "Skipping %s because duration %.2fs exceeds max allowed %.2fs",
                        video,
                        duration,
                        max_allowed_duration,
                    )
                    continue
                if ffmpeg_test_mode and duration <= MAX_SEGMENT_SECONDS:
                    logging.debug(
                        "Skipping %s because ffmpeg_test mode requires a split candidate (duration %.2fs <= %ss)",
                        video,
                        duration,
                        MAX_SEGMENT_SECONDS,
                    )
                    continue

                logging.info("Selected %s candidate: %s (%.2fs)", group_name, video, duration)

                if not test_mode:
                    add_video_to_history(video, state_file, history_count)

                return video

            except Exception as e:
                logging.error("Could not read duration for %s: %s", video, e)
                logging.debug("Duration probe failure details for %s", video, exc_info=True)

    raise RuntimeError("No valid video found")

def get_video_selection(test_mode: bool, ffmpeg_test_mode: bool) -> VideoSelection:
    if not STATE_FILE:
        raise RuntimeError("STATE_FILE is not set")

    override_video = choose_override_video(OVERRIDE_VIDEO_FILE, STATE_FILE, LAST_VIDEOS_COUNT, test_mode)
    if override_video is not None:
        return override_video

    videos = list_videos(VIDEO_DIR)
    max_allowed_duration = MAX_SEGMENT_SECONDS * MAX_SEGMENTS
    return VideoSelection(choose_random_video(
        videos, STATE_FILE, LAST_VIDEOS_COUNT, max_allowed_duration, test_mode, ffmpeg_test_mode
    ))


def get_video(test_mode: bool, ffmpeg_test_mode: bool) -> Path:
    return get_video_selection(test_mode, ffmpeg_test_mode).path

if __name__ == "__main__":
    setup_dailyvid_logging()
    get_video(True, False)
