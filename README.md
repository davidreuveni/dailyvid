# DailyPic

DailyPic chooses one picture from a folder, builds a caption, and sends it through the WhatsApp HTTP API. It supports recent-picture history, scheduled overrides, test recipients, status posts, forwarding, Friday/Motzei Shabbat captions, and the existing zman melacha safety check.

## Requirements

- Python 3.10+
- A reachable WhatsApp API
- JPEG or PNG pictures

No external media-conversion tool is required.

## Setup

```bash
cd /path/to/dailyvid/dailypic
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Set `PICTURE_DIR`, `DATA_DIR`, and DailyPic recipient settings before running. WhatsApp credentials and forwarding defaults come from DailyVid's `../.env`.

## Reused from DailyVid

DailyPic stays nested under DailyVid and reuses DailyVid's requirements, Motzei scheduler, zman check, WhatsApp device discovery, and message forwarding. DailyVid files are not moved or changed for this integration.

Picture selection, image upload, caption/target settings, history, overrides, logs, and scheduler state remain local to DailyPic.

## Configuration

DailyPic loads its local `.env` first, then uses DailyVid's `../.env` for missing shared values. To use another file:

```bash
DAILYPIC_ENV_FILE=/path/to/other.env python3 send.py test
```

The main picture settings are:

```env
PICTURE_DIR=/path/to/pictures
DATA_DIR=/path/to/dailyvid/dailypic/data
STATE_FILE=${DATA_DIR}/.picture_history.txt
OVERRIDE_PICTURE_FILE=${DATA_DIR}/override_picture.txt
LAST_PICTURES_COUNT=50
```

Pictures are found recursively. DailyPic first chooses a picture outside the recent-history window, then falls back to a recent picture if every available picture has already been used. Test modes do not change history or consume overrides.

### Captions and targets

`SETTINGS_FILE` defaults to `${DATA_DIR}/settings.json`:

```json
{
  "caption": {
    "prefix": {
      "regular": "Daily prefix ",
      "motzei": "Motzei Shabbat prefix ",
      "shishi": "Friday prefix "
    },
    "caption": "Daily caption\nSecond line"
  },
  "targets": {
    "regular": {
      "whatsapp_recipients": ["120363000000000000@g.us"],
      "status": false
    },
    "test": {
      "whatsapp_recipients": ["15551234567@s.whatsapp.net"],
      "status": false
    },
    "shishi": {
      "whatsapp_recipients": ["120363000000000000@g.us"],
      "status": true
    }
  }
}
```

DailyPic sends the selected prefix followed by the base caption from settings. `WHATSAPP_USE_FORWARD=true` sends once and forwards to other non-status recipients; status is always sent directly.

### Override pictures

`OVERRIDE_PICTURE_FILE` accepts an absolute picture path:

```text
/path/to/special-picture.jpg
```

Or a date and path:

```text
2026-06-28: /path/to/special-picture.jpg
28/06/2026: /path/to/another-picture.png
```

An override path can also be a directory:

```text
2026-06-28: /path/to/special-pictures
```

Directory overrides are searched recursively. Starting on the specified date, each normal run uses a random
picture from the directory that is not already in picture history. After all supported pictures in the directory
have been added to history, DailyPic removes the directory entry from the override file. An undated absolute
directory starts immediately.

For individual pictures, dated overrides still match only the specified date and normal runs consume the entry
after one use. Test runs do not change history or consume any override entry.

## Commands

```bash
python3 send.py             # regular targets and caption
python3 send.py test        # test targets; history is unchanged
python3 send.py adtest      # print the composed caption without sending
python3 send.py shishi      # Friday caption and targets
python3 send.py motzei      # Motzei Shabbat caption
python3 motzei.py           # schedule/run the Motzei Shabbat send
```

The legacy `motsai`, `shabbat`, and `shabat` aliases still select the Motzei caption. Test-like arguments always use `targets.test`.

## WhatsApp API

Pictures are uploaded with `POST /send/image`, multipart field `image`, and `compress=true`. DailyPic uses the fixed device ID `jelly`, shared with DailyVid, without API device discovery.

Status posts include `allow_reshare=true` so viewers can reshare them. This requires
a GOWA build that supports `allow_reshare` on `/send/message`, `/send/image`, and
`/send/video` and maps it to WhatsMeow `ContextInfo.FeatureEligibilities.CanBeReshared`.
The field is sent only for `status@broadcast`; existing statuses are not updated.

## Logging

```env
LOG_FILE=${DATA_DIR}/daily-picture.log
FULL_LOG_FILE=${DATA_DIR}/daily-picture-full.log
```

The main log receives `INFO` records. The full log also receives debug details.

Run the tests from this bot's directory:

```sh
cd /home/jelly/bots/dailyvid/dailypic
python3 -m unittest discover -s tests -p 'test_*.py'
```

## Git branch and shared code

DailyPic is maintained on the `dailypic` branch of the DailyVid repository.
Keep this checkout nested at `dailyvid/dailypic`, with the parent DailyVid
checkout on `master`: `utils/dailyvid.py` loads shared delivery and timing
modules from that parent directory.
