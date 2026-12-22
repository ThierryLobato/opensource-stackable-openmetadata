"""A realm that already runs is brought in line with realm.json, and nothing is taken away."""

import re
from urllib.parse import parse_qs, urlsplit

from vend import idp_admin

WANTED = {
    "bruteForceProtected": True,
    "clients": [
        {
            "clientId": "airflow",
            "redirectUris": ["${AIRFLOW_BROWSER_URL:http://localhost:8080}/auth/back"],
            "webOrigins": ["${AIRFLOW_BROWSER_URL:http://localhost:8080}"],
        },
        {
            "clientId": "svc-finance",
            "serviceAccountsEnabled": True,
            "defaultClientScopes": ["basic", "lakekeeper", "trino"],
        },
        {"clientId": "not-in-this-realm", "redirectUris": ["http://x/y"]},
    ],
    "users": [
        {"username": "anna", "groups": ["/domain-sales-owner"]},
        {
            "username": "service-account-svc-finance",
            "groups": ["/domain-finance-owner", "/domain-sales-consumer", "/gone"],
        },
    ],
}


class OldRealm:
    """A realm as an earlier release imported it."""

    def __init__(self) -> None:
        self.settings = {"realm": "platform", "bruteForceProtected": False}
        self.clients = {
            "airflow": {
                "id": "c-airflow",
                "clientId": "airflow",
                "redirectUris": ["http://localhost:8080/*"],
                "webOrigins": ["http://localhost:8080"],
                "description": "kept",
            },
            "svc-finance": {"id": "c-svc-finance", "clientId": "svc-finance"},
        }
        self.groups = {
            "domain-finance-owner": "g-1",
            "domain-sales-consumer": "g-2",
            "domain-sales-consumer-extra": "g-3",
            "by-hand": "g-4",
        }
        self.scopes = {"c-svc-finance": ["trino", "added-by-hand"]}
        self.memberships = {"u-c-svc-finance": {"g-1", "g-4"}}
        self.writes: list[str] = []

    def call(self, method: str, path: str, body: object = None) -> object:
        url = urlsplit(path)
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        if method != "GET":
            self.writes.append(f"{method} {url.path}")
        if url.path == "":
            if method == "PUT":
                self.settings |= body
                return None
            return self.settings
        if url.path == "/clients":
            return [c for name, c in self.clients.items() if name == query["clientId"]]
        if method == "PUT" and (match := re.fullmatch(r"/clients/(c-[\w-]+)", url.path)):
            self.clients[body["clientId"]] = body
            return None
        if url.path == "/client-scopes":
            return [{"id": f"s-{name}", "name": name} for name in ("lakekeeper", "trino")]
        scopes = r"/clients/(c-[\w-]+)/default-client-scopes(?:/s-(\w+))?"
        if match := re.fullmatch(scopes, url.path):
            assert method != "DELETE", "a scope is only ever added"
            if match[2]:
                self.scopes[match[1]].append(match[2])
            return [{"name": name} for name in self.scopes[match[1]]]
        if match := re.fullmatch(r"/clients/(c-[\w-]+)/service-account-user", url.path):
            return {"id": f"u-{match[1]}"}
        if match := re.fullmatch(r"/users/(u-[\w-]+)/groups", url.path):
            names = {i: name for name, i in self.groups.items()}
            return [{"id": i, "name": names[i]} for i in self.memberships.get(match[1], set())]
        if match := re.fullmatch(r"/users/(u-[\w-]+)/groups/(g-[\w-]+)", url.path):
            assert method == "PUT", "a membership is only ever added"
            self.memberships.setdefault(match[1], set()).add(match[2])
            return None
        if url.path == "/groups":
            return [
                {"id": i, "name": name}
                for name, i in self.groups.items()
                if query["search"] in name
            ]
        raise AssertionError(f"unexpected call {method} {path}")


def test_what_a_release_changed_reaches_a_realm_that_already_runs() -> None:
    realm = OldRealm()
    done = idp_admin.update_realm(realm, WANTED, {"AIRFLOW_BROWSER_URL": "https://airflow.test"})
    assert done == [
        "realm bruteForceProtected = true",
        "client airflow redirectUris",
        "client airflow webOrigins",
        "svc-finance has scope lakekeeper",
        "svc-finance in domain-sales-consumer",
    ]
    assert realm.settings["bruteForceProtected"] is True
    assert realm.clients["airflow"]["redirectUris"] == ["https://airflow.test/auth/back"]
    assert realm.clients["airflow"]["webOrigins"] == ["https://airflow.test"]
    assert realm.clients["airflow"]["description"] == "kept"


def test_nothing_is_taken_away_and_only_the_named_group_is_joined() -> None:
    realm = OldRealm()
    idp_admin.update_realm(realm, WANTED, {})
    assert realm.memberships["u-c-svc-finance"] == {"g-1", "g-2", "g-4"}
    assert realm.scopes["c-svc-finance"] == ["trino", "added-by-hand", "lakekeeper"]
    assert all(not write.startswith("DELETE") for write in realm.writes)


def test_a_second_run_changes_nothing() -> None:
    realm = OldRealm()
    idp_admin.update_realm(realm, WANTED, {})
    realm.writes.clear()
    assert idp_admin.update_realm(realm, WANTED, {}) == []
    assert realm.writes == []


def test_a_value_of_realm_json_is_read_as_the_identity_provider_reads_it() -> None:
    value = "${SUPERSET_BROWSER_URL:http://localhost:8088}/oauth-authorized/keycloak"
    assert idp_admin.resolved(value, {}) == "http://localhost:8088/oauth-authorized/keycloak"
    assert idp_admin.resolved(value, {"SUPERSET_BROWSER_URL": "https://s.test"}) == (
        "https://s.test/oauth-authorized/keycloak"
    )
