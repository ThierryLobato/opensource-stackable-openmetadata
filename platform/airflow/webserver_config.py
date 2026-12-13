"""People log in to Airflow through the identity provider.

Their groups decide what they get: members of `platform-admin` administer Airflow,
members of a domain group get the role of the same name, which the DAG factory gives
access to that domain's DAGs. Anyone else can log in and sees nothing.
"""

import os

from airflow.providers.fab.auth_manager.security_manager.override import (
    FabAirflowSecurityManagerOverride,
)
from flask_appbuilder.const import AUTH_OAUTH

# Airflow reaches the identity provider inside the network; the browser from outside.
REALM = os.environ["OIDC_REALM_URL"]
BROWSER_REALM = os.environ["OIDC_BROWSER_REALM_URL"]
ADMIN_GROUP = "platform-admin"
DOMAIN_PREFIX = "domain-"
# What every domain member may do besides the DAGs of the own domain.
MEMBER_ROLE = "domain-member"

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
            "client_id": "airflow",
            # Only the API server holds it; the command line tools load this file too.
            "client_secret": os.environ.get("OIDC_AIRFLOW_SECRET", ""),
            "api_base_url": f"{REALM}/protocol/",
            "access_token_url": f"{REALM}/protocol/openid-connect/token",
            "authorize_url": f"{BROWSER_REALM}/protocol/openid-connect/auth",
            "jwks_uri": f"{REALM}/protocol/openid-connect/certs",
            "client_kwargs": {"scope": "openid"},
        },
    }
]


class DomainSecurityManager(FabAirflowSecurityManagerOverride):
    def get_oauth_user_info(self, provider: str, resp: dict) -> dict:
        # The claims of the ID token, whose signature was checked at login. Asking the
        # identity provider's userinfo endpoint instead fails here: the token names the
        # address the browser used, which is not the address Airflow reaches it at.
        claims = resp.get("userinfo") or {}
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
            names = ["Admin"]
        else:
            names = [group for group in groups if group.startswith(DOMAIN_PREFIX)]
            if names:
                names.append(MEMBER_ROLE)
        roles = [self.find_role(name) for name in names]
        return [role for role in roles if role] or [self.find_role("Public")]


SECURITY_MANAGER_CLASS = DomainSecurityManager
