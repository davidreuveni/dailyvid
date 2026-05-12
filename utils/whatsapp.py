import logging
import time
from pathlib import Path

import requests

def send_all(
    config,
    chosen_video: Path,
    parts: list[Path],
    targets: list[str],
    uncut_targets: list[str],
    video_title: str,
    base_caption: str,
) -> None:
    if not targets and not uncut_targets:
        raise SystemExit("No targets configured")

    logging.info(
        "Sending video | recipients=%d | uncut_recipients=%d | parts=%d | targets=%s | uncut_targets=%s",
        len(targets),
        len(uncut_targets),
        len(parts),
        ", ".join(targets) or "<none>",
        ", ".join(uncut_targets) or "<none>",
    )

    started = time.perf_counter()
    results = _new_results(targets, uncut_targets)
    any_success = False

    for target in targets:
        for index, part in enumerate(parts, start=1):
            caption = _part_caption(video_title, config.caption, base_caption, index, len(parts))
            any_success = _send_one(config, results, target, part, caption, index, len(parts)) or any_success

    for target in uncut_targets:
        any_success = _send_uncut(config, results, target, chosen_video, base_caption) or any_success

    _log_summary(results, targets, uncut_targets, len(parts), started)

    if not any_success:
        raise SystemExit("All sends failed")


def send_video(config, target: str, video_path: Path, caption: str | None):
    device_id = get_device_id(config)
    url = f"{config.whatsapp_api_url}/send/video"
    headers = {"accept": "application/json"}
    if device_id:
        headers["X-Device-Id"] = device_id

    data = {"phone": target, "caption": caption}
    if device_id:
        data["device_id"] = device_id

    with video_path.open("rb") as f:
        response = requests.post(
            url,
            headers=headers,
            data=data,
            auth=_auth(config),
            files={"video": (video_path.name, f, _mime_type(video_path))},
            timeout=300,
        )

    if not response.ok:
        logging.error(
            "Send failed | target=%s | status=%s | body=%s",
            target,
            response.status_code,
            response.text[:500],
        )
    else:
        logging.debug(
            "Send response | target=%s | status=%s | body=%s",
            target,
            response.status_code,
            response.text[:500],
        )

    response.raise_for_status()
    return response


def get_device_id(config) -> str | None:
    headers = {"accept": "application/json"}

    for endpoint in ("/devices", "/app/devices"):
        try:
            logging.debug("Looking up device via %s", endpoint)
            response = requests.get(
                f"{config.whatsapp_api_url}{endpoint}",
                headers=headers,
                auth=_auth(config),
                timeout=20,
            )
            response.raise_for_status()

            device_id = _extract_device_id(response.json(), prefer_connected=endpoint == "/devices")
            if device_id:
                logging.debug("Using device from %s: %s", endpoint, device_id)
                return device_id
        except Exception as e:
            logging.debug("Device lookup via %s failed: %s", endpoint, e)

    logging.debug("No explicit device_id found; sending without X-Device-Id")
    return None


def _send_one(
    config,
    results: dict[str, dict[str, object]],
    target: str,
    part: Path,
    caption: str,
    index: int,
    total_parts: int,
) -> bool:
    try:
        logging.debug("Sending target=%s | part=%d/%d | file=%s", target, index, total_parts, part.name)
        if config.ad_test_mode:
            print(caption)
        else:
            send_video(config, target, part, caption)
        results[target]["success"] += 1
        return True
    except requests.exceptions.RequestException as e:
        results[target]["failed"] += 1
        results[target]["errors"].append(f"part {index}/{total_parts}: {e}")
        logging.error("Failed sending to %s | part %d/%d | %s", target, index, total_parts, e)
        logging.debug("Request failure details for %s part %d/%d", target, index, total_parts, exc_info=True)
        return False


def _send_uncut(
    config,
    results: dict[str, dict[str, object]],
    target: str,
    chosen_video: Path,
    caption: str,
) -> bool:
    try:
        logging.debug("Sending uncut video to %s | file=%s", target, chosen_video.name)
        if config.ad_test_mode:
            print(caption)
        else:
            send_video(config, target, chosen_video, caption)
        results[target]["success"] += 1
        return True
    except requests.exceptions.RequestException as e:
        results[target]["failed"] += 1
        results[target]["errors"].append(f"uncut: {e}")
        logging.error("Failed sending uncut video to %s | %s", target, e)
        logging.debug("Request failure details for uncut target %s", target, exc_info=True)
        return False


def _new_results(targets: list[str], uncut_targets: list[str]) -> dict[str, dict[str, object]]:
    return {
        target: {"success": 0, "failed": 0, "errors": []}
        for target in [*targets, *uncut_targets]
    }


def _part_caption(video_title: str, caption: str, base_caption: str, index: int, total_parts: int) -> str:
    if total_parts == 1:
        return base_caption
    return f"{video_title} ({index}/{total_parts})\n{caption}".strip()


def _log_summary(
    results: dict[str, dict[str, object]],
    targets: list[str],
    uncut_targets: list[str],
    parts_count: int,
    started: float,
) -> None:
    elapsed = time.perf_counter() - started
    total_attempts = (len(targets) * parts_count) + len(uncut_targets)
    total_success = sum(result["success"] for result in results.values())
    total_failed = sum(result["failed"] for result in results.values())
    recipient_summary = ", ".join(
        f"{target} {result['success']}/{1 if target in uncut_targets else parts_count}"
        for target, result in results.items()
    )

    logging.info(
        "Send summary | ok=%d/%d | failed=%d | elapsed=%.2fs",
        total_success,
        total_attempts,
        total_failed,
        elapsed,
    )
    logging.debug("Recipient results | %s", recipient_summary)

    for target, result in results.items():
        if result["errors"]:
            logging.error("Delivery failures for %s | %s", target, " ; ".join(result["errors"]))


def _auth(config) -> tuple[str, str]:
    return (config.whatsapp_api_username, config.whatsapp_api_pwd)


def _extract_device_id(data, prefer_connected: bool) -> str | None:
    results = data.get("results") or data.get("data") or data if isinstance(data, dict) else data
    if not isinstance(results, list):
        return None

    if prefer_connected:
        for device in results:
            if isinstance(device, dict) and device.get("is_connected") and device.get("is_logged_in"):
                return device.get("device_id") or device.get("id")

    for device in results:
        if isinstance(device, dict):
            return device.get("device_id") or device.get("id")
        if isinstance(device, str):
            return device

    return None


def _mime_type(video_path: Path) -> str:
    suffix = video_path.suffix.lower()
    if suffix == ".webm":
        return "video/webm"
    if suffix == ".mkv":
        return "video/x-matroska"
    return "video/mp4"
