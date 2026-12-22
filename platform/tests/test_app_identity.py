"""How the app logs a person in, and that it queries as that person."""

import base64
import json
from types import ModuleType

import pytest
import requests
from platform_doubles import Page, Stopped


def a_token(username: str) -> str:
    claims = base64.urlsafe_b64encode(json.dumps({"preferred_username": username}).encode())
    return f"header.{claims.decode().rstrip('=')}.signature"


@pytest.fixture
def page(app_identity: ModuleType) -> Page:
    return app_identity.st


@pytest.fixture
def exchanged(app_identity: ModuleType, monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Every form the app sends to the token endpoint, answered with fresh tokens."""
    forms: list[dict] = []

    def tokens(**form: str) -> dict:
        forms.append(form)
        return {"access_token": "new", "refresh_token": "r", "expires_at": 10**12}

    monkeypatch.setattr(app_identity, "_tokens", tokens)
    return forms


def test_a_state_the_app_issued_is_its_own_for_ten_minutes(
    app_identity: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = app_identity._new_state()
    assert app_identity._state_is_ours(state)
    now = app_identity.time.time()
    monkeypatch.setattr(app_identity.time, "time", lambda: now + 599)
    assert app_identity._state_is_ours(state)
    monkeypatch.setattr(app_identity.time, "time", lambda: now + 601)
    assert not app_identity._state_is_ours(state)


def test_a_state_that_was_changed_or_made_elsewhere_is_refused(
    app_identity: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    issued, nonce, signature = app_identity._new_state().split(".")
    refused = [
        "",
        "not-a-state",
        f"{issued}.{nonce}",
        f"{issued}.{nonce}.{'0' * len(signature)}",
        f"{int(issued) + 1}.{nonce}.{signature}",
        f"{issued}.other.{signature}",
    ]
    for state in refused:
        assert not app_identity._state_is_ours(state), state
    ours = app_identity._new_state()
    monkeypatch.setattr(app_identity, "SECRET", "the secret of another app")
    assert not app_identity._state_is_ours(ours)


def test_someone_without_tokens_gets_a_link_to_log_in_and_nothing_else(
    app_identity: ModuleType, page: Page, exchanged: list[dict]
) -> None:
    with pytest.raises(Stopped):
        app_identity.access_token()
    assert exchanged == []
    assert "tokens" not in page.session_state
    [link] = [shown for shown in page.shown if "href" in shown]
    query = dict(requests.utils.urlparse(link.split('"')[1])._asdict())["query"]
    sent = dict(pair.split("=", 1) for pair in query.split("&"))
    assert link.split('"')[1].startswith(
        "http://localhost:9082/realms/platform/protocol/openid-connect/auth?"
    )
    assert sent["client_id"] == "dashboard"
    assert requests.utils.unquote(sent["redirect_uri"]) == "http://localhost:8501"
    assert sent["response_type"] == "code"
    assert app_identity._state_is_ours(sent["state"])


def test_a_code_that_comes_with_a_state_that_is_not_ours_is_not_exchanged(
    app_identity: ModuleType, page: Page, exchanged: list[dict]
) -> None:
    page.query_params.update(code="c", state="1.x.y")
    with pytest.raises(Stopped):
        app_identity.access_token()
    assert exchanged == []
    page.query_params.pop("state")
    with pytest.raises(Stopped):
        app_identity.access_token()
    assert exchanged == []


def test_a_code_that_comes_with_our_state_becomes_the_tokens_of_the_person(
    app_identity: ModuleType, page: Page, exchanged: list[dict]
) -> None:
    page.query_params.update(code="c", state=app_identity._new_state())
    assert app_identity.access_token() == "new"
    assert exchanged == [
        {"grant_type": "authorization_code", "code": "c", "redirect_uri": "http://localhost:8501"}
    ]
    assert page.query_params == {}
    assert page.session_state["tokens"]["access_token"] == "new"
    assert app_identity.access_token() == "new"
    assert len(exchanged) == 1


def test_tokens_that_ran_out_are_refreshed_and_a_refusal_means_logging_in_again(
    app_identity: ModuleType, page: Page, exchanged: list[dict], monkeypatch: pytest.MonkeyPatch
) -> None:
    page.session_state["tokens"] = {"access_token": "old", "refresh_token": "r0", "expires_at": 0}
    assert app_identity.access_token() == "new"
    assert exchanged == [{"grant_type": "refresh_token", "refresh_token": "r0"}]

    def refused(**_: str) -> dict:
        raise requests.HTTPError("400")

    page.session_state["tokens"] = {"access_token": "old", "refresh_token": "r0", "expires_at": 0}
    monkeypatch.setattr(app_identity, "_tokens", refused)
    with pytest.raises(Stopped):
        app_identity.access_token()
    assert "tokens" not in page.session_state


def test_logging_out_drops_the_tokens(app_identity: ModuleType, page: Page) -> None:
    page.session_state["tokens"] = {"access_token": "a"}
    app_identity.logout()
    app_identity.logout()
    assert page.session_state == {}


def test_a_query_runs_as_the_person_in_the_token_and_not_as_the_app(
    app_identity: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in {"TRINO_HOST": "trino", "TRINO_PORT": "8443", "TRINO_CA": "/ca.crt"}.items():
        monkeypatch.setenv(name, value)
    made: dict = {}

    class Cursor:
        description = [("store",), ("revenue",)]

        def execute(self, sql: str) -> None:
            made["sql"] = sql

        def fetchall(self) -> list[tuple]:
            return [("north", 10)]

    class Connection:
        def cursor(self) -> Cursor:
            return Cursor()

    def connect(**how: object) -> Connection:
        made.update(how)
        return Connection()

    monkeypatch.setattr(app_identity.trino.dbapi, "connect", connect, raising=False)
    monkeypatch.setattr(
        app_identity.trino.auth, "JWTAuthentication", lambda token: ("jwt", token), raising=False
    )
    token = a_token("anna")
    assert app_identity.username(token) == "anna"
    rows, columns = app_identity.query(token, "SELECT 1")
    assert (rows, columns) == ([("north", 10)], ["store", "revenue"])
    assert made["user"] == "anna"
    assert made["auth"] == ("jwt", token)
    assert made["http_scheme"] == "https"
    assert made["verify"] == "/ca.crt"
    assert made["sql"] == "SELECT 1"
