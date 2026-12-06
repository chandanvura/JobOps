from dataclasses import dataclass

import httpx

from engine.adapters.base import (
    BaseATS,
    SourceResult,
    SourceStatus,
    call_adapter_source,
)
from engine.models import Company, RawJob


class PermissionStatus:
    AUTHORIZED = "AUTHORIZED"
    PUBLIC_ACCESS_REVIEWED = "PUBLIC_ACCESS_REVIEWED"
    EMPLOYER_APPROVED = "EMPLOYER_APPROVED"
    LICENSED_PARTNER = "LICENSED_PARTNER"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    NOT_PERMITTED = "NOT_PERMITTED"

    PERMITTED = frozenset({
        AUTHORIZED,
        PUBLIC_ACCESS_REVIEWED,
        EMPLOYER_APPROVED,
        LICENSED_PARTNER,
    })


@dataclass
class SourceRecord:
    company_id: str
    source_id: str
    source_type: str
    provider: str
    source_url: str
    employer_careers_url: str = ""
    endpoint_url: str = ""
    permission_status: str = PermissionStatus.REVIEW_REQUIRED
    source_dependency_group: str = "default"


class MultiSourceOrchestrator:
    """Selects permitted discovery routes and falls back only across independent sources."""

    def __init__(self, adapters: dict[str, BaseATS]) -> None:
        self.adapters = adapters

    async def collect(
        self,
        company: Company,
        sources: list[SourceRecord],
        client: httpx.AsyncClient,
    ) -> SourceResult:
        eligible = [s for s in sources if s.permission_status in PermissionStatus.PERMITTED]
        if not eligible:
            return SourceResult(
                status=SourceStatus.UNSUPPORTED,
                pagination_complete=False,
                error_code="NO_PERMITTED_SOURCES",
                error_message="All configured sources require review or are not permitted",
            )

        blocked_groups: set[str] = set()
        merged_jobs: list[RawJob] = []
        seen_ids: set[str] = set()
        last_result: SourceResult | None = None
        any_incomplete = False
        any_complete = False
        pages_req = 0
        pages_ok = 0

        for src in eligible:
            if src.source_dependency_group in blocked_groups:
                any_incomplete = True
                continue

            adapter = self.adapters.get(src.provider)
            if not adapter:
                any_incomplete = True
                continue

            scoped_company = company.model_copy(
                update={
                    "ats_provider": src.provider,
                    "careers_url": src.source_url or company.careers_url,
                }
            )
            result = await call_adapter_source(adapter, scoped_company, client)
            last_result = result
            pages_req += result.pages_requested
            pages_ok += result.pages_succeeded

            for job in result.jobs:
                if job.external_id not in seen_ids:
                    seen_ids.add(job.external_id)
                    merged_jobs.append(job)

            if result.status in (SourceStatus.VERIFIED_COMPLETE, SourceStatus.VERIFIED_EMPTY):
                any_complete = True
            else:
                any_incomplete = True

            if result.status in (SourceStatus.RATE_LIMITED, SourceStatus.BLOCKED):
                blocked_groups.add(src.source_dependency_group)

        if merged_jobs:
            final_status = SourceStatus.PARTIAL if any_incomplete else SourceStatus.VERIFIED_COMPLETE
            return SourceResult(
                jobs=merged_jobs,
                status=final_status,
                raw_listing_count=len(merged_jobs),
                unique_listing_count=len(merged_jobs),
                pages_requested=pages_req,
                pages_succeeded=pages_ok,
                pagination_complete=not any_incomplete,
                coverage_warning="Combined inventory includes partial or failed sources" if any_incomplete else None,
            )

        if any_complete and not any_incomplete:
            return SourceResult(
                jobs=[],
                status=SourceStatus.VERIFIED_EMPTY,
                pages_requested=pages_req,
                pages_succeeded=pages_ok,
                pagination_complete=True,
            )

        return last_result or SourceResult(
            status=SourceStatus.FAILED,
            pagination_complete=False,
            error_code="ALL_SOURCES_FAILED",
        )
