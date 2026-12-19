"""Superset: people log in through the identity provider and query as themselves.

Superset holds no right to read data. Every query goes to Trino with the access token
of the person looking, so the policy engine applies that person's row filters and
column masks. What Superset decides is only which datasets a person gets to see.
"""

import os
from urllib.parse import quote, urlsplit

import requests
from flask import Flask
from flask_appbuilder.const import AUTH_OAUTH
from sqlalchemy.engine import URL
from superset.security import SupersetSecurityManager

# Superset reaches the identity provider inside the network; the browser from outside.
REALM = os.environ["OIDC_REALM_URL"]
BROWSER_REALM = os.environ["OIDC_BROWSER_REALM_URL"]
APP_URL = os.environ.get("SUPERSET_URL", "http://localhost:8088")
# Behind a router that ends TLS, the address a login returns to is the one the router was
# asked on. Off elsewhere: the headers that say so are then anyone's to send.
ENABLE_PROXY_FIX = os.environ.get("SUPERSET_BEHIND_PROXY") == "true"
CLIENT = "superset"
CLIENT_SECRET = os.environ.get("OIDC_SUPERSET_SECRET", "")
ADMIN_GROUP = "platform-admin"
DOMAIN_GROUP = "domain-"
DOMAIN_ROLES = ("owner", "consumer")
# What a domain member may do besides seeing the datasets of the own domain.
MEMBER_ROLE = "Gamma"

SECRET_KEY = os.environ["SUPERSET_SECRET_KEY"]
SQLALCHEMY_DATABASE_URI = (
    f"postgresql+psycopg2://superset:{quote(os.environ['SUPERSET_DB_PASSWORD'], safe='')}"
    "@postgres:5432/superset"
)

AUTH_TYPE = AUTH_OAUTH
AUTH_USER_REGISTRATION = True
AUTH_USER_REGISTRATION_ROLE = "Public"
AUTH_ROLES_SYNC_AT_LOGIN = True
OAUTH_PROVIDERS = [
    {
        "name": "keycloak",
        "icon": "fa-key",
        "token_key": "access_token",
        "remote_app": {
            "client_id": CLIENT,
            "client_secret": CLIENT_SECRET,
            "api_base_url": f"{REALM}/protocol/",
            "access_token_url": f"{REALM}/protocol/openid-connect/token",
            "authorize_url": f"{BROWSER_REALM}/protocol/openid-connect/auth",
            "jwks_uri": f"{REALM}/protocol/openid-connect/certs",
            "client_kwargs": {"scope": "openid"},
        },
    }
]

# The token Trino receives is the person's own: Superset asks the identity provider for
# it once per person, with the audience Trino requires, and refreshes it.
DATABASE_OAUTH2_REDIRECT_URI = f"{APP_URL}/api/v1/database/oauth2/"
DATABASE_OAUTH2_CLIENTS = {
    "Trino": {
        "id": CLIENT,
        "secret": CLIENT_SECRET,
        "scope": "openid trino",
        "authorization_request_uri": f"{BROWSER_REALM}/protocol/openid-connect/auth",
        "token_request_uri": f"{REALM}/protocol/openid-connect/token",
        "request_content_type": "data",
    }
}


def verify_trino(url: URL, params: dict, *_: object) -> tuple[URL, dict]:
    """Have the connection that carries a person's token check Trino's certificate.

    Superset 6.1 builds that connection without the certificate the database is
    configured with, so it would trust nothing Trino presents. Fixed in Superset after
    6.1; this can go with the upgrade.
    """
    connect_args = params.get("connect_args", {})
    session = connect_args.get("http_session")
    if session is not None and "verify" in connect_args:
        session.verify = connect_args["verify"]
    return url, params


DB_CONNECTION_MUTATOR = verify_trino


def refresh_as_the_browser(cls: type, config: dict, refresh_token: str) -> dict:
    """Trade a person's refresh token for a new access token.

    The identity provider names itself in a token after the address the browser used,
    and only refreshes a token for a request that uses that same name. Superset's own
    refresh asks under the address inside the network and is refused.
    """
    response = requests.post(
        config["token_request_uri"],
        data={
            "client_id": config["id"],
            "client_secret": config["secret"],
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        # Under the name and scheme the browser used: behind a router that ends TLS the
        # identity provider learns the scheme from this header, and ignores it elsewhere.
        headers={
            "Host": urlsplit(BROWSER_REALM).netloc,
            "X-Forwarded-Proto": urlsplit(BROWSER_REALM).scheme,
        },
        timeout=30,
    )
    if response.status_code == 400:
        # The person's session at the identity provider has ended. Superset drops the
        # token and asks for authorization again only when told so with this error.
        raise cls.oauth2_exception(response.json().get("error_description", "token refused"))
    response.raise_for_status()
    return response.json()


def FLASK_APP_MUTATOR(app: Flask) -> None:  # noqa: N802
    # Only here can the engine be imported: it needs the app this file configures.
    from superset.db_engine_specs.trino import TrinoEngineSpec

    TrinoEngineSpec.get_oauth2_fresh_token = classmethod(refresh_as_the_browser)


# Results are not cached. Should a cache be switched on, it is kept per person: a shared
# one would hand one person the rows another was allowed to see.
FEATURE_FLAGS = {"CACHE_QUERY_BY_USER": True}


def domain_role(domain: str) -> str:
    return f"{DOMAIN_GROUP}{domain}"


class DomainSecurityManager(SupersetSecurityManager):
    def oauth_user_info(self, provider: str, response: dict | None = None) -> dict:
        # The claims of the ID token, whose signature was checked at login. The userinfo
        # endpoint fails here: the token names the address the browser used, which is
        # not the address Superset reaches the identity provider at.
        claims = (response or {}).get("userinfo") or {}
        return {
            "username": claims.get("preferred_username", ""),
            "first_name": claims.get("given_name", ""),
            "last_name": claims.get("family_name", ""),
            "email": claims.get("email", ""),
            "role_keys": claims.get("groups", []),
        }

    def _oauth_calculate_user_roles(self, userinfo: dict) -> list:
        groups = userinfo.get("role_keys", [])
        if ADMIN_GROUP in groups:
            names = {"Admin"}
        else:
            names = {
                domain_role(group[len(DOMAIN_GROUP) :].rsplit("-", 1)[0])
                for group in groups
                if group.startswith(DOMAIN_GROUP) and group.rsplit("-", 1)[-1] in DOMAIN_ROLES
            }
            if names:
                names.add(MEMBER_ROLE)
        roles = [self.find_role(name) for name in sorted(names)]
        return [role for role in roles if role] or [self.find_role("Public")]


CUSTOM_SECURITY_MANAGER = DomainSecurityManager
