import os
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DAILYVID_ROOT = PROJECT_ROOT.parent


def load_dailypic_env() -> None:
    env_file = os.getenv("DAILYPIC_ENV_FILE", "").strip()
    load_dotenv(Path(env_file).expanduser() if env_file else PROJECT_ROOT / ".env")
    load_dotenv(DAILYVID_ROOT / ".env")


# DailyVid modules reused by DailyPic import this established name.
load_dailyvid_env = load_dailypic_env
