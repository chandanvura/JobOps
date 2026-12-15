import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from engine import cli


def _write_dummy_shards(shards_dir: Path, count: int) -> None:
    shards_dir.mkdir(parents=True, exist_ok=True)
    for i in range(count):
        (shards_dir / f"shard-{i}.json").write_text(
            json.dumps({"summary": {"shard": i}, "jobs": []}),
            encoding="utf-8",
        )


def test_finalize_shards_exits_zero_when_exported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shards_dir = tmp_path / "shards"
    _write_dummy_shards(shards_dir, 2)
    output_path = tmp_path / "jobs.json"

    mock_db = MagicMock()
    mock_db.save_processed_jobs.return_value = 0
    mock_db.export_with_lkg_guard.return_value = {
        "status": "exported",
        "exported_jobs": 100,
    }

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "engine.cli",
            "finalize-shards",
            "--shards-dir",
            str(shards_dir),
            "--expected-shards",
            "2",
            "--output",
            str(output_path),
        ],
    )
    with patch("engine.cli.JobDatabase", return_value=mock_db):
        cli.main()


def test_finalize_shards_exits_one_when_blocked_by_lkg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shards_dir = tmp_path / "shards"
    _write_dummy_shards(shards_dir, 2)
    output_path = tmp_path / "jobs.json"

    mock_db = MagicMock()
    mock_db.save_processed_jobs.return_value = 0
    mock_db.export_with_lkg_guard.return_value = {
        "status": "blocked_lkg_guard",
        "exported_jobs": 0,
    }

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "engine.cli",
            "finalize-shards",
            "--shards-dir",
            str(shards_dir),
            "--expected-shards",
            "2",
            "--output",
            str(output_path),
        ],
    )
    with patch("engine.cli.JobDatabase", return_value=mock_db):
        with pytest.raises(SystemExit) as exc_info:
            cli.main()
        assert exc_info.value.code == 1
