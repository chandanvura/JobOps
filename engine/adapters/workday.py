import asyncio
from urllib.parse import urlparse

import httpx

from engine.adapters.base import BaseATS, SourceResult, SourceStatus
from engine.dedup.freshness import parse_datetime
from engine.models import Company, RawJob
from engine.retry import compute_backoff, parse_retry_after


class WorkdayAdapter(BaseATS):
    provider_name = "workday"

    def __init__(
        self,
        complete: bool = False,
        max_pages: int = 1,
        search_text: str = "India",
        fetch_details: bool = False,
    ) -> None:
        self.complete = complete
        self.max_pages = max_pages
        self.search_text = search_text
        self.fetch_details = fetch_details

    def _resolve_config(self, company: Company):
        raw_ident = (company.ats_identifier or "").strip()
        if raw_ident.startswith(("http://", "https://")) and "myworkdayjobs.com" not in raw_ident:
            return "", "", ""

        sep = "|" if "|" in raw_ident else "/"
        parts = [p.strip() for p in raw_ident.split(sep) if p.strip()]
        parsed = urlparse(company.careers_url or "")
        hostname = parsed.hostname or ""

        if parts and "." in parts[0]:
            host = parts[0]
            tenant = parts[1] if len(parts) > 1 else host.split(".")[0]
            site = parts[2] if len(parts) > 2 else "careers"
            return host, tenant, site

        wd_host = hostname if "myworkdayjobs.com" in hostname else ""
        host = wd_host or (f"{parts[0]}.wd3.myworkdayjobs.com" if parts else "")
        tenant = parts[0] if parts else (hostname.split(".")[0] if "." in hostname else "careers")
        site = parts[1] if len(parts) > 1 else "careers"
        return host, tenant, site

    async def fetch_jobs(self, company: Company, client: httpx.AsyncClient) -> list[RawJob]:
        result = await self.fetch_source(company, client)
        return result.jobs

    async def fetch_source(self, company: Company, client: httpx.AsyncClient) -> SourceResult:
        host, tenant, site = self._resolve_config(company)
        if not host or not tenant or not site:
            return SourceResult(
                status=SourceStatus.FAILED,
                pagination_complete=False,
                error_code="INVALID_CONFIG",
                error_message="Missing Workday host, tenant, or site",
            )

        url = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"

        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        }

        results: list[RawJob] = []
        seen_ids: set[str] = set()
        limit = 20
        offset = 0
        pages_requested = 0
        pages_succeeded = 0
        advertised_total: int | None = None
        raw_count = 0

        try:
            while pages_requested < self.max_pages:
                pages_requested += 1
                payload = {
                    "appliedFacets": {},
                    "limit": limit,
                    "offset": offset,
                    "searchText": self.search_text,
                }
                response = None
                for attempt in range(3):
                    response = await client.post(url, json=payload, headers=headers, timeout=20.0)
                    if response.status_code not in (429, 503) or attempt == 2:
                        break
                    ra = parse_retry_after(response.headers.get("Retry-After"))
                    delay = ra if ra is not None else compute_backoff(attempt, base_seconds=1.0, max_seconds=15.0)
                    await asyncio.sleep(min(delay, 30.0))

                code = response.status_code
                if code != 200:
                    err_status = (
                        SourceStatus.RATE_LIMITED if code == 429
                        else SourceStatus.BLOCKED if code in (401, 403)
                        else SourceStatus.FAILED
                    )
                    if results:
                        err_status = SourceStatus.PARTIAL
                    return SourceResult(
                        jobs=results,
                        status=err_status,
                        advertised_count=advertised_total,
                        raw_listing_count=raw_count,
                        unique_listing_count=len(results),
                        pages_requested=pages_requested,
                        pages_succeeded=pages_succeeded,
                        pagination_complete=False,
                        error_code=f"HTTP_{code}",
                        error_message=f"Workday returned HTTP {code}",
                    )

                try:
                    data = response.json()
                except ValueError as e:
                    return SourceResult(
                        jobs=results,
                        status=SourceStatus.PARTIAL if results else SourceStatus.SCHEMA_CHANGED,
                        advertised_count=advertised_total,
                        raw_listing_count=raw_count,
                        unique_listing_count=len(results),
                        pages_requested=pages_requested,
                        pages_succeeded=pages_succeeded,
                        pagination_complete=False,
                        error_code="INVALID_JSON",
                        error_message=str(e),
                    )

                pages_succeeded += 1
                raw_total = data.get("total")
                if raw_total is not None:
                    try:
                        advertised_total = int(raw_total)
                    except (TypeError, ValueError):
                        advertised_total = None
                postings = data.get("jobPostings", [])
                if not postings:
                    break

                for item in postings:
                    raw_count += 1
                    title = item.get("title", "").strip()
                    external_path = str(item.get("externalPath", "")).strip()
                    if not title or not external_path:
                        continue

                    job_id = external_path.strip("/").split("/")[-1]
                    if not job_id or job_id in seen_ids:
                        continue
                    seen_ids.add(job_id)

                    loc_str = item.get("locationsText", "")
                    posted_str = item.get("postedOn", "")
                    posted_at = parse_datetime(posted_str)

                    clean_path = external_path if external_path.startswith("/") else f"/{external_path}"
                    job_url = f"https://{host}/en-US/{site}{clean_path}" if external_path else company.careers_url or ""

                    results.append(
                        RawJob(
                            external_id=job_id,
                            company_id=company.id,
                            company_name=company.name,
                            ats_provider=self.provider_name,
                            title=title,
                            job_url=job_url,
                            location_raw=loc_str,
                            description_text="",
                            description_html="",
                            posted_at=posted_at,
                            raw_payload={"bulletFields": item.get("bulletFields", []), "externalPath": clean_path},
                        )
                    )

                offset += limit
                if advertised_total and offset >= advertised_total:
                    break

            details_requested = 0
            details_succeeded = 0
            details_failed = 0
            details_complete = True

            if self.fetch_details and results:
                sem = asyncio.Semaphore(4)

                async def _enrich(job: RawJob) -> None:
                    nonlocal details_requested, details_succeeded, details_failed
                    ep = (job.raw_payload or {}).get("externalPath", "")
                    if not ep:
                        return
                    details_requested += 1
                    detail_url = f"https://{host}/wday/cxs/{tenant}/{site}{ep}"
                    async with sem:
                        try:
                            d_resp = await client.get(detail_url, headers={"Accept": "application/json"}, timeout=15.0)
                            if d_resp.status_code != 200:
                                details_failed += 1
                                return
                            info = d_resp.json().get("jobPostingInfo", {})
                            desc_html = info.get("jobDescription", "") or ""
                            if desc_html:
                                job.description_html = desc_html
                                job.description_text = self.clean_html(desc_html)
                            if not job.posted_at and info.get("postedOn"):
                                job.posted_at = parse_datetime(info.get("postedOn"))
                            details_succeeded += 1
                        except (httpx.HTTPError, OSError, ValueError, TypeError, KeyError):
                            details_failed += 1

                await asyncio.gather(*[_enrich(j) for j in results])
                details_complete = details_failed == 0

            pagination_complete = (
                advertised_total is not None
                and (len(results) >= advertised_total or offset >= advertised_total)
            )
            final_status = (
                SourceStatus.VERIFIED_EMPTY if advertised_total == 0 and not results
                else SourceStatus.VERIFIED_COMPLETE if (pagination_complete and details_complete)
                else SourceStatus.PARTIAL
            )
            return SourceResult(
                jobs=results,
                status=final_status,
                advertised_count=advertised_total,
                raw_listing_count=raw_count,
                unique_listing_count=len(results),
                pages_requested=pages_requested,
                pages_succeeded=pages_succeeded,
                details_requested=details_requested,
                details_succeeded=details_succeeded,
                details_failed=details_failed,
                pagination_complete=pagination_complete,
                details_complete=details_complete,
            )
        except (httpx.HTTPError, OSError, ValueError, TypeError, KeyError) as e:
            return SourceResult(
                jobs=results,
                status=SourceStatus.PARTIAL if results else SourceStatus.FAILED,
                advertised_count=advertised_total,
                raw_listing_count=raw_count,
                unique_listing_count=len(results),
                pages_requested=pages_requested,
                pages_succeeded=pages_succeeded,
                pagination_complete=False,
                error_code=type(e).__name__,
                error_message=str(e),
            )
