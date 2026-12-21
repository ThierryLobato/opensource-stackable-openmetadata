"""Stand-ins for what the scripts of the platform talk to."""

import re
from urllib.parse import urlsplit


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
