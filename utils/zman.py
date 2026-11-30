import os
import logging
import time
import requests
from utils.env import load_dailyvid_env
from utils.logging_config import setup_dailyvid_logging

load_dailyvid_env()

CHECK_ZMAN_MELACHA = os.getenv("CHECK_ZMAN_MELACHA", "true").strip().lower() not in ("0", "false", "no", "off")

RETRY_DELAYS_SECONDS = (10 * 60, 30 * 60, 60 * 60)


def check_zman_melacha():
    if not CHECK_ZMAN_MELACHA:
        return

    attempts = len(RETRY_DELAYS_SECONDS) + 1
    for attempt in range(attempts):
        try:
            response = requests.get(
                "https://www.hebcal.com/zmanim",
                params={
                    "cfg": "json",
                    "im": 1,
                    "latitude": 32.0853,
                    "longitude": 34.7818,
                    "tzid": "Asia/Jerusalem",
                },
                timeout=10,
            )
            response.raise_for_status()
            data = response.json()
            status = data.get("status") if isinstance(data, dict) else None
            prohibited = status.get("isAssurBemlacha") if isinstance(status, dict) else None
            if type(prohibited) is not bool:
                raise ValueError("Hebcal response is missing a boolean status.isAssurBemlacha")
        except (requests.exceptions.RequestException, ValueError) as exc:
            if attempt == attempts - 1:
                logging.error("Could not verify issur melacha status after %d attempts: %s", attempts, exc)
                raise SystemExit(1) from None
            delay = RETRY_DELAYS_SECONDS[attempt]
            logging.warning(
                "Could not verify issur melacha status (attempt %d/%d): %s; retrying in %d minutes",
                attempt + 1, attempts, exc, delay // 60,
            )
            time.sleep(delay)
            continue

        if prohibited:
            raise SystemExit("Blocked: issur melacha is currently in effect")
        return

if __name__ == "__main__":
    setup_dailyvid_logging()
    if check_zman_melacha():
        print ("zman")
    else:
        print ("not zman")
