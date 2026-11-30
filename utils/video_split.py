import json
import logging
import math
import os
import subprocess
import time
from pathlib import Path

SPLIT_TOLERANCE_SECONDS = 0.5
MAX_TRAILING_REMAINDER_SECONDS = 3
DEFAULT_MAX_DIRECT_SEND_MB = 10
TRUE_VALUES = ("1", "true", "yes", "on")


def split_video_if_needed(
    video_path: Path, max_seconds: int, temp_dir: str, *, prepare_for_whatsapp: bool = False,
    compression: int | None = None,
) -> list[Path]:
    """Optionally prepare downloaded media while encoding each output part once."""
    if compression is not None:
        validate_compression(compression)
        prepare_for_whatsapp = True
    duration = get_video_duration_seconds(video_path)
    source_size = get_video_size(video_path)
    max_direct_send_bytes = get_max_direct_send_bytes()

    if duration <= max_seconds and not prepare_for_whatsapp:
        logging.info(
            "Video fits in one part | size=%s | no split needed",
            format_bytes(source_size),
        )
        return [video_path]

    out_dir = Path(temp_dir) / f"split_{video_path.stem}"
    out_dir.mkdir(parents=True, exist_ok=True)

    split_started = time.perf_counter()
    ranges = plan_equal_reencode_ranges(duration, max_seconds)
    planned_duration = ranges[-1][1]
    if planned_duration < duration:
        logging.info(
            "Dropping short trailing remainder | remainder=%.2fs | cutoff=%ds",
            duration - planned_duration,
            MAX_TRAILING_REMAINDER_SECONDS,
        )
    mode = "prepare" if prepare_for_whatsapp else ("smartcut" if allow_fast_cut() else "reencode")

    try:
        return _split_with_mode(video_path, out_dir, ranges, max_seconds, split_started, mode, source_size, compression)
    except Exception as e:
        if mode != "smartcut":
            raise

        logging.warning("Smartcut split failed; falling back to re-encode: %s", e)
        return _split_with_mode(video_path, out_dir, ranges, max_seconds, split_started, "reencode", source_size, compression)


def allow_fast_cut() -> bool:
    return os.getenv("ALLOW_FAST_CUT", "").strip().lower() in TRUE_VALUES


def get_max_direct_send_bytes() -> int:
    raw = os.getenv("MAX_MB", str(DEFAULT_MAX_DIRECT_SEND_MB)).strip()
    try:
        max_mb = int(raw)
    except ValueError as e:
        raise ValueError(f"MAX_MB must be a whole number of megabytes, got {raw!r}") from e

    if max_mb <= 0:
        raise ValueError(f"MAX_MB must be greater than 0, got {max_mb}")

    return max_mb * 1024 * 1024


def reencode_single_video(
    video_path: Path,
    duration: float,
    max_seconds: int,
    temp_dir: str,
    source_size: int,
    max_direct_send_bytes: int,
) -> list[Path]:
    out_dir = Path(temp_dir) / f"reencode_{video_path.stem}"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"{video_path.stem}_reencoded.mp4"

    logging.info(
        "Video fits in one part but is over direct-send size; re-encoding | duration=%.2fs | size=%s | limit=%s",
        duration,
        format_bytes(source_size),
        format_bytes(max_direct_send_bytes),
    )

    started = time.perf_counter()
    elapsed = _run_command("ffmpeg", _reencode_cmd(video_path, out_file, 0, duration), out_file)
    actual = get_video_duration_seconds(out_file)
    output_size = get_video_size(out_file)

    if actual > max_seconds + SPLIT_TOLERANCE_SECONDS:
        raise RuntimeError(
            f"Re-encoded video exceeds max duration: {out_file.name} is {actual:.2f}s "
            f"(limit {max_seconds}s)"
        )

    logging.info(
        "Re-encode complete | elapsed=%.2fs | speed=%.2fx | size_difference=%s | output=%s | duration=%.2fs | size=%s",
        time.perf_counter() - started,
        actual / elapsed if elapsed > 0 else 0.0,
        format_signed_bytes(output_size - source_size),
        out_file.name,
        actual,
        format_bytes(output_size),
    )
    return [out_file]


def _split_with_mode(
    video_path: Path,
    out_dir: Path,
    ranges: list[tuple[float, float]],
    max_seconds: int,
    split_started: float,
    mode: str,
    source_size: int,
    compression: int | None = None,
) -> list[Path]:
    logging.info(
        "Splitting video with %s | source_duration=%.2fs | source_size=%s | parts=%d | max_per_part=%ds",
        "smartcut" if mode == "smartcut" else "re-encode",
        ranges[-1][1],
        format_bytes(source_size),
        len(ranges),
        max_seconds,
    )
    return _create_parts(video_path, out_dir, ranges, max_seconds, split_started, mode, source_size, compression)


def _create_parts(
    video_path: Path,
    out_dir: Path,
    ranges: list[tuple[float, float]],
    max_seconds: int,
    split_started: float,
    mode: str,
    source_size: int,
    compression: int | None = None,
) -> list[Path]:
    parts: list[Path] = []
    part_summaries: list[dict[str, float | int | str]] = []
    total_parts = len(ranges)

    for index, (start, end) in enumerate(ranges):
        out_file = out_dir / f"part_{index + 1:03d}.mp4"
        length = end - start

        if mode == "smartcut":
            logging.debug(
                "Smartcutting part %d/%d | start=%.2f | end=%.2f | output=%s",
                index + 1,
                total_parts,
                start,
                end,
                out_file,
            )
            elapsed = _run_command("smc", _smartcut_cmd(video_path, out_file, start, end), out_file)
        else:
            logging.debug(
                "Creating part %d/%d | start=%.2f | length=%.2f | output=%s",
                index + 1,
                total_parts,
                start,
                length,
                out_file,
            )
            elapsed = _run_command("ffmpeg", _reencode_cmd(video_path, out_file, start, length, prepare_for_whatsapp=mode == "prepare", compression=compression), out_file)

        actual = get_video_duration_seconds(out_file)
        size = get_video_size(out_file)
        speed = actual / elapsed if elapsed > 0 else 0.0

        if actual > max_seconds + SPLIT_TOLERANCE_SECONDS:
            raise RuntimeError(
                f"Split part exceeds max duration: {out_file.name} is {actual:.2f}s "
                f"(limit {max_seconds}s)"
            )

        logging.debug(
            "Created split part | name=%s | duration=%.2fs | size=%s | elapsed=%.2fs | speed=%.2fx",
            out_file.name,
            actual,
            format_bytes(size),
            elapsed,
            speed,
        )
        part_summaries.append(
            {
                "name": out_file.name,
                "actual": actual,
                "elapsed": elapsed,
                "size": size,
                "speed": speed,
            }
        )
        parts.append(out_file)

    if not parts:
        raise RuntimeError("No split parts were produced")

    _log_split_summary(part_summaries, split_started, source_size)
    return parts


def plan_equal_reencode_ranges(duration: float, max_seconds: int) -> list[tuple[float, float]]:
    if max_seconds <= 0:
        raise ValueError("max_seconds must be greater than 0")

    full_parts = math.floor(duration / max_seconds)
    remainder = duration - (full_parts * max_seconds)
    trim_remainder = full_parts > 0 and 0 < remainder <= MAX_TRAILING_REMAINDER_SECONDS
    planned_duration = full_parts * max_seconds if trim_remainder else duration
    total_parts = max(1, math.ceil(planned_duration / max_seconds))
    equal_seconds = planned_duration / total_parts

    ranges = []
    for index in range(total_parts):
        start = index * equal_seconds
        end = planned_duration if index == total_parts - 1 else start + equal_seconds
        ranges.append((start, end))

    return ranges


def get_video_duration_seconds(video_path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(result.stdout.strip())


def get_video_size(video_path: Path) -> int:
    return video_path.stat().st_size


def format_bytes(size_bytes: int) -> str:
    size = float(size_bytes)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024

    return f"{size_bytes} B"


def format_signed_bytes(size_bytes: int) -> str:
    sign = "+" if size_bytes >= 0 else "-"
    return f"{sign}{format_bytes(abs(size_bytes))}"

def get_video_info(video_path: Path) -> dict:
    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries",
            "stream=codec_name,width,height,avg_frame_rate,bit_rate",
            "-of", "json",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    stream = json.loads(result.stdout)["streams"][0]

    try:
        bitrate = int(stream.get("bit_rate") or 0)
    except (TypeError, ValueError):
        bitrate = 0

    if bitrate <= 0:
        duration = get_video_duration_seconds(video_path)
        total_bitrate = int((get_video_size(video_path) * 8) / duration)
        bitrate = max(300_000, total_bitrate - 192_000)

    return {
        "codec": (stream.get("codec_name") or "").lower(),
        "height": int(stream.get("height") or 0),
        "bitrate": bitrate,
    }


def choose_h264_bitrate(info: dict) -> int:
    bitrate = info["bitrate"]
    codec = info["codec"]
    height = info["height"]

    if codec in ("hevc", "h265", "av1"):
        bitrate = int(bitrate * 1.35)
    elif codec == "vp9":
        bitrate = int(bitrate * 1.25)

    if height >= 2160:
        ceiling = 8_000_000
    elif height >= 1440:
        ceiling = 5_000_000
    elif height >= 1080:
        ceiling = 4_000_000
    elif height >= 720:
        ceiling = 2_500_000
    else:
        ceiling = 1_500_000

    return max(300_000, min(bitrate, ceiling))

# Heuristic bitrate budgets, not percentages of visual quality.
COMPRESSION_FACTORS = (1.5, 1.25, 1.0, 0.85, 0.70, 0.55, 0.40, 0.30, 0.20, 0.12)


def validate_compression(level: int) -> None:
    if type(level) is not int or not 1 <= level <= 10:
        raise ValueError("compression must be an integer from 1 to 10")


def compression_bitrate(info: dict, level: int) -> int:
    validate_compression(level)
    # Efficient source codecs need extra H.264 bitrate for comparable detail.
    codec_factor = {"hevc": 1.5, "h265": 1.5, "av1": 1.5, "vp9": 1.3}.get(info["codec"], 1.0)
    return max(64_000, round(info["bitrate"] * codec_factor * COMPRESSION_FACTORS[level - 1]))


def _reencode_cmd(
    video_path: Path,
    out_file: Path,
    start: float,
    length: float,
    *,
    prepare_for_whatsapp: bool = False,
    compression: int | None = None,
) -> list[str]:
    if compression is not None:
        validate_compression(compression)
        prepare_for_whatsapp = True
    if prepare_for_whatsapp:
        # Match compress_with_audio_fix.sh, directly on each source range.
        if compression is None:
            video_options = ["-qp", os.getenv("VIDEO_QP", "23")]
        else:
            info = get_video_info(video_path)
            bitrate = compression_bitrate(info, compression)
            logging.info(
                "Compression %d/10 | source_codec=%s | source_bitrate=%d | target_h264_bitrate=%d",
                compression, info["codec"], info["bitrate"], bitrate,
            )
            video_options = [
                "-rc_mode", "VBR", "-b:v", str(bitrate),
                "-maxrate", str(int(bitrate * 1.5)), "-bufsize", str(bitrate * 2),
            ]
        audio_options = ["-b:a", os.getenv("AUDIO_BITRATE", "192k"), "-ac", "2"]
        device = os.getenv("VAAPI_DEVICE", "/dev/dri/renderD128")
    else:
        video_bitrate = choose_h264_bitrate(get_video_info(video_path))
        video_options = [
            "-b:v", str(video_bitrate),
            "-maxrate", str(int(video_bitrate * 1.15)),
            "-bufsize", str(video_bitrate * 2),
        ]
        audio_options = ["-b:a", "192k"]
        device = "/dev/dri/renderD128"

    return [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel", "error",
        "-stats",
        "-nostdin",
        "-vaapi_device", device,
        "-ss", str(start),
        "-i", str(video_path),
        "-t", str(length),
        "-map", "0:v:0",
        "-map", "0:a:0?",
        "-vf", "format=nv12,hwupload",
        "-c:v", "h264_vaapi",
        *video_options,
        "-profile:v", "high",
        "-c:a", "aac",
        *audio_options,
        "-movflags", "+faststart",
        str(out_file),
    ]


def _smartcut_cmd(
    video_path: Path,
    out_file: Path,
    start: float,
    end: float,
) -> list[str]:
    return [
        "smc",
        str(video_path),
        str(out_file),
        "--keep",
        f"{start:.6f},{end:.6f}",
    ]


def _run_command(command_name: str, cmd: list[str], out_file: Path) -> float:
    logging.debug("%s command: %s", command_name, " ".join(cmd))
    started = time.perf_counter()
    result = subprocess.run(cmd, capture_output=True, text=True)
    elapsed = time.perf_counter() - started

    if result.stderr.strip():
        logging.debug("%s stderr for %s:\n%s", command_name, out_file.name, result.stderr.strip().replace("\r", "\n"))
    if result.stdout.strip():
        logging.debug("%s stdout for %s:\n%s", command_name, out_file.name, result.stdout.strip())

    logging.debug("%s finished for %s | exit_code=%s | elapsed=%.2fs", command_name, out_file.name, result.returncode, elapsed)

    if result.returncode != 0:
        logging.error("%s failed for %s with exit code %s", command_name, out_file.name, result.returncode)
        raise subprocess.CalledProcessError(
            result.returncode,
            cmd,
            output=result.stdout,
            stderr=result.stderr,
        )

    return elapsed


def _log_split_summary(
    part_summaries: list[dict[str, float | int | str]],
    split_started: float,
    source_size: int,
) -> None:
    total_elapsed = time.perf_counter() - split_started
    total_output = sum(float(part["actual"]) for part in part_summaries)
    total_size = sum(int(part["size"]) for part in part_summaries)
    avg_speed = total_output / total_elapsed if total_elapsed > 0 else 0.0
    size_difference = total_size - source_size
    durations = ", ".join(f"{part['name']}={float(part['actual']):.2f}s" for part in part_summaries)

    logging.info(
        "Split complete | parts=%d | elapsed=%.2fs | avg_speed=%.2fx | size_difference=%s | outputs=%s",
        len(part_summaries),
        total_elapsed,
        avg_speed,
        format_signed_bytes(size_difference),
        durations,
    )
