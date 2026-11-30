#!/usr/bin/env python3

import argparse
import logging
import json
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
import time

from utils.env import load_dailyvid_env
from utils.getvideo import get_video_selection
from utils.logging_config import DEFAULT_FULL_LOG_FILE, DEFAULT_LOG_FILE, setup_dailyvid_logging
from utils.title import extract_video_title, extract_link
from utils.video_split import split_video_if_needed
from utils.whatsapp import send_all
from utils.zman import check_zman_melacha

TRUE_VALUES = ("1", "true", "yes", "on")
FALSE_VALUES = ("0", "false", "no", "off")
MOTZEI_ARGS = {"motzei", "motsai", "shabbat", "shabat"}
TEST_ARGS = {"test", "adtest", "ffmpegtest", "ffmpgtest"}


@dataclass
class DailyVideoConfig:
    whatsapp_api_url: str
    whatsapp_api_username: str
    whatsapp_api_pwd: str
    whatsapp_recipients: list[str]
    uncut_recipients: list[str]
    link_recipients: list[str]
    full_video_recipients: list[str]
    post_to_status: bool
    use_forward: bool
    video_dir: str
    log_file: str
    full_log_file: str
    caption: str
    caption_body: str
    link_caption: str
    temp_dir: str
    max_segment_seconds: int
    test: bool
    ffmpeg_test: bool
    ad_test_mode: bool
    compression: int | None = None

def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Send the daily video to configured recipients.")
    parser.add_argument("modes", nargs="*", help="Existing modes: test, adtest, ffmpegtest, shishi, motzei (and aliases)")
    parser.add_argument(
        "-c", "--compression", type=int, choices=range(1, 11), metavar="1-10",
        help="Source-relative compression: 1 favors detail, 10 favors small files; omitted keeps existing encoding",
    )
    return parser.parse_intermixed_args(argv)


def load_config(argv: list[str]) -> DailyVideoConfig:
    parsed = parse_args(argv)
    load_dailyvid_env()

    args = set(parsed.modes)
    settings = load_settings()
    targets = load_targets(settings, args)
    use_forward = bool_env("WHATSAPP_USE_FORWARD", default=False)
    caption = load_caption(settings, args)
    link_caption = load_link_caption(settings)

    test = is_test_mode(args)
    ffmpeg_test = "ffmpegtest" in args or "ffmpgtest" in args
    ad_test_mode = "adtest" in args

    return DailyVideoConfig(
        whatsapp_api_url=os.getenv("WHATSAPP_API_URL", "").rstrip("/"),
        whatsapp_api_username=os.getenv("WHATSAPP_API_USERNAME", ""),
        whatsapp_api_pwd=os.getenv("WHATSAPP_API_PWD", ""),
        whatsapp_recipients=targets["whatsapp_recipients"],
        uncut_recipients=targets["uncut_recipients"],
        link_recipients=targets["link_recipients"],
        full_video_recipients=targets["full_video_recipients"],
        post_to_status=targets["post_to_status"],
        use_forward=use_forward,
        video_dir=os.getenv("VIDEO_DIR", ""),
        log_file=os.getenv("LOG_FILE", DEFAULT_LOG_FILE),
        full_log_file=os.getenv("FULL_LOG_FILE", DEFAULT_FULL_LOG_FILE),
        caption=caption,
        caption_body=settings["caption"]["caption"],
        link_caption=link_caption,
        temp_dir=make_temp_dir(),
        max_segment_seconds=int(os.getenv("MAX_SEGMENT_SECONDS", "90")),
        test=test,
        ffmpeg_test=ffmpeg_test,
        ad_test_mode=ad_test_mode,
        compression=parsed.compression,
    )


def settings_path() -> Path:
    settings_file = os.getenv("SETTINGS_FILE", "").strip()
    if settings_file:
        return Path(os.path.expandvars(settings_file)).expanduser()

    data_dir = os.getenv("DATA_DIR", "").strip()
    if not data_dir:
        raise SystemExit("DATA_DIR is not set")
    return Path(os.path.expandvars(data_dir)).expanduser() / "settings.json"


def load_settings() -> dict:
    path = settings_path()
    try:
        with path.open(encoding="utf-8") as f:
            settings = json.load(f)
    except FileNotFoundError:
        raise SystemExit(f"Settings file not found: {path}") from None
    except json.JSONDecodeError as e:
        raise SystemExit(f"Invalid settings JSON in {path}: {e}") from None

    if not isinstance(settings, dict):
        raise SystemExit(f"Settings file must contain an object: {path}")
    return settings


def load_caption(settings: dict, args: set[str]) -> str:
    caption_data = settings.get("caption")
    if not isinstance(caption_data, dict):
        raise SystemExit("settings.caption must be an object")

    mode = caption_prefix_mode(args)
    prefixes = caption_data.get("prefix", {})
    if not isinstance(prefixes, dict):
        raise SystemExit("settings.caption.prefix must be an object")

    prefix = caption_prefix(prefixes, mode)
    caption = caption_data.get("caption")
    if not isinstance(caption, str):
        raise SystemExit("settings.caption.caption must be a string")

    return f"{prefix}{caption}".strip()


def load_link_caption(settings: dict) -> str:
    caption_data = settings.get("caption")
    if not isinstance(caption_data, dict):
        raise SystemExit("settings.caption must be an object")

    link_caption = caption_data.get("link_caption", "")
    if not isinstance(link_caption, str):
        raise SystemExit("settings.caption.link_caption must be a string")
    return link_caption.strip()


def caption_prefix(prefixes: dict, mode: str) -> str:
    aliases = (mode, "motsai") if mode == "motzei" else (mode,)
    for key in aliases:
        prefix = prefixes.get(key)
        if isinstance(prefix, str):
            return prefix
    raise SystemExit(f"settings.caption.prefix.{mode} is missing")


def load_targets(settings: dict, args: set[str]) -> dict[str, object]:
    targets = settings.get("targets")
    if not isinstance(targets, dict):
        raise SystemExit("settings.targets must be an object")

    mode = target_mode(args)
    target_settings = targets.get(mode)
    if not isinstance(target_settings, dict):
        raise SystemExit(f"settings.targets.{mode} must be an object")

    return {
        "whatsapp_recipients": string_list_setting(target_settings.get("whatsapp_recipients", []), f"settings.targets.{mode}.whatsapp_recipients"),
        "uncut_recipients": string_list_setting(target_settings.get("uncut_recipients", []), f"settings.targets.{mode}.uncut_recipients"),
        "link_recipients": string_list_setting(target_settings.get("link_recipients", []), f"settings.targets.{mode}.link_recipients"),
        "full_video_recipients": string_list_setting(target_settings.get("full_video_recipients", []), f"settings.targets.{mode}.full_video_recipients"),
        "post_to_status": bool_setting(target_settings.get("status", False), f"settings.targets.{mode}.status"),
    }


def string_list_setting(value: object, name: str) -> list[str]:
    if not isinstance(value, list):
        raise SystemExit(f"{name} must be a list")

    strings = []
    for item in value:
        if not isinstance(item, str):
            raise SystemExit(f"{name} must contain only strings")
        item = item.strip()
        if item:
            strings.append(item)
    return strings


def bool_setting(value: object, name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        raw = value.strip().lower()
        if raw in TRUE_VALUES:
            return True
        if raw in FALSE_VALUES:
            return False
    raise SystemExit(f"{name} must be true or false")


def caption_prefix_mode(args: set[str]) -> str:
    if "shishi" in args:
        return "shishi"
    if args.intersection(MOTZEI_ARGS):
        return "motzei"
    return "regular"


def target_mode(args: set[str]) -> str:
    # Test-like args always use the test target list, even when combined with shishi/motzei.
    if is_test_mode(args):
        return "test"
    if "shishi" in args:
        return "shishi"
    return "regular"


def is_test_mode(args: set[str]) -> bool:
    return bool(args.intersection(TEST_ARGS))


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


def bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    raw = raw.strip().lower()
    if raw in TRUE_VALUES:
        return True
    if raw in FALSE_VALUES:
        return False
    return default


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
    logging.info("\n")

    setup_logging(config)
    start_time = time.time()

    try:
        if not config.test:
            check_zman_melacha()

        if not config.whatsapp_api_url:
            raise SystemExit("WHATSAPP_API_URL is not set")
        if not config.video_dir:
            raise SystemExit("VIDEO_DIR is not set")

        selection = get_video_selection(config.test, config.ffmpeg_test)
        chosen_video = selection.path
        if selection.caption_prefix is not None:
            config.caption = f"{selection.caption_prefix}{config.caption_body}".strip()
        video_path = Path(chosen_video) if chosen_video else None
        if not video_path or not video_path.is_file():
            raise SystemExit(f"Invalid video selected: {chosen_video}")
        chosen_video = video_path

        video_title = extract_video_title(chosen_video)
        base_caption = f"{video_title}\n{config.caption}".strip()
        parts = split_video_if_needed(
            chosen_video, config.max_segment_seconds, config.temp_dir, compression=config.compression,
        )
        targets, uncut_targets = build_delivery_groups(config, len(parts))
        link_url = extract_link(chosen_video) if config.link_recipients else ""
        link_text = f"{link_url}\n{config.link_caption}".strip()
        send_all(config, chosen_video, parts, targets, uncut_targets, video_title, base_caption, link_text)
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
