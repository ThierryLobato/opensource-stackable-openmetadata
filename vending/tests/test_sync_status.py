import subprocess

from vend import sync_status

SECOND = 1_000_000_000


def round_at(finished: int, took: int = 10, error: BaseException | None = None) -> dict:
    return sync_status.record((finished - took) * SECOND, finished * SECOND, 120, error)


def test_a_round_without_failures_is_relied_on() -> None:
    assert sync_status.verdict(round_at(1000), 1100 * SECOND) == ""


def test_no_record_is_not_a_good_round() -> None:
    assert "no round" in sync_status.verdict(None, 0)
    assert "no round" in sync_status.verdict({}, 0)


def test_a_failed_round_says_what_failed() -> None:
    last = round_at(1000, error=RuntimeError("failed this round: sales"))
    assert sync_status.verdict(last, 1001 * SECOND) == (
        "the last round failed: RuntimeError: failed this round: sales"
    )


def test_a_round_that_did_not_come_is_noticed() -> None:
    last = round_at(1000, took=10)
    assert sync_status.verdict(last, (1000 + 260) * SECOND) == ""
    assert "finished 261s ago" in sync_status.verdict(last, (1000 + 261) * SECOND)


def test_a_slow_round_gets_the_time_it_takes() -> None:
    last = round_at(1000, took=100)
    assert sync_status.verdict(last, (1000 + 430) * SECOND) == ""


def test_a_command_line_is_not_kept() -> None:
    error = subprocess.CalledProcessError(
        1, ["airflow", "connections", "import", "/tmp/x/connections.json"], stderr="secret"
    )
    kept = sync_status.record(0, 1, 120, error)["failed"]
    assert kept == "airflow: exited with 1"


def test_a_long_reason_is_cut() -> None:
    kept = sync_status.record(0, 1, 120, RuntimeError("x" * 2000))["failed"]
    assert len(kept) == sync_status.REASON_LENGTH
