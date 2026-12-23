"""What the access sync gives and takes away, against a catalog that only exists here."""

from types import ModuleType

import pytest
from platform_doubles import FakeCatalog

SALES = {"id": "u-sales", "username": "service-account-svc-sales"}
ANNA = {"id": "p-anna", "username": "anna"}


@pytest.fixture
def catalog() -> FakeCatalog:
    return FakeCatalog()


def sync_sales(sync: ModuleType, catalog: FakeCatalog, groups: dict, roles: list[str]) -> None:
    sync.sync_lake_domain(catalog, catalog.WAREHOUSE, groups, "sales", roles)


def test_an_owner_gets_every_right_in_every_layer_and_a_consumer_none(
    access_sync: ModuleType, catalog: FakeCatalog
) -> None:
    groups = {"domain-sales-owner": [SALES], "domain-sales-consumer": [ANNA]}
    sync_sales(access_sync, catalog, groups, ["owner", "consumer"])
    for layer in ("bronze", "silver", "gold"):
        namespace = catalog.namespaces[f"sales__{layer}"]
        assert catalog.held("namespace", namespace, role="r-domain-sales-owner") == {
            "describe",
            "select",
            "create",
            "modify",
        }
        assert catalog.held("namespace", namespace, role="r-domain-sales-consumer") == set()


def test_a_right_from_an_earlier_version_of_the_rules_is_withdrawn(
    access_sync: ModuleType, catalog: FakeCatalog
) -> None:
    groups = {"domain-sales-consumer": [ANNA]}
    sync_sales(access_sync, catalog, groups, ["consumer"])
    gold = catalog.namespaces["sales__gold"]
    path = f"/management/v1/permissions/namespace/{gold}/assignments"
    catalog.call("POST", path, {"writes": [{"type": "select", "role": "r-domain-sales-consumer"}]})
    sync_sales(access_sync, catalog, groups, ["consumer"])
    assert catalog.held("namespace", gold, role="r-domain-sales-consumer") == set()


def test_only_a_service_account_becomes_a_member_and_one_that_left_goes(
    access_sync: ModuleType, catalog: FakeCatalog
) -> None:
    former = {"id": "u-former", "username": "service-account-svc-former"}
    sync_sales(access_sync, catalog, {"domain-sales-owner": [SALES, ANNA, former]}, ["owner"])
    assert catalog.held("role", "r-domain-sales-owner") == {"assignee"}
    members = {
        one["user"]
        for found in catalog.assignments.values()
        for one in found
        if one["type"] == "assignee"
    }
    assert members == {"oidc~u-sales", "oidc~u-former"}
    sync_sales(access_sync, catalog, {"domain-sales-owner": [SALES, ANNA]}, ["owner"])
    assert catalog.held("role", "r-domain-sales-owner", user="oidc~u-former") == set()
    assert catalog.held("role", "r-domain-sales-owner", user="oidc~u-sales") == {"assignee"}
    assert "oidc~p-anna" not in catalog.users


def test_a_second_round_writes_no_right_anew(access_sync: ModuleType, catalog: FakeCatalog) -> None:
    groups = {"domain-sales-owner": [SALES]}
    sync_sales(access_sync, catalog, groups, ["owner"])
    before = {path: list(found) for path, found in catalog.assignments.items()}
    sync_sales(access_sync, catalog, groups, ["owner"])
    assert catalog.assignments == before


def test_a_table_is_read_directly_by_exactly_the_pipelines_that_may(
    access_sync: ModuleType, catalog: FakeCatalog
) -> None:
    table = catalog.table("sales__gold", "menu__dim_products")
    share = access_sync.share_lake_table
    share(
        catalog, catalog.WAREHOUSE, "sales__gold", "menu__dim_products", {"oidc~a", "oidc~b"}, True
    )
    assert catalog.held("table", table, user="oidc~a") == {"describe", "select"}
    share(catalog, catalog.WAREHOUSE, "sales__gold", "menu__dim_products", {"oidc~b"}, True)
    assert catalog.held("table", table, user="oidc~a") == set()
    assert catalog.held("table", table, user="oidc~b") == {"describe", "select"}


def test_nothing_is_taken_from_a_table_in_a_round_that_does_not_withdraw(
    access_sync: ModuleType, catalog: FakeCatalog
) -> None:
    table = catalog.table("sales__gold", "menu__dim_products")
    share = access_sync.share_lake_table
    share(catalog, catalog.WAREHOUSE, "sales__gold", "menu__dim_products", {"oidc~a"}, True)
    share(catalog, catalog.WAREHOUSE, "sales__gold", "menu__dim_products", {"oidc~b"}, False)
    assert catalog.held("table", table, user="oidc~a") == {"describe", "select"}
    assert catalog.held("table", table, user="oidc~b") == {"describe", "select"}


def test_a_right_on_a_table_that_someone_else_gave_is_left_alone(
    access_sync: ModuleType, catalog: FakeCatalog
) -> None:
    table = catalog.table("sales__gold", "menu__dim_products")
    path = f"/management/v1/permissions/warehouse/{catalog.WAREHOUSE}/table/{table}/assignments"
    catalog.call("POST", path, {"writes": [{"type": "ownership", "user": "oidc~maker"}]})
    catalog.call("POST", path, {"writes": [{"type": "select", "role": "r-some-role"}]})
    access_sync.share_lake_table(
        catalog, catalog.WAREHOUSE, "sales__gold", "menu__dim_products", set(), True
    )
    assert catalog.held("table", table, user="oidc~maker") == {"ownership"}
    assert catalog.held("table", table, role="r-some-role") == {"select"}


def test_a_table_that_is_not_there_is_passed_over(
    access_sync: ModuleType, catalog: FakeCatalog
) -> None:
    catalog.namespaces["sales__gold"] = "n-sales__gold"
    access_sync.share_lake_table(
        catalog, catalog.WAREHOUSE, "sales__gold", "gone", {"oidc~a"}, True
    )
    assert catalog.writes == []


def test_every_gold_table_is_looked_at_and_no_other(
    access_sync: ModuleType, catalog: FakeCatalog
) -> None:
    catalog.table("sales__gold", "orders__fct_orders")
    catalog.table("sales__gold", "orders__fct_orders__dbt_tmp")
    catalog.table("sales__silver", "orders__orders")
    catalog.table("finance__gold", "prices__dim_prices")
    assert sorted(access_sync.lake_gold_tables(catalog, catalog.WAREHOUSE)) == [
        ("finance__gold", "prices__dim_prices"),
        ("sales__gold", "orders__fct_orders"),
    ]


def test_a_table_that_fails_does_not_stop_the_others(
    access_sync: ModuleType, catalog: FakeCatalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog.table("sales__gold", "a")
    catalog.table("sales__gold", "b")
    seen = []

    def share(*arguments: object) -> None:
        table = arguments[3]
        seen.append(table)
        if table == "a":
            raise RuntimeError("catalog said no")

    monkeypatch.setattr(access_sync, "share_lake_table", share)
    assert access_sync.share_lake_tables(catalog, catalog.WAREHOUSE, {}, True) == ["sales__gold.a"]
    assert seen == ["a", "b"]


@pytest.mark.parametrize(
    ("in_catalog", "in_idp", "gone"),
    [
        (4, 2, False),
        (4, 1, True),
        (6, 2, True),
        (3, 0, False),
        (4, 4, False),
    ],
)
def test_the_brake_on_withdrawing_everything_at_once(
    access_sync: ModuleType, in_catalog: int, in_idp: int, gone: bool
) -> None:
    names = [f"domain-d{i}-owner" for i in range(in_catalog)]
    roles = {name: f"r-{name}" for name in names} | {"not-a-domain-role": "r-x"}
    groups = {name: [] for name in names[:in_idp]}
    assert access_sync.most_domains_gone(groups, roles) is gone


def test_the_contract_test_reads_gold_and_nothing_else(
    access_sync: ModuleType, catalog: FakeCatalog
) -> None:
    tester = {"id": "u-test", "username": "service-account-svc-sales-test"}
    groups = {"domain-sales-owner": [SALES], "domain-sales-tester": [tester]}
    sync_sales(access_sync, catalog, groups, ["owner", "tester"])
    held = {
        layer: catalog.held(
            "namespace", catalog.namespaces[f"sales__{layer}"], role="r-domain-sales-tester"
        )
        for layer in ("bronze", "silver", "gold")
    }
    assert held == {"bronze": set(), "silver": set(), "gold": {"describe", "select"}}
    assert catalog.held("role", "r-domain-sales-tester", user="oidc~u-test")


def test_a_domain_is_a_group_named_as_one(access_sync: ModuleType) -> None:
    groups = {
        "domain-sales-owner": [],
        "domain-sales-consumer": [],
        "domain-finance-owner": [],
        "domain-sales-tester": [],
        "domain-sales-store_id-all": [],
        "domain-left_over-tester": [],
        "platform-reader-metadata": [],
    }
    assert access_sync.domains(groups) == {
        "sales": ["owner", "consumer", "tester"],
        "finance": ["owner"],
    }


def test_small_names(access_sync: ModuleType) -> None:
    sql = access_sync.sql
    assert access_sync.grantee("public") == sql.SQL("PUBLIC")
    assert access_sync.grantee("domain_sales") == sql.Identifier("domain_sales")


class Round:
    """One round of main with everything outside the catalog replaced, and what it did."""

    def __init__(
        self, sync: ModuleType, monkeypatch: pytest.MonkeyPatch, catalog: FakeCatalog
    ) -> None:
        self.sync, self.catalog = sync, catalog
        self.groups: dict[str, list[dict[str, str]]] = {}
        # What does not answer in this round: a domain in the lake, or a whole store.
        self.failing: set[str] = set()
        self.reached: list[tuple[str, str]] = []
        self.kept_connections = {"domain_gone", "landing_gone_writer", "someone_elses"}
        self.stored: dict[str, dict[str, str]] = {}
        self.retired: list[set[str]] = []
        self.retired_users: list[set[str]] = []
        self.deleted: list[str] = []
        self.withdraw_seen: list[bool] = []
        self.lake_seen: list[str | None] = []
        monkeypatch.setenv("OIDC_PLATFORM_ADMIN_SECRET", "x")
        for name in ("WAREHOUSE_CATALOG_PASSWORD", "WAREHOUSE_ROLE_KEY"):
            monkeypatch.setenv(name, "x")
        for name in ("CLICKHOUSE_CATALOG_PASSWORD", "CLICKHOUSE_ROLE_KEY"):
            monkeypatch.setenv(name, "x")
        monkeypatch.delenv("SYNC_ALLOW_MASS_WITHDRAWAL", raising=False)
        monkeypatch.setattr(sync, "token", lambda *_: "t")
        monkeypatch.setattr(sync, "Api", lambda base, _bearer: catalog if "8181" in base else None)
        monkeypatch.setattr(sync, "memberships", self.memberships)
        monkeypatch.setattr(sync, "load_policy_data", lambda _groups: None)
        monkeypatch.setattr(sync, "ensure_warehouse", self.ensure_warehouse)
        monkeypatch.setattr(sync, "identity", lambda *_, **__: None)
        monkeypatch.setattr(sync, "artifacts_key", lambda _domain: {"login": "k"})
        monkeypatch.setattr(sync, "landing_key", lambda _domain, _kind: {"login": "k"})
        monkeypatch.setattr(sync, "sync_lake_domain", self.sync_lake_domain)
        monkeypatch.setattr(sync, "warehouse_role", self.warehouse_role)
        monkeypatch.setattr(sync.clickhouse_access, "domain_users", self.domain_users)
        monkeypatch.setattr(sync, "share_tables", self.share_tables)
        monkeypatch.setattr(sync, "retire_warehouse_roles", self.retired.append)
        monkeypatch.setattr(sync.clickhouse_access, "retire_users", self.retired_users.append)
        monkeypatch.setattr(sync.clickhouse_access, "ensure_readers", self.ensure_readers)
        monkeypatch.setattr(sync, "ensure_airflow_roles", lambda _domains: None)
        monkeypatch.setattr(sync, "store_connections", self.store_connections)
        monkeypatch.setattr(sync, "stored_connections", lambda: set(self.kept_connections))
        monkeypatch.setattr(
            sync.subprocess, "run", lambda command, **_: self.deleted.append(command[-1])
        )

    def memberships(self, _keycloak: None) -> dict[str, list[dict[str, str]]]:
        self.reached.clear()
        return self.groups

    def reach(self, store: str, domain: str = "") -> None:
        if {store, domain} & self.failing:
            raise RuntimeError(f"the {store} did not answer")
        self.reached.append((store, domain))

    def ensure_warehouse(self, _catalog: FakeCatalog) -> str:
        self.reach("lake")
        return self.catalog.WAREHOUSE

    def sync_lake_domain(self, *arguments: object) -> None:
        self.reach("lake", arguments[3])

    def warehouse_role(self, _domain: str) -> None:
        self.reach("warehouse")

    def ensure_readers(self) -> None:
        self.reach("clickhouse")

    def domain_users(self, _domain: str, _key: dict[str, str]) -> None:
        self.reach("clickhouse")

    def store_connections(self, connections: dict[str, dict[str, str]]) -> None:
        assert self.reached == [], "the keys are stored before any store is asked anything"
        self.stored.update(connections)

    def share_tables(self, *arguments: object) -> list[str]:
        self.lake_seen.append(arguments[1])
        withdraw = arguments[3]
        self.withdraw_seen.append(withdraw)
        return []


@pytest.fixture
def a_round(
    access_sync: ModuleType, monkeypatch: pytest.MonkeyPatch, catalog: FakeCatalog
) -> Round:
    found = Round(access_sync, monkeypatch, catalog)
    found.groups = {"domain-sales-owner": [SALES], "domain-finance-owner": []}
    return found


def test_a_round_takes_away_what_no_longer_follows_from_the_identity_provider(
    access_sync: ModuleType, a_round: Round, catalog: FakeCatalog
) -> None:
    catalog.roles = {"domain-gone-owner": "r-gone", "domain-sales-owner": "r-sales", "other": "r-o"}
    access_sync.main()
    assert set(catalog.roles) == {"domain-sales-owner", "other"}
    assert a_round.retired == a_round.retired_users == [{"sales", "finance"}]
    assert sorted(a_round.deleted) == ["domain_gone", "landing_gone_writer"]
    assert {"landing_sales_writer", "landing_finance_writer", "catalog_warehouse"} <= set(
        a_round.stored
    )


def test_a_domain_that_fails_does_not_stop_the_others_and_the_round_fails(
    access_sync: ModuleType, a_round: Round
) -> None:
    a_round.failing = {"finance"}
    with pytest.raises(RuntimeError, match="failed this round: finance in the lake"):
        access_sync.main()
    assert ("lake", "sales") in a_round.reached


def test_a_domain_without_keys_does_not_stop_the_others(
    access_sync: ModuleType, a_round: Round, monkeypatch: pytest.MonkeyPatch
) -> None:
    def landing_key(domain: str, _kind: str) -> dict[str, str]:
        if domain == "finance":
            raise RuntimeError("no key")
        return {"login": "k"}

    monkeypatch.setattr(access_sync, "landing_key", landing_key)
    with pytest.raises(RuntimeError, match="failed this round: keys of finance"):
        access_sync.main()
    assert "landing_sales_writer" in a_round.stored
    assert "landing_finance_writer" not in a_round.stored
    # A key that failed is no reason to take away the one of the round before.
    assert a_round.deleted == []


@pytest.mark.parametrize("down", ["lake", "warehouse", "clickhouse"])
def test_a_store_that_is_down_leaves_every_key_and_the_other_stores(
    access_sync: ModuleType, a_round: Round, catalog: FakeCatalog, down: str
) -> None:
    catalog.roles = {"domain-gone-owner": "r-gone"}
    a_round.failing = {down}
    with pytest.raises(RuntimeError, match=f"(in|all domains in) the {down}"):
        access_sync.main()
    for domain in ("sales", "finance"):
        assert {
            f"landing_{domain}_writer",
            f"landing_{domain}_reader",
            f"artifacts_{domain}",
            f"warehouse_{domain}",
            f"clickhouse_{domain}",
        } <= set(a_round.stored)
    assert {store for store, _ in a_round.reached} == {"lake", "warehouse", "clickhouse"} - {down}
    # Direct reads in the stores that answer are still taken away, and nothing else is.
    assert a_round.withdraw_seen == [True]
    assert a_round.lake_seen == [None if down == "lake" else catalog.WAREHOUSE]
    assert "domain-gone-owner" in catalog.roles
    assert a_round.retired == a_round.retired_users == []
    assert a_round.deleted == []


def test_a_failing_grant_of_trino_takes_neither_the_lake_nor_the_brake_away(
    access_sync: ModuleType, a_round: Round, catalog: FakeCatalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    def ensure_user(*_: object) -> None:
        raise RuntimeError("no")

    trino = access_sync.Identity("trino", "", "s-trino")
    monkeypatch.setattr(access_sync, "identity", lambda *_, **__: trino)
    monkeypatch.setattr(access_sync, "ensure_user", ensure_user)
    catalog.roles = {f"domain-d{i}-owner": f"r-{i}" for i in range(4)}
    with pytest.raises(RuntimeError, match="failed this round: trino in the lake"):
        access_sync.main()
    assert a_round.lake_seen == [catalog.WAREHOUSE]
    assert a_round.withdraw_seen == [False]


def test_without_the_lake_the_other_stores_are_still_shared(
    access_sync: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []
    monkeypatch.setattr(access_sync, "share_lake_tables", lambda *_: asked.append("lake") or [])
    monkeypatch.setattr(
        access_sync, "share_warehouse_tables", lambda *_: asked.append("warehouse") or []
    )
    clickhouse = access_sync.clickhouse_access
    monkeypatch.setattr(clickhouse, "share_tables", lambda *_: asked.append("clickhouse") or [])
    monkeypatch.setattr(clickhouse, "close_strays", lambda: [])
    assert access_sync.share_tables(None, None, {}, True) == []
    assert asked == ["warehouse", "clickhouse"]


def test_a_round_in_which_a_domain_failed_withdraws_only_the_direct_reads(
    access_sync: ModuleType, a_round: Round, catalog: FakeCatalog
) -> None:
    catalog.roles = {"domain-gone-owner": "r-gone"}
    a_round.failing = {"finance"}
    with pytest.raises(RuntimeError):
        access_sync.main()
    assert a_round.withdraw_seen == [True]
    assert "domain-gone-owner" in catalog.roles
    assert a_round.retired == a_round.retired_users == []
    assert a_round.deleted == []


def test_nothing_is_withdrawn_when_most_domains_vanish_at_once(
    access_sync: ModuleType, a_round: Round, catalog: FakeCatalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog.roles = {f"domain-d{i}-owner": f"r-{i}" for i in range(4)}
    a_round.groups = {"domain-d0-owner": []}
    access_sync.main()
    assert len(catalog.roles) == 4
    assert a_round.withdraw_seen == [False]
    assert a_round.retired == a_round.retired_users == []
    assert a_round.deleted == []
    monkeypatch.setenv("SYNC_ALLOW_MASS_WITHDRAWAL", "1")
    access_sync.main()
    assert set(catalog.roles) == {"domain-d0-owner"}


def test_trino_holds_the_whole_warehouse_and_is_the_only_one(
    access_sync: ModuleType, a_round: Round, catalog: FakeCatalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    trino = access_sync.Identity("trino", "", "s-trino")
    monkeypatch.setattr(
        access_sync,
        "identity",
        lambda _keycloak, client_id, **_: trino if client_id == "trino" else None,
    )
    access_sync.main()
    assert catalog.held("warehouse", catalog.WAREHOUSE, user="oidc~s-trino") == {
        "describe",
        "select",
        "create",
        "modify",
    }
    assert catalog.held("warehouse", catalog.WAREHOUSE) == {
        "describe",
        "select",
        "create",
        "modify",
    }
    holders = {
        one["user"]
        for path, found in catalog.assignments.items()
        if "/warehouse/" in path
        for one in found
    }
    assert holders == {"oidc~s-trino"}


def test_how_a_round_ended_is_left_behind(
    access_sync: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept: dict[str, dict] = {}
    monkeypatch.setattr(access_sync, "keep", kept.__setitem__)
    access_sync.recorded(lambda: None)
    status = access_sync.sync_status
    assert set(kept) == {status.LAST_ROUND, status.LAST_SUCCESS}
    kept.clear()

    def fails() -> None:
        raise RuntimeError("failed this round: finance")

    with pytest.raises(RuntimeError):
        access_sync.recorded(fails)
    assert set(kept) == {status.LAST_ROUND}
    assert "finance" in str(kept[status.LAST_ROUND])


def test_a_record_that_cannot_be_kept_does_not_change_how_the_round_ended(
    access_sync: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    def cannot(_name: str, _document: dict) -> None:
        raise RuntimeError("nowhere to write")

    monkeypatch.setattr(access_sync, "keep", cannot)
    access_sync.recorded(lambda: None)


def test_the_policy_engine_is_told_who_is_in_which_group_and_for_how_long(
    access_sync: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    written: list[dict] = []
    monkeypatch.setattr(access_sync, "NAMESPACE", "platform")
    monkeypatch.setattr(access_sync, "kube_apply", lambda _kind, body: written.append(body))
    access_sync.load_policy_data(
        {"domain-sales-owner": [ANNA, SALES], "domain-sales-consumer": [ANNA]}
    )
    document = written[0]["data"]["platform.rego"]
    assert written[0]["metadata"]["labels"] == {"opa.stackable.tech/bundle": "true"}
    assert '"anna": [\n  "domain-sales-owner",\n  "domain-sales-consumer"\n ]' in document
    assert f"valid_ns := {5 * 120 * 1_000_000_000}" in document
    assert 'landing_bucket := "landing"' in document


@pytest.fixture
def on_kubernetes(
    access_sync: ModuleType, a_round: Round, monkeypatch: pytest.MonkeyPatch
) -> dict[str, set[str]]:
    """The Secrets a round stores and removes on a cluster."""
    secrets: dict[str, set[str]] = {"stored": set(), "removed": set()}
    monkeypatch.setattr(access_sync, "NAMESPACE", "platform")
    monkeypatch.setattr(access_sync, "store_secrets", secrets["stored"].update)
    monkeypatch.setattr(access_sync, "remove_secret", secrets["removed"].add)
    return secrets


def test_on_kubernetes_airflow_holds_no_key_of_a_domain(
    access_sync: ModuleType, a_round: Round, on_kubernetes: dict[str, set[str]]
) -> None:
    a_round.kept_connections = {"landing_sales_writer", "domain_sales", "artifacts_reader"}
    access_sync.main()
    assert set(a_round.stored) == {
        "artifacts_reader",
        "catalog_warehouse",
        "catalog_clickhouse",
    }
    assert sorted(a_round.deleted) == ["domain_sales", "landing_sales_writer"]
    assert {"landing_sales_writer", "landing_finance_writer", "artifacts_reader"} <= (
        on_kubernetes["stored"]
    )
    assert not on_kubernetes["removed"] & on_kubernetes["stored"]


def test_on_kubernetes_the_secrets_of_a_domain_go_with_it(
    access_sync: ModuleType,
    a_round: Round,
    catalog: FakeCatalog,
    on_kubernetes: dict[str, set[str]],
) -> None:
    catalog.roles = {"domain-gone-owner": "r-gone", "domain-sales-owner": "r-sales"}
    access_sync.main()
    assert access_sync.domain_connections("gone") <= on_kubernetes["removed"]
    # What a domain that is still there no longer has goes as well.
    assert {"domain_sales", "test_sales"} <= on_kubernetes["removed"]
    assert "domain-gone-owner" not in catalog.roles


def test_on_kubernetes_a_round_that_does_not_withdraw_removes_no_secret(
    access_sync: ModuleType,
    a_round: Round,
    catalog: FakeCatalog,
    on_kubernetes: dict[str, set[str]],
) -> None:
    catalog.roles = {"domain-gone-owner": "r-gone"}
    a_round.failing = {"finance"}
    with pytest.raises(RuntimeError):
        access_sync.main()
    assert on_kubernetes["removed"] == set()
    assert "domain-gone-owner" in catalog.roles
