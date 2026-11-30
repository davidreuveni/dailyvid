#!/usr/bin/env python3

import logging
import os
import random
from datetime import datetime
from pathlib import Path

from utils.env import load_dailypic_env
from utils.logging_config import setup_dailypic_logging

load_dailypic_env()

PICTURE_DIR = os.getenv("PICTURE_DIR", "")
STATE_FILE = os.getenv("STATE_FILE", "")
OVERRIDE_PICTURE_FILE = os.getenv("OVERRIDE_PICTURE_FILE", "")
LAST_PICTURES_COUNT = int(os.getenv("LAST_PICTURES_COUNT", "5"))

PICTURE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
OVERRIDE_DATE_FORMATS = ("%d/%m/%Y", "%Y-%m-%d")


def load_picture_history(state_file: str) -> list[str]:
    state_path = Path(state_file)
    if not state_path.exists():
        return []
    try:
        return [line.strip() for line in state_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except OSError as e:
        logging.warning("Could not read picture history %s: %s", state_path, e)
        return []


def save_picture_history(state_file: str, history: list[str], history_count: int) -> None:
    state_path = Path(state_file)
    if history_count > 0:
        history = history[-history_count:]
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text("\n".join(history) + "\n", encoding="utf-8")


def add_picture_to_history(picture_path: Path, state_file: str, history_count: int) -> None:
    history = load_picture_history(state_file)
    history.append(str(picture_path))
    save_picture_history(state_file, history, history_count)


def list_pictures(picture_dir: str) -> list[Path]:
    root = Path(picture_dir).expanduser()
    if not root.is_dir():
        raise FileNotFoundError(f"PICTURE_DIR does not exist or is not a directory: {picture_dir}")

    pictures = list_supported_pictures(root)
    if not pictures:
        raise FileNotFoundError(f"No picture files found in: {picture_dir}")
    return pictures


def list_supported_pictures(root: Path) -> list[Path]:
    return sorted(
        path for path in root.rglob("*") if path.is_file() and path.suffix.lower() in PICTURE_EXTENSIONS
    )


def parse_override_date(raw_date: str):
    for date_format in OVERRIDE_DATE_FORMATS:
        try:
            return datetime.strptime(raw_date, date_format).date()
        except ValueError:
            pass
    return None


def parse_override_line(raw_line: str, today) -> Path | None:
    raw_picture_path = raw_line.strip()
    if not raw_picture_path:
        return None
    if raw_picture_path.startswith(("/", "~")):
        return Path(raw_picture_path).expanduser()

    raw_date, separator, picture_path = raw_picture_path.partition(":")
    if not separator:
        logging.warning("Ignoring override line without a date/path separator: %s", raw_picture_path)
        return None

    scheduled_date = parse_override_date(raw_date.strip())
    if scheduled_date is None:
        logging.warning("Ignoring override line with invalid date: %s", raw_picture_path)
        return None
    picture_path = picture_path.strip()
    if not picture_path:
        logging.warning("Ignoring override line without a picture path: %s", raw_picture_path)
        return None

    picture = Path(picture_path).expanduser()
    if scheduled_date == today:
        return picture
    if scheduled_date < today and picture.is_dir():
        return picture
    return None


def read_first_override_picture(override_file: str) -> tuple[Path, int] | tuple[None, None]:
    if not override_file:
        return None, None

    override_path = Path(override_file).expanduser()
    if not override_path.is_file():
        return None, None
    try:
        lines = override_path.read_text(encoding="utf-8").splitlines()
    except OSError as e:
        logging.error("Could not read override picture file %s: %s", override_path, e)
        return None, None

    today = datetime.now().date()
    for index, line in enumerate(lines):
        picture = parse_override_line(line, today)
        if picture is not None:
            return picture, index
    return None, None


def remove_override_picture(override_file: str, line_index: int) -> None:
    override_path = Path(override_file).expanduser()
    lines = override_path.read_text(encoding="utf-8").splitlines()
    remaining = lines[:line_index] + lines[line_index + 1 :]
    override_path.write_text("\n".join(remaining) + ("\n" if remaining else ""), encoding="utf-8")


def choose_override_picture(
    override_file: str,
    state_file: str,
    history_count: int,
    test_mode: bool,
) -> Path | None:
    while True:
        picture, line_index = read_first_override_picture(override_file)
        if picture is None:
            return None

        if picture.is_dir():
            pictures = list_supported_pictures(picture)
            if not pictures:
                logging.warning("Ignoring override directory because it has no pictures: %s", picture)
                return None

            history = load_picture_history(state_file)
            used = set(history)
            unused = [candidate for candidate in pictures if str(candidate) not in used]
            if not unused:
                logging.info("All pictures from override directory are in history: %s", picture)
                if test_mode:
                    return None
                remove_override_picture(override_file, line_index)
                continue

            chosen = random.choice(unused)
            logging.info("Selected picture from override directory: %s", chosen)
            if not test_mode:
                updated_history = history + [str(chosen)]
                # Keep enough entries for every directory picture while this override
                # is active, even when LAST_PICTURES_COUNT is smaller than the folder.
                effective_history_count = history_count
                if history_count > 0:
                    effective_history_count += len(pictures)
                save_picture_history(state_file, updated_history, effective_history_count)

                updated_used = set(updated_history)
                if all(str(candidate) in updated_used for candidate in pictures):
                    remove_override_picture(override_file, line_index)
            return chosen

        if not picture.is_file():
            logging.warning("Ignoring override picture because it is not a file: %s", picture)
            return None
        if picture.suffix.lower() not in PICTURE_EXTENSIONS:
            logging.warning("Ignoring override picture with unsupported extension: %s", picture)
            return None

        logging.info("Selected override picture: %s", picture)
        if not test_mode:
            add_picture_to_history(picture, state_file, history_count)
            remove_override_picture(override_file, line_index)
        return picture


def choose_random_picture(
    pictures: list[Path],
    state_file: str,
    history_count: int,
    test_mode: bool,
) -> Path:
    history = load_picture_history(state_file)
    recent = set(history[-history_count:]) if history_count > 0 else set()
    shuffled = pictures[:]
    random.shuffle(shuffled)

    preferred = [picture for picture in shuffled if str(picture) not in recent]
    chosen = (preferred or shuffled)[0]
    logging.info("Selected %s picture: %s", "new" if preferred else "history fallback", chosen)
    if not test_mode:
        add_picture_to_history(chosen, state_file, history_count)
    return chosen


def get_picture(test_mode: bool) -> Path:
    if not STATE_FILE:
        raise RuntimeError("STATE_FILE is not set")

    override_picture = choose_override_picture(
        OVERRIDE_PICTURE_FILE,
        STATE_FILE,
        LAST_PICTURES_COUNT,
        test_mode,
    )
    if override_picture is not None:
        return override_picture
    return choose_random_picture(list_pictures(PICTURE_DIR), STATE_FILE, LAST_PICTURES_COUNT, test_mode)


if __name__ == "__main__":
    setup_dailypic_logging()
    get_picture(True)
