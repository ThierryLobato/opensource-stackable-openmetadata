"""What a round of the access sync leaves behind, and how to read it."""

import subprocess
from typing import Any

# Where the sync keeps its two records: on Kubernetes the names of ConfigMaps, in the
# policy engine the documents under `access_sync`.
LAST_ROUND = "access-sync-last-round"
LAST_SUCCESS = "access-sync-last-success"
REASON_LENGTH = 500


def reason(error: BaseException) -> str:
    """Why a round failed, as it may be kept: a command line can carry what it was given."""
    if isinstance(error, subprocess.CalledProcessError):
        command = error.cmd if isinstance(error.cmd, str) else " ".join(map(str, error.cmd[:2]))
        return f"{command.split()[0]}: exited with {error.returncode}"
    return f"{type(error).__name__}: {error}"[:REASON_LENGTH]


def record(
    started_ns: int, finished_ns: int, round_seconds: int, error: BaseException | None
) -> dict[str, Any]:
    return {
        "started_ns": started_ns,
        "finished_ns": finished_ns,
        "round_seconds": round_seconds,
        "failed": reason(error) if error else "",
    }


def verdict(last: dict[str, Any] | None, now_ns: int) -> str:
    """Empty when the last round is one to rely on, else what is wrong with it."""
    if not last:
        return "no round of the access sync has been recorded"
    if last["failed"]:
        return f"the last round failed: {last['failed']}"
    # A round that did not come: by now the next one would have finished twice over.
    took = last["finished_ns"] - last["started_ns"]
    allowed = 2 * (last["round_seconds"] * 1_000_000_000 + took)
    late = now_ns - last["finished_ns"]
    if late > allowed:
        return (
            f"the last round finished {late / 1e9:.0f}s ago, "
            f"every {last['round_seconds']}s is expected"
        )
    return ""
