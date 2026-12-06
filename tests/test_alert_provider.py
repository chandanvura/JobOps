from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import httpx

from engine.api.server import JobOpsAPI, send_alert_via_provider
from engine.models import ProcessedJob, RoleCategory, WorkMode


def test_send_alert_via_provider_missing_credentials(monkeypatch) -> None:
    monkeypatch.delenv("JOBOPS_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    assert send_alert_via_provider({"alert_id": "a1", "job_ids": ["j1"]}) is False


def test_send_alert_via_provider_webhook_success_and_failure(monkeypatch) -> None:
    monkeypatch.setenv("JOBOPS_WEBHOOK_URL", "https://hooks.example.test/jobops")

    with patch("engine.api.server.httpx.post", return_value=MagicMock(status_code=200)):
        assert send_alert_via_provider({"alert_id": "a1", "job_ids": ["j1"]}) is True

    with patch("engine.api.server.httpx.post", return_value=MagicMock(status_code=500)):
        assert send_alert_via_provider({"alert_id": "a1", "job_ids": ["j1"]}) is False

    with patch("engine.api.server.httpx.post", side_effect=httpx.ConnectError("down")):
        assert send_alert_via_provider({"alert_id": "a1", "job_ids": ["j1"]}) is False


def test_dispatch_alerts_records_provider_failure_status(tmp_path) -> None:
    api = JobOpsAPI(db_path=tmp_path / "alert_fail.db", secret_key="sec")
    now = datetime.now(UTC)
    api.db.save_processed_jobs([
        ProcessedJob(
            id="co-gh-1",
            external_id="1",
            company_id="co",
            company_name="Co",
            ats_provider="greenhouse",
            title="Backend Engineer",
            job_url="https://example.com/1",
            role_category=RoleCategory.BACKEND,
            role_label="Backend",
            location_raw="Bengaluru",
            city="Bengaluru",
            work_mode=WorkMode.ONSITE,
            is_india=True,
            experience_level="1-3 yrs",
            skills=[],
            posted_at=now,
            age_hours=0.1,
            is_fresh_24h=True,
            first_seen_at=now,
            last_seen_at=now,
            summary="Build APIs.",
        )
    ])
    _, reg = api.register("u@example.com", "StrongPass123!")
    api.create_alert(reg["user_id"], {"city": "Bengaluru"}, frequency="daily")
    _, res = api.dispatch_alerts(reg["user_id"], notifier=lambda _p: False)
    assert res["dispatched"][0]["delivered"] is False
    assert res["dispatched"][0]["status"] == "failed"
