"""Nightly database backup: `pg_dump -Fc | gzip` streamed straight to R2.

Nothing is written to disk (the host's filesystem is ephemeral; only /tmp is scratch). The dump
is read from the gzip pipe in 8 MB parts with one upload thread, so the extra memory is
about 8–16 MB plus the two niced subprocesses. If pg_dump or gzip fails, reading the
stream raises at EOF, so boto3 aborts the multipart upload instead of completing a
truncated object.

This is synchronous; the job runs it with asyncio.to_thread.
"""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import IO, TYPE_CHECKING, Any

import structlog

from app.core.config import Settings, get_settings
from app.core.storage import s3_client
from app.ops import procstats

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

log = structlog.get_logger(__name__)

BACKUP_PREFIX = "backups/"
PART_SIZE = 8 * 1024 * 1024


class BackupError(RuntimeError):
    pass


@dataclass(frozen=True)
class BackupResult:
    key: str
    size_bytes: int
    seconds: float
    pruned: int


def _name(proc: subprocess.Popen[bytes]) -> str:
    raw: list[Any] = list(proc.args) if isinstance(proc.args, (list, tuple)) else [proc.args]
    args = [os.fsdecode(a) for a in raw]
    if args and args[0] == "nice" and len(args) > 3:
        return args[3]
    return args[0] if args else "process"


class CheckedStream:
    """A read-only stream over the gzip pipe that fails at EOF if any process failed."""

    def __init__(self, raw: IO[bytes], processes: list[subprocess.Popen[bytes]]) -> None:
        self._raw = raw
        self._processes = processes
        self.bytes_read = 0

    def read(self, size: int = -1) -> bytes:
        data = self._raw.read(size)
        if data:
            self.bytes_read += len(data)
            return data
        self._check()
        return b""

    def _check(self) -> None:
        failures: list[str] = []
        for proc in self._processes:
            code = proc.wait()
            if code != 0:
                err = proc.stderr.read().decode(errors="replace").strip() if proc.stderr else ""
                failures.append(f"{_name(proc)} exited {code}: {err[-500:]}")
        if failures:
            raise BackupError("; ".join(failures))


def dump_command(database_url: str) -> list[str]:
    # procrastinate's tables live in `public`, so one schema covers the whole app.
    return [
        "nice",
        "-n",
        "10",
        "pg_dump",
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        "--schema=public",
        f"--dbname={database_url}",
    ]


def backup_key(now: datetime | None = None) -> str:
    moment = now or datetime.now(UTC)
    return f"{BACKUP_PREFIX}runns-{moment:%Y%m%d-%H%M%S}.dump.gz"


def stream_backup(settings: Settings, client: S3Client, key: str) -> int:
    from boto3.s3.transfer import TransferConfig

    dump = subprocess.Popen(dump_command(settings.jobs_database_url), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert dump.stdout is not None
    gz = subprocess.Popen(
        ["nice", "-n", "10", "gzip", "-6"], stdin=dump.stdout, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    dump.stdout.close()  # gzip owns the read end now; pg_dump gets SIGPIPE if gzip dies
    assert gz.stdout is not None
    stream = CheckedStream(gz.stdout, [dump, gz])
    try:
        client.upload_fileobj(
            stream,  # type: ignore[arg-type]
            settings.s3_bucket_backups,
            key,
            ExtraArgs={"ContentType": "application/gzip"},
            Config=TransferConfig(
                multipart_threshold=PART_SIZE,
                multipart_chunksize=PART_SIZE,
                max_concurrency=1,
                use_threads=False,
            ),
        )
    except BaseException:
        for proc in (dump, gz):
            if proc.poll() is None:
                proc.kill()
        raise
    return stream.bytes_read


def prune_backups(settings: Settings, client: S3Client, now: datetime | None = None) -> int:
    cutoff = (now or datetime.now(UTC)) - timedelta(days=settings.backup_retention_days)
    deleted = 0
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=settings.s3_bucket_backups, Prefix=BACKUP_PREFIX):
        old = [{"Key": o["Key"]} for o in page.get("Contents", []) if o["LastModified"] < cutoff]
        if old:
            client.delete_objects(Bucket=settings.s3_bucket_backups, Delete={"Objects": old, "Quiet": True})  # type: ignore[typeddict-item]
            deleted += len(old)
    return deleted


def run_backup(settings: Settings | None = None, client: S3Client | None = None) -> BackupResult:
    s = settings or get_settings()
    c = client or s3_client(s)
    key = backup_key()
    started = time.monotonic()
    before = procstats.snapshot()
    log.info("backup_started", key=key, **before)
    size = stream_backup(s, c, key)
    pruned = prune_backups(s, c)
    result = BackupResult(key=key, size_bytes=size, seconds=round(time.monotonic() - started, 2), pruned=pruned)
    after = procstats.snapshot()
    log.info(
        "backup_finished",
        key=key,
        size_bytes=size,
        seconds=result.seconds,
        pruned=pruned,
        **after,
        **procstats.cpu_delta(before, after),
    )
    return result


def latest_backup_key(settings: Settings | None = None, client: S3Client | None = None) -> str | None:
    s = settings or get_settings()
    c = client or s3_client(s)
    latest: tuple[datetime, str] | None = None
    paginator = c.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=s.s3_bucket_backups, Prefix=BACKUP_PREFIX):
        for obj in page.get("Contents", []):
            if latest is None or obj["LastModified"] > latest[0]:
                latest = (obj["LastModified"], obj["Key"])
    return latest[1] if latest else None
