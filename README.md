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

Download a video link and send it to one phone number or WhatsApp group:

```bash
python3 send_link.py "https://www.youtube.com/watch?v=dQw4w9WgXcQ" "+15551234567"
python3 send_link.py "https://www.youtube.com/watch?v=dQw4w9WgXcQ" "120363000000000000@g.us"
```

Phone numbers must include the country code. Group targets must be full WhatsApp
group IDs ending in `@g.us`. This command uses the regular caption from
`settings.json`, downloads one video (not a playlist), splits it according to
`MAX_SEGMENT_SECONDS`, and sends every part only to the supplied target.
Each output part is encoded directly from the download once, combining cutting
and preparation: VAAPI H.264 video and stereo AAC audio. Short videos are also
prepared once. This uses `VIDEO_QP`, `AUDIO_BITRATE`, and `VAAPI_DEVICE`, matching
`compress_with_audio_fix.sh`. For this command, `ALLOW_FAST_CUT` is bypassed so
downloaded media always receives the compatibility conversion.

Control compression relative to the downloaded source using `-c` or `--compression`:

```sh
python3 send_link.py "URL" "GROUP@g.us" -c 1
python3 send_link.py "URL" "GROUP@g.us" --compression 10
```

Levels 1–10 increasingly reduce the target video bitrate; 1 favors detail and
10 favors small files. Resolution and frame rate remain unchanged. The target
uses the source video bitrate, multiplied by a codec allowance (1.5 for AV1/HEVC,
1.3 for VP9, otherwise 1), then by the selected level's factor:

| Level | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| Factor | 1.50 | 1.25 | 1.00 | 0.85 | 0.70 | 0.55 | 0.40 | 0.30 | 0.20 | 0.12 |

A 64 kbps video minimum applies. Missing source bitrate metadata is estimated
from file size and duration, subtracting an audio allowance. These are heuristic
bitrate budgets, not visual-quality percentages or guaranteed output sizes.
Level 1 is lossy and can produce a larger file. Audio still uses `AUDIO_BITRATE`
(default 192k). Each part is encoded once, including videos needing no cut.
Omitting the option preserves the existing `VIDEO_QP` behavior (default 23).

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
python3 send.py motzei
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

DailyVid sends videos with `POST /send/video`. It uses the fixed device ID `jelly` for videos, links, and forwarding, with no API device discovery.

Status posts include `allow_reshare=true` so viewers can reshare them. This requires
a GOWA build that supports `allow_reshare` on `/send/message`, `/send/image`, and
`/send/video` and maps it to WhatsMeow `ContextInfo.FeatureEligibilities.CanBeReshared`.
The field is sent only for `status@broadcast`; existing statuses are not updated.

### Settings

`send.py` reads captions and target lists from `SETTINGS_FILE`, or `${DATA_DIR}/settings.json` when `SETTINGS_FILE` is not set:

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
      "uncut_recipients": [],
      "link_recipients": [],
      "full_video_recipients": [],
      "status": false
    },
    "test": {
      "whatsapp_recipients": ["15551234567@s.whatsapp.net"],
      "uncut_recipients": [],
      "link_recipients": [],
      "full_video_recipients": [],
      "status": false
    },
    "shishi": {
      "whatsapp_recipients": ["120363000000000000@g.us"],
      "uncut_recipients": [],
      "link_recipients": [],
      "full_video_recipients": [],
      "status": true
    }
  }
}
```

Use `motzei` for the Motzei Shabbat prefix and `shishi` for the Friday prefix; otherwise DailyVid uses `regular`. The old `motsai` argument is still accepted as an alias.
When `test`, `adtest`, or `ffmpegtest` is combined with another mode, recipients always come from `targets.test`.

- `whatsapp_recipients`: normal targets for that mode.
- `uncut_recipients`: receive the original full video when normal recipients receive split parts.
- `link_recipients`: receive the source YouTube URL as a separate regular text message.
- `full_video_recipients`: receive the full video and are excluded from split-part delivery.
- `status: true`: adds `status@broadcast` to the normal targets for that mode.
- `WHATSAPP_USE_FORWARD=true`: for each identical file+caption delivery group, send to the first chat and forward that message to the remaining chats through GoWA's `POST /message/{message_id}/forward` endpoint. This requires a GoWA release that includes the forward-by-message-ID API. `status@broadcast` is still sent directly.

When a video does not need splitting, `full_video_recipients` are included with normal targets and `uncut_recipients` are not used.
Link recipients are independent of video recipients and may be used on their own. Source filenames must end in an 11-character YouTube ID in brackets, for example `Daily video [dQw4w9WgXcQ].mp4`.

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

Blank lines and lines starting with `#` (including after leading whitespace) are ignored.

The override file can contain either an absolute video path:

```text
/path/to/special-video.mp4
```

Or a dated override:

```text
2026-05-12: /path/to/special-video.mp4
12/05/2026: /path/to/another-video.mp4
```

Append ` : "prefix"` to either format to replace only the configured caption
prefix for that video. The video title and regular caption body are preserved:

```text
2026-09-20: /JELpool/Backup/האדמור/videos/סלחתי כדברך [qltFQYxHodY].mp4 : "🔥גמר חתימה טובה!🔥"
```

Use spaces around the caption separator and double quotes around the caption.
Captions use JSON string escaping: `\n` adds a line break and `\"` adds a quote.
An empty prefix (`""`) removes the prefix while keeping the regular caption body.
The prefix is joined directly to the body, just like the configured prefix; include
`\n` at the end if you need an extra line break. Split parts retain their part
counters and use the same override prefix; link messages keep their configured
link caption. Lines without an override prefix use the normal settings.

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
python3 send.py motzei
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

The Hebcal melacha check retries connection, HTTP, JSON, or invalid-status errors
after waits of 10 minutes, then 30 minutes, then 1 hour (four attempts total).
After the final failure the run exits without sending. A valid prohibited status
blocks immediately. The process stays running during retry waits.

Run the tests from this bot's directory:

```sh
cd /home/jelly/bots/dailyvid
python3 -m unittest discover -s tests -p 'test_*.py'
```

The daily sender supports the same `-c` / `--compression` levels, mixed freely
with existing mode words:

```sh
python3 send.py -c 3
python3 send.py test -c 3
python3 send.py -c 3 motzei
python3 send.py test motzei --compression 5
```

With compression specified, even short videos are encoded once. Without it,
existing encoding and mode behavior is preserved. Compression applies to the
produced parts; recipients configured for an uncut original still receive the
original file when the video is split.
