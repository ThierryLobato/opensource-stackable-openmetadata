"""Ask the identity provider which domains exist.

A domain exists when the identity provider has a group `domain-<name>-owner`. The
platform keeps no list of its own.
"""

import json
import re
import urllib.parse
import urllib.request

OWNER_GROUP = re.compile(r"^domain-(?P<domain>[a-z][a-z0-9_]*)-owner$")


def _json(request: urllib.request.Request) -> object:
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def domains_in(group_names: list[str]) -> set[str]:
    return {match["domain"] for name in group_names if (match := OWNER_GROUP.match(name))}


def _token(url: str, realm: str, client_id: str, secret: str) -> str:
    form = urllib.parse.urlencode(
        {"grant_type": "client_credentials", "client_id": client_id, "client_secret": secret}
    ).encode()
    return _json(
        urllib.request.Request(f"{url}/realms/{realm}/protocol/openid-connect/token", data=form)
    )["access_token"]


def group_members(url: str, realm: str, client_id: str, secret: str) -> dict[str, list[str]]:
    """Group name to the user names in it, read with a client that may only look."""
    headers = {"Authorization": f"Bearer {_token(url, realm, client_id, secret)}"}
    admin = f"{url}/admin/realms/{realm}"
    groups = _json(urllib.request.Request(f"{admin}/groups?max=10000", headers=headers))
    return {
        group["name"]: [
            member["username"]
            for member in _json(
                urllib.request.Request(
                    f"{admin}/groups/{group['id']}/members?max=10000", headers=headers
                )
            )
        ]
        for group in groups
    }


def group_names(url: str, realm: str, client_id: str, secret: str) -> list[str]:
    return list(group_members(url, realm, client_id, secret))


def known_domains(url: str, realm: str, client_id: str, secret: str) -> set[str]:
    return domains_in(group_names(url, realm, client_id, secret))
