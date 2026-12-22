import re
from urllib.parse import parse_qs, urlsplit

import pytest

from vend import idp_admin


class FakeRealm:
    """Just enough of the Admin REST API to create a domain against."""

    def __init__(self, *, permission: bool = True) -> None:
        self.groups: dict[str, str] = {}
        self.clients: dict[str, dict[str, object]] = {"admin-permissions": {"id": "c-perm"}}
        self.memberships: dict[str, set[str]] = {}
        self.permitted: list[str] = ["c-existing"]
        self.has_permission = permission
        self.writes: list[str] = []

    def call(self, method: str, path: str, body: object = None) -> object:
        url = urlsplit(path)
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        if method != "GET":
            self.writes.append(f"{method} {url.path}")
        if url.path == "/groups":
            if method == "POST":
                self.groups[body["name"]] = f"g-{body['name']}"
                return None
            # Like the real API, a search also returns names that only contain the term.
            return [
                {"id": i, "name": name}
                for name, i in self.groups.items()
                if query["search"] in name
            ]
        if url.path == "/clients":
            if method == "POST":
                self.clients[body["clientId"]] = body | {"id": f"c-{body['clientId']}"}
                return None
            return [c for name, c in self.clients.items() if name == query["clientId"]]
        if url.path == "/client-scopes":
            return [{"id": f"s-{name}", "name": name} for name in ("lakekeeper", "trino")]
        scopes = r"/clients/c-([\w-]+)/default-client-scopes(?:/s-(\w+))?"
        if match := re.fullmatch(scopes, url.path):
            held = self.clients[match[1]].setdefault("defaultClientScopes", [])
            if match[2]:
                held.append(match[2])
            return [{"name": name} for name in held]
        if match := re.fullmatch(r"/clients/(c-[\w-]+)/service-account-user", url.path):
            return {"id": f"u-{match[1]}"}
        if match := re.fullmatch(r"/users/(u-[\w-]+)/groups", url.path):
            return [{"id": i} for i in self.memberships.get(match[1], set())]
        if match := re.fullmatch(r"/users/(u-[\w-]+)/groups/(g-[\w-]+)", url.path):
            self.memberships.setdefault(match[1], set()).add(match[2])
            return None
        server = "/clients/c-perm/authz/resource-server"
        if url.path == f"{server}/permission/scope":
            if not self.has_permission:
                return []
            return [{"id": "p-1", "name": idp_admin.SECRETS_PERMISSION, "type": "scope"}]
        if url.path == f"{server}/policy/p-1/resources":
            return [{"name": name} for name in self.permitted]
        if url.path == f"{server}/policy/p-1/scopes":
            return [{"name": "manage"}]
        if url.path == f"{server}/policy/p-1/associatedPolicies":
            return [{"id": "pol-sync"}]
        if method == "PUT" and url.path == f"{server}/permission/scope/p-1":
            assert body["scopes"] == ["manage"]
            assert body["policies"] == ["pol-sync"]
            self.permitted = body["resources"]
            return None
        raise AssertionError(f"unexpected call {method} {path}")


def test_a_new_domain_gets_groups_clients_memberships_and_the_permission() -> None:
    realm = FakeRealm()

    created = idp_admin.add_domain(realm, "marketing")

    assert set(realm.groups) == {
        "domain-marketing-owner",
        "domain-marketing-consumer",
        "domain-marketing-tester",
    }
    assert realm.clients["svc-marketing"]["defaultClientScopes"] == ["lakekeeper", "trino"]
    assert realm.clients["svc-marketing-test"]["defaultClientScopes"] == [
        "lakekeeper",
        "trino",
    ]
    assert realm.memberships == {
        "u-c-svc-marketing": {"g-domain-marketing-owner"},
        "u-c-svc-marketing-test": {"g-domain-marketing-tester"},
    }
    assert realm.permitted == ["c-existing", "c-svc-marketing", "c-svc-marketing-test"]
    assert len(created) == 9


def test_a_second_run_changes_nothing() -> None:
    realm = FakeRealm()
    idp_admin.add_domain(realm, "marketing")
    realm.writes.clear()

    assert idp_admin.add_domain(realm, "marketing") == []
    assert realm.writes == []


def test_a_half_made_domain_is_completed() -> None:
    realm = FakeRealm()
    realm.groups["domain-marketing-owner"] = "g-domain-marketing-owner"
    realm.clients["svc-marketing"] = {"id": "c-svc-marketing"}

    created = idp_admin.add_domain(realm, "marketing")

    assert "group domain-marketing-owner" not in created
    assert "client svc-marketing" not in created
    assert "svc-marketing in domain-marketing-owner" in created
    assert "svc-marketing has scope lakekeeper" in created
    assert "c-svc-marketing" in realm.permitted


def test_a_domain_whose_name_contains_another_keeps_its_own_groups() -> None:
    realm = FakeRealm()
    idp_admin.add_domain(realm, "sales_eu")

    idp_admin.add_domain(realm, "sales")

    assert realm.memberships["u-c-svc-sales"] == {"g-domain-sales-owner"}


@pytest.mark.parametrize("name", ["Marketing", "1st", "sales-eu", "", "a b"])
def test_a_name_the_platform_cannot_use_is_refused_before_anything_is_made(name: str) -> None:
    realm = FakeRealm()

    with pytest.raises(ValueError, match="not a domain name"):
        idp_admin.add_domain(realm, name)

    assert realm.writes == []


def test_a_realm_without_the_permission_says_so() -> None:
    with pytest.raises(RuntimeError, match=idp_admin.SECRETS_PERMISSION):
        idp_admin.add_domain(FakeRealm(permission=False), "marketing")
