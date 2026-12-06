import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

from engine.adapters.custom import CustomAdapter
from engine.models import Company, ProcessedJob, RoleCategory, WorkMode
from engine.storage.db import JobDatabase


def test_save_processed_jobs_upserts_metadata_and_preserves_first_seen(tmp_path) -> None:
    db = JobDatabase(db_path=tmp_path / "upsert.db", auto_seed=False)
    t1 = datetime.now(UTC) - timedelta(hours=5)
    t2 = datetime.now(UTC)

    job1 = ProcessedJob(
        id="co-gh-1",
        external_id="1",
        company_id="co",
        company_name="Co",
        ats_provider="greenhouse",
        title="Backend Engineer",
        job_url="https://example.com/1",
        role_category=RoleCategory.BACKEND,
        role_label="Backend",
        location_raw="Bangalore",
        city="Bengaluru",
        work_mode=WorkMode.ONSITE,
        is_india=True,
        experience_level="1-3 yrs",
        skills=["Python"],
        posted_at=t1,
        age_hours=5.0,
        is_fresh_24h=True,
        first_seen_at=t1,
        last_seen_at=t1,
        summary="Original summary",
    )
    assert db.save_processed_jobs([job1]) == 1

    updated = job1.model_copy(
        update={
            "title": "Senior Backend Engineer",
            "city": "Hyderabad",
            "summary": "Updated summary",
            "first_seen_at": t2,
            "last_seen_at": t2,
        }
    )
    assert db.save_processed_jobs([updated]) == 0

    with db._get_conn() as conn:
        row = conn.execute("SELECT title, city, summary, first_seen_at, last_seen_at FROM jobs WHERE id = 'co-gh-1'").fetchone()
    assert row["title"] == "Senior Backend Engineer"
    assert row["city"] == "Hyderabad"
    assert row["summary"] == "Updated summary"
    assert row["first_seen_at"] == t1.isoformat()
    assert row["last_seen_at"] == t2.isoformat()


def test_custom_adapter_parses_jsonld_graph_multiloc_and_skips_title_only() -> None:
    html = """
    <html><head>
    <script type="application/ld+json">
    {
      "@graph": [
        {
          "@type": ["JobPosting", "Thing"],
          "title": "Platform Engineer",
          "identifier": {"value": "REQ-42"},
          "url": "https://example.com/jobs/42",
          "datePosted": "2026-12-05T10:00:00Z",
          "description": "<p>Build cloud infra.</p>",
          "jobLocation": [
            {"address": {"addressLocality": "Bengaluru"}},
            {"address": {"addressLocality": "Hyderabad"}}
          ]
        },
        {
          "@type": "JobPosting",
          "title": "No ID Or URL Role",
          "description": "Should be skipped"
        }
      ]
    }
    </script>
    </head></html>
    """
    resp = MagicMock(status_code=200, text=html)
    client = MagicMock()
    client.get = AsyncMock(return_value=resp)

    comp = Company(
        id="ex",
        name="Example",
        ats_provider="custom",
        ats_identifier="https://example.com/careers",
        careers_url="https://example.com/careers",
    )
    jobs = asyncio.run(CustomAdapter().fetch_jobs(comp, client))
    assert len(jobs) == 1
    assert jobs[0].external_id == "REQ-42"
    assert jobs[0].location_raw == "Bengaluru; Hyderabad"
