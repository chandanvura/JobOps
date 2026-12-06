import hashlib
import json
import logging
import re

import httpx

from engine.adapters.base import BaseATS, SourceResult, SourceStatus
from engine.dedup.freshness import parse_datetime
from engine.models import Company, RawJob

logger = logging.getLogger("JobOpsCustom")


class CustomAdapter(BaseATS):
    """
    Crawls custom career pages, auto-detects embedded ATS providers,
    or extracts JSON-LD JobPosting schema.
    """
    provider_name = "custom"

    async def fetch_jobs(self, company: Company, client: httpx.AsyncClient) -> list[RawJob]:
        if not company.careers_url:
            return []

        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }

        try:
            response = await client.get(company.careers_url, headers=headers, timeout=20.0, follow_redirects=True)
            if response.status_code == 200:
                html = response.text
            else:
                html = ""
        except (httpx.HTTPError, OSError):
            html = ""

        if not html:
            try:
                from curl_cffi.requests import AsyncSession as CurlAsyncSession
                async with CurlAsyncSession(impersonate="chrome124", verify=True, timeout=20) as c_session:
                    c_resp = await c_session.get(company.careers_url, allow_redirects=True)
                    if c_resp.status_code == 200:
                        html = c_resp.text
            except (ImportError, OSError):
                return []

        if not html:
            return []

        # 1. Check for embedded Greenhouse
        gh_match = re.search(r"boards(?:\.greenhouse\.io|-api\.greenhouse\.io/v1/boards)/([A-Za-z0-9_-]+)", html)
        if gh_match:
            token = gh_match.group(1)
            from engine.adapters.greenhouse import GreenhouseAdapter
            sub_comp = company.model_copy(update={"ats_identifier": token})
            return await GreenhouseAdapter().fetch_jobs(sub_comp, client)

        # 2. Check for embedded Lever
        lever_match = re.search(r"jobs\.lever\.co/([A-Za-z0-9_-]+)", html)
        if lever_match:
            token = lever_match.group(1)
            from engine.adapters.lever import LeverAdapter
            sub_comp = company.model_copy(update={"ats_identifier": token})
            return await LeverAdapter().fetch_jobs(sub_comp, client)

        # 3. Check for embedded Ashby
        ashby_match = re.search(r"jobs\.ashbyhq\.com/([A-Za-z0-9_-]+)", html)
        if ashby_match:
            token = ashby_match.group(1)
            from engine.adapters.ashby import AshbyAdapter
            sub_comp = company.model_copy(update={"ats_identifier": token})
            return await AshbyAdapter().fetch_jobs(sub_comp, client)

        # 4. Check for JSON-LD JobPosting schemas (supports arrays, @graph, @type lists, multi-location)
        results: list[RawJob] = []
        json_ld_blocks = re.findall(
            r'<script[^>]*type=[\'"]application/ld\+json[\'"][^>]*>(.*?)</script>',
            html,
            re.DOTALL | re.IGNORECASE,
        )

        for block in json_ld_blocks:
            try:
                data = json.loads(block.strip())
                raw_items = data if isinstance(data, list) else [data]
                items: list[dict] = []
                for entry in raw_items:
                    if isinstance(entry, dict) and isinstance(entry.get("@graph"), list):
                        items.extend(g for g in entry["@graph"] if isinstance(g, dict))
                    elif isinstance(entry, dict):
                        items.append(entry)

                for item in items:
                    item_type = item.get("@type")
                    is_job_posting = (
                        item_type == "JobPosting"
                        or (isinstance(item_type, list) and "JobPosting" in item_type)
                    )
                    if not is_job_posting:
                        continue

                    title = str(item.get("title", "")).strip()
                    if not title:
                        continue

                    job_url = str(item.get("url") or "").strip()
                    ident_val = (
                        item.get("identifier", {}).get("value")
                        if isinstance(item.get("identifier"), dict)
                        else item.get("identifier")
                    )
                    if ident_val:
                        job_id = str(ident_val).strip()
                    elif job_url:
                        job_id = hashlib.sha256(job_url.encode("utf-8")).hexdigest()[:16]
                    else:
                        continue  # Never use job title as unique ID

                    raw_desc = str(item.get("description", ""))
                    clean_desc = self.clean_html(raw_desc)
                    posted_at = parse_datetime(item.get("datePosted"))

                    loc_raw = item.get("jobLocation")
                    loc_list = loc_raw if isinstance(loc_raw, list) else ([loc_raw] if loc_raw else [])
                    loc_parts: list[str] = []
                    for loc in loc_list:
                        if isinstance(loc, dict):
                            address = loc.get("address", {}) if isinstance(loc.get("address"), dict) else {}
                            part = address.get("addressLocality") or address.get("addressRegion") or address.get("addressCountry") or ""
                            if part:
                                loc_parts.append(str(part).strip())
                    loc_str = "; ".join(dict.fromkeys(loc_parts))

                    results.append(
                            RawJob(
                                external_id=job_id,
                                company_id=company.id,
                                company_name=company.name,
                                ats_provider=self.provider_name,
                                title=title,
                                job_url=job_url or company.careers_url,
                                location_raw=loc_str,
                                description_text=clean_desc,
                                description_html=raw_desc,
                                posted_at=posted_at,
                            )
                        )
            except (json.JSONDecodeError, ValueError, TypeError, KeyError) as e:
                logger.debug(f"Skipping malformed custom JSON-LD block for {company.name}: {e}")
                continue

        return results

    async def fetch_source(self, company: Company, client: httpx.AsyncClient) -> SourceResult:
        if not company.careers_url:
            return SourceResult(status=SourceStatus.UNSUPPORTED, pagination_complete=False, error_code="NO_CAREERS_URL")
        jobs = await self.fetch_jobs(company, client)
        return SourceResult(
            jobs=jobs,
            status=SourceStatus.VERIFIED_COMPLETE if jobs else SourceStatus.VERIFIED_EMPTY,
            raw_listing_count=len(jobs),
            unique_listing_count=len({j.external_id for j in jobs}),
            pages_requested=1,
            pages_succeeded=1,
        )
