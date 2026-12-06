import asyncio
from unittest.mock import AsyncMock, MagicMock

from engine.adapters.base import BaseATS, SourceResult, SourceStatus
from engine.adapters.multi_source import (
    MultiSourceOrchestrator,
    PermissionStatus,
    SourceRecord,
)
from engine.models import Company, RawJob


def _company() -> Company:
    return Company(
        id="ex-co",
        name="Example Co",
        ats_provider="workday",
        ats_identifier="example|careers",
        careers_url="https://example.com/careers",
    )


def _raw(eid: str) -> RawJob:
    return RawJob(
        external_id=eid,
        company_id="ex-co",
        company_name="Example Co",
        ats_provider="workday",
        title=f"Engineer {eid}",
        job_url=f"https://example.com/jobs/{eid}",
        location_raw="Bengaluru, India",
    )


def test_unauthorized_sources_are_rejected() -> None:
    adapter = MagicMock(spec=BaseATS)
    orch = MultiSourceOrchestrator({"workday": adapter})
    sources = [
        SourceRecord("ex-co", "s1", "ats", "workday", "https://example.com", permission_status=PermissionStatus.REVIEW_REQUIRED),
        SourceRecord("ex-co", "s2", "feed", "workday", "https://example.com/feed", permission_status=PermissionStatus.NOT_PERMITTED),
    ]
    res = asyncio.run(orch.collect(_company(), sources, MagicMock()))
    assert res.status == SourceStatus.UNSUPPORTED
    adapter.fetch_source.assert_not_called()


def test_fallback_to_independent_source_on_failure_and_respects_dependency_group() -> None:
    primary = MagicMock(spec=BaseATS)
    primary.fetch_source = AsyncMock(return_value=SourceResult(status=SourceStatus.RATE_LIMITED, error_code="HTTP_429"))

    same_group = MagicMock(spec=BaseATS)
    same_group.fetch_source = AsyncMock(return_value=SourceResult(status=SourceStatus.VERIFIED_COMPLETE, jobs=[_raw("skip-1")]))

    independent = MagicMock(spec=BaseATS)
    independent.fetch_source = AsyncMock(return_value=SourceResult(status=SourceStatus.VERIFIED_COMPLETE, jobs=[_raw("ok-1")], raw_listing_count=1, unique_listing_count=1))

    orch = MultiSourceOrchestrator({"wd": primary, "wd_embed": same_group, "feed": independent})
    sources = [
        SourceRecord("ex-co", "s1", "ats", "wd", "https://wd.example", permission_status=PermissionStatus.AUTHORIZED, source_dependency_group="workday"),
        SourceRecord("ex-co", "s2", "embed", "wd_embed", "https://example.com/wd", permission_status=PermissionStatus.AUTHORIZED, source_dependency_group="workday"),
        SourceRecord("ex-co", "s3", "feed", "feed", "https://example.com/jobs.xml", permission_status=PermissionStatus.LICENSED_PARTNER, source_dependency_group="xml_feed"),
    ]
    res = asyncio.run(orch.collect(_company(), sources, MagicMock()))
    assert res.status == SourceStatus.PARTIAL
    assert res.coverage_warning is not None
    assert [j.external_id for j in res.jobs] == ["ok-1"]
    same_group.fetch_source.assert_not_called()
