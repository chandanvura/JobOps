import argparse
import asyncio
import json
import sys
from pathlib import Path

from engine.adapters.registry import get_adapter
from engine.collector import JobCollector
from engine.models import Company
from engine.storage.db import JobDatabase


def main():
    parser = argparse.ArgumentParser(description="JobOps CLI - Engineering Job Intelligence Platform")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Command: run
    run_parser = subparsers.add_parser("run", help="Run ingestion pipeline")
    run_parser.add_argument("--all-time", action="store_true", help="Include jobs older than 24 hours")
    run_parser.add_argument("--concurrency", type=int, default=5, help="Concurrent workers")
    run_parser.add_argument("--shard-index", type=int, default=0, help="Deterministic shard index (0-based)")
    run_parser.add_argument("--shard-count", type=int, default=1, help="Total deterministic shards")
    run_parser.add_argument("--shard-output", default="", help="Optional JSON path to write shard summary artifact")

    # Command: finalize-shards
    fin_parser = subparsers.add_parser("finalize-shards", help="Validate all expected shard artifacts and finalize export")
    fin_parser.add_argument("--shards-dir", required=True, help="Directory containing shard-<index>.json files")
    fin_parser.add_argument("--expected-shards", type=int, required=True, help="Expected shard count")
    fin_parser.add_argument("--output", default="web/public/jobs.json", help="Output catalog path")
    fin_parser.add_argument("--force", action="store_true", help="Bypass LKG drop guard")

    # Command: serve
    serve_parser = subparsers.add_parser("serve", help="Run public & candidate JobOps API server")
    serve_parser.add_argument("--host", default="127.0.0.1", help="Bind host")
    serve_parser.add_argument("--port", type=int, default=8000, help="Bind port")

    # Command: test-adapter
    test_parser = subparsers.add_parser("test-adapter", help="Test an ATS adapter for a single company")
    test_parser.add_argument("provider", help="ATS provider (greenhouse, lever, ashby, smartrecruiters, workday, recruitee, bamboohr)")
    test_parser.add_argument("identifier", help="ATS identifier/slug")
    test_parser.add_argument("--name", default="TestCompany", help="Company Name")

    # Command: stats
    subparsers.add_parser("stats", help="Display catalog statistics")

    # Command: export
    export_parser = subparsers.add_parser("export", help="Export active jobs to JSON file for frontend/API")
    export_parser.add_argument("--output", default="data/jobs.json", help="Output file path")
    export_parser.add_argument("--limit", type=int, default=0, help="Maximum number of active jobs to export (0 = unlimited)")
    export_parser.add_argument("--max-age-days", type=int, default=None, help="Deactivate jobs older than N days (defaults to JOBOPS_MAX_AGE_DAYS or 14)")
    export_parser.add_argument("--force", action="store_true", help="Bypass Last-Known-Good >25%% drop safety guard")

    # Command: reap
    reap_parser = subparsers.add_parser("reap", help="Probe oldest active job URLs and deactivate 404/410 dead listings")
    reap_parser.add_argument("--sample", type=int, default=120, help="Number of oldest active URLs to verify")
    reap_parser.add_argument("--concurrency", type=int, default=15, help="Concurrent HTTP probes")

    # Command: playbook
    playbook_parser = subparsers.add_parser("playbook", help="Manage and run autonomous zero-cost operational playbooks")
    playbook_sub = playbook_parser.add_subparsers(dest="action", required=True)

    # playbook list
    playbook_sub.add_parser("list", help="List all registered operational playbooks")

    # playbook diagnose
    playbook_sub.add_parser("diagnose", help="Diagnose current system and data health against known issues")

    # playbook resolve
    resolve_parser = playbook_sub.add_parser("resolve", help="Auto-resolve identified issues using playbooks")
    resolve_parser.add_argument("--id", help="Specific playbook ID to resolve (e.g. PB-001)")
    resolve_parser.add_argument("--auto", action="store_true", help="Auto-resolve all diagnosed issues")

    # Command: health
    health_parser = subparsers.add_parser("health", help="Execute real HTTP health checks on employer career portals")
    health_parser.add_argument("--concurrency", type=int, default=10, help="Concurrent HTTP workers")
    health_parser.add_argument("--limit", type=int, default=None, help="Limit number of companies to probe")
    health_parser.add_argument("--output", default="web/public/companies.json", help="Path to write updated companies JSON")
    health_parser.add_argument("--validate-only", action="store_true", help="Only validate dataset schema and exit")

    args = parser.parse_args()

    if args.command == "run":
        db = JobDatabase(auto_seed=False) if args.shard_output else None
        collector = JobCollector(db=db)
        results = asyncio.run(
            collector.run(
                strict_24h=not args.all_time,
                concurrency=args.concurrency,
                shard_index=args.shard_index,
                shard_count=args.shard_count,
            )
        )
        print("\n--- INGESTION SUMMARY ---")
        print(json.dumps(results, indent=2))
        if args.shard_output:
            shard_path = Path(args.shard_output)
            shard_path.parent.mkdir(parents=True, exist_ok=True)
            shard_jobs = collector.db.get_filtered_jobs(limit=0)
            shard_payload = {
                "shard_index": args.shard_index,
                "shard_count": args.shard_count,
                "summary": results,
                "jobs": shard_jobs,
            }
            shard_path.write_text(json.dumps(shard_payload, indent=2, default=str), encoding="utf-8")

    elif args.command == "finalize-shards":
        from datetime import datetime

        from engine.models import ProcessedJob, RoleCategory, WorkMode

        shards_dir = Path(args.shards_dir)
        missing = [
            i for i in range(args.expected_shards)
            if not (shards_dir / f"shard-{i}.json").exists()
        ]
        if missing:
            print(f"ERROR: Missing expected shard artifacts: {missing}. Aborting finalization.")
            sys.exit(1)

        db = JobDatabase()
        merged_models: list[ProcessedJob] = []
        shard_summaries = []
        for i in range(args.expected_shards):
            payload = json.loads((shards_dir / f"shard-{i}.json").read_text(encoding="utf-8"))
            shard_summaries.append(payload.get("summary", {}))
            for j in payload.get("jobs", []):
                try:
                    merged_models.append(
                        ProcessedJob(
                            id=j["id"],
                            external_id=j["external_id"],
                            company_id=j["company_id"],
                            company_name=j["company_name"],
                            ats_provider=j["ats_provider"],
                            title=j["title"],
                            job_url=j["job_url"],
                            role_category=RoleCategory(j.get("role_category", "software_general")),
                            role_label=j.get("role_label", "Software Engineering"),
                            location_raw=j.get("location_raw", ""),
                            city=j.get("city", "Other-India"),
                            work_mode=WorkMode(j.get("work_mode", "unknown")),
                            is_india=bool(j.get("is_india", True)),
                            min_years=j.get("min_years"),
                            max_years=j.get("max_years"),
                            experience_level=j.get("experience_level", "Any Experience"),
                            skills=j.get("skills", []) if isinstance(j.get("skills"), list) else json.loads(j.get("skills") or "[]"),
                            posted_at=datetime.fromisoformat(j["posted_at"]) if j.get("posted_at") else None,
                            age_hours=j.get("age_hours"),
                            is_fresh_24h=bool(j.get("is_fresh_24h", False)),
                            first_seen_at=datetime.fromisoformat(j["first_seen_at"]) if j.get("first_seen_at") else datetime.now(),
                            last_seen_at=datetime.fromisoformat(j["last_seen_at"]) if j.get("last_seen_at") else datetime.now(),
                            summary=j.get("summary", ""),
                        )
                    )
                except (KeyError, ValueError, TypeError):
                    continue

        inserted = db.save_processed_jobs(merged_models)
        db.refresh_freshness_and_prune()
        res = db.export_with_lkg_guard(output_path=Path(args.output), force=args.force)
        print(json.dumps({"shards_verified": len(shard_summaries), "merged_jobs": len(merged_models), "inserted": inserted, "export": res}, indent=2))
        if res.get("status") != "exported":
            sys.exit(1)

    elif args.command == "serve":
        from engine.api.server import run_api_server
        print(f"Starting JobOps API server on http://{args.host}:{args.port}")
        run_api_server(host=args.host, port=args.port)

    elif args.command == "test-adapter":
        adapter = get_adapter(args.provider)
        if not adapter:
            print(f"Error: Unknown adapter '{args.provider}'")
            return

        company = Company(
            id="test-co",
            name=args.name,
            ats_provider=args.provider,
            ats_identifier=args.identifier,
        )

        async def run_test():
            import httpx
            async with httpx.AsyncClient(timeout=20.0) as client:
                res = await adapter.fetch_source(company, client)
                jobs = res.jobs
                print(
                    json.dumps(
                        {
                            "company": args.name,
                            "provider": args.provider,
                            "status": res.status,
                            "advertised_count": res.advertised_count,
                            "raw_listing_count": res.raw_listing_count,
                            "unique_listing_count": res.unique_listing_count,
                            "pages_requested": res.pages_requested,
                            "pages_succeeded": res.pages_succeeded,
                            "details_requested": res.details_requested,
                            "details_succeeded": res.details_succeeded,
                            "pagination_complete": res.pagination_complete,
                            "error_code": res.error_code,
                        },
                        indent=2,
                    )
                )
                for j in jobs[:5]:
                    print(f" - [{j.external_id}] {j.title} | {j.location_raw} | {j.posted_at}")

        asyncio.run(run_test())

    elif args.command == "stats":
        db = JobDatabase()
        stats = db.get_stats()
        print("\n--- JOBOPS CATALOG STATS ---")
        print(json.dumps(stats, indent=2))

    elif args.command == "export":
        db = JobDatabase()
        export_limit = args.limit if args.limit and args.limit > 0 else None
        out_path = Path(args.output)
        res = db.export_with_lkg_guard(
            output_path=out_path,
            limit=export_limit,
            max_age_days=args.max_age_days,
            force=args.force,
        )
        if res["status"] == "aborted_lkg":
            print(f"ERROR: {res['reason']}", file=sys.stderr)
            sys.exit(1)
        print(f"Exported {res['exported_jobs']} active jobs to {out_path.resolve()} (telemetry updated)")

    elif args.command == "reap":
        from engine.health import CompanyHealthChecker
        db = JobDatabase()
        checker = CompanyHealthChecker(timeout_seconds=8.0)
        res = asyncio.run(checker.reap_dead_jobs(db, sample=args.sample, concurrency=args.concurrency))
        print(json.dumps({"command": "reap", **res}, indent=2))

    elif args.command == "playbook":
        from engine.playbooks.resolver import PlaybookResolver
        resolver = PlaybookResolver()

        if args.action == "list":
            playbooks = resolver.list_playbooks()
            print("\n=== JOBOPS OPERATIONAL PLAYBOOKS (100% FREE & AUTONOMOUS) ===")
            for pb in playbooks:
                print(f"[{pb['id']}] {pb['name']} ({pb['severity'].upper()}) - Auto-Resolvable: {pb['auto_resolvable']}")
                print(f"   Category: {pb['category']}")
                print(f"   Description: {pb['description']}")
                print("   Symptoms:")
                for sym in pb['trigger_symptoms']:
                    print(f"     * {sym}")
                print()

        elif args.action == "diagnose":
            issues = resolver.diagnose()
            print("\n=== PLAYBOOK SYSTEM HEALTH DIAGNOSIS ===")
            if not issues:
                print("All systems healthy. No known playbook symptoms detected! (100% HEALTHY)")
            else:
                print(f"Detected {len(issues)} actionable issue(s):")
                for iss in issues:
                    d = iss.to_dict()
                    print(f"- [{d['playbook_id']}] {d['playbook_name']}: {d['symptom']}")
                    print(f"  Details: {d['details']}")
                print("\nRun 'python -m engine.cli playbook resolve --auto' to execute zero-cost auto-remediation.")

        elif args.action == "resolve":
            print("\n=== EXECUTING AUTONOMOUS PLAYBOOK RESOLUTION ===")
            if args.id:
                pb_id = args.id.upper()
                if pb_id == "PB-001":
                    res = resolver.resolve_pb001()
                elif pb_id == "PB-002":
                    res = resolver.resolve_pb002()
                elif pb_id == "PB-003":
                    res = resolver.resolve_pb003()
                elif pb_id == "PB-004":
                    res = resolver.resolve_pb004()
                elif pb_id == "PB-005":
                    res = resolver.resolve_pb005()
                elif pb_id == "PB-006":
                    res = resolver.resolve_pb006()
                elif pb_id == "PB-008":
                    res = resolver.resolve_pb008()
                else:
                    print(f"Unknown or manual playbook ID: {pb_id}")
                    return
                print(json.dumps(res, indent=2))
            else:
                summary = resolver.resolve_all()
                print(json.dumps(summary, indent=2))
                if summary.get("system_health") == "100% HEALTHY":
                    print("\nAll diagnosed issues successfully healed! Zero operational downtime, $0.00 spent.")

    elif args.command == "health":
        from engine.health import CompanyHealthChecker, validate_companies_dataset
        with open("registry/companies.json", "r", encoding="utf-8") as f:
            companies = json.load(f)

        validation = validate_companies_dataset(companies)
        print("\n=== COMPANY DATASET VALIDATION REPORT ===")
        print(json.dumps(validation, indent=2))

        if args.validate_only:
            return

        target_count = args.limit if args.limit else len(companies)
        print(f"\nProbing real HTTP health for {target_count} company portals (concurrency={args.concurrency})...")
        checker = CompanyHealthChecker()
        updated = asyncio.run(checker.run_checks(companies, concurrency=args.concurrency, limit=args.limit))

        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(updated, f, indent=2)

        post_val = validate_companies_dataset(updated)
        print(f"\nSaved updated health telemetry to {out_path.resolve()}")
        print("Updated health status distribution:", post_val["status_distribution"])


if __name__ == "__main__":
    main()
