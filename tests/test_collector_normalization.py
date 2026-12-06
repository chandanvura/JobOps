import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

from engine.collector import JobCollector
from engine.models import Company, RawJob
from engine.storage.db import JobDatabase


def _make_company() -> Company:
    return Company(
        id="test-co",
        name="TestCo",
        ats_provider="greenhouse",
        ats_identifier="testco",
    )


def test_collector_filters_non_india_and_normalizes_remote_and_summary(tmp_path) -> None:
    collector = JobCollector(db=JobDatabase(db_path=tmp_path / "norm.db", auto_seed=False))
    company = _make_company()
    now = datetime.now(UTC)

    raw_jobs = [
        RawJob(
            external_id="us-1",
            company_id="test-co",
            company_name="TestCo",
            ats_provider="greenhouse",
            title="Senior Software Engineer",
            location_raw="San Francisco, CA, USA",
            job_url="https://example.com/us-1",
            posted_at=now,
            description_text="Build distributed systems in San Francisco.",
        ),
        RawJob(
            external_id="in-1",
            company_id="test-co",
            company_name="TestCo",
            ats_provider="greenhouse",
            title="Backend Engineer",
            location_raw="Remote, India",
            job_url="https://example.com/in-1",
            posted_at=now,
            description_text="Short.",
        ),
        RawJob(
            external_id="unk-1",
            company_id="test-co",
            company_name="TestCo",
            ats_provider="greenhouse",
            title="Platform Engineer",
            location_raw="",
            job_url="https://example.com/unk-1",
            posted_at=now,
            description_text="Build reliable platform tooling.",
        ),
    ]

    mock_provider = MagicMock()
    mock_provider.fetch_jobs = AsyncMock(return_value=raw_jobs)
    collector.registry.is_seen = MagicMock(return_value=False)
    collector.registry.mark_seen = MagicMock()
    collector.db.record_company_outcome = MagicMock()

    with patch("engine.collector.get_adapter", return_value=mock_provider):
        processed = asyncio.run(collector.collect_from_company(company, MagicMock(), strict_24h=False))

    assert len(processed) == 3
    by_id = {j.external_id: j for j in processed}
    assert by_id["us-1"].is_india is False
    assert by_id["us-1"].city == "San Francisco, CA, USA"
    assert by_id["in-1"].is_india is True
    assert by_id["in-1"].city == "Remote India"
    assert by_id["in-1"].summary == "Backend Engineer at TestCo"
    assert by_id["unk-1"].is_india is False
    assert by_id["unk-1"].city == "Location not specified"
