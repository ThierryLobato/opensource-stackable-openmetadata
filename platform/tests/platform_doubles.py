"""Stand-ins for what the scripts of the platform talk to."""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from vend.product import Engine


class FakeCatalog:
    """Just enough of the catalog's two APIs to give and take rights against."""

    WAREHOUSE = "w-1"

    def __init__(self) -> None:
        self.namespaces: dict[str, str] = {}
        self.tables: dict[tuple[str, str], str] = {}
        self.roles: dict[str, str] = {}
        self.users: dict[str, str] = {}
        self.assignments: dict[str, list[dict[str, str]]] = {}
        self.writes: list[str] = []

    def table(self, schema: str, name: str) -> str:
        self.namespaces.setdefault(schema, f"n-{schema}")
        self.tables[(schema, name)] = f"t-{schema}-{name}"
        return self.tables[(schema, name)]

    def held(self, kind: str, of: str, **by: str) -> set[str]:
        """The rights on a namespace, table or role that this user or role holds."""
        return {
            one["type"]
            for path, found in self.assignments.items()
            if path.endswith(f"/{kind}/{of}/assignments")
            for one in found
            if by.items() <= one.items()
        }

    def call(
        self, method: str, path: str, body: dict | None = None, ok: tuple[int, ...] = ()
    ) -> dict:
        url = urlsplit(path)
        if method != "GET":
            self.writes.append(f"{method} {url.path}")
        if url.path.endswith("/assignments"):
            found = self.assignments.setdefault(url.path, [])
            if method == "GET":
                return {"assignments": list(found)}
            for one in body.get("writes", []):
                if one not in found:
                    found.append(one)
            for one in body.get("deletes", []):
                found.remove(one)
            return {}
        base = f"/catalog/v1/{self.WAREHOUSE}/namespaces"
        if url.path == base:
            if method == "POST":
                self.namespaces.setdefault(body["namespace"][0], f"n-{body['namespace'][0]}")
                return {}
            return {"namespaces": [[name] for name in self.namespaces]}
        if match := re.fullmatch(rf"{base}/(\w+)", url.path):
            return {"namespace-uuid": self.namespaces[match[1]]}
        if match := re.fullmatch(rf"{base}/(\w+)/tables", url.path):
            return {
                "identifiers": [
                    {"name": name} for schema, name in self.tables if schema == match[1]
                ]
            }
        if match := re.fullmatch(rf"{base}/(\w+)/tables/(\w+)", url.path):
            uuid = self.tables.get((match[1], match[2]))
            assert uuid or 404 in ok, f"{path} does not exist"
            return {"metadata": {"table-uuid": uuid}} if uuid else {}
        if url.path == "/management/v1/role":
            if method == "POST":
                self.roles.setdefault(body["name"], f"r-{body['name']}")
                return {}
            return {"roles": [{"id": i, "name": name} for name, i in self.roles.items()]}
        if url.path == "/management/v1/search/role":
            return {
                "roles": [
                    {"id": i, "name": name}
                    for name, i in self.roles.items()
                    if body["search"] in name
                ]
            }
        if match := re.fullmatch(r"/management/v1/role/([\w-]+)", url.path):
            assert method == "DELETE"
            self.roles = {name: i for name, i in self.roles.items() if i != match[1]}
            return {}
        if url.path == "/management/v1/user":
            self.users[body["id"]] = body["name"]
            return {}
        raise AssertionError(f"unexpected call {method} {path}")


@dataclass(frozen=True)
class Sent:
    method: str
    path: str
    params: dict
    json: object
    data: bytes | None


class FakeOpenMetadata:
    """Holds tables as an ingestion left them, and keeps everything that was sent to it.

    An entity that is asked for by name exists, unless the caller accepts that it does not.
    What is written is answered with an id, and is not applied to what is held: a test
    reads what was sent.
    """

    def __init__(self) -> None:
        self.held: dict[str, dict] = {}
        self.answers: dict[tuple[str, str], dict] = {}
        self.sent: list[Sent] = []

    def add_table(
        self, address: str, columns: dict[str, list[dict]] | None = None, tags: tuple[str, ...] = ()
    ) -> dict:
        name = address.rsplit(".", 1)[-1]
        self.held[f"t-{name}"] = {
            "id": f"t-{name}",
            "name": name,
            "fullyQualifiedName": address,
            "columns": [{"name": c, "tags": found} for c, found in (columns or {}).items()],
            "tags": [{"tagFQN": tag} for tag in tags],
        }
        return self.held[f"t-{name}"]

    def tables(self, engine: Engine, schema: str) -> list[dict]:
        within = f"{engine.value}.{engine.catalog}.{schema}."
        return [t for t in self.held.values() if t["fullyQualifiedName"].startswith(within)]

    def wrote(self, method: str, path: str) -> list[Sent]:
        """What was sent with this method to a path that starts like this."""
        return [one for one in self.sent if one.method == method and one.path.startswith(path)]

    def put(self, path: str, body: dict) -> dict:
        return self.call("PUT", path, json=body)

    def call(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json: object = None,
        data: bytes | None = None,
        content_type: str = "application/json",
        accept: tuple[int, ...] = (),
    ) -> dict:
        self.sent.append(Sent(method, path, params or {}, json, data))
        if (method, path) in self.answers:
            return self.answers[(method, path)]
        name = path.rsplit("/", 1)[-1]
        if method == "GET" and path.startswith("/tables/name/"):
            found = [t for t in self.held.values() if t["fullyQualifiedName"] == name]
            return {} if not found and 404 in accept else found[0]
        if method == "GET" and path.startswith("/tables/"):
            return self.held[name]
        if method == "GET":
            return {} if 404 in accept else {"id": f"id-{name}", "name": name}
        if method == "PUT" and path == "/dataContracts/odcs/yaml":
            of = params["objectName"]
            return {"id": f"c-{of}", "fullyQualifiedName": f"contract.{of}"}
        if method == "PUT" and isinstance(json, dict) and "name" in json:
            return {**json, "id": f"id-{json['name']}", "fullyQualifiedName": json["name"]}
        return {}


@dataclass(frozen=True)
class Asset:
    name: str


class DAG:
    """A DAG as the factory describes it: what it was made with, and its tasks."""

    current: "DAG | None" = None

    def __init__(self, **made_with: object) -> None:
        self.made_with = made_with
        self.tasks: dict[str, Operator] = {}

    def __enter__(self) -> "DAG":
        DAG.current = self
        return self

    def __exit__(self, *_: object) -> None:
        DAG.current = None


class Operator:
    def __init__(self, **made_with: object) -> None:
        self.made_with = made_with
        self.then: list[str] = []
        DAG.current.tasks[made_with["task_id"]] = self

    def __rshift__(self, other: "Operator") -> "Operator":
        self.then.append(other.made_with["task_id"])
        return other


class BashOperator(Operator):
    """Runs next to Airflow."""


class KubernetesPodOperator(Operator):
    """Runs in a pod of its own."""


@dataclass(frozen=True)
class Secret:
    deploy_type: str
    deploy_target: str
    secret: str
    key: str


class Stopped(Exception):
    """The page stopped, as Streamlit does when there is nothing more to show."""


class Page:
    """What a Streamlit page holds between runs, and what was put on it."""

    def __init__(self) -> None:
        self.session_state: dict = {}
        self.query_params: dict = {}
        self.shown: list[str] = []

    def title(self, text: str) -> None:
        self.shown.append(text)

    def markdown(self, text: str, **_: object) -> None:
        self.shown.append(text)

    def stop(self) -> None:
        raise Stopped
