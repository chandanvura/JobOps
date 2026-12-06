from datetime import UTC, datetime

import httpx

from engine.adapters.base import (
    BaseATS,
    SourceResult,
    SourceStatus,
    classify_http_status,
)
from engine.models import Company, RawJob


class LeverAdapter(BaseATS):
    provider_name = "lever"

    async def fetch_jobs(self, company: Company, client: httpx.AsyncClient) -> list[RawJob]:
        return (await self.fetch_source(company, client)).jobs

    async def fetch_source(self, company: Company, client: httpx.AsyncClient) -> SourceResult:
        site_token = company.ats_identifier.strip()
        url = f"https://api.lever.co/v0/postings/{site_token}?mode=json"

        response = await client.get(url, timeout=20.0)
        if response.status_code != 200:
            return SourceResult(
                status=classify_http_status(response.status_code),
                pages_requested=1,
                pages_succeeded=0,
                pagination_complete=False,
                error_code=f"HTTP_{response.status_code}",
                error_message=f"Lever returned HTTP {response.status_code}",
            )

        try:
            postings = response.json()
            if not isinstance(postings, list):
                raise TypeError("Expected list response from Lever")
        except (ValueError, TypeError) as e:
            return SourceResult(
                status=SourceStatus.SCHEMA_CHANGED,
                pages_requested=1,
                pages_succeeded=0,
                pagination_complete=False,
                error_code="INVALID_SCHEMA",
                error_message=str(e),
            )

        results: list[RawJob] = []

        for item in postings:
            job_id = str(item.get("id"))
            title = item.get("text", "").strip()
            if not title:
                continue

            cats = item.get("categories", {})
            loc_name = cats.get("location", "") if isinstance(cats, dict) else ""

            clean_desc = item.get("descriptionPlain", "")
            if not clean_desc:
                clean_desc = self.clean_html(item.get("description", ""))

            # Handle createdAt (epoch ms)
            created_at_ms = item.get("createdAt")
            posted_at = None
            if created_at_ms and isinstance(created_at_ms, (int, float)):
                posted_at = datetime.fromtimestamp(created_at_ms / 1000.0, tz=UTC)

            job_url = item.get("hostedUrl") or f"https://jobs.lever.co/{site_token}/{job_id}"

            results.append(
                RawJob(
                    external_id=job_id,
                    company_id=company.id,
                    company_name=company.name,
                    ats_provider=self.provider_name,
                    title=title,
                    job_url=job_url,
                    location_raw=loc_name,
                    description_text=clean_desc,
                    description_html=item.get("description", ""),
                    posted_at=posted_at,
                    raw_payload={"categories": cats},
                )
            )

        return SourceResult(
            jobs=results,
            status=SourceStatus.VERIFIED_COMPLETE if results else SourceStatus.VERIFIED_EMPTY,
            advertised_count=len(postings),
            raw_listing_count=len(postings),
            unique_listing_count=len({j.external_id for j in results}),
            pages_requested=1,
            pages_succeeded=1,
            pagination_complete=True,
        )
