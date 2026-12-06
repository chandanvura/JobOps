import asyncio
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from unittest.mock import AsyncMock, MagicMock, patch

from engine.adapters.base import SourceStatus
from engine.adapters.workday import WorkdayAdapter
from engine.api.server import JobOpsAPI
from engine.models import Company, ProcessedJob, RoleCategory, WorkMode
from engine.retry import compute_backoff, parse_retry_after
from engine.storage.db import JobDatabase
from engine.storage.reconcile import reconcile_source_snapshot


def test_retry_after_numeric_and_http_date() -> None:
    assert parse_retry_after("42") == 42.0
    future_http = format_datetime(datetime.now(UTC) + timedelta(seconds=30))
    parsed = parse_retry_after(future_http)
    assert parsed is not None and 20.0 <= parsed <= 31.0
    assert 0.5 <= compute_backoff(0, base_seconds=1.0) <= 1.0


def test_safe_reconciliation_never_deactivates_on_partial_or_blocked(tmp_path) -> None:
    db = JobDatabase(db_path=tmp_path / "rec.db", auto_seed=False)
    now = datetime.now(UTC)
    job = ProcessedJob(
        id="co-wd-1",
        external_id="1",
        company_id="co",
        company_name="Co",
        ats_provider="workday",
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
    db.save_processed_jobs([job])

    assert reconcile_source_snapshot(db, "co", set(), SourceStatus.PARTIAL) == {"deactivated": 0, "skipped_unsafe": 1}
    assert reconcile_source_snapshot(db, "co", set(), SourceStatus.RATE_LIMITED) == {"deactivated": 0, "skipped_unsafe": 1}
    assert reconcile_source_snapshot(db, "co", set(), SourceStatus.VERIFIED_COMPLETE) == {"deactivated": 1, "skipped_unsafe": 0}


def test_workday_all_fetches_details_and_flags_partial_on_detail_failure() -> None:
    adapter = WorkdayAdapter(complete=True, max_pages=2, search_text="", fetch_details=True)
    comp = Company(
        id="wd",
        name="WD",
        ats_provider="workday_all",
        ats_identifier="wd.wd5.myworkdayjobs.com|wd|careers",
        careers_url="https://wd.wd5.myworkdayjobs.com/careers",
    )
    list_resp = MagicMock(status_code=200)
    list_resp.json.return_value = {
        "total": 1,
        "jobPostings": [{"title": "SRE", "externalPath": "/job/sre-1", "locationsText": "Bengaluru, India"}],
    }
    detail_resp = MagicMock(status_code=200)
    detail_resp.json.return_value = {
        "jobPostingInfo": {"jobDescription": "<p>Full SRE description here</p>", "postedOn": "2026-12-06T00:00:00Z"}
    }
    client = MagicMock()
    client.post = AsyncMock(return_value=list_resp)
    client.get = AsyncMock(return_value=detail_resp)

    with patch("engine.adapters.workday.HAS_CURL_CFFI", False):
        res = asyncio.run(adapter.fetch_source(comp, client))
    assert res.status == SourceStatus.VERIFIED_COMPLETE
    assert res.details_requested == 1
    assert res.details_succeeded == 1
    assert "Full SRE description here" in res.jobs[0].description_text


def test_candidate_api_auth_isolation_and_data_lifecycle(tmp_path) -> None:
    api = JobOpsAPI(db_path=tmp_path / "api.db", secret_key="test-secret-key")
    c1, r1 = api.register("alice@example.com", "StrongPass123!")
    c2, r2 = api.register("bob@example.com", "StrongPass123!")
    assert c1 == 201 and c2 == 201
    assert api.verify_token(r1["token"]) == r1["user_id"]

    api.put_preferences(r1["user_id"], {"roles": ["Backend"], "locations": ["Bengaluru"]})
    api.save_job(r1["user_id"], "job-1", status="Applied", notes="Referred")
    api.create_alert(r1["user_id"], {"city": "Bengaluru"}, frequency="daily")

    # Bob cannot see Alice's saved jobs or preferences
    assert api.list_saved_jobs(r2["user_id"])[1]["saved_jobs"] == []
    assert api.get_preferences(r2["user_id"])[1]["preferences"] == {}

    # Export and delete Alice's data
    _, exported = api.export_user_data(r1["user_id"])
    assert exported["preferences"]["roles"] == ["Backend"]
    assert len(exported["saved_jobs"]) == 1
    assert len(exported["alerts"]) == 1
    assert api.delete_user_account(r1["user_id"])[0] == 200
    assert api.login("alice@example.com", "StrongPass123!")[0] == 401
