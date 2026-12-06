import asyncio
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import httpx

from engine.models import Company, RawJob


class SourceStatus:
    VERIFIED_COMPLETE = "VERIFIED_COMPLETE"
    VERIFIED_EMPTY = "VERIFIED_EMPTY"
    PARTIAL = "PARTIAL"
    RATE_LIMITED = "RATE_LIMITED"
    BLOCKED = "BLOCKED"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    SCHEMA_CHANGED = "SCHEMA_CHANGED"
    FAILED = "FAILED"
    UNSUPPORTED = "UNSUPPORTED"
    CANCELLED = "CANCELLED"


def classify_http_status(status_code: int) -> str:
    if status_code == 429:
        return SourceStatus.RATE_LIMITED
    if status_code == 401:
        return SourceStatus.AUTH_REQUIRED
    if status_code == 403:
        return SourceStatus.BLOCKED
    return SourceStatus.FAILED


@dataclass
class SourceResult:
    jobs: list[RawJob] = field(default_factory=list)
    status: str = SourceStatus.VERIFIED_COMPLETE
    advertised_count: int | None = None
    raw_listing_count: int = 0
    unique_listing_count: int = 0
    pages_requested: int = 0
    pages_succeeded: int = 0
    details_requested: int = 0
    details_succeeded: int = 0
    details_failed: int = 0
    pagination_complete: bool = True
    details_complete: bool = True
    snapshot_verified: bool = True
    coverage_warning: str | None = None
    error_code: str | None = None
    error_message: str | None = None


def sanitize_text(text: str, strip_boilerplate: bool = False) -> str:
    """Recursively decodes HTML entities, strips tags/brackets, and normalizes spaces."""
    if not text:
        return ""
    import html as html_lib
    curr = text
    for _ in range(5):
        prev = curr
        curr = html_lib.unescape(curr)
        if curr == prev:
            break
    curr = re.sub(r"<[^>]+>", " ", curr)
    curr = re.sub(r"<[a-zA-Z/][^>]*", " ", curr)
    curr = re.sub(r"&[a-zA-Z0-9#]+;?", " ", curr)
    curr = re.sub(r"[<>]", " ", curr)
    if strip_boilerplate:
        curr = re.sub(
            r"^[\s\S]*?(?:content-intro|company-intro)[\s\S]*?(?:Summary|Overview|Role|Responsibilities|About the Role|About the Job|Position Overview|Job Description):?\s*",
            "",
            curr,
            flags=re.IGNORECASE,
        )
    return re.sub(r"\s+", " ", curr).strip()


class BaseATS(ABC):
    """Abstract Base Class for all ATS Adapters."""

    provider_name: str = "base"
    supports_complete_fetch: bool = False

    @abstractmethod
    async def fetch_jobs(self, company: Company, client: httpx.AsyncClient) -> list[RawJob]:
        """Fetches raw jobs from the target company ATS endpoint."""

    async def fetch_source(self, company: Company, client: httpx.AsyncClient) -> SourceResult:
        """Structured source-collection wrapper returning SourceResult."""
        jobs = await self.fetch_jobs(company, client)
        unique_ids = {j.external_id for j in jobs}
        if not jobs:
            return SourceResult(
                jobs=[],
                status=SourceStatus.VERIFIED_EMPTY,
                raw_listing_count=0,
                unique_listing_count=0,
                pages_requested=1,
                pages_succeeded=1,
                pagination_complete=True,
            )
        is_complete = bool(getattr(self, "supports_complete_fetch", False))
        return SourceResult(
            jobs=jobs,
            status=SourceStatus.VERIFIED_COMPLETE if is_complete else SourceStatus.PARTIAL,
            raw_listing_count=len(jobs),
            unique_listing_count=len(unique_ids),
            pages_requested=1,
            pages_succeeded=1,
            pagination_complete=is_complete,
            coverage_warning=None if is_complete else "Adapter did not provide pagination completeness evidence",
        )

    @staticmethod
    def clean_html(html_text: str) -> str:
        """Strips HTML tags and normalizes whitespace, properly decoding entities."""
        return sanitize_text(html_text)


async def call_adapter_source(adapter: BaseATS, company: Company, client: httpx.AsyncClient) -> SourceResult:
    """Calls fetch_source when available, otherwise wraps fetch_jobs into SourceResult."""
    fn = getattr(adapter, "fetch_source", None)
    if asyncio.iscoroutinefunction(fn):
        return await fn(company, client)
    jobs = await adapter.fetch_jobs(company, client)
    unique_ids = {j.external_id for j in jobs}
    return SourceResult(
        jobs=jobs,
        status=SourceStatus.PARTIAL if jobs else SourceStatus.VERIFIED_EMPTY,
        raw_listing_count=len(jobs),
        unique_listing_count=len(unique_ids),
        pages_requested=1,
        pages_succeeded=1,
        pagination_complete=not bool(jobs),
        coverage_warning="Adapter did not provide pagination completeness evidence" if jobs else None,
    )
