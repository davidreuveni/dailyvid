import logging
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SPLIT_TOLERANCE_SECONDS = 0.5
TRUE_VALUES = ("1", "true", "yes", "on")


def split_video_if_needed(video_path: Path, max_seconds: int, temp_dir: str) -> list[Path]:
    duration = get_video_duration_seconds(video_path)
    source_size = get_video_size(video_path)

    if duration <= max_seconds:
        logging.info(
            "Video fits in one part | duration=%.2fs | size=%s | no split needed",
            duration,
            format_bytes(source_size),
        )
        return [video_path]

    out_dir = Path(temp_dir) / f"split_{video_path.stem}"
    out_dir.mkdir(parents=True, exist_ok=True)

    split_started = time.perf_counter()
    ranges = plan_equal_reencode_ranges(duration, max_seconds)

    if allow_fast_cut():
        logging.info(
            "Splitting video with smartcut | source_duration=%.2fs | source_size=%s | parts=%d | max_per_part=%ds",
            duration,
            format_bytes(source_size),
            len(ranges),
            max_seconds,
        )

        try:
            return _create_parts(video_path, out_dir, ranges, max_seconds, split_started, mode="smartcut")
        except Exception as e:
            logging.warning("Smartcut split failed; falling back to re-encode: %s", e)

    logging.info(
        "Splitting video with re-encode | source_duration=%.2fs | source_size=%s | parts=%d | max_per_part=%ds",
        duration,
        format_bytes(source_size),
        len(ranges),
        max_seconds,
    )

    return _create_parts(video_path, out_dir, ranges, max_seconds, split_started, mode="reencode")


def allow_fast_cut() -> bool:
    return os.getenv("ALLOW_FAST_CUT", "").strip().lower() in TRUE_VALUES


def _create_parts(
    video_path: Path,
    out_dir: Path,
    ranges: list[tuple[float, float]],
    max_seconds: int,
    split_started: float,
    mode: str,
) -> list[Path]:
    parts: list[Path] = []
    part_summaries: list[dict[str, float | int | str]] = []
    total_parts = len(ranges)

    for index, (start, end) in enumerate(ranges):
        out_file = out_dir / f"part_{index + 1:03d}.mp4"
        length = end - start
        if mode == "smartcut":
            elapsed = _smartcut_part(video_path, out_file, start, end, index + 1, total_parts)
        else:
            elapsed = _create_part(video_path, out_file, start, length, index + 1, total_parts)

        actual = get_video_duration_seconds(out_file)
        size = get_video_size(out_file)
        speed = actual / elapsed if elapsed > 0 else 0.0

        if actual > max_seconds + SPLIT_TOLERANCE_SECONDS:
            raise RuntimeError(
                f"Split part exceeds max duration: {out_file.name} is {actual:.2f}s "
                f"(limit {max_seconds}s)"
            )

        logging.info(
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

    _log_split_summary(part_summaries, split_started)
    return parts


def plan_equal_reencode_ranges(duration: float, max_seconds: int) -> list[tuple[float, float]]:
    total_parts = math.ceil(duration / max_seconds)
    equal_seconds = duration / total_parts

    ranges = []
    for index in range(total_parts):
        start = index * equal_seconds
        end = duration if index == total_parts - 1 else start + equal_seconds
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


def _create_part(
    video_path: Path,
    out_file: Path,
    start: float,
    length: float,
    part_number: int,
    total_parts: int,
) -> float:
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel", "error",
        "-stats",
        "-ss", str(start),
        "-i", str(video_path),
        "-t", str(length),
        "-map", "0:v:0",
        "-map", "0:a:0?",
        "-vaapi_device", "/dev/dri/renderD128",
        "-vf", "format=nv12,hwupload",
        "-c:v", "hevc_vaapi",
        "-qp", "28",
        "-c:a", "aac",
        "-movflags", "+faststart",
        str(out_file),
    ]

    logging.debug(
        "Creating part %d/%d | start=%.2f | length=%.2f | output=%s",
        part_number,
        total_parts,
        start,
        length,
        out_file,
    )
    logging.debug("ffmpeg command: %s", " ".join(cmd))

    started = time.perf_counter()
    result = subprocess.run(cmd, capture_output=True, text=True)
    elapsed = time.perf_counter() - started
    _log_command_result("ffmpeg", result, out_file, elapsed)

    if result.returncode != 0:
        logging.error("ffmpeg failed for %s with exit code %s", out_file.name, result.returncode)
        raise subprocess.CalledProcessError(
            result.returncode,
            cmd,
            output=result.stdout,
            stderr=result.stderr,
        )

    return elapsed


def _smartcut_part(
    video_path: Path,
    out_file: Path,
    start: float,
    end: float,
    part_number: int,
    total_parts: int,
) -> float:
    cmd = [
        "smc",
        str(video_path),
        str(out_file),
        "--keep",
        f"{start:.6f},{end:.6f}",
    ]

    logging.debug(
        "Smartcutting part %d/%d | start=%.2f | end=%.2f | output=%s",
        part_number,
        total_parts,
        start,
        end,
        out_file,
    )
    logging.debug("smc command: %s", " ".join(cmd))

    started = time.perf_counter()
    result = subprocess.run(cmd, capture_output=True, text=True)
    elapsed = time.perf_counter() - started
    _log_command_result("smc", result, out_file, elapsed)

    if result.returncode != 0:
        logging.error("smartcut failed for %s with exit code %s", out_file.name, result.returncode)
        raise subprocess.CalledProcessError(
            result.returncode,
            cmd,
            output=result.stdout,
            stderr=result.stderr,
        )

    return elapsed


def _log_command_result(
    command_name: str,
    result: subprocess.CompletedProcess,
    out_file: Path,
    elapsed: float,
) -> None:
    if result.stderr.strip():
        logging.debug("%s stderr for %s:\n%s", command_name, out_file.name, result.stderr.strip().replace("\r", "\n"))
    if result.stdout.strip():
        logging.debug("%s stdout for %s:\n%s", command_name, out_file.name, result.stdout.strip())

    stats = _parse_ffmpeg_stats(result.stderr)
    if stats:
        logging.debug(
            "%s finished for %s | exit_code=%s | elapsed=%.2fs | encoded_size=%s | speed=%s | bitrate=%s",
            command_name,
            out_file.name,
            result.returncode,
            elapsed,
            stats.get("size", "n/a"),
            stats.get("speed", "n/a"),
            stats.get("bitrate", "n/a"),
        )
    else:
        logging.debug(
            "%s finished for %s | exit_code=%s | elapsed=%.2fs",
            command_name,
            out_file.name,
            result.returncode,
            elapsed,
        )


def _parse_ffmpeg_stats(stderr: str) -> dict[str, str]:
    stats: dict[str, str] = {}
    patterns = {
        "frame": r"frame=\s*([0-9]+)",
        "size": r"L?size=\s*([^\s]+)",
        "time": r"time=\s*([0-9:.]+)",
        "bitrate": r"bitrate=\s*([^\s]+)",
        "speed": r"speed=\s*([0-9.]+x)",
    }

    for line in stderr.replace("\r", "\n").splitlines():
        if "time=" not in line and "speed=" not in line:
            continue
        for key, pattern in patterns.items():
            match = re.search(pattern, line)
            if match:
                stats[key] = match.group(1)

    return stats


def _log_split_summary(part_summaries: list[dict[str, float | int | str]], split_started: float) -> None:
    total_elapsed = time.perf_counter() - split_started
    total_output = sum(float(part["actual"]) for part in part_summaries)
    total_size = sum(int(part["size"]) for part in part_summaries)
    avg_speed = total_output / total_elapsed if total_elapsed > 0 else 0.0
    outputs = ", ".join(
        (
            f"{part['name']}={float(part['actual']):.2f}s/"
            f"{format_bytes(int(part['size']))}/"
            f"{float(part['speed']):.2f}x"
        )
        for part in part_summaries
    )

    logging.info(
        "Split complete | parts=%d | elapsed=%.2fs | total_size=%s | avg_speed=%.2fx | outputs=%s",
        len(part_summaries),
        total_elapsed,
        format_bytes(total_size),
        avg_speed,
        outputs,
    )


def _make_test_temp_dir() -> str:
    temp_root = os.getenv("TEMP_DIR", "").strip()
    if temp_root:
        root = Path(temp_root).expanduser()
        root.mkdir(parents=True, exist_ok=True)
        return tempfile.mkdtemp(prefix="dailyvid-split-test-", dir=root)

    return tempfile.mkdtemp(prefix="dailyvid-split-test-")


def _setup_test_logging() -> None:
    log_level_name = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    log_level = getattr(logging, log_level_name, logging.INFO)
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s %(levelname)s %(message)s",
        force=True,
    )


def _run_split_test() -> None:
    dailyvid_root = Path(__file__).resolve().parents[1]
    if str(dailyvid_root) not in sys.path:
        sys.path.insert(0, str(dailyvid_root))

    from utils.getvideo import MAX_SEGMENT_SECONDS, get_video

    _setup_test_logging()
    temp_dir = _make_test_temp_dir()

    try:
        video_path = Path(get_video(test_mode=True, ffmpg_test_mode=True))
        logging.info(
            "Running split test | video=%s | size=%s | max_segment_seconds=%s",
            video_path,
            format_bytes(get_video_size(video_path)),
            MAX_SEGMENT_SECONDS,
        )

        parts = split_video_if_needed(video_path, MAX_SEGMENT_SECONDS, temp_dir)
        logging.info("Split test produced %d part(s)", len(parts))
        for part in parts:
            logging.info(
                "Part: %s | duration=%.2fs | size=%s",
                part,
                get_video_duration_seconds(part),
                format_bytes(get_video_size(part)),
            )
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    _run_split_test()
