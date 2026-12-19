"""Log a person in through the identity provider and query Trino as that person.

The app holds no rights of its own on the data: every query carries the token of whoever
is looking, so Trino applies that person's column masks and row filters.
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.parse

import pandas as pd
import requests
import streamlit as st
import trino

CLIENT = "dashboard"
SECRET = os.environ["OIDC_DASHBOARD_SECRET"]
# The browser reaches the identity provider on localhost, this container inside the network.
BROWSER_REALM = os.environ["OIDC_BROWSER_REALM_URL"]
TOKEN_ENDPOINT = os.environ["OIDC_REALM_URL"] + "/protocol/openid-connect/token"
APP_URL = os.environ["APP_URL"]
STATE_SECONDS = 600


def _sign(value: str) -> str:
    return hmac.new(SECRET.encode(), value.encode(), hashlib.sha256).hexdigest()


def _new_state() -> str:
    # The session does not survive the trip to the identity provider, so the state
    # proves by itself that this app issued it, and when.
    value = f"{int(time.time())}.{secrets.token_urlsafe(16)}"
    return f"{value}.{_sign(value)}"


def _state_is_ours(state: str) -> bool:
    value, _, signature = state.rpartition(".")
    issued = value.split(".")[0]
    return (
        hmac.compare_digest(signature, _sign(value))
        and issued.isdigit()
        and time.time() - int(issued) < STATE_SECONDS
    )


def _tokens(**form: str) -> dict:
    response = requests.post(
        TOKEN_ENDPOINT,
        data={"client_id": CLIENT, "client_secret": SECRET, **form},
        # The identity provider names itself in a token after the address the browser
        # used, and refreshes a token only for a request under that same name.
        # Behind a router that ends TLS it learns the scheme from the second header, and
        # ignores it elsewhere.
        headers={
            "Host": urllib.parse.urlsplit(BROWSER_REALM).netloc,
            "X-Forwarded-Proto": urllib.parse.urlsplit(BROWSER_REALM).scheme,
        },
        timeout=30,
    )
    response.raise_for_status()
    tokens = response.json()
    tokens["expires_at"] = time.time() + tokens["expires_in"] - 30
    return tokens


def _login_url() -> str:
    query = urllib.parse.urlencode(
        {
            "client_id": CLIENT,
            "redirect_uri": APP_URL,
            "response_type": "code",
            "scope": "openid",
            "state": _new_state(),
        }
    )
    return f"{BROWSER_REALM}/protocol/openid-connect/auth?{query}"


def access_token() -> str:
    """The person's token; stops the page with a login link when there is none."""
    tokens = st.session_state.get("tokens")
    if tokens and time.time() >= tokens["expires_at"]:
        try:
            tokens = _tokens(grant_type="refresh_token", refresh_token=tokens["refresh_token"])
        except requests.HTTPError:
            tokens = None
    params = st.query_params
    if not tokens and "code" in params and _state_is_ours(params.get("state", "")):
        tokens = _tokens(grant_type="authorization_code", code=params["code"], redirect_uri=APP_URL)
        st.query_params.clear()
    if not tokens:
        st.session_state.pop("tokens", None)
        st.title("Sales overview")
        st.markdown(f'<a href="{_login_url()}" target="_self">Log in</a>', unsafe_allow_html=True)
        st.stop()
    st.session_state["tokens"] = tokens
    return tokens["access_token"]


def username(token: str) -> str:
    claims = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))[
        "preferred_username"
    ]


def query(token: str, sql: str) -> pd.DataFrame:
    connection = trino.dbapi.connect(
        host=os.environ["TRINO_HOST"],
        port=int(os.environ["TRINO_PORT"]),
        user=username(token),
        http_scheme="https",
        verify=os.environ["TRINO_CA"],
        auth=trino.auth.JWTAuthentication(token),
    )
    cursor = connection.cursor()
    cursor.execute(sql)
    return pd.DataFrame(cursor.fetchall(), columns=[column[0] for column in cursor.description])


def logout() -> None:
    st.session_state.pop("tokens", None)
