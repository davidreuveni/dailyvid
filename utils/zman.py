import os
import logging
import requests
from utils.env import load_dailyvid_env
from utils.logging_config import setup_dailyvid_logging

load_dailyvid_env()

CHECK_ZMAN_MELACHA = os.getenv("CHECK_ZMAN_MELACHA", "true").strip().lower() not in ("0", "false", "no", "off")

def check_zman_melacha():
    if CHECK_ZMAN_MELACHA:
        try:
            r = requests.get(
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
            
            r.raise_for_status()
            data = r.json()
            ok = data.get("status", {}).get("isAssurBemlacha") is False
        except Exception as e:
            logging.error("Could not verify issur melacha status: %s", e)
            raise SystemExit(1) from None
        if not ok:
            raise SystemExit("Blocked: issur melacha is currently in effect")

if __name__ == "__main__":
    setup_dailyvid_logging()
    if check_zman_melacha():
        print ("zman")
    else:
        print ("not zman")
