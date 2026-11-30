#!/usr/bin/env python3
"""Download a video URL, optionally select a segment, and send it to one WhatsApp chat."""

import argparse
import logging
import re
import shutil
import sys
import time
from pathlib import Path

from send import load_config, setup_logging
from utils.video_split import split_video_if_needed
from utils.whatsapp import send_all


PHONE_RE = re.compile(r"^\+?[0-9][0-9 ()-]*$")
WHATSAPP_JID_RE = re.compile(r"^[A-Za-z0-9_.:-]+@(g\.us|s\.whatsapp\.net)$")


def parse_timestamp(value: str) -> float:
    """Convert SS, MM:SS, or HH:MM:SS to seconds."""
    try:
        parts = value.strip().split(":")

        if len(parts) == 1:
            seconds = float(parts[0])

        elif len(parts) == 2:
            minutes, seconds_part = parts
            seconds = int(minutes) * 60 + float(seconds_part)

        elif len(parts) == 3:
            hours, minutes, seconds_part = parts
            seconds = int(hours) * 3600 + int(minutes) * 60 + float(seconds_part)

        else:
            raise ValueError

        if seconds < 0:
            raise ValueError

        return seconds

    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError(
            f"invalid timestamp: {value!r}; use SS, MM:SS, or HH:MM:SS"
        )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Download a video, optionally select a segment, split it when needed, "
            "and send it to one WhatsApp chat."
        )
    )

    parser.add_argument("link", help="Video URL supported by yt-dlp")

    parser.add_argument(
        "target",
        help="Phone number, or a full group ID such as 120363000000000000@g.us",
    )

    parser.add_argument(
        "-c", "--compression",
        type=int,
        choices=range(1, 11),
        metavar="1-10",
        help=(
            "Source-relative compression: 1 favors detail, 10 favors small files; "
            "omitted uses VIDEO_QP"
        ),
    )

    parser.add_argument(
        "-s", "--start",
        type=parse_timestamp,
        metavar="TIME",
        help="Start time of segment: SS, MM:SS, or HH:MM:SS",
    )

    parser.add_argument(
        "-e", "--end",
        type=parse_timestamp,
        metavar="TIME",
        help="End time of segment: SS, MM:SS, or HH:MM:SS",
    )

    args = parser.parse_args(argv)

    if args.start is not None and args.end is not None:
        if args.end <= args.start:
            parser.error("--end must be later than --start")

    return args


def normalize_target(raw_target: str) -> str:
    target = raw_target.strip()

    if WHATSAPP_JID_RE.fullmatch(target):
        return target

    if not PHONE_RE.fullmatch(target):
        raise ValueError(
            "target must be a phone number or a full WhatsApp group ID ending in @g.us"
        )

    number = re.sub(r"\D", "", target)

    if not 7 <= len(number) <= 15:
        raise ValueError(
            "phone number must contain 7 to 15 digits, including country code"
        )

    return f"{number}@s.whatsapp.net"


def download_video(
    link: str,
    destination: Path,
    start: float | None = None,
    end: float | None = None,
) -> tuple[Path, str]:

    try:
        import yt_dlp
        from yt_dlp.utils import download_range_func
    except ImportError as error:
        raise RuntimeError(
            "yt-dlp is not installed; run: python3 -m pip install -r requirements.txt"
        ) from error

    output_template = str(destination / "%(title)s [%(id)s].%(ext)s")

    options = {
        "continuedl": True,
        "file_access_retries": 3,
        "fragment_retries": 10,
        "merge_output_format": "mp4",
        "noplaylist": True,
        "outtmpl": output_template,
        "restrictfilenames": False,
        "retries": 10,
        "socket_timeout": 120,
    }

    # Download only the requested section rather than the entire video.
    if start is not None or end is not None:
        range_start = start if start is not None else 0.0
        range_end = end if end is not None else float("inf")

        options["download_ranges"] = download_range_func(
            None,
            [(range_start, range_end)],
        )

        logging.info(
            "Downloading video segment: %.2fs -> %s",
            range_start,
            f"{range_end:.2f}s" if range_end != float("inf") else "end",
        )
    else:
        logging.info("Downloading full video")

    logging.info("Video URL: %s", link)

    with yt_dlp.YoutubeDL(options) as downloader:
        info = downloader.extract_info(link, download=True)

        if info is None:
            raise RuntimeError("yt-dlp did not return video information")

        requested_downloads = info.get("requested_downloads") or []

        candidates = [
            item.get("filepath")
            for item in requested_downloads
            if item.get("filepath")
        ]

        candidates.append(
            info.get("filepath") or downloader.prepare_filename(info)
        )

    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            title = str(
                info.get("title") or Path(candidate).stem
            ).strip()

            return Path(candidate), title

    # A merge or section download can change the filename/extension
    # reported by yt-dlp.
    downloaded_files = [
        path
        for path in destination.iterdir()
        if path.is_file()
    ]

    if len(downloaded_files) == 1:
        title = str(
            info.get("title") or downloaded_files[0].stem
        ).strip()

        return downloaded_files[0], title

    raise RuntimeError("could not locate the downloaded video file")


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)

    target = normalize_target(args.target)

    config = load_config([])
    setup_logging(config)

    started = time.perf_counter()

    try:
        if not config.whatsapp_api_url:
            raise SystemExit("WHATSAPP_API_URL is not set")

        download_dir = Path(config.temp_dir) / "download"
        download_dir.mkdir(parents=True, exist_ok=True)

        video_path, video_title = download_video(
            args.link,
            download_dir,
            start=args.start,
            end=args.end,
        )

        base_caption = f"{video_title}\n{config.caption}".strip()

        parts = split_video_if_needed(
            video_path,
            config.max_segment_seconds,
            config.temp_dir,
            prepare_for_whatsapp=True,
            compression=args.compression,
        )

        # This command always sends only to the target supplied on the command line.
        config.link_recipients = []

        send_all(
            config,
            video_path,
            parts,
            [target],
            [],
            video_title,
            base_caption,
            args.link,
        )

        logging.info(
            "Operation completed in %.2fs",
            time.perf_counter() - started,
        )

    finally:
        shutil.rmtree(config.temp_dir, ignore_errors=True)


if __name__ == "__main__":
    try:
        main()

    except KeyboardInterrupt:
        logging.info("Interrupted by user")
        sys.exit(130)

    except (ValueError, RuntimeError) as error:
        logging.error("%s", error)
        sys.exit(1)

    except SystemExit:
        raise

    except Exception as error:
        logging.error("Fatal error: %s", error)
        logging.debug("Fatal exception details", exc_info=True)
        sys.exit(1)
