#!/usr/bin/env python3

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
import logging
import requests
from utils.env import load_dailyvid_env

load_dailyvid_env()

LOG_LEVEL = getattr(logging, os.getenv("LOG_LEVEL", "INFO").strip().upper(), logging.INFO)
logging.basicConfig(level=LOG_LEVEL, format="%(asctime)s %(levelname)s %(message)s")

HEBCAL_URL = "https://www.hebcal.com/zmanim"
GEONAMEID = "281184"
TARGET_SCRIPT = os.getenv("MOTZEI_TARGET_SCRIPT", "")
STATE_FILE = os.getenv("MOTZEI_STATE_FILE", "")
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

    havdalah_dt = datetime.fromisoformat(havdalah_str)
    return havdalah_dt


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
    state_file.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def already_ran_today(state: dict, today: str) -> bool:
    return state.get("last_run_date") == today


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

    if now >= target_dt and not already_ran_today(state, today):
        logging.info("")
        logging.info("One hour after tzeit Shabbat has passed")
        target_script = require_path("MOTZEI_TARGET_SCRIPT", TARGET_SCRIPT)
        subprocess.run([sys.executable, str(target_script), "shabbat"], check=True)

        state["last_run_date"] = today
        state["havdalah"] = havdalah_dt.strftime("%Y-%m-%d %H:%M")
        state["target_time"] = target_dt.strftime("%Y-%m-%d %H:%M")
        save_state(state)


if __name__ == "__main__":
    main()
