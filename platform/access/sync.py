"""Turn what the identity provider says into what the catalog enforces.

The identity provider is the only place where domains exist: a domain is a pair of
groups `domain-<name>-owner` and `domain-<name>-consumer` plus a client `svc-<name>`
that its pipelines run as and a client `svc-<name>-test` that its contract tests run as.
This script reads them and makes sure that:

- the catalog is bootstrapped and has its warehouse;
- every domain has its three namespaces;
- every group is a role in the catalog: owners may create and change tables in the
  domain's namespaces, consumers get nothing there and read through Trino;
- a pipeline of another domain may read a gold table directly, in the lake, the warehouse
  or ClickHouse, only while it holds every group that shows the whole table. These rights
  are read from those three stores themselves, so one on a table that no contract offers
  any more goes too;
- the service identities in a group are members of that role. People are not: they
  reach data through Trino only, where columns can be masked;
- the policy engine behind Trino knows who is in which group and how the contracts
  classify each column. That goes first and needs only the identity provider, and it
  carries the time: the policy engine refuses everything once it is five rounds old;
- Airflow has one connection per service identity that pipelines run as;
- every domain has keys for its own part of the landing zone, one to write and one to
  read. They are temporary: each round hands out fresh ones, so a domain that is gone or
  a sync that has stopped ends the access by itself;
- every domain has a role in the warehouse, where the products on Postgres live, that owns
  that domain's schemas and no others, and a user in ClickHouse that owns that domain's
  databases there;
- the contract tests of a domain read its gold, and nothing else, on every engine: as a
  member of the tester group in the lake, and as a role or user of their own in those two;
- what the identity provider no longer says is withdrawn: memberships, roles of groups
  that are gone, connections of domains that are gone, and the login of their roles in
  the warehouse and of their users in ClickHouse. Namespaces, schemas and their tables are
  never dropped, they only become unreachable.

A domain that fails does not stop the others, and neither does a store that is down: the
keys are made and stored first, with the identity provider and the object store alone, and
after that the lake, the warehouse and ClickHouse each fail on their own. Nothing is
withdrawn in a round in which most domains seem to have disappeared at once; in a round in
which something failed only the direct reads are, as those are cheap to give back. Whether
most have disappeared is held against the lake's catalog; while that is down, the direct
reads in the other stores are withdrawn without that check.

Safe to repeat; with `--every <seconds>` it keeps repeating, so a change in the identity
provider takes effect without a restart. It is the only component that holds the
catalog's admin identity.
"""

import argparse
import hashlib
import hmac
import json
import os
import re
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

import boto3
import clickhouse_access
import psycopg
import requests
from botocore.exceptions import BotoCoreError, ClientError
from psycopg import sql

from vend import naming, policy, sync_status

KEYCLOAK = os.environ.get("KEYCLOAK_URL", "http://keycloak:8080")
REALM = os.environ.get("KEYCLOAK_REALM", "platform")
LAKEKEEPER = os.environ.get("LAKEKEEPER_URL", "http://lakekeeper:8181")
TOKEN_URI = f"{KEYCLOAK}/realms/{REALM}/protocol/openid-connect/token"
ADMIN_CLIENT = "platform-admin"
TRINO_CLIENT = "trino"
SECRETS_PERMISSION = "access-sync-reads-secrets"
OPA = os.environ.get("OPA_URL")
# Set on Kubernetes. There the policy engine reads its data from a ConfigMap and the
# identities also go to Secrets, for what runs outside Airflow.
NAMESPACE = os.environ.get("KUBERNETES_NAMESPACE")
KUBERNETES = "https://kubernetes.default.svc"
SERVICE_ACCOUNT_DIR = Path("/var/run/secrets/kubernetes.io/serviceaccount")
POLICY_CONFIGMAP = "platform-policy-data"
PRODUCTS = Path(os.environ.get("PRODUCTS_DIR", "/opt/platform/products"))
SERVICE_ACCOUNT = "service-account-"
# Read-only service identities, and the Airflow connection each gets.
READERS = {
    "openmetadata": "trino_openmetadata",
    "domain-reader": "idp_reader",
}
WAREHOUSE = os.environ["LAKE_WAREHOUSE"]
LAYERS = ("bronze", "silver", "gold")
GROUP = re.compile(rf"^domain-(?P<domain>{naming.NAME})-(?P<role>owner|consumer|tester)$")
# What a role may do in which layer of its own domain.
# A consumer holds nothing in the catalog: people read through Trino, where the policy
# engine masks and filters, and a pipeline of another domain gets a table at a time below.
GRANTS: dict[str, dict[str, tuple[str, ...]]] = {
    "owner": {layer: ("describe", "select", "create", "modify") for layer in LAYERS},
    "consumer": {},
    # The contract test reads what the product offers, on the engine that built it.
    "tester": {"gold": ("describe", "select")},
}
# The roles people have; they are what makes a domain, and what Airflow knows.
PEOPLE = ("owner", "consumer")
# What a pipeline of another domain gets on a table it may read whole, and no more.
SHARED = ("describe", "select")
# The two identities of the landing zone, and what a domain's key of each kind may do in
# the domain's own part. This script is the only holder of their secrets.
LANDING_BUCKET = os.environ["LANDING_BUCKET"]
LANDING_KEYS = {
    "writer": (
        "ingestion",
        "S3_INGESTION_SECRET",
        ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
    ),
    "reader": ("landing-reader", "S3_LANDING_READER_SECRET", ["s3:GetObject"]),
}
LANDING_KEY_SECONDS = int(os.environ.get("LANDING_KEY_SECONDS", "3600"))
# The identity of the artifacts bucket; keys for it are derived the same way.
ARTIFACTS_IDENTITY = "artifacts"
ARTIFACTS_READER = "artifacts_reader"
# Connections this script owns: one that no longer follows from the identity provider goes.
# The warehouse: its owner's login, and the key every domain role's password is derived from,
# so a role has the same password on every round without it being kept anywhere.
WAREHOUSE_HOST = os.environ.get("WAREHOUSE_HOST", "postgres")
WAREHOUSE_DATABASE = "warehouse"
WAREHOUSE_ROLE = re.compile(rf"^(?:domain|test)_(?P<domain>{naming.NAME})$")

OWNED_CONNECTIONS = ("domain_", "test_", "landing_", "warehouse_", "clickhouse_", "artifacts_")
# The policy engine treats its data as absent when it is older than this many rounds.
ROUND_SECONDS = int(os.environ.get("ACCESS_SYNC_SECONDS", "120"))
VALID_ROUNDS = 5
PAGE = 100
SYNC_ERRORS = (
    requests.RequestException,
    RuntimeError,
    subprocess.CalledProcessError,
    BotoCoreError,
    ClientError,
    psycopg.Error,
)


@dataclass(frozen=True)
class Identity:
    client_id: str
    secret: str
    subject: str

    @property
    def user_id(self) -> str:
        return f"oidc~{self.subject}"

    @property
    def connection(self) -> dict[str, str]:
        return {"login": self.client_id, "password": self.secret}


def token(client_id: str, secret: str, scope: str = "lakekeeper") -> str:
    response = requests.post(
        TOKEN_URI,
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": secret,
            "scope": scope,
        },
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["access_token"]


class Api:
    def __init__(self, base: str, bearer: str) -> None:
        self.base = base
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {bearer}"

    def call(
        self, method: str, path: str, body: object = None, ok: tuple[int, ...] = ()
    ) -> dict[str, Any]:
        response = self.session.request(method, f"{self.base}{path}", json=body, timeout=60)
        if not response.ok and response.status_code not in ok:
            raise RuntimeError(f"{method} {path}: {response.status_code} {response.text[:300]}")
        try:
            return response.json()
        except ValueError:
            return {}


def identity(keycloak: Api, client_id: str, *, with_secret: bool = True) -> Identity | None:
    clients = keycloak.call("GET", f"/clients?clientId={client_id}")
    if not clients:
        return None
    internal = clients[0]["id"]
    subject = keycloak.call("GET", f"/clients/{internal}/service-account-user")["id"]
    if not with_secret:
        return Identity(client_id, "", subject)
    try:
        secret = keycloak.call("GET", f"/clients/{internal}/client-secret")["value"]
    except RuntimeError as error:
        raise RuntimeError(
            f"cannot read the secret of {client_id}: add the client to the permission "
            f"{SECRETS_PERMISSION} in the identity provider"
        ) from error
    return Identity(client_id, secret, subject)


def pages(keycloak: Api, path: str) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    while True:
        page = keycloak.call("GET", f"{path}?first={len(found)}&max={PAGE}")
        found += page
        if len(page) < PAGE:
            return found


def memberships(keycloak: Api) -> dict[str, list[dict[str, str]]]:
    """Group name to its members, for every group in the realm."""
    return {
        group["name"]: pages(keycloak, f"/groups/{group['id']}/members")
        for group in pages(keycloak, "/groups")
    }


def domains(groups: dict[str, list[dict[str, str]]]) -> dict[str, list[str]]:
    """Domain name to the roles it has a group for."""
    found: dict[str, list[str]] = {}
    for name in groups:
        match = GROUP.match(name)
        if match:
            found.setdefault(match["domain"], []).append(match["role"])
    return {domain: roles for domain, roles in found.items() if set(roles) & set(PEOPLE)}


def load_policy_data(groups: dict[str, list[dict[str, str]]]) -> None:
    """Replace what the policy engine knows; it keeps nothing across a restart."""
    by_user: dict[str, list[str]] = {}
    for name, members in groups.items():
        for member in members:
            by_user.setdefault(member["username"], []).append(name)
    broken = policy.broken_products(PRODUCTS)
    for schema, prefixes in sorted(broken.items()):
        print(
            f"policy engine: {schema} has a product that does not load ({', '.join(prefixes)}); "
            "consumers see no rows of its tables until it does"
        )
    data = {
        "groups": by_user,
        "classifications": policy.column_classifications(PRODUCTS),
        "row_filters": policy.row_filters(PRODUCTS),
        "broken": broken,
        "landing_bucket": LANDING_BUCKET,
        "synced_at_ns": time.time_ns(),
        "valid_ns": VALID_ROUNDS * ROUND_SECONDS * 1_000_000_000,
    }
    if NAMESPACE:
        document = "package platform\n\n" + "\n\n".join(
            f"{name} := {json.dumps(value, indent=1, sort_keys=True)}"
            for name, value in data.items()
        )
        kube_apply(
            "configmaps",
            {
                "metadata": {
                    "name": POLICY_CONFIGMAP,
                    "labels": {"opa.stackable.tech/bundle": "true"},
                },
                "data": {"platform.rego": document + "\n"},
            },
        )
        print(f"policy engine: wrote groups of {len(by_user)} identities to a ConfigMap")
        return
    headers = {"Authorization": f"Bearer {os.environ['OPA_ADMIN_TOKEN']}"}
    for attempt in range(30):
        try:
            response = requests.put(
                f"{OPA}/v1/data/platform", json=data, headers=headers, timeout=30
            )
            response.raise_for_status()
            break
        except requests.ConnectionError:
            if attempt == 29:
                raise
            time.sleep(2)
    print(f"policy engine: loaded groups of {len(by_user)} identities")


def landing_key(domain: str, kind: str) -> dict[str, str]:
    """A temporary key for the domain's own part of the landing zone, as a connection."""
    parent, variable, actions = LANDING_KEYS[kind]
    bucket = f"arn:aws:s3:::{LANDING_BUCKET}"
    prefix = naming.landing_prefix(domain)
    session_policy = {
        "Version": "2012-10-17",
        "Statement": [
            {"Effect": "Allow", "Action": actions, "Resource": [f"{bucket}/{prefix}/*"]},
            {
                "Effect": "Allow",
                "Action": ["s3:ListBucket"],
                "Resource": [bucket],
                "Condition": {"StringLike": {"s3:prefix": [f"{prefix}/*"]}},
            },
            {"Effect": "Allow", "Action": ["s3:GetBucketLocation"], "Resource": [bucket]},
        ],
    }
    return temporary_key(parent, variable, f"{domain}-{kind}", session_policy)


def artifacts_key(domain: str | None) -> dict[str, str]:
    """A temporary key that writes a domain's artifacts, or with no domain reads them all."""
    bucket = f"arn:aws:s3:::{naming.ARTIFACTS_BUCKET}"
    statements = (
        [{"Effect": "Allow", "Action": ["s3:PutObject"], "Resource": [f"{bucket}/{domain}/*"]}]
        if domain
        else [
            {"Effect": "Allow", "Action": ["s3:GetObject"], "Resource": [f"{bucket}/*"]},
            {"Effect": "Allow", "Action": ["s3:ListBucket"], "Resource": [bucket]},
        ]
    )
    session = f"artifacts-{domain}" if domain else "artifacts-reader"
    policy = {"Version": "2012-10-17", "Statement": statements}
    return temporary_key(ARTIFACTS_IDENTITY, "S3_ARTIFACTS_SECRET", session, policy)


def temporary_key(parent: str, variable: str, session: str, policy: dict) -> dict[str, str]:
    """A key with the parent's rights narrowed to the policy, as a connection."""
    sts = boto3.client(
        "sts",
        endpoint_url=os.environ["S3_ENDPOINT"],
        region_name=os.environ["S3_REGION"],
        aws_access_key_id=parent,
        aws_secret_access_key=os.environ[variable],
    )
    # The object store has no roles; it narrows the caller's own rights to the policy.
    key = sts.assume_role(
        RoleArn="arn:aws:iam::000000000000:role/landing",
        RoleSessionName=session,
        Policy=json.dumps(policy),
        DurationSeconds=LANDING_KEY_SECONDS,
    )["Credentials"]
    return {
        "login": key["AccessKeyId"],
        "password": key["SecretAccessKey"],
        "extra": json.dumps({"session_token": key["SessionToken"]}),
    }


def warehouse() -> psycopg.Connection:
    return psycopg.connect(
        host=WAREHOUSE_HOST,
        dbname=WAREHOUSE_DATABASE,
        user=WAREHOUSE_DATABASE,
        password=os.environ["WAREHOUSE_DB_PASSWORD"],
        autocommit=True,
        # Without it a host that does not answer holds up the round for minutes per domain.
        connect_timeout=10,
    )


def warehouse_password(name: str) -> str:
    return hmac.new(
        os.environ["WAREHOUSE_ROLE_KEY"].encode(), name.encode(), hashlib.sha256
    ).hexdigest()


def warehouse_connections(domain: str) -> dict[str, dict[str, str]]:
    """The logins of the two roles below. They follow from a key, so Postgres need not answer."""
    return {
        naming.store_connection("warehouse", domain, kind): {
            "login": f"{kind}_{domain}",
            "password": warehouse_password(f"{kind}_{domain}"),
            "host": WAREHOUSE_HOST,
        }
        for kind in ("domain", "test")
    }


def warehouse_role(domain: str) -> None:
    """The domain's roles in the warehouse, for its pipeline and its contract test, and its
    schemas."""
    name, test_name = f"domain_{domain}", f"test_{domain}"
    role, tester = sql.Identifier(name), sql.Identifier(test_name)
    landing = sql.Identifier(f"{domain}{naming.SEPARATOR}landing")
    layers = {layer: sql.Identifier(naming.schema(domain, layer)) for layer in LAYERS}
    with warehouse() as connection:
        known = {found for (found,) in connection.execute("SELECT rolname FROM pg_roles")}
        statements = [
            *(
                sql.SQL("CREATE ROLE {}").format(sql.Identifier(one))
                for one in (name, test_name)
                if one not in known
            ),
            *(
                sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(one), sql.Literal(warehouse_password(one))
                )
                for one in (name, test_name)
            ),
            # Every engine works in UTC.
            *(sql.SQL("ALTER ROLE {} SET timezone = 'UTC'").format(one) for one in (role, tester)),
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}, {}").format(
                sql.Identifier(WAREHOUSE_DATABASE), role, tester
            ),
            # Needed to hand the role its schemas; the owner of the database logs in nowhere else.
            sql.SQL("GRANT {} TO CURRENT_USER").format(role),
            # Only the loading function writes here, with what it read from the domain's own
            # part of the landing zone.
            sql.SQL("CREATE SCHEMA IF NOT EXISTS {} AUTHORIZATION landing_loader").format(landing),
            sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(landing, role),
            sql.SQL("GRANT USAGE ON SCHEMA landing TO {}").format(role),
            sql.SQL("GRANT EXECUTE ON FUNCTION landing.load(text, text) TO {}").format(role),
            *(
                sql.SQL("CREATE SCHEMA IF NOT EXISTS {} AUTHORIZATION {}").format(schema, role)
                for schema in layers.values()
            ),
            # The catalog lists what there is; people read gold through Trino, which keeps
            # that right on tables dbt builds anew.
            sql.SQL("GRANT USAGE ON SCHEMA {} TO catalog_reader").format(
                sql.SQL(", ").join(layers.values())
            ),
            sql.SQL("GRANT USAGE ON SCHEMA {} TO trino_reader, {}").format(layers["gold"], tester),
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA {} "
                "GRANT SELECT ON TABLES TO trino_reader, {}"
            ).format(role, layers["gold"], tester),
            # A table that is only added to was there before the line above knew the tester.
            sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(layers["gold"], tester),
        ]
        for statement in statements:
            connection.execute(statement)


def retire_warehouse_roles(current: set[str]) -> None:
    """End the login of every domain role whose domain is gone; its tables stay."""
    with warehouse() as connection:
        roles = connection.execute("SELECT rolname FROM pg_roles WHERE rolcanlogin").fetchall()
        for (name,) in roles:
            match = WAREHOUSE_ROLE.match(name)
            if match and match["domain"] not in current:
                connection.execute(sql.SQL("ALTER ROLE {} NOLOGIN").format(sql.Identifier(name)))
                print(f"warehouse: role {name} can no longer log in, its domain is gone")


def kube() -> tuple[requests.Session, str]:
    """A session as this pod's service account, and the address of its namespace."""
    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {(SERVICE_ACCOUNT_DIR / 'token').read_text()}"
    session.verify = str(SERVICE_ACCOUNT_DIR / "ca.crt")
    return session, f"{KUBERNETES}/api/v1/namespaces/{NAMESPACE}"


def kube_apply(kind: str, body: dict[str, Any]) -> None:
    """Create or replace an object in this pod's namespace."""
    session, namespace = kube()
    collection = f"{namespace}/{kind}"
    response = session.put(f"{collection}/{body['metadata']['name']}", json=body, timeout=30)
    if response.status_code == 404:
        response = session.post(collection, json=body, timeout=30)
    response.raise_for_status()


def domain_connections(domain: str) -> set[str]:
    """Every name a domain's identities and keys can go by, whether it has them or not."""
    return {
        f"domain_{domain}",
        f"test_{domain}",
        *(
            naming.store_connection(store, domain, role)
            for store in ("warehouse", clickhouse_access.STORE)
            for role in ("domain", "test")
        ),
        f"artifacts_{domain}",
        *(f"landing_{domain}_{kind}" for kind in LANDING_KEYS),
    }


def remove_secret(connection: str) -> None:
    session, namespace = kube()
    response = session.delete(
        f"{namespace}/secrets/{naming.identity_secret(connection)}", timeout=30
    )
    if response.status_code != 404:
        response.raise_for_status()


def store_secrets(connections: dict[str, dict[str, str]]) -> None:
    for name, connection in connections.items():
        kube_apply(
            "secrets",
            {
                "metadata": {"name": naming.identity_secret(name)},
                "stringData": {
                    "clientId": connection["login"],
                    "clientSecret": connection["password"],
                    **json.loads(connection.get("extra", "{}")),
                },
            },
        )


def ensure_warehouse(catalog: Api) -> str:
    if not catalog.call("GET", "/management/v1/info")["bootstrapped"]:
        catalog.call("POST", "/management/v1/bootstrap", {"accept-terms-of-use": True})
        print("catalog: bootstrapped")
    for warehouse in catalog.call("GET", "/management/v1/warehouse")["warehouses"]:
        if warehouse["name"] == WAREHOUSE:
            return warehouse["warehouse-id"] if "warehouse-id" in warehouse else warehouse["id"]
    created = catalog.call(
        "POST",
        "/management/v1/warehouse",
        {
            "warehouse-name": WAREHOUSE,
            "storage-profile": {
                "type": "s3",
                "bucket": os.environ["LAKE_BUCKET"],
                "key-prefix": "warehouse",
                "endpoint": os.environ["S3_ENDPOINT"],
                "sts-endpoint": os.environ["S3_ENDPOINT"],
                "region": os.environ["S3_REGION"],
                "path-style-access": True,
                "flavor": "s3-compat",
                "sts-enabled": True,
            },
            "storage-credential": {
                "type": "s3",
                "credential-type": "access-key",
                "access-key-id": "lakekeeper",
                "secret-access-key": os.environ["S3_LAKEKEEPER_SECRET"],
            },
        },
    )
    print(f"catalog: created warehouse {WAREHOUSE}")
    return created["warehouse-id"] if "warehouse-id" in created else created["id"]


def ensure_namespace(catalog: Api, warehouse_id: str, name: str) -> str:
    base = f"/catalog/v1/{warehouse_id}/namespaces"
    catalog.call("POST", base, {"namespace": [name]}, ok=(409,))
    loaded = catalog.call("GET", f"{base}/{name}?returnUuid=true")
    return loaded.get("namespace-uuid") or loaded["properties"]["namespace_id"]


def ensure_role(catalog: Api, name: str) -> str:
    catalog.call(
        "POST",
        "/management/v1/role",
        {"name": name, "description": "Mirrors the identity provider group of the same name."},
        ok=(409,),
    )
    found = catalog.call("POST", "/management/v1/search/role", {"search": name})
    return next(role["id"] for role in found["roles"] if role["name"] == name)


def ensure_user(catalog: Api, who: Identity) -> None:
    catalog.call(
        "POST",
        "/management/v1/user",
        {"id": who.user_id, "name": who.client_id, "user-type": "application"},
        ok=(409,),
    )


def grant(catalog: Api, path: str, assignments: list[dict[str, str]]) -> None:
    # One at a time: a batch fails as a whole when any of its grants already exists.
    for assignment in assignments:
        catalog.call("POST", path, {"writes": [assignment]}, ok=(409,))


def catalog_roles(catalog: Api) -> dict[str, str]:
    """Name to id of every role in the catalog."""
    roles: dict[str, str] = {}
    page = ""
    while True:
        result = catalog.call("GET", f"/management/v1/role?pageSize=100{page}")
        roles.update({role["name"]: role["id"] for role in result["roles"]})
        if not result["roles"] or not result.get("next-page-token"):
            return roles
        page = f"&pageToken={result['next-page-token']}"


def set_members(catalog: Api, role_id: str, user_ids: set[str]) -> int:
    """Make the role's members exactly these; returns how many were withdrawn."""
    path = f"/management/v1/permissions/role/{role_id}/assignments"
    current = {
        assignment["user"]
        for assignment in catalog.call("GET", path)["assignments"]
        if assignment["type"] == "assignee" and "user" in assignment
    }
    grant(catalog, path, [{"type": "assignee", "user": user} for user in user_ids - current])
    withdrawn = current - user_ids
    for user in withdrawn:
        catalog.call("POST", path, {"deletes": [{"type": "assignee", "user": user}]})
    return len(withdrawn)


def stored_connections() -> set[str]:
    return {connection["conn_id"] for connection in airflow_json("connections", "list")}


AIRFLOW_MEMBER_ROLE = "domain-member"
AIRFLOW_ROLE_TEMPLATE = "Viewer"


def airflow(*arguments: str) -> str:
    result = subprocess.run(["airflow", *arguments], check=True, capture_output=True, text=True)
    return result.stdout


def airflow_json(*arguments: str) -> list[dict[str, Any]]:
    # Some Airflow builds print log lines to the same stream; the list is the last line.
    lines = airflow(*arguments, "-o", "json").splitlines()
    return json.loads(next(line for line in reversed(lines) if line.startswith("[")))


def ensure_airflow_roles(domain_names: list[str]) -> None:
    """One Airflow role per domain group, and one for what all domain members share.

    The DAG factory names the domain roles in each DAG's access control; a DAG that
    names a role Airflow does not have fails to load, so both roles of every domain
    exist even when the identity provider has only one of the groups.
    """
    permissions = airflow_json("roles", "list", "-p")
    existing = {entry["name"] for entry in airflow_json("roles", "list")}
    wanted = {AIRFLOW_MEMBER_ROLE} | {
        f"domain-{domain}-{role}" for domain in domain_names for role in PEOPLE
    }
    missing = sorted(wanted - existing)
    if missing:
        airflow("roles", "create", *missing)
        print(f"airflow: created roles {', '.join(missing)}")
    if AIRFLOW_MEMBER_ROLE in missing:
        # A viewer without the right to read every DAG; DAGs come per domain.
        for entry in permissions:
            if entry["name"] != AIRFLOW_ROLE_TEMPLATE:
                continue
            actions = [
                action
                for action in entry["action"].split(",")
                if not (entry["resource"] == "DAGs" and action != "menu_access")
            ]
            if actions:
                airflow(
                    "roles",
                    "add-perms",
                    AIRFLOW_MEMBER_ROLE,
                    "-r",
                    entry["resource"],
                    "-a",
                    *actions,
                )
    # Applies each DAG's access control to the roles.
    airflow("sync-perm", "--include-dags")


def store_connections(connections: dict[str, dict[str, str]]) -> None:
    connections = {
        name: {"conn_type": "generic", **connection} for name, connection in connections.items()
    }
    # Imported from a private file so no secret shows up in a process listing.
    with tempfile.TemporaryDirectory() as directory:
        file = Path(directory) / "connections.json"
        file.touch(mode=0o600)
        file.write_text(json.dumps(connections))
        subprocess.run(
            ["airflow", "connections", "import", str(file), "--overwrite"],
            check=True,
            capture_output=True,
        )


def domain_keys(keycloak: Api, domain: str, roles: list[str]) -> dict[str, dict[str, str]]:
    """Everything a domain's tasks log in with, as connections.

    It takes the identity provider and the object store and no engine's own store, so one
    that is down cannot end the keys of the others.
    """
    keys: dict[str, dict[str, str]] = {}
    for client_id, connection, purpose in (
        (f"svc-{domain}", f"domain_{domain}", "pipeline"),
        (f"svc-{domain}-test", f"test_{domain}", "contract test"),
    ):
        service = identity(keycloak, client_id)
        if service is None:
            print(f"domain {domain}: no client {client_id}, so no {purpose} identity")
        else:
            keys[connection] = service.connection
    keys |= {f"landing_{domain}_{kind}": landing_key(domain, kind) for kind in LANDING_KEYS}
    keys[f"artifacts_{domain}"] = artifacts_key(domain)
    if "owner" in roles:
        keys |= warehouse_connections(domain) | clickhouse_access.connections(domain)
    return keys


def platform_keys(keycloak: Api) -> dict[str, dict[str, str]]:
    """What the platform's own tasks log in with, as connections."""
    readers = {name: identity(keycloak, client_id) for client_id, name in READERS.items()}
    return {
        ARTIFACTS_READER: artifacts_key(None),
        # The catalog lists what the two hold, as a role and a user that can read no table.
        "catalog_warehouse": {
            "login": "catalog_reader",
            "password": os.environ["WAREHOUSE_CATALOG_PASSWORD"],
            "host": WAREHOUSE_HOST,
        },
        "catalog_clickhouse": clickhouse_access.catalog_connection(),
        **{name: reader.connection for name, reader in readers.items() if reader},
    }


def sync_lake_domain(
    catalog: Api,
    warehouse_id: str,
    groups: dict[str, list[dict[str, str]]],
    domain: str,
    roles: list[str],
) -> None:
    """One domain's namespaces, roles and members in the lake's catalog."""
    namespaces = {
        layer: ensure_namespace(catalog, warehouse_id, f"{domain}__{layer}") for layer in LAYERS
    }
    for role in roles:
        role_id = ensure_role(catalog, f"domain-{domain}-{role}")
        for layer, namespace in namespaces.items():
            path = f"/management/v1/permissions/namespace/{namespace}/assignments"
            wanted = set(GRANTS[role].get(layer, ()))
            grant(catalog, path, [{"type": action, "role": role_id} for action in wanted])
            # A right this role had under an earlier version of these rules goes.
            held = {
                one["type"]
                for one in catalog.call("GET", path)["assignments"]
                if one.get("role") == role_id
            }
            for action in held - wanted:
                catalog.call("POST", path, {"deletes": [{"type": action, "role": role_id}]})
                print(f"domain {domain}: withdrew {action} on {layer} from role {role}")
        services = {
            f"oidc~{member['id']}": member["username"]
            for member in groups[f"domain-{domain}-{role}"]
            if member["username"].startswith(SERVICE_ACCOUNT)
        }
        for user_id, name in services.items():
            catalog.call(
                "POST",
                "/management/v1/user",
                {"id": user_id, "name": name, "user-type": "application"},
                ok=(409,),
            )
        withdrawn = set_members(catalog, role_id, set(services))
        if withdrawn:
            print(f"domain {domain}: withdrew {withdrawn} member(s) from role {role}")
    print(f"domain {domain}: namespaces and roles {', '.join(sorted(roles))} in place")


def pipeline_identities(
    groups: dict[str, list[dict[str, str]]],
) -> tuple[dict[str, set[str]], dict[str, str]]:
    """Per domain the groups its pipeline identity is in, and that identity's id."""
    held: dict[str, set[str]] = {}
    ids: dict[str, str] = {}
    for name, members in groups.items():
        for member in members:
            username = member["username"]
            if username.startswith(f"{SERVICE_ACCOUNT}svc-") and not username.endswith("-test"):
                domain = username.removeprefix(f"{SERVICE_ACCOUNT}svc-")
                held.setdefault(domain, set()).add(name)
                ids[domain] = f"oidc~{member['id']}"
    return held, ids


def catalog_pages(catalog: Api, path: str, key: str) -> list[Any]:
    """Every entry of a paged list of the catalog's Iceberg API."""
    found: list[Any] = []
    page = ""
    while True:
        result = catalog.call("GET", f"{path}?pageSize={PAGE}{page}")
        found += result.get(key) or []
        if not result.get(key) or not result.get("next-page-token"):
            return found
        page = f"&pageToken={result['next-page-token']}"


def lake_gold_tables(catalog: Api, warehouse_id: str) -> list[tuple[str, str]]:
    """Schema and name of every table in a gold namespace, whatever the contracts say."""
    base = f"/catalog/v1/{warehouse_id}/namespaces"
    schemas = [
        namespace[0]
        for namespace in catalog_pages(catalog, base, "namespaces")
        if len(namespace) == 1 and namespace[0].endswith("__gold")
    ]
    return [
        (schema, found["name"])
        for schema in schemas
        for found in catalog_pages(catalog, f"{base}/{schema}/tables", "identifiers")
        if not naming.is_being_built(found["name"])
    ]


def share_lake_table(
    catalog: Api, warehouse_id: str, schema: str, table: str, users: set[str], withdraw: bool
) -> None:
    """Make the pipelines of other domains that read a lake table directly exactly these."""
    loaded = catalog.call(
        "GET", f"/catalog/v1/{warehouse_id}/namespaces/{schema}/tables/{table}", ok=(404,)
    )
    # A table that is built anew is a new table to the catalog, so a reader gets it back
    # in the round after the build.
    table_id = loaded.get("metadata", {}).get("table-uuid")
    if not table_id:
        return
    path = f"/management/v1/permissions/warehouse/{warehouse_id}/table/{table_id}/assignments"
    held = {
        (one["type"], one["user"])
        for one in catalog.call("GET", path)["assignments"]
        if one["type"] in SHARED and "user" in one
    }
    wanted = {(action, user) for user in users for action in SHARED}
    give, take = policy.reconcile(held, wanted, withdraw)
    grant(catalog, path, [{"type": action, "user": user} for action, user in give])
    for action, user in take:
        catalog.call("POST", path, {"deletes": [{"type": action, "user": user}]})
    if give or take:
        print(f"catalog: {schema}.{table} is read directly by {len(users)} other domain(s)")


def share_lake_tables(
    catalog: Api, warehouse_id: str, wanted: dict[tuple[str, str], set[str]], withdraw: bool
) -> list[str]:
    """Every gold table in the lake, so that a right outlives no contract; returns failures."""
    failed = []
    for schema, table in lake_gold_tables(catalog, warehouse_id):
        try:
            share_lake_table(
                catalog, warehouse_id, schema, table, wanted.get((schema, table), set()), withdraw
            )
        except SYNC_ERRORS as error:
            failed.append(f"{schema}.{table}")
            print(f"catalog: sharing {schema}.{table} failed, the others go on: {error}")
    return failed


# Every SELECT on a table and every USAGE on a schema in a gold schema, read from the
# rights themselves rather than from what this script once gave.
WAREHOUSE_TABLE_RIGHTS = """
    SELECT n.nspname, c.relname, COALESCE(r.rolname, 'public')
    FROM pg_class AS c
    JOIN pg_namespace AS n ON n.oid = c.relnamespace
    CROSS JOIN LATERAL aclexplode(c.relacl) AS a
    LEFT JOIN pg_roles AS r ON r.oid = a.grantee
    WHERE RIGHT(n.nspname, 6) = '__gold' AND a.privilege_type = 'SELECT'
"""
WAREHOUSE_SCHEMA_RIGHTS = """
    SELECT n.nspname, COALESCE(r.rolname, 'public')
    FROM pg_namespace AS n
    CROSS JOIN LATERAL aclexplode(n.nspacl) AS a
    LEFT JOIN pg_roles AS r ON r.oid = a.grantee
    WHERE RIGHT(n.nspname, 6) = '__gold' AND a.privilege_type = 'USAGE'
"""


def grantee(role: str) -> sql.Composable:
    # A right given to everyone has no role to name; PUBLIC is a word of the language.
    return sql.SQL("PUBLIC") if role == policy.EVERYONE else sql.Identifier(role)


def share_warehouse_tables(wanted: set[tuple[str, str, str]], withdraw: bool) -> list[str]:
    """The same for Postgres: SELECT per table and USAGE on its schema to a domain's role."""
    failed = []
    with warehouse() as connection:
        known = {role for (role,) in connection.execute("SELECT rolname FROM pg_roles")}
        tables = {
            (schema, table)
            for schema, table in connection.execute(
                "SELECT schemaname, tablename FROM pg_tables WHERE RIGHT(schemaname, 6) = '__gold'"
            )
        }
        wanted = {(s, t, r) for s, t, r in wanted if (s, t) in tables and r in known}
        held = {
            (s, t, r)
            for s, t, r in connection.execute(WAREHOUSE_TABLE_RIGHTS)
            if policy.outsider(s, r)
        }
        give, take = policy.reconcile(held, wanted, withdraw)
        usage_held = {
            (s, r) for s, r in connection.execute(WAREHOUSE_SCHEMA_RIGHTS) if policy.outsider(s, r)
        }
        usage_give, usage_take = policy.reconcile(
            usage_held, {(s, r) for s, _, r in wanted}, withdraw
        )
        statements = (
            [("GRANT USAGE ON SCHEMA {} TO {}", (s,), r) for s, r in usage_give]
            + [("GRANT SELECT ON {} TO {}", (s, t), r) for s, t, r in give]
            + [("REVOKE SELECT ON {} FROM {}", (s, t), r) for s, t, r in take]
            + [("REVOKE USAGE ON SCHEMA {} FROM {}", (s,), r) for s, r in usage_take]
        )
        for statement, name, role in statements:
            target = ".".join(name)
            try:
                connection.execute(sql.SQL(statement).format(sql.Identifier(*name), grantee(role)))
            except psycopg.Error as error:
                failed.append(target)
                print(f"warehouse: {statement.split()[0]} on {target} failed: {error}")
                continue
            print(f"warehouse: {statement.format(target, role)}")
        # A REVOKE takes away only what the owner gave; one given by someone else stays
        # without an error, so it is read back.
        stayed = {
            (s, t, r) for s, t, r in connection.execute(WAREHOUSE_TABLE_RIGHTS) if (s, t, r) in take
        }
        for schema, table, role in sorted(stayed):
            failed.append(f"{schema}.{table}")
            print(f"warehouse: {role} still reads {schema}.{table}; not given by its owner")
    return failed


def share_tables(
    catalog: Api,
    warehouse_id: str | None,
    groups: dict[str, list[dict[str, str]]],
    withdraw: bool,
) -> list[str]:
    """Let a pipeline read a table of another domain directly where it may see all of it.

    Returns what failed. Without a warehouse id the lake did not answer and is left out.
    Each store goes on when the other fails, and each table when another table fails.
    """
    held, ids = pipeline_identities(groups)
    lake: dict[tuple[str, str], set[str]] = {}
    in_warehouse: set[tuple[str, str, str]] = set()
    in_clickhouse: set[policy.Right] = set()
    for store, schema, table, domain in policy.shares(policy.gold_tables(PRODUCTS), held):
        if store == WAREHOUSE_DATABASE:
            in_warehouse.add((schema, table, f"domain_{domain}"))
        elif store == clickhouse_access.STORE:
            in_clickhouse.add((schema, table, f"domain_{domain}"))
        else:
            lake.setdefault((schema, table), set()).add(ids[domain])
    failed: list[str] = []
    in_lake = (
        [("lake", lambda: share_lake_tables(catalog, warehouse_id, lake, withdraw))]
        if warehouse_id
        else []
    )
    for name, share in (
        *in_lake,
        ("warehouse", lambda: share_warehouse_tables(in_warehouse, withdraw)),
        ("clickhouse", lambda: clickhouse_access.share_tables(in_clickhouse, withdraw)),
        ("clickhouse", clickhouse_access.close_strays),
    ):
        try:
            failed += share()
        except SYNC_ERRORS as error:
            failed.append(f"shared tables in the {name}")
            print(f"shared tables in the {name}: failed, the rest goes on: {error}")
    return failed


def most_domains_gone(groups: dict[str, list[dict[str, str]]], roles: dict[str, str]) -> bool:
    """Whether the identity provider suddenly knows fewer than half the groups the catalog has.

    That is far more likely a wrong answer than a decision, and withdrawing on it would
    remove roles and keys that take work to bring back.
    """
    known = {name for name in roles if GROUP.match(name)}
    return len(known) >= 4 and len(known & set(groups)) < len(known) / 2


def attempt[T](what: str, step: Callable[[], T], failed: list[str]) -> T | None:
    """Do one part of a round; when it fails, say so, keep its name and let the rest go on."""
    try:
        return step()
    except SYNC_ERRORS as error:
        failed.append(what)
        print(f"{what}: failed, the rest goes on: {error}")
        return None


def grant_trino(keycloak: Api, catalog: Api, warehouse_id: str) -> None:
    # Trino reaches the catalog as one identity for all its users, so it holds rights on
    # the whole warehouse; what each user may do is decided by the policy engine.
    trino = identity(keycloak, TRINO_CLIENT, with_secret=False)
    if trino:
        ensure_user(catalog, trino)
        grant(
            catalog,
            f"/management/v1/permissions/warehouse/{warehouse_id}/assignments",
            [
                {"type": action, "user": trino.user_id}
                for action in ("describe", "select", "create", "modify")
            ],
        )


def sync_lake(
    keycloak: Api, catalog: Api, groups: dict[str, list[dict[str, str]]], failed: list[str]
) -> tuple[str, dict[str, str]]:
    """The lake's catalog: its warehouse, every domain in it and Trino; returns the
    warehouse and the roles that were there before."""
    warehouse_id = ensure_warehouse(catalog)
    roles_before = catalog_roles(catalog)
    for domain, roles in sorted(domains(groups).items()):
        attempt(
            f"{domain} in the lake",
            partial(sync_lake_domain, catalog, warehouse_id, groups, domain, roles),
            failed,
        )
    attempt("trino in the lake", partial(grant_trino, keycloak, catalog, warehouse_id), failed)
    return warehouse_id, roles_before


def sync_clickhouse(owners: list[str], keys: dict[str, dict[str, str]], failed: list[str]) -> None:
    # First: every domain gives these two their rights on its databases.
    clickhouse_access.ensure_readers()
    for domain in owners:
        # A domain whose key failed is reported already, and keeps the one it had.
        if key := keys.get(f"landing_{domain}_reader"):
            attempt(
                f"{domain} in the clickhouse",
                partial(clickhouse_access.domain_users, domain, key),
                failed,
            )


def main() -> None:
    secret = os.environ["OIDC_PLATFORM_ADMIN_SECRET"]
    # Two tokens: the one the catalog receives is not valid for the identity provider's
    # admin API.
    admin = token(ADMIN_CLIENT, secret)
    keycloak = Api(f"{KEYCLOAK}/admin/realms/{REALM}", token(ADMIN_CLIENT, secret, "kc-admin-api"))
    groups = memberships(keycloak)
    # First, and without the catalog: this is what ends a person's access in Trino.
    load_policy_data(groups)

    found = sorted(domains(groups).items())
    current = {domain for domain, _ in found}
    owners = [domain for domain, roles in found if "owner" in roles]
    failed: list[str] = []
    # Next, and stored before any engine's store is asked anything: these keys last an hour,
    # so a store that is down would otherwise stop the products on every engine.
    connections: dict[str, dict[str, str]] = (
        attempt("keys of the platform", partial(platform_keys, keycloak), failed) or {}
    )
    for domain, roles in found:
        keys = attempt(f"keys of {domain}", partial(domain_keys, keycloak, domain, roles), failed)
        connections |= keys or {}
    in_airflow = connections
    if NAMESPACE:
        attempt("storing the Secrets", partial(store_secrets, connections), failed)
        print(f"kubernetes: identities {', '.join(sorted(connections)) or '(none)'}")
        # Airflow gives any task any connection, so there it holds none of a domain: the
        # pod of a product's task takes them from the Secrets.
        of_domains = set().union(*map(domain_connections, current))
        in_airflow = {name: held for name, held in connections.items() if name not in of_domains}
    attempt("storing the connections", partial(store_connections, in_airflow), failed)

    catalog = Api(LAKEKEEPER, admin)
    warehouse_id, roles_before = attempt(
        "all domains in the lake", partial(sync_lake, keycloak, catalog, groups, failed), failed
    ) or (None, {})
    for domain in owners:
        attempt(f"{domain} in the warehouse", partial(warehouse_role, domain), failed)
    attempt(
        "all domains in the clickhouse",
        partial(sync_clickhouse, owners, connections, failed),
        failed,
    )
    # Without the lake there is nothing to hold the groups against. The direct reads then go
    # without this brake, as Trino's rights always do: they come back in the next round.
    withdraw = True
    if most_domains_gone(groups, roles_before) and not os.environ.get("SYNC_ALLOW_MASS_WITHDRAWAL"):
        withdraw = False
        print(
            "most domain groups are gone from the identity provider; nothing is withdrawn. "
            "Set SYNC_ALLOW_MASS_WITHDRAWAL=1 for one round if that is intended"
        )
    # A direct read is taken away whatever else failed: it needs only the identity
    # provider's answer, read in full above, and it comes back in the next round.
    shared_failed = share_tables(catalog, warehouse_id, groups, withdraw)
    withdraw = withdraw and not failed
    failed += shared_failed

    if withdraw:
        retire_warehouse_roles(current)
        clickhouse_access.retire_users(current)
        if NAMESPACE:
            # The sync may not list Secrets. The catalog still has a role for a domain that is
            # gone, which is why its Secrets go before that role does.
            known = current | set(domains(dict.fromkeys(roles_before, [])))
            for name in sorted(set().union(*map(domain_connections, known)) - set(connections)):
                remove_secret(name)
        for name, role_id in roles_before.items():
            if GROUP.match(name) and name not in groups:
                catalog.call("DELETE", f"/management/v1/role/{role_id}")
                print(f"catalog: removed role {name}, its group is gone")
    ensure_airflow_roles(sorted(current))
    if withdraw:
        for name in stored_connections() - set(in_airflow):
            if name.startswith(OWNED_CONNECTIONS):
                subprocess.run(
                    ["airflow", "connections", "delete", name], check=True, capture_output=True
                )
                print(f"airflow: removed connection {name}")
    print(f"airflow: connections {', '.join(sorted(in_airflow)) or '(none)'}")
    if failed:
        raise RuntimeError(f"failed this round: {', '.join(failed)}")


def keep(name: str, document: dict[str, Any]) -> None:
    """Leave a record where the policy data lives, with the rights this script has."""
    if NAMESPACE:
        kube_apply(
            "configmaps",
            {"metadata": {"name": name}, "data": {"record.json": json.dumps(document)}},
        )
        return
    response = requests.put(
        f"{OPA}/v1/data/access_sync/{name.replace('-', '_')}",
        json=document,
        headers={"Authorization": f"Bearer {os.environ['OPA_ADMIN_TOKEN']}"},
        timeout=30,
    )
    response.raise_for_status()


def recorded(a_round: Callable[[], None]) -> None:
    """Run a round and leave behind how it ended, so a failed one does not pass unseen."""
    started = time.time_ns()
    error: BaseException | None = None
    try:
        a_round()
    except Exception as caught:
        error = caught
        raise
    finally:
        last = sync_status.record(started, time.time_ns(), ROUND_SECONDS, error)
        try:
            keep(sync_status.LAST_ROUND, last)
            if not error:
                keep(sync_status.LAST_SUCCESS, {"finished_ns": last["finished_ns"]})
        except SYNC_ERRORS as unkept:
            # The round stands as it ended; a record that is missing shows as a late round.
            print(f"the record of this round was not kept: {unkept}")


def repeat(seconds: int) -> None:
    while True:
        time.sleep(seconds)
        try:
            recorded(main)
        except SYNC_ERRORS as error:
            # Keep going: the next round may find the service back.
            print(f"sync failed, retrying in {seconds}s: {error}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--every", type=int, help="keep syncing, this many seconds apart")
    every = parser.parse_args().every
    if every:
        repeat(every)
    else:
        recorded(main)
