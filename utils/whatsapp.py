import logging
import time
from dataclasses import dataclass
from pathlib import Path

import requests

DEVICE_ID = "jelly"


@dataclass(frozen=True)
class DeliveryJob:
    target: str
    video_path: Path
    caption: str
    label: str


def send_all(
    config,
    chosen_video: Path,
    parts: list[Path],
    targets: list[str],
    uncut_targets: list[str],
    video_title: str,
    base_caption: str,
    link_url: str,
) -> None:
    link_targets = list(config.link_recipients)
    if not targets and not uncut_targets and not link_targets:
        raise SystemExit("No targets configured")

    logging.info(
        "Sending video | recipients=%d | uncut_recipients=%d | link_recipients=%d | parts=%d | use_forward=%s | targets=%s | uncut_targets=%s | link_targets=%s",
        len(targets),
        len(uncut_targets),
        len(link_targets),
        len(parts),
        config.use_forward,
        ", ".join(targets) or "<none>",
        ", ".join(uncut_targets) or "<none>",
        ", ".join(link_targets) or "<none>",
    )

    started = time.perf_counter()
    results = _new_results(targets, uncut_targets)
    link_results = _new_results(link_targets, [])
    any_success = False
    device_id = DEVICE_ID
    jobs = _build_delivery_jobs(config, chosen_video, parts, targets, uncut_targets, video_title, base_caption)

    if jobs:
        if config.use_forward:
            any_success = _send_jobs_with_forward(config, results, jobs, device_id)
        else:
            for job in jobs:
                any_success = _send_job(config, results, job, device_id) or any_success
        _log_summary(results, targets, uncut_targets, len(parts), started)

    for target in link_targets:
        any_success = _send_link_job(config, link_results, target, link_url, device_id) or any_success

    if link_targets:
        _log_link_summary(link_results, link_targets)

    if not any_success:
        raise SystemExit("All sends failed")


def send_video(config, target: str, video_path: Path, caption: str | None, device_id: str | None = None) -> str:
    url = f"{config.whatsapp_api_url}/send/video"
    headers = {"accept": "application/json"}
    if device_id:
        headers["X-Device-Id"] = device_id

    data = {"phone": target, "caption": caption}
    if target == "status@broadcast":
        data["allow_reshare"] = "true"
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
    try:
        payload = response.json()
    except ValueError as e:
        raise requests.exceptions.RequestException("send response was not valid JSON") from e

    message_id = _extract_message_id(payload)
    if not message_id:
        raise requests.exceptions.RequestException("send response did not include message_id")
    return message_id


def send_link(config, target: str, link_url: str, device_id: str | None = None) -> str:
    url = f"{config.whatsapp_api_url}/send/message"
    headers = {"accept": "application/json"}
    if device_id:
        headers["X-Device-Id"] = device_id

    data = {"phone": target, "message": link_url}
    if target == "status@broadcast":
        data["allow_reshare"] = "true"
    if device_id:
        data["device_id"] = device_id

    response = requests.post(url, headers=headers, data=data, auth=_auth(config), timeout=120)
    if not response.ok:
        logging.error("Link send failed | target=%s | status=%s | body=%s", target, response.status_code, response.text[:500])
    else:
        logging.debug("Link send response | target=%s | status=%s | body=%s", target, response.status_code, response.text[:500])

    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as e:
        raise requests.exceptions.RequestException("link send response was not valid JSON") from e

    message_id = _extract_message_id(payload)
    if not message_id:
        raise requests.exceptions.RequestException("link send response did not include message_id")
    return message_id


def forward_message(config, target: str, message_id: str, device_id: str | None = None) -> None:
    url = f"{config.whatsapp_api_url}/message/{message_id}/forward"
    headers = {"accept": "application/json"}
    if device_id:
        headers["X-Device-Id"] = device_id

    response = requests.post(
        url,
        headers=headers,
        json={"phone": target},
        auth=_auth(config),
        timeout=120,
    )

    if not response.ok:
        logging.error(
            "Forward failed | target=%s | source_message_id=%s | status=%s | body=%s",
            target,
            message_id,
            response.status_code,
            response.text[:500],
        )
    else:
        logging.debug(
            "Forward response | target=%s | source_message_id=%s | status=%s | body=%s",
            target,
            message_id,
            response.status_code,
            response.text[:500],
        )

    response.raise_for_status()


def _build_delivery_jobs(
    config,
    chosen_video: Path,
    parts: list[Path],
    targets: list[str],
    uncut_targets: list[str],
    video_title: str,
    base_caption: str,
) -> list[DeliveryJob]:
    jobs: list[DeliveryJob] = []
    for target in targets:
        for index, part in enumerate(parts, start=1):
            caption = _part_caption(video_title, config.caption, base_caption, index, len(parts))
            jobs.append(DeliveryJob(target, part, caption, f"part {index}/{len(parts)}"))

    for target in uncut_targets:
        jobs.append(DeliveryJob(target, chosen_video, base_caption, "uncut"))

    return jobs


def _send_jobs_with_forward(
    config,
    results: dict[str, dict[str, object]],
    jobs: list[DeliveryJob],
    device_id: str | None,
) -> bool:
    any_success = False
    groups = _group_forward_jobs(jobs)
    direct_count, forward_count = _forward_plan_counts(groups, config.ad_test_mode)
    logging.debug(
        "Forward delivery plan | groups=%d | direct_sends=%d | forwards=%d",
        len(groups),
        direct_count,
        forward_count,
    )

    for group in groups:
        status_jobs = [job for job in group if job.target == "status@broadcast"]
        forward_jobs = [job for job in group if job.target != "status@broadcast"]

        for job in status_jobs:
            any_success = _send_job(config, results, job, device_id) or any_success

        if not forward_jobs:
            continue
        if len(forward_jobs) == 1 or config.ad_test_mode:
            for job in forward_jobs:
                any_success = _send_job(config, results, job, device_id) or any_success
            continue

        seed = forward_jobs[0]
        try:
            logging.debug(
                "Sending seed for forward group | target=%s | file=%s | caption_len=%d | forwards=%d",
                seed.target,
                seed.video_path.name,
                len(seed.caption or ""),
                len(forward_jobs) - 1,
            )
            message_id = send_video(config, seed.target, seed.video_path, seed.caption, device_id)
            results[seed.target]["success"] += 1
            any_success = True
        except requests.exceptions.RequestException as e:
            _record_failure(results, seed, e)
            logging.error("Seed send failed for %s | %s | falling back to direct sends for group", seed.target, e)
            for job in forward_jobs[1:]:
                any_success = _send_job(config, results, job, device_id) or any_success
            continue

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
        logging.debug("Forwarding to %s | source_message_id=%s | %s", job.target, message_id, job.label)
        forward_message(config, job.target, message_id, device_id)
        results[job.target]["success"] += 1
        return True
    except requests.exceptions.RequestException as first_error:
        logging.warning(
            "Forward failed; retrying in 10s | target=%s | %s | %s",
            job.target,
            job.label,
            first_error,
        )
        logging.debug("Forward failure details for %s | %s", job.target, job.label, exc_info=True)

    time.sleep(10)

    try:
        logging.debug("Retrying forward to %s | source_message_id=%s | %s", job.target, message_id, job.label)
        forward_message(config, job.target, message_id, device_id)
        results[job.target]["success"] += 1
        return True
    except requests.exceptions.RequestException as retry_error:
        logging.error(
            "Forward retry failed; falling back to regular send | target=%s | %s | %s",
            job.target,
            job.label,
            retry_error,
        )
        logging.debug("Forward retry failure details for %s | %s", job.target, job.label, exc_info=True)

    return _send_job(config, results, job, device_id)


def _send_job(
    config,
    results: dict[str, dict[str, object]],
    job: DeliveryJob,
    device_id: str | None,
) -> bool:
    try:
        logging.debug("Sending target=%s | %s | file=%s", job.target, job.label, job.video_path.name)
        if config.ad_test_mode:
            print(job.caption)
        else:
            send_video(config, job.target, job.video_path, job.caption, device_id)
        results[job.target]["success"] += 1
        return True
    except requests.exceptions.RequestException as e:
        _record_failure(results, job, e)
        logging.error("Failed sending to %s | %s | %s", job.target, job.label, e)
        logging.debug("Request failure details for %s | %s", job.target, job.label, exc_info=True)
        return False


def _send_link_job(
    config,
    results: dict[str, dict[str, object]],
    target: str,
    link_url: str,
    device_id: str | None,
) -> bool:
    try:
        logging.debug("Sending link target=%s | link=%s", target, link_url)
        if config.ad_test_mode:
            print(link_url)
        else:
            send_link(config, target, link_url, device_id)
        results[target]["success"] += 1
        return True
    except requests.exceptions.RequestException as e:
        results[target]["failed"] += 1
        results[target]["errors"].append(f"link: {e}")
        logging.error("Failed sending link to %s | %s", target, e)
        logging.debug("Link request failure details for %s", target, exc_info=True)
        return False


def _group_forward_jobs(jobs: list[DeliveryJob]) -> list[list[DeliveryJob]]:
    groups: dict[tuple[str, str], list[DeliveryJob]] = {}
    for job in jobs:
        key = (str(job.video_path.resolve()), job.caption or "")
        groups.setdefault(key, []).append(job)
    return list(groups.values())


def _forward_plan_counts(groups: list[list[DeliveryJob]], ad_test_mode: bool) -> tuple[int, int]:
    direct_count = 0
    forward_count = 0
    for group in groups:
        status_count = sum(1 for job in group if job.target == "status@broadcast")
        forwardable_count = len(group) - status_count
        direct_count += status_count

        if forwardable_count <= 1 or ad_test_mode:
            direct_count += forwardable_count
            continue

        direct_count += 1
        forward_count += forwardable_count - 1

    return direct_count, forward_count


def _record_failure(results: dict[str, dict[str, object]], job: DeliveryJob, error: Exception) -> None:
    results[job.target]["failed"] += 1
    results[job.target]["errors"].append(f"{job.label}: {error}")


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


def _log_link_summary(results: dict[str, dict[str, object]], targets: list[str]) -> None:
    total_success = sum(result["success"] for result in results.values())
    total_failed = sum(result["failed"] for result in results.values())
    logging.info("Link send summary | ok=%d/%d | failed=%d", total_success, len(targets), total_failed)

    for target, result in results.items():
        if result["errors"]:
            logging.error("Link delivery failures for %s | %s", target, " ; ".join(result["errors"]))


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


def _mime_type(video_path: Path) -> str:
    suffix = video_path.suffix.lower()
    if suffix == ".webm":
        return "video/webm"
    if suffix == ".mkv":
        return "video/x-matroska"
    return "video/mp4"
