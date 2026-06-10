#!/usr/bin/env python3

import logging
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
import time

from utils.env import load_dailyvid_env
from utils.getvideo import get_video
from utils.logging_config import DEFAULT_FULL_LOG_FILE, DEFAULT_LOG_FILE, setup_dailyvid_logging
from utils.title import extract_video_title
from utils.video_split import split_video_if_needed
from utils.whatsapp import send_all
from utils.zman import check_zman_melacha

TRUE_VALUES = ("1", "true", "yes", "on")


@dataclass
class DailyVideoConfig:
    whatsapp_api_url: str
    whatsapp_api_username: str
    whatsapp_api_pwd: str
    whatsapp_recipients: list[str]
    uncut_recipients: list[str]
    full_video_recipients: list[str]
    post_to_status: bool
    use_forward: bool
    video_dir: str
    log_file: str
    full_log_file: str
    caption: str
    temp_dir: str
    max_segment_seconds: int
    test: bool
    ffmpeg_test: bool
    ad_test_mode: bool

def load_config(argv: list[str]) -> DailyVideoConfig:
    load_dailyvid_env()

    args = set(argv)
    recipients = csv_env("WHATSAPP_RECIPIENTS")
    test_recipients = csv_env("WHATSAPP_RECIPIENTS_TEST")
    uncut_recipients = csv_env("UNCUT_RECIPIENTS")
    full_video_recipients = csv_env("FULL_VIDEO_RECIPIENTS")
    post_to_status = bool_env("POST_TO_STATUS", default=False)
    use_forward = bool_env("WHATSAPP_USE_FORWARD", default=False)
    caption = os.getenv("CAPTION", "").replace("\\n", "\n")

    test = False
    ffmpeg_test = False
    ad_test_mode = False

    if "test" in args:
        recipients = test_recipients
        uncut_recipients = []
        full_video_recipients = []
        post_to_status = False
        test = True

    if "adtest" in args:
        ad_test_mode = True
        test = True

    if "ffmpegtest" in args or "ffmpgtest" in args:
        ffmpeg_test = True
        test = True
        recipients = test_recipients
        full_video_recipients = []
        post_to_status = False

    if "shabbat" in args or "shabat" in args:
        caption = os.getenv("CAPTION_MO", "").replace("\\n", "\n")

    return DailyVideoConfig(
        whatsapp_api_url=os.getenv("WHATSAPP_API_URL", "").rstrip("/"),
        whatsapp_api_username=os.getenv("WHATSAPP_API_USERNAME", ""),
        whatsapp_api_pwd=os.getenv("WHATSAPP_API_PWD", ""),
        whatsapp_recipients=recipients,
        uncut_recipients=uncut_recipients,
        full_video_recipients=full_video_recipients,
        post_to_status=post_to_status,
        use_forward=use_forward,
        video_dir=os.getenv("VIDEO_DIR", ""),
        log_file=os.getenv("LOG_FILE", DEFAULT_LOG_FILE),
        full_log_file=os.getenv("FULL_LOG_FILE", DEFAULT_FULL_LOG_FILE),
        caption=caption,
        temp_dir=make_temp_dir(),
        max_segment_seconds=int(os.getenv("MAX_SEGMENT_SECONDS", "90")),
        test=test,
        ffmpeg_test=ffmpeg_test,
        ad_test_mode=ad_test_mode,
    )


def make_temp_dir() -> str:
    temp_root = os.getenv("TEMP_DIR", "").strip()
    if temp_root:
        root = Path(temp_root).expanduser()
        root.mkdir(parents=True, exist_ok=True)
        return tempfile.mkdtemp(prefix="dailyvid-", dir=root)

    return tempfile.mkdtemp(prefix="dailyvid-")


def setup_logging(config: DailyVideoConfig) -> None:
    setup_dailyvid_logging(
        log_file=config.log_file,
        full_log_file=config.full_log_file,
        to_stdout=config.test,
    )


def csv_env(name: str) -> list[str]:
    return [value.strip() for value in os.getenv(name, "").split(",") if value.strip()]


def bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in TRUE_VALUES


def build_targets(config) -> list[str]:
    targets = list(config.whatsapp_recipients)
    if config.post_to_status:
        targets.append("status@broadcast")
    return targets


def build_delivery_groups(config, parts_count: int) -> tuple[list[str], list[str]]:
    targets = build_targets(config)
    full_video_recipients = list(config.full_video_recipients)

    if parts_count == 1:
        return unique_targets([*targets, *full_video_recipients]), []

    full_video_set = set(full_video_recipients)
    split_targets = [target for target in targets if target not in full_video_set]
    uncut_targets = [*config.uncut_recipients, *full_video_recipients]
    return unique_targets(split_targets), unique_targets(uncut_targets)


def unique_targets(targets: list[str]) -> list[str]:
    seen = set()
    unique = []
    for target in targets:
        if target in seen:
            continue
        seen.add(target)
        unique.append(target)
    return unique


def main() -> None:

    config = load_config(sys.argv[1:])
    logging.info(" ")

    setup_logging(config)
    start_time = time.time()

    try:
        check_zman_melacha()

        if not config.whatsapp_api_url:
            raise SystemExit("WHATSAPP_API_URL is not set")
        if not config.video_dir:
            raise SystemExit("VIDEO_DIR is not set")

        chosen_video = get_video(config.test, config.ffmpeg_test)
        video_path = Path(chosen_video) if chosen_video else None
        if not video_path or not video_path.is_file():
            raise SystemExit(f"Invalid video selected: {chosen_video}")
        chosen_video = video_path

        video_title = extract_video_title(chosen_video)
        base_caption = f"{video_title}\n{config.caption}".strip()
        parts = split_video_if_needed(chosen_video, config.max_segment_seconds, config.temp_dir)
        targets, uncut_targets = build_delivery_groups(config, len(parts))

        send_all(config, chosen_video, parts, targets, uncut_targets, video_title, base_caption)
        logging.info("Operation completed in: %.2fs ",(time.time() - start_time))
    finally:
        shutil.rmtree(config.temp_dir, ignore_errors=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logging.info("Interrupted by user.")
        sys.exit(130)
    except SystemExit as e:
        if e.code in (None, 0):
            raise
        if isinstance(e.code, str):
            logging.error("%s", e.code)
            sys.exit(1)
        logging.error("Exiting with status %s", e.code)
        sys.exit(e.code)
    except Exception as e:
        logging.error("Fatal error: %s", e)
        logging.debug("Fatal exception details", exc_info=True)
        sys.exit(1)
