import os
from pathlib import Path

from dotenv import load_dotenv


def load_dailyvid_env() -> None:
    env_file = os.getenv("DAILYVID_ENV_FILE", "").strip()
    if env_file:
        load_dotenv(Path(env_file).expanduser())
        return

    load_dotenv((Path(__file__).resolve().parents[1] / ".env").resolve())
