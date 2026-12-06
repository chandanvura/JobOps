import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from engine.adapters.registry import get_adapter
from engine.adapters.workday import WorkdayAdapter
from engine.dedup.freshness import evaluate_freshness
from engine.models import Company


def _make_wd_company() -> Company:
    return Company(
        id="wd-test",
        name="WD Test",
        ats_provider="workday_complete",
        ats_identifier="wdtest.wd5.myworkdayjobs.com|wdtest|careers",
        careers_url="https://wdtest.wd5.myworkdayjobs.com/careers",
    )


def test_workday_modes_are_distinct() -> None:
    wd = get_adapter("workday")
    wd_comp = get_adapter("workday_complete")
    wd_all = get_adapter("workday_all")
    assert wd is not wd_comp
    assert wd_comp is not wd_all
    assert getattr(wd, "max_pages", 1) == 1
    assert getattr(wd_comp, "max_pages", 1) >= 25
    assert getattr(wd_all, "max_pages", 1) >= 50


def test_workday_pagination_and_dedup() -> None:
    adapter = WorkdayAdapter(complete=True, max_pages=5, search_text="")
    company = _make_wd_company()

    page1 = {
        "total": 22,
        "jobPostings": [
            {"title": f"Engineer {i}", "externalPath": f"/job/eng-{i}", "locationsText": "Bengaluru, India"}
            for i in range(20)
        ],
    }
    page2 = {
        "total": 22,
        "jobPostings": [
            {"title": "Engineer 19", "externalPath": "/job/eng-19", "locationsText": "Bengaluru, India"},
            {"title": "Engineer 20", "externalPath": "/job/eng-20", "locationsText": "Hyderabad, India"},
            {"title": "Engineer 21", "externalPath": "/job/eng-21", "locationsText": "Pune, India"},
        ],
    }

    resp1 = MagicMock(status_code=200)
    resp1.json.return_value = page1
    resp2 = MagicMock(status_code=200)
    resp2.json.return_value = page2

    mock_client = MagicMock()
    mock_client.post = AsyncMock(side_effect=[resp1, resp2])

    with patch("engine.adapters.workday.HAS_CURL_CFFI", False):
        jobs = asyncio.run(adapter.fetch_jobs(company, mock_client))

    assert len(jobs) == 22
    assert len({j.external_id for j in jobs}) == 22
    assert mock_client.post.await_count == 2


def test_freshness_strict_boundary_and_future_rejection() -> None:
    now = datetime.now(UTC)
    assert evaluate_freshness(None, max_hours=24.0) == (False, None)
    assert evaluate_freshness(now + timedelta(minutes=30), max_hours=24.0) == (False, None)
    is_fresh_over, _ = evaluate_freshness(now - timedelta(hours=24, minutes=2), max_hours=24.0)
    assert is_fresh_over is False
    is_fresh_under, _ = evaluate_freshness(now - timedelta(hours=23, minutes=59), max_hours=24.0)
    assert is_fresh_under is True
