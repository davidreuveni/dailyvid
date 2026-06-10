# DailyVid

DailyVid picks one video from a folder, prepares a WhatsApp caption, splits the video when needed, and sends it through a WhatsApp HTTP API. It is built for a daily scheduled video workflow, with test recipients, override videos, recent-video history, and a Motzei Shabbat runner.

## What It Does

- Selects a random video from `VIDEO_DIR`.
- Avoids recently sent videos using `STATE_FILE`.
- Supports one-off or date-based override videos.
- Extracts a readable title from the video filename.
- Splits videos that exceed `MAX_SEGMENT_SECONDS`.
- Sends split parts to normal recipients.
- Sends the original full video to configured uncut recipients.
- Can post to WhatsApp Status.
- Blocks sending during issur melacha unless disabled.
- Includes a Motzei Shabbat helper that runs one hour after tzeit.

## Project Layout

```text
dailyvid/
├── send.py                 # Main daily sender
├── motzei.py               # Motzei Shabbat scheduler helper
├── .env.example            # Safe example configuration
└── utils/
    ├── env.py              # Loads .env
    ├── getvideo.py         # Video selection, history, overrides
    ├── logging_config.py   # Internal file logging setup
    ├── title.py            # Caption title extraction
    ├── video_split.py      # ffmpeg/smartcut splitting
    ├── whatsapp.py         # WhatsApp API delivery
    └── zman.py             # Melacha safety check
```

## Requirements

System tools:

```bash
ffmpeg
ffprobe
```

Optional:

```bash
smc
```

`smc` is used only when `ALLOW_FAST_CUT=true`. If smartcut fails, DailyVid falls back to ffmpeg re-encoding.

Python packages:

```bash
python-dotenv
requests
```

Install them however this project is managed on your machine, for example:

```bash
python3 -m pip install python-dotenv requests
```

## Setup

From the `bots/dailyvid` directory:

```bash
python3 -m pip install -r requirements.txt
cp .env.example .env
```

Then edit `.env`:

```bash
WHATSAPP_API_URL=https://your-whatsapp-api
WHATSAPP_API_USERNAME=...
WHATSAPP_API_PWD=...
VIDEO_DIR=/path/to/videos
DATA_DIR=/path/to/dailyvid/data
```

The app loads `bots/dailyvid/.env` by default. To use a different env file:

```bash
DAILYVID_ENV_FILE=/path/to/other.env python3 send.py test
```

## Running

Send normally:

```bash
python3 send.py
```

Send to test recipients only:

```bash
python3 send.py test
```

Force selection of a video that needs splitting:

```bash
python3 send.py ffmpegtest
```

Motzei Shabbat caption mode:

```bash
python3 send.py shabbat
```

Ad/caption preview mode:

```bash
python3 send.py adtest
```

`adtest` prints captions instead of sending videos. In test modes, DailyVid writes log output to stdout instead of the log files.

## Configuration

### WhatsApp API

```env
WHATSAPP_API_URL=
WHATSAPP_API_USERNAME=
WHATSAPP_API_PWD=
```

DailyVid sends videos with `POST /send/video`. It also tries to find a connected device from `/devices` or `/app/devices`, then includes that device ID when available.

### Recipients

```env
WHATSAPP_RECIPIENTS=
WHATSAPP_RECIPIENTS_TEST=
UNCUT_RECIPIENTS=
FULL_VIDEO_RECIPIENTS=
POST_TO_STATUS=false
WHATSAPP_USE_FORWARD=false
```

Recipient values are comma-separated WhatsApp IDs.

- `WHATSAPP_RECIPIENTS`: normal production targets.
- `WHATSAPP_RECIPIENTS_TEST`: targets used by `test` and `ffmpegtest`.
- `UNCUT_RECIPIENTS`: receive the original full video when normal recipients receive split parts.
- `FULL_VIDEO_RECIPIENTS`: receive the full video and are excluded from split-part delivery.
- `POST_TO_STATUS=true`: adds `status@broadcast` to the normal targets.
- `WHATSAPP_USE_FORWARD=true`: for each identical file+caption delivery group, send to the first chat and forward that message to the remaining chats. `status@broadcast` is still sent directly.

When a video does not need splitting, `FULL_VIDEO_RECIPIENTS` are included with normal targets and `UNCUT_RECIPIENTS` are not used.

### Captions

```env
CAPTION=Daily caption\nSecond line
CAPTION_MO=Motzei Shabbat caption\nSecond line
```

Use `\n` in `.env`; `send.py` converts it into real newlines.

The final caption starts with the extracted video title. When a video is split, each part gets a counter:

```text
Video Title (1/3)
Daily caption
```

### Video Selection

```env
VIDEO_DIR=/path/to/video/files
STATE_FILE=${DATA_DIR}/.video_history.txt
LAST_VIDEOS_COUNT=50
MAX_SEGMENT_SECONDS=90
MAX_SEGMENTS=4
```

Supported video extensions:

```text
.mp4, .mkv, .webm, .mov, .avi, .m4v
```

DailyVid skips videos longer than:

```text
MAX_SEGMENT_SECONDS * MAX_SEGMENTS
```

It prefers videos not listed in the recent history file. In normal mode, the chosen video is written to `STATE_FILE`. In test modes, history is not updated.

### Override Videos

```env
OVERRIDE_VIDEO_FILE=${DATA_DIR}/override_video.txt
```

The legacy `OVERIDE_VIDEO_FILE` name is still accepted for existing installations.

The override file can contain either an absolute video path:

```text
/path/to/special-video.mp4
```

Or a dated override:

```text
2026-05-12: /path/to/special-video.mp4
12/05/2026: /path/to/another-video.mp4
```

Only the first matching override is used. In normal mode, DailyVid removes the consumed override line after sending. In test mode, it leaves the file untouched.

### Splitting

```env
TEMP_DIR=/tmp/dailyvid
MAX_SEGMENT_SECONDS=90
ALLOW_FAST_CUT=false
```

Videos at or below `MAX_SEGMENT_SECONDS` are sent as one file.

Longer videos are split into equal-duration parts. The splitter verifies every output part is within the max duration, allowing a small tolerance.

By default, DailyVid re-encodes parts with ffmpeg/VAAPI HEVC. With `ALLOW_FAST_CUT=true`, it tries smartcut first and falls back to re-encode if smartcut fails.

`TEMP_DIR` is only the parent directory. Each run creates and later removes its own temporary subdirectory.

### Zman Safety

```env
CHECK_ZMAN_MELACHA=true
```

When enabled, DailyVid checks Hebcal before sending and exits if issur melacha is currently in effect.

Set to `false` only when you intentionally want to skip that safety check.

### Motzei Shabbat Runner

```env
MOTZEI_TARGET_SCRIPT=/path/to/dailyvid/send.py
MOTZEI_STATE_FILE=${DATA_DIR}/.last_run_motzei.json
```

`motzei.py` fetches today’s havdalah time from Hebcal, waits until one hour after tzeit, then schedules or runs:

```bash
python3 send.py shabbat
```

When it schedules through `at`, stdout and stderr from that command are appended to `LOG_FILE`. It records the date in `MOTZEI_STATE_FILE` so it only schedules or runs once per day.

## Scheduling Examples

Create the log directory before adding cron entries:

```bash
mkdir -p /path/to/dailyvid/log
```

Edit your crontab:

```bash
crontab -e
```

Add:

```cron
DAILYVID_DIR=/path/to/dailyvid

0 7 * * 0-5 cd "$DAILYVID_DIR" && /usr/bin/env python3 send.py >> "$DAILYVID_DIR/log/daily-video.log" 2>&1
*/15 18-22 * * 6 cd "$DAILYVID_DIR" && /usr/bin/env python3 motzei.py >> "$DAILYVID_DIR/log/daily-video.log" 2>&1
```

This schedule does two things:

- Runs the regular daily send at `07:00`, Sunday through Friday.
- Checks every 15 minutes on Saturday from `18:00` through `22:59`; `motzei.py` only runs the sender once, one hour after tzeit.

Adjust paths, timing, and timezone for your machine.

## Logging

DailyVid configures file logging internally from `.env`:

```env
LOG_FILE=${DATA_DIR}/daily-video.log
FULL_LOG_FILE=${DATA_DIR}/daily-video-full.log
```

`FULL_LOG_FILE` receives all DailyVid log records, including debug details. `LOG_FILE` receives only `INFO` records, such as selected video, split summary, send summary, and completion time.

## Troubleshooting

### `WHATSAPP_API_URL is not set`

Your `.env` was not loaded or the value is empty. Make sure you are running from `bots/dailyvid`, or set `DAILYVID_ENV_FILE`.

### `VIDEO_DIR does not exist`

Check `VIDEO_DIR` and make sure the process user can read it.

### `No valid video found`

Possible causes:

- The folder has no supported video files.
- Every video is longer than `MAX_SEGMENT_SECONDS * MAX_SEGMENTS`.
- `ffprobe` cannot read the files.

### Split fails with VAAPI errors

The ffmpeg re-encode path uses:

```text
/dev/dri/renderD128
hevc_vaapi
```

Make sure the machine has VAAPI support and the process user has permission to access the render device.

### Sends fail for every target

Check:

- API URL, username, and password.
- Recipient IDs.
- Whether the WhatsApp device is connected and logged in.
- API response body in `FULL_LOG_FILE`.

## Notes

- `.env` contains secrets and private recipient IDs. Keep it out of git.
- `.env.example` should stay sanitized.
- State files and override files belong under `DATA_DIR`.
- Test modes are intentionally non-destructive for video history and override consumption.
- This project was developed with assistance from a large language model.
