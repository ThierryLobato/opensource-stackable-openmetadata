import json
from pathlib import Path

REALM = Path(__file__).resolve().parents[2] / "platform" / "keycloak" / "realm.json"


def test_a_login_returns_to_one_address_per_service_and_no_pattern() -> None:
    clients = json.loads(REALM.read_text())["clients"]
    returning = {c["clientId"]: c["redirectUris"] for c in clients if c.get("redirectUris")}
    assert set(returning) == {"airflow", "superset", "dashboard", "openmetadata-ui"}
    for client, addresses in returning.items():
        assert not [a for a in addresses if "*" in a], client
