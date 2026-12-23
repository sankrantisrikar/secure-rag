"""Where and with what a result was produced."""
from __future__ import annotations

import os
import platform
import subprocess
from datetime import datetime, timezone
from importlib.metadata import version


def _command(*args: str) -> str | None:
    try:
        return subprocess.run(args, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def run_info() -> dict:
    changes = _command("git", "status", "--porcelain", "--", "rag", "evals/*.py", "corpus")
    return {
        "date_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "commit": _command("git", "rev-parse", "--short", "HEAD"),
        "uncommitted_code_changes": None if changes is None else bool(changes),
        "machine": _command("sysctl", "-n", "machdep.cpu.brand_string") or platform.processor() or platform.machine(),
        "system": platform.platform(), "cpus": os.cpu_count(), "load_average": [round(x, 2) for x in os.getloadavg()],
        "python": platform.python_version(),
        "packages": {p: version(p) for p in ("numpy", "scipy", "scikit-learn", "rank-bm25", "fastapi")},
    }
