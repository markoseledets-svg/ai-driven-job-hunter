import gzip
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
from uuid6 import uuid7

from job_hunter.core.log_shipper import (
    build_gcs_object_name,
    parse_log_file,
    send_heartbeat,
    ship_to_betterstack,
    ship_worker_logs,
    should_route_to_betterstack,
    upload_to_gcs,
)


def _rand_val(prefix: str) -> str:
    return f"{prefix}-{uuid7().hex}"


def test_parse_log_file_handles_json_raw_lines_missing_file_and_failure_outcome(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 12, 20, 10, 30, 0, tzinfo=UTC)
    missing_events = parse_log_file(
        tmp_path / "missing.log",
        outcome="cancelled",
        run_url="https://github.com/example/repo/actions/runs/42",
        now=now,
    )
    assert len(missing_events) == 1
    assert missing_events[0]["level"] == "ERROR"
    assert missing_events[0]["outcome"] == "cancelled"
    assert missing_events[0]["run_url"] == "https://github.com/example/repo/actions/runs/42"

    log_file = tmp_path / "worker.log"
    log_file.write_text(
        "\n".join(
            [
                json.dumps({"dt": "2026-12-20T10:29:00+00:00", "level": "INFO", "message": "ok"}),
                "",
                "Traceback (most recent call last):",
                "RuntimeError: boom",
            ]
        ),
        encoding="utf-8",
    )

    events = parse_log_file(log_file, outcome="failure", now=now)
    assert len(events) == 4
    assert events[0]["message"] == "ok"
    assert events[0]["service"] == "worker"
    assert events[0]["category"] == "worker"

    assert events[1]["level"] == "ERROR"
    assert events[1]["logger"] == "worker.stdout"
    assert events[1]["message"] == "Traceback (most recent call last):"

    assert events[2]["level"] == "ERROR"
    assert events[2]["message"] == "RuntimeError: boom"

    assert events[3]["level"] == "ERROR"
    assert events[3]["outcome"] == "failure"

    # Non-JSON output on a successful run is downgraded to WARNING instead of ERROR.
    success_events = parse_log_file(log_file, outcome="success", now=now)
    assert len(success_events) == 3
    assert success_events[0]["level"] == "INFO"
    assert success_events[1]["level"] == "WARNING"
    assert success_events[2]["level"] == "WARNING"


def test_should_route_to_betterstack_filters_levels_auth_and_failed_health() -> None:
    assert should_route_to_betterstack({"level": "INFO", "category": "worker"}) is False
    assert should_route_to_betterstack({"level": "INFO", "category": "http"}) is False
    assert should_route_to_betterstack({"level": "DEBUG", "category": "health"}) is False
    assert (
        should_route_to_betterstack({"level": "INFO", "category": "health", "status_code": 200})
        is False
    )
    assert (
        should_route_to_betterstack({"level": "INFO", "category": "health", "status_code": True})
        is False
    )

    assert should_route_to_betterstack({"level": "WARNING", "category": "worker"}) is True
    assert should_route_to_betterstack({"level": "ERROR", "category": "http"}) is True
    assert should_route_to_betterstack({"level": "CRITICAL", "category": "worker"}) is True
    assert should_route_to_betterstack({"level": "INFO", "category": "auth"}) is True
    assert (
        should_route_to_betterstack({"level": "INFO", "category": "health", "status_code": 503})
        is True
    )


def test_upload_to_gcs_compresses_all_events_and_uses_expected_path() -> None:
    now = datetime(2026, 12, 20, 10, 15, 30, tzinfo=UTC)
    object_name = build_gcs_object_name(run_id="run/123:456", now=now)
    assert object_name == "logs/worker/2026/12/20/101530_run_123_456.jsonl.gz"

    captured: list[httpx.Request] = []
    bearer_val = _rand_val("gcp")

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(status_code=200, json={"name": object_name})

    events: list[dict[str, object]] = [
        {"dt": now.isoformat(), "level": "INFO", "message": "started"},
        {"dt": now.isoformat(), "level": "WARNING", "message": "slow"},
    ]

    with httpx.Client(transport=httpx.MockTransport(_handler)) as client:
        ok = upload_to_gcs(
            events,
            bucket="job-hunter-logs",
            object_name=object_name,
            client=client,
            token_provider=lambda: bearer_val,
            sleep_fn=lambda _: None,
        )

    assert ok is True
    assert len(captured) == 1
    req = captured[0]
    assert req.url.host == "storage.googleapis.com"
    assert req.url.path == "/upload/storage/v1/b/job-hunter-logs/o"
    assert req.url.params["uploadType"] == "media"
    assert req.url.params["name"] == object_name
    assert req.headers["authorization"] == f"Bearer {bearer_val}"
    assert req.headers["content-type"] == "application/gzip"

    decompressed = gzip.decompress(req.content).decode("utf-8").strip().splitlines()
    assert [json.loads(line) for line in decompressed] == events


def test_ship_to_betterstack_normalizes_host_batches_and_retries_transient_5xx() -> None:
    attempts: list[tuple[str, str, int]] = []
    auth_val = _rand_val("bs")

    def _handler(request: httpx.Request) -> httpx.Response:
        batch = json.loads(request.content.decode("utf-8"))
        attempts.append((str(request.url), request.headers["authorization"], len(batch)))
        if len(attempts) == 1:
            return httpx.Response(status_code=503, text="temporary outage")
        return httpx.Response(status_code=202)

    events: list[dict[str, object]] = [
        {"dt": "2026-12-20T10:00:00+00:00", "level": "ERROR", "message": f"e{i}"} for i in range(3)
    ]

    with httpx.Client(transport=httpx.MockTransport(_handler)) as client:
        ok = ship_to_betterstack(
            events,
            ingestion_url="s123.eu-nbg-2.betterstackdata.com/",
            source_token=auth_val,
            client=client,
            batch_size=2,
            sleep_fn=lambda _: None,
        )

    assert ok is True
    assert attempts == [
        ("https://s123.eu-nbg-2.betterstackdata.com", f"Bearer {auth_val}", 2),
        ("https://s123.eu-nbg-2.betterstackdata.com", f"Bearer {auth_val}", 2),
        ("https://s123.eu-nbg-2.betterstackdata.com", f"Bearer {auth_val}", 1),
    ]


def test_send_heartbeat_uses_success_and_fail_endpoints() -> None:
    seen_urls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        return httpx.Response(status_code=200)

    base = "https://uptime.betterstack.com/api/v1/heartbeat/abc123/"
    with httpx.Client(transport=httpx.MockTransport(_handler)) as client:
        assert (
            send_heartbeat(
                heartbeat_url=base,
                outcome="success",
                client=client,
                sleep_fn=lambda _: None,
            )
            is True
        )
        assert (
            send_heartbeat(
                heartbeat_url=base,
                outcome="failure",
                client=client,
                sleep_fn=lambda _: None,
            )
            is True
        )

    assert seen_urls == [
        "https://uptime.betterstack.com/api/v1/heartbeat/abc123",
        "https://uptime.betterstack.com/api/v1/heartbeat/abc123/fail",
    ]


def test_ship_worker_logs_isolates_gcs_failure_and_alerts_betterstack(tmp_path: Path) -> None:
    log_file = tmp_path / "worker.log"
    log_file.write_text(
        json.dumps({"dt": "2026-12-20T10:00:00+00:00", "level": "INFO", "message": "all good"}),
        encoding="utf-8",
    )

    bs_payloads: list[list[dict[str, object]]] = []
    hb_urls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "storage.googleapis.com":
            return httpx.Response(status_code=500, text="gcs down")
        if request.url.host == "logs.example.test":
            bs_payloads.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(status_code=202)
        hb_urls.append(str(request.url))
        return httpx.Response(status_code=200)

    with httpx.Client(transport=httpx.MockTransport(_handler)) as client:
        summary = ship_worker_logs(
            log_path=log_file,
            outcome="success",
            run_id="777",
            gcs_logs_bucket="job-hunter-logs",
            betterstack_ingestion_url="https://logs.example.test",
            betterstack_token=_rand_val("bs"),
            heartbeat_url="https://hb.example.test/ping",
            client=client,
            token_provider=lambda: _rand_val("gcp"),
            sleep_fn=lambda _: None,
        )

    assert summary.gcs_uploaded is False
    assert summary.betterstack_shipped is True
    assert summary.heartbeat_sent is True
    assert summary.total_events == 2
    assert summary.hot_events == 1
    assert len(bs_payloads) == 1
    assert bs_payloads[0][0]["level"] == "ERROR"
    assert "GCS" in str(bs_payloads[0][0]["message"])
    assert hb_urls == ["https://hb.example.test/ping"]


def test_ship_worker_logs_skips_unconfigured_sinks_gracefully(tmp_path: Path) -> None:
    log_file = tmp_path / "worker.log"
    log_file.write_text(
        json.dumps({"dt": "2026-12-20T10:00:00+00:00", "level": "INFO", "message": "quiet run"}),
        encoding="utf-8",
    )

    called = False

    def _handler(_: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(status_code=200)

    with httpx.Client(transport=httpx.MockTransport(_handler)) as client:
        summary = ship_worker_logs(
            log_path=log_file,
            outcome="success",
            client=client,
            sleep_fn=lambda _: None,
        )

    assert called is False
    assert summary.total_events == 1
    assert summary.hot_events == 0
    assert summary.gcs_uploaded is None
    assert summary.betterstack_shipped is None
    assert summary.heartbeat_sent is None
