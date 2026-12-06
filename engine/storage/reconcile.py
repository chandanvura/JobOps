from engine.adapters.base import SourceStatus
from engine.storage.db import JobDatabase


def reconcile_source_snapshot(
    db: JobDatabase,
    company_id: str,
    seen_external_ids: set[str],
    source_status: str,
) -> dict[str, int]:
    """
    Safely reconciles active jobs for a company.
    Only deactivates missing jobs when source_status is VERIFIED_COMPLETE or VERIFIED_EMPTY.
    Never deactivates on PARTIAL, RATE_LIMITED, BLOCKED, SCHEMA_CHANGED, or FAILED.
    """
    if source_status not in (SourceStatus.VERIFIED_COMPLETE, SourceStatus.VERIFIED_EMPTY):
        return {"deactivated": 0, "skipped_unsafe": 1}

    with db._get_conn() as conn:
        rows = conn.execute(
            "SELECT id, external_id FROM jobs WHERE company_id = ? AND is_active = 1",
            (company_id,),
        ).fetchall()
        missing_ids = [r["id"] for r in rows if r["external_id"] not in seen_external_ids]
        if missing_ids:
            placeholders = ",".join("?" for _ in missing_ids)
            conn.execute(
                f"UPDATE jobs SET is_active = 0 WHERE id IN ({placeholders})",
                missing_ids,
            )
    return {"deactivated": len(missing_ids), "skipped_unsafe": 0}
