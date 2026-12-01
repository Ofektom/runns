"""Streamed backup: no temp files, failed dumps never leave an object, retention pruning."""

from __future__ import annotations

import gzip
import io
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core.config import get_settings
from app.ops import backup


class FakeS3:
    """Records what upload_fileobj reads; behaves like boto3 in aborting on a read error."""

    def __init__(self, objects: dict[str, datetime] | None = None) -> None:
        self.uploaded: dict[str, bytes] = {}
        self.objects = dict(objects or {})
        self.deleted: list[str] = []

    def upload_fileobj(self, fileobj: Any, bucket: str, key: str, **_: Any) -> None:
        buf = io.BytesIO()
        while chunk := fileobj.read(1024 * 64):
            buf.write(chunk)
        self.uploaded[key] = buf.getvalue()  # only reached if every read succeeded

    def get_paginator(self, _: str) -> FakeS3:
        return self

    def paginate(self, **_: Any) -> list[dict[str, Any]]:
        return [{"Contents": [{"Key": k, "LastModified": t} for k, t in self.objects.items()]}]

    def delete_objects(self, Bucket: str, Delete: dict[str, Any]) -> None:
        for obj in Delete["Objects"]:
            self.deleted.append(obj["Key"])
            self.objects.pop(obj["Key"], None)


@pytest.fixture
def fake_dump(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(backup, "dump_command", lambda url: ["nice", "-n", "10", "printf", "PGDMP-fake-dump"])


@pytest.mark.usefixtures("fake_dump")
def test_backup_streams_gzip_without_temp_files(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    # Any attempt to create a temp file fails the test.
    import tempfile

    def no_temp(*a: Any, **k: Any) -> Any:
        raise AssertionError("backup must not write temp files")

    monkeypatch.setattr(tempfile, "NamedTemporaryFile", no_temp)
    monkeypatch.setattr(tempfile, "TemporaryFile", no_temp)
    monkeypatch.setattr(tempfile, "mkstemp", no_temp)

    from structlog.testing import capture_logs

    s3 = FakeS3()
    with capture_logs() as logs:
        result = backup.run_backup(get_settings(), s3)  # type: ignore[arg-type]
    finished = next(e for e in logs if e["event"] == "backup_finished")
    assert {"peak_rss_mb", "children_peak_rss_mb", "cpu_seconds_used", "children_cpu_seconds_used"} <= finished.keys()
    assert result.key.startswith("backups/runns-")
    assert result.key.endswith(".dump.gz")
    assert gzip.decompress(s3.uploaded[result.key]) == b"PGDMP-fake-dump"
    assert result.size_bytes == len(s3.uploaded[result.key])


def test_failed_dump_uploads_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        backup, "dump_command", lambda url: ["nice", "-n", "10", "sh", "-c", "printf partial; echo boom >&2; exit 3"]
    )
    s3 = FakeS3()
    with pytest.raises(backup.BackupError, match="exited 3"):
        backup.run_backup(get_settings(), s3)  # type: ignore[arg-type]
    assert s3.uploaded == {}


def test_prune_keeps_recent_backups() -> None:
    now = datetime.now(UTC)
    s3 = FakeS3(
        {
            "backups/old.dump.gz": now - timedelta(days=15),
            "backups/edge.dump.gz": now - timedelta(days=13),
            "backups/new.dump.gz": now - timedelta(hours=1),
        }
    )
    assert backup.prune_backups(get_settings(), s3, now) == 1  # type: ignore[arg-type]
    assert s3.deleted == ["backups/old.dump.gz"]


def test_latest_backup_key() -> None:
    now = datetime.now(UTC)
    s3 = FakeS3({"backups/a.dump.gz": now - timedelta(days=2), "backups/b.dump.gz": now})
    assert backup.latest_backup_key(get_settings(), s3) == "backups/b.dump.gz"  # type: ignore[arg-type]
    assert backup.latest_backup_key(get_settings(), FakeS3()) is None  # type: ignore[arg-type]


def test_dump_command_is_niced_custom_format() -> None:
    cmd = backup.dump_command("postgresql://u:p@h:5432/d")
    assert cmd[:4] == ["nice", "-n", "10", "pg_dump"]
    assert "--format=custom" in cmd
    assert "--no-owner" in cmd


def test_process_stats_report_memory_and_cpu(tmp_path: Any) -> None:
    from app.ops import procstats

    stats = procstats.snapshot()
    assert (stats["peak_rss_mb"] or 0) > 0
    assert (stats["cpu_seconds"] or 0) >= 0
    status = tmp_path / "status"
    status.write_text("Name:\tpython\nVmRSS:\t  204800 kB\n")
    assert procstats.current_rss_bytes(status) == 200 * 1024 * 1024
    assert procstats.current_rss_bytes(tmp_path / "missing") is None
    assert procstats.cpu_delta(
        {"cpu_seconds": 1.0, "children_cpu_seconds": 0.5}, {"cpu_seconds": 3.5, "children_cpu_seconds": 2.0}
    ) == {"cpu_seconds_used": 2.5, "children_cpu_seconds_used": 1.5}
