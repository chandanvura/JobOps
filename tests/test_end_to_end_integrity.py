import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

from engine.adapters.base import BaseATS, SourceResult, SourceStatus
from engine.adapters.multi_source import PermissionStatus
from engine.api.server import JobOpsAPI
from engine.collector import JobCollector
from engine.models import Company, ProcessedJob, RawJob, RoleCategory, WorkMode
from engine.storage.db import JobDatabase


def test_collector_uses_db_sources_and_never_fabricates_undated_freshness(tmp_path) -> None:
    db = JobDatabase(db_path=tmp_path / "e2e.db", auto_seed=False)
    collector = JobCollector(db=db)
    comp = Company(
        id="acme",
        name="Acme",
        ats_provider="workday",
        ats_identifier="acme|careers",
        careers_url="https://acme.example/careers",
    )
    db.upsert_company(comp)
    db.upsert_source_record("acme", "s-review", "ats", "workday", "https://acme.example/wd", PermissionStatus.REVIEW_REQUIRED, "workday")
    db.upsert_source_record("acme", "s-primary", "ats", "workday", "https://acme.example/wd2", PermissionStatus.AUTHORIZED, "workday")
    db.upsert_source_record("acme", "s-partner", "feed", "partner_feed", "https://partner.example/jobs", PermissionStatus.LICENSED_PARTNER, "partner")

    primary = MagicMock(spec=BaseATS)
    primary.fetch_source = AsyncMock(return_value=SourceResult(status=SourceStatus.RATE_LIMITED, error_code="HTTP_429"))

    undated_raw = RawJob(
        external_id="p-1",
        company_id="acme",
        company_name="Acme",
        ats_provider="partner_feed",
        title="Backend Engineer",
        job_url="https://acme.example/jobs/p-1",
        location_raw="Bengaluru, India",
        posted_at=None,
        description_text="Build scalable backend APIs in Bengaluru.",
    )
    partner = MagicMock(spec=BaseATS)
    partner.fetch_source = AsyncMock(
        return_value=SourceResult(
            status=SourceStatus.VERIFIED_COMPLETE,
            jobs=[undated_raw],
            raw_listing_count=1,
            unique_listing_count=1,
        )
    )

    collector.orchestrator.adapters["workday"] = primary
    collector.orchestrator.adapters["partner_feed"] = partner

    processed = asyncio.run(collector.collect_from_company(comp, MagicMock(), strict_24h=False))
    assert len(processed) == 1
    assert processed[0].posted_at is None
    assert processed[0].is_fresh_24h is False
    assert processed[0].age_hours is None

    db.save_processed_jobs(processed)
    db.refresh_freshness_and_prune()
    with db._get_conn() as conn:
        row = conn.execute("SELECT posted_at, is_fresh_24h FROM jobs WHERE external_id = 'p-1'").fetchone()
    assert row["posted_at"] is None
    assert row["is_fresh_24h"] == 0


def test_alert_dispatch_deduplication_and_unsubscribe(tmp_path) -> None:
    db_path = tmp_path / "alerts.db"
    api = JobOpsAPI(db_path=db_path, secret_key="secret")
    now = datetime.now(UTC)
    api.db.save_processed_jobs([
        ProcessedJob(
            id="co-gh-99",
            external_id="99",
            company_id="co",
            company_name="Co",
            ats_provider="greenhouse",
            title="Platform Engineer",
            job_url="https://example.com/99",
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
            summary="Build platform infra.",
        )
    ])
    _, reg = api.register("user@example.com", "StrongPass123!")
    _, al = api.create_alert(reg["user_id"], {"city": "Bengaluru"}, frequency="daily")

    _, d1 = api.dispatch_alerts(reg["user_id"])
    assert len(d1["dispatched"]) == 1
    assert d1["dispatched"][0]["job_ids"] == ["co-gh-99"]
    # Without an explicit notifier, never falsely mark delivered=True
    assert d1["dispatched"][0]["delivered"] is False
    assert d1["dispatched"][0]["status"] == "pending_no_provider"

    # With a real notifier, delivery succeeds
    _, _al2 = api.create_alert(reg["user_id"], {"role": "platform"}, frequency="daily")
    sent_payloads = []
    _, d_real = api.dispatch_alerts(reg["user_id"], notifier=lambda p: sent_payloads.append(p) or True)
    assert len(sent_payloads) == 1
    assert d_real["dispatched"][0]["delivered"] is True
    assert d_real["dispatched"][0]["status"] == "delivered"

    # Second dispatch must suppress duplicate delivery
    _, d2 = api.dispatch_alerts(reg["user_id"])
    assert d2["dispatched"] == []

    # Unsubscribe disables alert
    assert api.unsubscribe_alert(reg["user_id"], al["id"])[1]["is_active"] is False
