"""What the access sync says to ClickHouse: whose user, which rights, and what it takes away."""

from types import ModuleType

import pytest
from conftest import load

LANDING_KEY = {"login": "key", "password": "se'cret", "extra": '{"session_token": "token"}'}


class Server:
    """Answers the lookups and remembers every statement."""

    def __init__(self) -> None:
        self.said: list[str] = []
        self.tables = [["sales__gold", "orders"]]
        self.users = [["domain_sales"], ["test_sales"], ["domain_finance"], ["trino_reader"]]
        self.rights: list[list[str]] = []
        self.strays: list[list[str]] = []

    def run(self, statement: str) -> list[list[str]]:
        if "engine != 'MergeTree'" in statement:
            return self.strays
        if "system.tables" in statement:
            return self.tables
        if "system.grants" in statement:
            return self.rights
        if "system.users" in statement:
            return self.users
        self.said.append(statement)
        return []

    def grants(self, user: str) -> set[str]:
        return {s for s in self.said if s.startswith("GRANT") and user in s.split(" TO ")[1]}


@pytest.fixture
def access(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    return load(
        "access/clickhouse_access.py",
        monkeypatch,
        CLICKHOUSE_ROLE_KEY="k",
        S3_ENDPOINT="http://s3:9000",
        LANDING_BUCKET="landing",
    )


@pytest.fixture
def server(access: ModuleType, monkeypatch: pytest.MonkeyPatch) -> Server:
    server = Server()
    monkeypatch.setattr(access, "run", server.run)
    return server


def test_a_domain_works_in_its_own_databases_and_its_test_reads_gold(
    access: ModuleType, server: Server
) -> None:
    access.domain_users("sales", LANDING_KEY)
    stored = access.connections("sales")
    assert {name: c["login"] for name, c in stored.items()} == {
        "clickhouse_sales": "domain_sales",
        "test_sales__clickhouse": "test_sales",
    }
    assert len({c["password"] for c in stored.values()}) == 2
    on = {s.split(" ON ")[1].split(" TO ")[0] for s in server.grants("domain_sales")}
    layers = {f"sales__{layer}.*" for layer in ("bronze", "silver", "gold")}
    assert on == layers | {"landing_sales", "S3", "*.*", "MergeTree"}
    assert server.grants("test_sales") == {"GRANT SELECT ON sales__gold.* TO test_sales"}
    assert server.grants("trino_reader") == {"GRANT SELECT ON sales__gold.* TO trino_reader"}
    assert all("SHOW ON" in s for s in server.grants("catalog_reader"))
    assert not any("GRANT OPTION" in s for s in server.said)


def test_trino_does_not_read_what_is_no_plain_table_and_the_round_fails(
    access: ModuleType, server: Server
) -> None:
    server.strays = [["sales__gold", "a`b"]]
    assert access.close_strays() == ["sales__gold.a`b"]
    assert server.said == ["REVOKE SELECT ON sales__gold.`a\\`b` FROM trino_reader"]
    access.domain_users("sales", LANDING_KEY)
    access.domain_users("finance", LANDING_KEY)
    given = server.grants("trino_reader")
    assert given == {"GRANT SELECT ON finance__gold.* TO trino_reader"}, "not given back"


def test_the_landing_key_is_renewed_and_quoted(access: ModuleType, server: Server) -> None:
    access.domain_users("sales", LANDING_KEY)
    renewed = next(s for s in server.said if s.startswith("ALTER NAMED COLLECTION"))
    assert "url = 'http://s3:9000/landing/sales/'" in renewed
    assert r"'se\'cret'" in renewed, "a quote in a key does not end the text"


def test_only_a_domain_that_is_gone_loses_its_login(access: ModuleType, server: Server) -> None:
    access.retire_users({"sales"})
    assert [s for s in server.said if s.startswith("ALTER USER")] == [
        "ALTER USER domain_finance HOST NAME 'none.invalid'"
    ]
    assert "DROP NAMED COLLECTION IF EXISTS landing_finance" in server.said


def test_a_table_is_shared_once_and_a_right_nobody_wants_is_taken(
    access: ModuleType, server: Server
) -> None:
    server.rights = [
        ["sales__gold", "", "test_sales"],
        ["sales__gold", "", "domain_gone"],
    ]
    wanted = {
        ("sales__gold", "orders", "domain_finance"),
        ("sales__gold", "not_built_yet", "domain_finance"),
    }
    failed = access.share_tables(wanted, withdraw=True)
    assert server.said == [
        "REVOKE ALL ON sales__gold.* FROM `domain_gone`",
        "GRANT SELECT ON sales__gold.`orders` TO `domain_finance`",
    ]
    assert failed == ["sales__gold.*"], "a right that is still there after the revoke is reported"


def test_an_error_does_not_quote_the_statement(
    access: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Refused:
        ok = False
        status_code = 500
        headers = {"X-ClickHouse-Exception-Code": "516"}
        text = "syntax error near 'hunter2'"

    monkeypatch.setenv("CLICKHOUSE_ADMIN_PASSWORD", "x")
    monkeypatch.setattr(access.requests, "post", lambda *_, **__: Refused())
    with pytest.raises(RuntimeError) as error:
        access.run("ALTER USER domain_sales IDENTIFIED WITH sha256_password BY 'hunter2'")
    assert str(error.value) == "clickhouse: ALTER USER domain_sales failed with code 516"
