#!/usr/bin/env python3

import json
import logging
import os
import shlex
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import requests
from utils.env import load_dailyvid_env
from utils.logging_config import DEFAULT_LOG_FILE, setup_dailyvid_logging

load_dailyvid_env()
setup_dailyvid_logging()

HEBCAL_URL = "https://www.hebcal.com/zmanim"
GEONAMEID = "281184"
TARGET_SCRIPT = os.getenv("MOTZEI_TARGET_SCRIPT", "")
STATE_FILE = os.getenv("MOTZEI_STATE_FILE", "")
LOG_FILE = os.getenv("LOG_FILE", DEFAULT_LOG_FILE)
HAVDALAH_DEG = 8.5


def require_path(name: str, value: str) -> Path:
    if not value:
        raise SystemExit(f"{name} is not set")
    return Path(value).expanduser()


def get_havdalah_time_for_today() -> datetime:
    today = datetime.now().strftime("%Y-%m-%d")

    params = {
        "cfg": "json",
        "geonameid": GEONAMEID,
        "date": today,
        "havdalahDeg": HAVDALAH_DEG,
    }

    resp = requests.get(HEBCAL_URL, params=params, timeout=20)
    resp.raise_for_status()
    data = resp.json()

    times = data.get("times", {})
    havdalah_str = times.get("tzeit85deg")
    if not havdalah_str:
        raise RuntimeError("No tzeit85deg time returned from Hebcal")

    return datetime.fromisoformat(havdalah_str)


def load_state() -> dict:
    state_file = require_path("MOTZEI_STATE_FILE", STATE_FILE)

    if not state_file.exists():
        return {}

    try:
        return json.loads(state_file.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(state: dict) -> None:
    state_file = require_path("MOTZEI_STATE_FILE", STATE_FILE)
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def already_scheduled_today(state: dict, today: str) -> bool:
    return state.get("last_scheduled_date") == today


def schedule_with_at(target_dt: datetime, target_script: Path) -> None:
    at_time = target_dt.strftime("%H:%M %Y-%m-%d")
    log_file = Path(LOG_FILE).expanduser()
    log_file.parent.mkdir(parents=True, exist_ok=True)

    command = (
        f"cd {shlex.quote(str(target_script.parent))} && "
        f"{shlex.quote(sys.executable)} "
        f"{shlex.quote(str(target_script))} "
        f"shabbat >> {shlex.quote(str(log_file))} 2>&1\n"
    )

    subprocess.run(
        ["at", at_time],
        input=command,
        text=True,
        check=True,
    )


def main() -> None:
    try:
        havdalah_dt = get_havdalah_time_for_today()
    except Exception as e:
        logging.error("Could not fetch havdalah time: %s", e)
        raise SystemExit(1) from None

    target_dt = havdalah_dt + timedelta(hours=1)
    now = datetime.now(havdalah_dt.tzinfo)
    today = now.strftime("%Y-%m-%d")

    state = load_state()

    if already_scheduled_today(state, today):
        logging.debug("Already scheduled/ran today")
        return

    target_script = require_path("MOTZEI_TARGET_SCRIPT", TARGET_SCRIPT)

    if not target_script.exists():
        raise SystemExit(f"Target script does not exist: {target_script}")

    if now >= target_dt:
        logging.debug("Target time already passed, running now")
        subprocess.run(
            [sys.executable, str(target_script), "shabbat"],
            check=True,
        )
    else:
        logging.debug("Scheduling target script for %s", target_dt)
        schedule_with_at(target_dt, target_script)

    state["last_scheduled_date"] = today
    state["havdalah"] = havdalah_dt.strftime("%Y-%m-%d %H:%M")
    state["target_time"] = target_dt.strftime("%Y-%m-%d %H:%M")
    save_state(state)


if __name__ == "__main__":
    main()
