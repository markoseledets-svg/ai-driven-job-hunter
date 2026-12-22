import argparse
import gzip
import json
import logging
import os
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import google.auth
import httpx
from google.auth.transport.requests import Request as GoogleAuthRequest
from uuid6 import uuid7

logger = logging.getLogger(__name__)

BETTERSTACK_LEVELS = frozenset({"WARNING", "ERROR", "CRITICAL"})
BETTERSTACK_BATCH_SIZE = 100
HTTP_MAX_ATTEMPTS = 3
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_GCS_UPLOAD_SCOPE = "https://www.googleapis.com/auth/devstorage.read_write"
_SAFE_RUN_ID_PATTERN = re.compile(r"[^A-Za-z0-9_-]")


@dataclass(frozen=True, slots=True)
class ShipSummary:
    total_events: int
    hot_events: int
    gcs_uploaded: bool | None
    betterstack_shipped: bool | None
    heartbeat_sent: bool | None


def _utc_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(tz=UTC)
    return now.astimezone(UTC) if now.tzinfo is not None else now.replace(tzinfo=UTC)


def _utc_now_iso(now: datetime | None = None) -> str:
    return _utc_now(now).isoformat()


def _normalize_betterstack_url(raw_url: str) -> str:
    cleaned = raw_url.strip().rstrip("/")
    if not cleaned.startswith(("http://", "https://")):
        return f"https://{cleaned}"
    return cleaned


def build_gcs_object_name(*, run_id: str | None, now: datetime) -> str:
    """Build a date-partitioned gzipped JSONL object path for a worker run."""
    utc_now = _utc_now(now)
    raw_id = (run_id or "").strip()
    safe_run_id = _SAFE_RUN_ID_PATTERN.sub("_", raw_id) if raw_id else uuid7().hex
    return (
        f"logs/worker/{utc_now:%Y}/{utc_now:%m}/{utc_now:%d}/"
        f"{utc_now:%H%M%S}_{safe_run_id}.jsonl.gz"
    )


def parse_log_file(
    log_path: Path,
    *,
    outcome: str,
    run_url: str | None = None,
    now: datetime | None = None,
) -> list[dict[str, object]]:
    """Parse worker JSONL logs, wrapping raw lines and appending synthetic errors on failure."""
    fallback_dt = _utc_now_iso(now)
    events: list[dict[str, object]] = []

    if log_path.is_file():
        for raw_line in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
            except json.JSONDecodeError:
                parsed = None

            if isinstance(parsed, dict):
                event: dict[str, object] = {str(k): v for k, v in parsed.items()}
                event.setdefault("dt", fallback_dt)
                event.setdefault("service", "worker")
                event.setdefault("category", "worker")
                event.setdefault("level", "INFO")
                events.append(event)
            else:
                raw_level = "WARNING" if outcome == "success" else "ERROR"
                events.append(
                    {
                        "dt": fallback_dt,
                        "level": raw_level,
                        "service": "worker",
                        "category": "worker",
                        "logger": "worker.stdout",
                        "message": line,
                    }
                )

    if outcome != "success":
        synthetic_event: dict[str, object] = {
            "dt": fallback_dt,
            "level": "ERROR",
            "service": "worker",
            "category": "worker",
            "logger": "job_hunter.core.log_shipper",
            "message": f"Worker step ended with outcome={outcome}",
            "outcome": outcome,
        }
        if run_url:
            synthetic_event["run_url"] = run_url
        events.append(synthetic_event)

    return events


def should_route_to_betterstack(event: dict[str, object]) -> bool:
    """Return True when an event belongs in the hot Better Stack stream."""
    level = str(event.get("level", "")).upper()
    if level in BETTERSTACK_LEVELS:
        return True

    category = str(event.get("category", "")).lower()
    if category == "auth":
        return True

    status_code = event.get("status_code")
    return (
        category == "health"
        and isinstance(status_code, int)
        and not isinstance(status_code, bool)
        and status_code >= 400
    )


def get_gcp_access_token() -> str:
    """Fetch a short-lived GCP OAuth2 bearer value via Application Default Credentials / OIDC."""
    credentials: Any
    credentials, _ = google.auth.default(scopes=[_GCS_UPLOAD_SCOPE])
    credentials.refresh(GoogleAuthRequest())
    bearer = getattr(credentials, "token", None)
    if not isinstance(bearer, str) or not bearer:
        raise RuntimeError("GCP ADC did not return an access value")
    return bearer


def _send_with_retries(
    send_once: Callable[[], httpx.Response],
    *,
    max_attempts: int = HTTP_MAX_ATTEMPTS,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> bool:
    for attempt in range(1, max_attempts + 1):
        try:
            response = send_once()
        except httpx.HTTPError as exc:
            logger.warning(
                "HTTP delivery attempt %s/%s failed: %s",
                attempt,
                max_attempts,
                type(exc).__name__,
            )
        else:
            if 200 <= response.status_code < 300:
                return True
            if response.status_code not in RETRYABLE_STATUS_CODES:
                logger.warning(
                    "HTTP delivery rejected with non-retryable status %s",
                    response.status_code,
                )
                return False
            logger.warning(
                "HTTP delivery attempt %s/%s returned retryable status %s",
                attempt,
                max_attempts,
                response.status_code,
            )

        if attempt < max_attempts:
            sleep_fn(0.5 * (2 ** (attempt - 1)))

    return False


def upload_to_gcs(
    events: list[dict[str, object]],
    *,
    bucket: str,
    object_name: str,
    client: httpx.Client,
    token_provider: Callable[[], str] = get_gcp_access_token,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> bool:
    """Gzip all events as JSONL and upload them to GCS as a single object."""
    if not events:
        return True

    payload_lines = "\n".join(json.dumps(event, ensure_ascii=False) for event in events) + "\n"
    compressed = gzip.compress(payload_lines.encode("utf-8"))

    try:
        access_val = token_provider()
    except Exception as exc:
        logger.warning("Failed to obtain GCP upload authorization: %s", type(exc).__name__)
        return False

    upload_url = f"https://storage.googleapis.com/upload/storage/v1/b/{bucket}/o"
    headers = {
        "Authorization": f"Bearer {access_val}",
        "Content-Type": "application/gzip",
    }
    params = {"uploadType": "media", "name": object_name}
    return _send_with_retries(
        lambda: client.post(upload_url, params=params, headers=headers, content=compressed),
        sleep_fn=sleep_fn,
    )


def ship_to_betterstack(
    events: list[dict[str, object]],
    *,
    ingestion_url: str,
    source_token: str,
    client: httpx.Client,
    batch_size: int = BETTERSTACK_BATCH_SIZE,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> bool:
    """Send filtered events to Better Stack in fixed-size JSON batches."""
    if not events:
        return True

    target_url = _normalize_betterstack_url(ingestion_url)
    headers = {
        "Authorization": f"Bearer {source_token}",
        "Content-Type": "application/json",
    }
    all_succeeded = True
    for start in range(0, len(events), batch_size):
        chunk = events[start : start + batch_size]
        ok = _send_with_retries(
            partial(client.post, target_url, headers=headers, json=chunk),
            sleep_fn=sleep_fn,
        )
        if not ok:
            all_succeeded = False
    return all_succeeded


def send_heartbeat(
    *,
    heartbeat_url: str,
    outcome: str,
    client: httpx.Client,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> bool:
    """Ping Better Stack heartbeat URL (or `/fail` when the worker step did not succeed)."""
    base_url = heartbeat_url.strip().rstrip("/")
    target_url = base_url if outcome == "success" else f"{base_url}/fail"
    return _send_with_retries(lambda: client.get(target_url), sleep_fn=sleep_fn)


def ship_worker_logs(
    *,
    log_path: Path,
    outcome: str,
    run_id: str | None = None,
    run_url: str | None = None,
    gcs_logs_bucket: str | None = None,
    betterstack_ingestion_url: str | None = None,
    betterstack_token: str | None = None,
    heartbeat_url: str | None = None,
    client: httpx.Client,
    token_provider: Callable[[], str] = get_gcp_access_token,
    sleep_fn: Callable[[float], None] = time.sleep,
    now: datetime | None = None,
) -> ShipSummary:
    """Route worker logs to GCS (100%) and Better Stack (filtered), then send heartbeat."""
    timestamp = _utc_now(now)
    events = parse_log_file(log_path, outcome=outcome, run_url=run_url, now=timestamp)

    gcs_uploaded: bool | None = None
    bucket = (gcs_logs_bucket or "").strip()
    if bucket and events:
        object_name = build_gcs_object_name(run_id=run_id, now=timestamp)
        gcs_uploaded = upload_to_gcs(
            events,
            bucket=bucket,
            object_name=object_name,
            client=client,
            token_provider=token_provider,
            sleep_fn=sleep_fn,
        )
        if not gcs_uploaded:
            events.append(
                {
                    "dt": timestamp.isoformat(),
                    "level": "ERROR",
                    "service": "worker",
                    "category": "worker",
                    "logger": "job_hunter.core.log_shipper",
                    "message": "Failed to archive worker logs to GCS",
                    "object_name": object_name,
                }
            )

    hot_events = [event for event in events if should_route_to_betterstack(event)]
    betterstack_shipped: bool | None = None
    ingestion_url = (betterstack_ingestion_url or "").strip()
    source_val = (betterstack_token or "").strip()
    if ingestion_url and source_val and hot_events:
        betterstack_shipped = ship_to_betterstack(
            hot_events,
            ingestion_url=ingestion_url,
            source_token=source_val,
            client=client,
            sleep_fn=sleep_fn,
        )

    heartbeat_sent: bool | None = None
    cleaned_heartbeat = (heartbeat_url or "").strip()
    if cleaned_heartbeat:
        heartbeat_sent = send_heartbeat(
            heartbeat_url=cleaned_heartbeat,
            outcome=outcome,
            client=client,
            sleep_fn=sleep_fn,
        )

    return ShipSummary(
        total_events=len(events),
        hot_events=len(hot_events),
        gcs_uploaded=gcs_uploaded,
        betterstack_shipped=betterstack_shipped,
        heartbeat_sent=heartbeat_sent,
    )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ship worker logs to GCS and Better Stack.")
    parser.add_argument("--log-file", type=Path, default=Path("worker.log"))
    parser.add_argument("--outcome", default="success")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--run-url", default=None)
    return parser.parse_args()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s | %(name)s | %(message)s",
        stream=sys.stdout,
    )
    args = _parse_args()
    ingestion_url = os.environ.get("BETTER_STACK_ACTIONS_INGESTION_URL") or os.environ.get(
        "BETTER_STACK_ACTIONS_INGESTING_HOST"
    )

    with httpx.Client(timeout=10.0) as client:
        summary = ship_worker_logs(
            log_path=args.log_file,
            outcome=args.outcome,
            run_id=args.run_id,
            run_url=args.run_url,
            gcs_logs_bucket=os.environ.get("GCS_LOGS_BUCKET"),
            betterstack_ingestion_url=ingestion_url,
            betterstack_token=os.environ.get("BETTER_STACK_ACTIONS_TOKEN"),
            heartbeat_url=os.environ.get("BETTER_STACK_HEARTBEAT_URL"),
            client=client,
        )

    logger.info(
        "Worker log shipping complete: total=%s hot=%s gcs=%s betterstack=%s heartbeat=%s",
        summary.total_events,
        summary.hot_events,
        summary.gcs_uploaded,
        summary.betterstack_shipped,
        summary.heartbeat_sent,
    )


if __name__ == "__main__":
    main()
