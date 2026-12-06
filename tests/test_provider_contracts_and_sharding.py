import asyncio
import json
import subprocess
import sys
from unittest.mock import AsyncMock, MagicMock

from engine.adapters.ashby import AshbyAdapter
from engine.adapters.base import BaseATS, SourceStatus
from engine.adapters.greenhouse import GreenhouseAdapter
from engine.adapters.lever import LeverAdapter
from engine.adapters.workday import WorkdayAdapter
from engine.models import Company, RawJob


class _MinimalAdapter(BaseATS):
    provider_name = "minimal"

    async def fetch_jobs(self, company: Company, client) -> list[RawJob]:
        return [
            RawJob(
                external_id="m-1",
                company_id=company.id,
                company_name=company.name,
                ats_provider="minimal",
                title="SWE",
                job_url="https://example.com/m-1",
            )
        ]


def _company(provider: str = "greenhouse") -> Company:
    return Company(
        id="co",
        name="Co",
        ats_provider=provider,
        ats_identifier="co-token",
        careers_url="https://example.com/careers",
    )


def test_base_adapter_nonempty_without_completeness_returns_partial() -> None:
    res = asyncio.run(_MinimalAdapter().fetch_source(_company("minimal"), MagicMock()))
    assert res.status == SourceStatus.PARTIAL
    assert res.pagination_complete is False


def test_workday_missing_total_returns_partial_and_skips_missing_external_path() -> None:
    adapter = WorkdayAdapter(complete=True, max_pages=1, search_text="")
    comp = Company(
        id="wd",
        name="WD",
        ats_provider="workday_complete",
        ats_identifier="wd.wd5.myworkdayjobs.com|wd|careers",
        careers_url="https://wd.wd5.myworkdayjobs.com/careers",
    )
    resp = MagicMock(status_code=200)
    resp.json.return_value = {
        "jobPostings": [
            {"title": "Missing Path Role"},
            {"title": "Valid Role", "externalPath": "/job/valid-1", "locationsText": "Bengaluru"},
        ]
    }
    client = MagicMock()
    client.post = AsyncMock(return_value=resp)

    res = asyncio.run(adapter.fetch_source(comp, client))
    assert res.status == SourceStatus.PARTIAL
    assert res.pagination_complete is False
    assert [j.external_id for j in res.jobs] == ["valid-1"]


def test_greenhouse_lever_ashby_classify_429_403_and_schema_errors() -> None:
    for adapter, prov in [(GreenhouseAdapter(), "greenhouse"), (LeverAdapter(), "lever"), (AshbyAdapter(), "ashby")]:
        comp = _company(prov)
        client = MagicMock()

        client.get = AsyncMock(return_value=MagicMock(status_code=429))
        assert asyncio.run(adapter.fetch_source(comp, client)).status == SourceStatus.RATE_LIMITED

        client.get = AsyncMock(return_value=MagicMock(status_code=403))
        assert asyncio.run(adapter.fetch_source(comp, client)).status == SourceStatus.BLOCKED

        bad_json = MagicMock(status_code=200)
        bad_json.json.side_effect = ValueError("bad json")
        client.get = AsyncMock(return_value=bad_json)
        assert asyncio.run(adapter.fetch_source(comp, client)).status == SourceStatus.SCHEMA_CHANGED


def test_finalize_shards_fails_when_shard_missing(tmp_path) -> None:
    shards_dir = tmp_path / "shards"
    shards_dir.mkdir()
    (shards_dir / "shard-0.json").write_text(json.dumps({"shard_index": 0}), encoding="utf-8")
    out_file = tmp_path / "jobs.json"

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "engine.cli",
            "finalize-shards",
            "--shards-dir",
            str(shards_dir),
            "--expected-shards",
            "2",
            "--output",
            str(out_file),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "Missing expected shard artifacts" in proc.stdout
    assert not out_file.exists()
