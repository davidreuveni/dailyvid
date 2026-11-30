import logging
import mimetypes
import time
from dataclasses import dataclass
from pathlib import Path

import requests

from utils.dailyvid import load_dailyvid_module

_dailyvid_whatsapp = load_dailyvid_module("whatsapp", "utils/whatsapp.py")
forward_message = _dailyvid_whatsapp.forward_message
DEVICE_ID = _dailyvid_whatsapp.DEVICE_ID


@dataclass(frozen=True)
class DeliveryJob:
    target: str
    picture_path: Path
    caption: str


def send_all(config, chosen_picture: Path, targets: list[str], caption: str) -> None:
    if not targets:
        raise SystemExit("No targets configured")

    logging.info(
        "Sending picture | recipients=%d | use_forward=%s | targets=%s",
        len(targets),
        config.use_forward,
        ", ".join(targets),
    )

    started = time.perf_counter()
    results = {target: {"success": 0, "failed": 0, "errors": []} for target in targets}
    jobs = [DeliveryJob(target, chosen_picture, caption) for target in targets]
    device_id = DEVICE_ID

    if config.use_forward and not config.ad_test_mode:
        any_success = _send_jobs_with_forward(config, results, jobs, device_id)
    else:
        any_success = False
        for job in jobs:
            any_success = _send_job(config, results, job, device_id) or any_success

    _log_summary(results, started)
    if not any_success:
        raise SystemExit("All sends failed")


def send_picture(
    config,
    target: str,
    picture_path: Path,
    caption: str,
    device_id: str | None = None,
) -> str:
    url = f"{config.whatsapp_api_url}/send/image"
    headers = {"accept": "application/json"}
    if device_id:
        headers["X-Device-Id"] = device_id

    data = {"phone": target, "caption": caption, "compress": "true"}
    if target == "status@broadcast":
        data["allow_reshare"] = "true"
    if device_id:
        data["device_id"] = device_id

    mime_type = mimetypes.guess_type(picture_path.name)[0] or "application/octet-stream"
    with picture_path.open("rb") as picture:
        response = requests.post(
            url,
            headers=headers,
            data=data,
            auth=_auth(config),
            files={"image": (picture_path.name, picture, mime_type)},
            timeout=120,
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
    try:
        payload = response.json()
    except ValueError as e:
        raise requests.exceptions.RequestException("send response was not valid JSON") from e

    message_id = _extract_message_id(payload)
    if not message_id:
        raise requests.exceptions.RequestException("send response did not include message_id")
    return message_id



def _send_jobs_with_forward(
    config,
    results: dict[str, dict[str, object]],
    jobs: list[DeliveryJob],
    device_id: str | None,
) -> bool:
    any_success = False
    status_jobs = [job for job in jobs if job.target == "status@broadcast"]
    forward_jobs = [job for job in jobs if job.target != "status@broadcast"]

    for job in status_jobs:
        any_success = _send_job(config, results, job, device_id) or any_success

    if not forward_jobs:
        return any_success
    if len(forward_jobs) == 1:
        return _send_job(config, results, forward_jobs[0], device_id) or any_success

    seed = forward_jobs[0]
    try:
        message_id = send_picture(config, seed.target, seed.picture_path, seed.caption, device_id)
        results[seed.target]["success"] += 1
        any_success = True
    except requests.exceptions.RequestException as e:
        _record_failure(results, seed, e)
        logging.error("Seed send failed for %s; falling back to direct sends: %s", seed.target, e)
        for job in forward_jobs[1:]:
            any_success = _send_job(config, results, job, device_id) or any_success
        return any_success

    for job in forward_jobs[1:]:
        any_success = _forward_or_fallback_send(config, results, job, message_id, device_id) or any_success
    return any_success


def _forward_or_fallback_send(
    config,
    results: dict[str, dict[str, object]],
    job: DeliveryJob,
    message_id: str,
    device_id: str | None,
) -> bool:
    try:
        forward_message(config, job.target, message_id, device_id)
        results[job.target]["success"] += 1
        return True
    except requests.exceptions.RequestException as first_error:
        logging.warning("Forward failed; retrying in 10s | target=%s | %s", job.target, first_error)

    time.sleep(10)
    try:
        forward_message(config, job.target, message_id, device_id)
        results[job.target]["success"] += 1
        return True
    except requests.exceptions.RequestException as retry_error:
        logging.error(
            "Forward retry failed; falling back to direct send | target=%s | %s",
            job.target,
            retry_error,
        )
    return _send_job(config, results, job, device_id)


def _send_job(
    config,
    results: dict[str, dict[str, object]],
    job: DeliveryJob,
    device_id: str | None,
) -> bool:
    try:
        logging.debug("Sending target=%s | file=%s", job.target, job.picture_path.name)
        if config.ad_test_mode:
            print(job.caption)
        else:
            send_picture(config, job.target, job.picture_path, job.caption, device_id)
        results[job.target]["success"] += 1
        return True
    except requests.exceptions.RequestException as e:
        _record_failure(results, job, e)
        logging.error("Failed sending to %s | %s", job.target, e)
        logging.debug("Request failure details for %s", job.target, exc_info=True)
        return False


def _record_failure(results: dict[str, dict[str, object]], job: DeliveryJob, error: Exception) -> None:
    results[job.target]["failed"] += 1
    results[job.target]["errors"].append(str(error))


def _log_summary(results: dict[str, dict[str, object]], started: float) -> None:
    total_success = sum(result["success"] for result in results.values())
    total_failed = sum(result["failed"] for result in results.values())
    logging.info(
        "Send summary | ok=%d/%d | failed=%d | elapsed=%.2fs",
        total_success,
        len(results),
        total_failed,
        time.perf_counter() - started,
    )
    logging.debug(
        "Recipient results | %s",
        ", ".join(f"{target} {result['success']}/1" for target, result in results.items()),
    )
    for target, result in results.items():
        if result["errors"]:
            logging.error("Delivery failures for %s | %s", target, " ; ".join(result["errors"]))


def _auth(config) -> tuple[str, str]:
    return (config.whatsapp_api_username, config.whatsapp_api_pwd)



def _extract_message_id(data) -> str | None:
    if not isinstance(data, dict):
        return None
    results = data.get("results")
    if isinstance(results, dict):
        message_id = results.get("message_id")
        if isinstance(message_id, str) and message_id:
            return message_id
    message_id = data.get("message_id")
    if isinstance(message_id, str) and message_id:
        return message_id
    return None
