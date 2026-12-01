"""Process memory and CPU, logged by the app itself.

Render's free plan shows no memory or CPU metrics, so the API logs its own: at startup,
at daily maintenance (idle) and at the end of each backup. `children_*` covers finished
subprocesses (pg_dump and gzip during a backup).
"""

from __future__ import annotations

import resource
import sys
from pathlib import Path

MIB = 1024 * 1024


def _maxrss_bytes(who: int) -> int:
    # ru_maxrss is in bytes on macOS and KiB on Linux.
    raw = resource.getrusage(who).ru_maxrss
    return raw if sys.platform == "darwin" else raw * 1024


def current_rss_bytes(status: Path = Path("/proc/self/status")) -> int | None:
    """Resident memory right now (Linux only; None elsewhere)."""
    try:
        for line in status.read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def snapshot() -> dict[str, float | None]:
    me = resource.getrusage(resource.RUSAGE_SELF)
    kids = resource.getrusage(resource.RUSAGE_CHILDREN)
    rss = current_rss_bytes()
    return {
        "rss_mb": round(rss / MIB, 1) if rss is not None else None,
        "peak_rss_mb": round(_maxrss_bytes(resource.RUSAGE_SELF) / MIB, 1),
        "children_peak_rss_mb": round(_maxrss_bytes(resource.RUSAGE_CHILDREN) / MIB, 1),
        "cpu_seconds": round(me.ru_utime + me.ru_stime, 2),
        "children_cpu_seconds": round(kids.ru_utime + kids.ru_stime, 2),
    }


def cpu_delta(before: dict[str, float | None], after: dict[str, float | None]) -> dict[str, float]:
    """CPU seconds spent between two snapshots, by the process and by its children."""
    return {
        f"{key}_used": round(float(after[key] or 0) - float(before[key] or 0), 2)
        for key in ("cpu_seconds", "children_cpu_seconds")
    }
