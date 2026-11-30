import logging
import os
import sys
from pathlib import Path

from utils.env import load_dailypic_env

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LOG_FILE = str(PROJECT_ROOT / "log" / "daily-picture.log")
DEFAULT_FULL_LOG_FILE = str(PROJECT_ROOT / "log" / "daily-picture-full.log")
LOG_FORMAT = "%(asctime)s %(levelname)s %(message)s"


class ExactLevelFilter(logging.Filter):
    def __init__(self, level: int) -> None:
        super().__init__()
        self.level = level

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno == self.level


def setup_dailypic_logging(
    *,
    log_file: str | None = None,
    full_log_file: str | None = None,
    to_stdout: bool = False,
) -> None:
    load_dailypic_env()

    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()

    root.setLevel(logging.DEBUG)

    if to_stdout:
        stdout_handler = logging.StreamHandler(sys.stdout)
        stdout_handler.setLevel(logging.DEBUG)
        stdout_handler.setFormatter(logging.Formatter(LOG_FORMAT))
        root.addHandler(stdout_handler)
        return

    log_path = Path(log_file or os.getenv("LOG_FILE", DEFAULT_LOG_FILE)).expanduser()
    full_log_path = Path(full_log_file or os.getenv("FULL_LOG_FILE", DEFAULT_FULL_LOG_FILE)).expanduser()

    log_path.parent.mkdir(parents=True, exist_ok=True)
    full_log_path.parent.mkdir(parents=True, exist_ok=True)

    full_handler = logging.FileHandler(full_log_path, encoding="utf-8")
    full_handler.setLevel(logging.DEBUG)
    full_handler.setFormatter(logging.Formatter(LOG_FORMAT))
    root.addHandler(full_handler)

    info_handler = logging.FileHandler(log_path, encoding="utf-8")
    info_handler.setLevel(logging.INFO)
    info_handler.addFilter(ExactLevelFilter(logging.INFO))
    info_handler.setFormatter(logging.Formatter(LOG_FORMAT))
    root.addHandler(info_handler)


# DailyVid modules reused by DailyPic import this established name.
setup_dailyvid_logging = setup_dailypic_logging
