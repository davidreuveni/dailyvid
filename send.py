#!/usr/bin/env python3

import json
import logging
import os
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from utils.env import load_dailypic_env
from utils.getpicture import get_picture
from utils.logging_config import DEFAULT_FULL_LOG_FILE, DEFAULT_LOG_FILE, setup_dailypic_logging
from utils.whatsapp import send_all
from utils.zman import check_zman_melacha

TRUE_VALUES = ("1", "true", "yes", "on")
FALSE_VALUES = ("0", "false", "no", "off")
MOTZEI_ARGS = {"motzei", "motsai", "shabbat", "shabat"}
TEST_ARGS = {"test", "adtest"}


@dataclass
class DailyPicConfig:
    whatsapp_api_url: str
    whatsapp_api_username: str
    whatsapp_api_pwd: str
    whatsapp_recipients: list[str]
    post_to_status: bool
    use_forward: bool
    picture_dir: str
    log_file: str
    full_log_file: str
    caption: str
    test: bool
    ad_test_mode: bool


def load_config(argv: list[str]) -> DailyPicConfig:
    load_dailypic_env()

    args = set(argv)
    settings = load_settings()
    targets = load_targets(settings, args)

    return DailyPicConfig(
        whatsapp_api_url=os.getenv("WHATSAPP_API_URL", "").rstrip("/"),
        whatsapp_api_username=os.getenv("WHATSAPP_API_USERNAME", ""),
        whatsapp_api_pwd=os.getenv("WHATSAPP_API_PWD", ""),
        whatsapp_recipients=targets["whatsapp_recipients"],
        post_to_status=targets["post_to_status"],
        use_forward=bool_env("WHATSAPP_USE_FORWARD", default=False),
        picture_dir=os.getenv("PICTURE_DIR", ""),
        log_file=os.getenv("LOG_FILE", DEFAULT_LOG_FILE),
        full_log_file=os.getenv("FULL_LOG_FILE", DEFAULT_FULL_LOG_FILE),
        caption=load_caption(settings, args),
        test=is_test_mode(args),
        ad_test_mode="adtest" in args,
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

    prefixes = caption_data.get("prefix", {})
    if not isinstance(prefixes, dict):
        raise SystemExit("settings.caption.prefix must be an object")

    mode = caption_prefix_mode(args)
    prefix = caption_prefix(prefixes, mode)
    caption = caption_data.get("caption")
    if not isinstance(caption, str):
        raise SystemExit("settings.caption.caption must be a string")
    return f"{prefix}{caption}".strip()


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
        "whatsapp_recipients": string_list_setting(
            target_settings.get("whatsapp_recipients", []),
            f"settings.targets.{mode}.whatsapp_recipients",
        ),
        "post_to_status": bool_setting(
            target_settings.get("status", False),
            f"settings.targets.{mode}.status",
        ),
    }


def string_list_setting(value: object, name: str) -> list[str]:
    if not isinstance(value, list):
        raise SystemExit(f"{name} must be a list")

    strings = []
    for item in value:
        if not isinstance(item, str):
            raise SystemExit(f"{name} must contain only strings")
        if item.strip():
            strings.append(item.strip())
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
    if is_test_mode(args):
        return "test"
    if "shishi" in args:
        return "shishi"
    return "regular"


def is_test_mode(args: set[str]) -> bool:
    return bool(args.intersection(TEST_ARGS))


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


def build_targets(config: DailyPicConfig) -> list[str]:
    targets = list(config.whatsapp_recipients)
    if config.post_to_status:
        targets.append("status@broadcast")
    return list(dict.fromkeys(targets))


def main() -> None:
    config = load_config(sys.argv[1:])
    setup_dailypic_logging(
        log_file=config.log_file,
        full_log_file=config.full_log_file,
        to_stdout=config.test,
    )
    logging.info("")
    start_time = time.time()

    if not config.test:
        check_zman_melacha()

    if not config.whatsapp_api_url:
        raise SystemExit("WHATSAPP_API_URL is not set")
    if not config.picture_dir:
        raise SystemExit("PICTURE_DIR is not set")

    chosen_picture = get_picture(config.test)
    if not chosen_picture.is_file():
        raise SystemExit(f"Invalid picture selected: {chosen_picture}")

    with tempfile.TemporaryDirectory(prefix="dailypic-") as temp_dir:
        temp_picture = Path(temp_dir) / f"picture{chosen_picture.suffix.lower()}"
        shutil.copyfile(chosen_picture, temp_picture)
        send_all(config, temp_picture, build_targets(config), config.caption)

    logging.info("Operation completed in %.2fs", time.time() - start_time)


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
