"""What the bootstrap lets the catalog sync's bot do, and where its token goes."""

import json
import os
from pathlib import Path
from types import ModuleType

import pytest


@pytest.fixture
def sent(bootstrap: ModuleType, monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    """Every call the bootstrap makes, answered as OpenMetadata would."""
    calls: list[tuple] = []
    answers = {
        "/policies": {"fullyQualifiedName": "PlatformSyncPolicy"},
        "/roles/name/PlatformSyncRole": {"id": "role-1"},
        "/users": {"id": "user-1"},
        "/users/generateToken/user-1": {"JWTToken": "the-bot-token"},
    }

    def call(path: str, token: str | None = None, body: object = None, method: str | None = None):  # noqa: ANN202
        calls.append((method or "GET", path, body))
        return answers.get(path, {})

    monkeypatch.setattr(bootstrap, "call", call)
    return calls


def body(sent: list[tuple], path: str) -> dict:
    [found] = [body for _method, to, body in sent if to == path]
    return found


def test_the_bot_may_maintain_what_the_sync_writes_and_nothing_on_who_may_do_what(
    bootstrap: ModuleType, sent: list[tuple]
) -> None:
    assert bootstrap.sync_bot_token("admin") == "the-bot-token"
    maintain, remove = body(sent, "/policies")["rules"]
    assert {rule["effect"] for rule in (maintain, remove)} == {"allow"}
    assert not {"user", "role", "policy", "bot", "All"} & set(maintain["resources"])
    assert not {"Delete", "All", "EditUsers", "EditRole"} & set(maintain["operations"])
    assert remove["operations"] == ["Delete"]
    assert set(remove["resources"]) == {
        "database",
        "databaseSchema",
        "table",
        "storedProcedure",
        "metric",
    }


def test_the_bot_holds_that_one_role_and_a_token_that_ends(
    bootstrap: ModuleType, sent: list[tuple]
) -> None:
    bootstrap.sync_bot_token("admin")
    assert body(sent, "/roles")["policies"] == ["PlatformSyncPolicy"]
    user = body(sent, "/users")
    assert user["isBot"] is True
    assert user["roles"] == ["role-1"]
    assert "isAdmin" not in user
    assert user["authenticationMechanism"]["config"]["JWTTokenExpiry"] == "30"
    assert ("PUT", "/users/generateToken/user-1", {"JWTTokenExpiry": "30"}) in sent


def test_the_token_reaches_airflow_in_a_file_and_never_on_a_command_line(
    bootstrap: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict = {}

    def run(command: list[str], **_: object) -> None:
        file = Path(command[3])
        seen.update(command=command, held=json.loads(file.read_text()), mode=file.stat().st_mode)

    monkeypatch.setattr(bootstrap.subprocess, "run", run)
    bootstrap.store("the-bot-token")
    assert seen["command"][:3] == ["airflow", "connections", "import"]
    assert "the-bot-token" not in " ".join(seen["command"])
    assert seen["held"]["openmetadata"]["password"] == "the-bot-token"  # pragma: allowlist secret
    assert not Path(seen["command"][3]).exists()
    if os.name == "posix":
        assert seen["mode"] & 0o077 == 0


def test_a_former_service_that_is_already_gone_is_no_error_and_another_refusal_is(
    bootstrap: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    def gone(path: str, *_: object, **__: object) -> None:
        raise RuntimeError(f"DELETE {path}: 404 not found")

    monkeypatch.setattr(bootstrap, "call", gone)
    bootstrap.remove_former_services("admin")

    def refused(path: str, *_: object, **__: object) -> None:
        raise RuntimeError(f"DELETE {path}: 403 forbidden")

    monkeypatch.setattr(bootstrap, "call", refused)
    with pytest.raises(RuntimeError, match="403"):
        bootstrap.remove_former_services("admin")
