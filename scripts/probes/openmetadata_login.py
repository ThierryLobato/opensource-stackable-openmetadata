"""Log in to OpenMetadata as the example people and report what each one is there.

Runs on the host, like a browser would: the page sends the person to the identity
provider with a one-time challenge and trades the code it gets back for a token.
A first login registers the person, as the page does. Prints one line per person as JSON.
"""

import base64
import hashlib
import html
import http.cookiejar
import json
import os
import re
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request

OPENMETADATA = os.environ.get("OPENMETADATA_URL", "http://localhost:8585")
REALM = os.environ.get("OIDC_BROWSER_REALM_URL", "http://localhost:8082/realms/platform")
CLIENT = "openmetadata-ui"
CALLBACK = f"{OPENMETADATA}/callback"
FORM_ACTION = re.compile(r'<form[^>]+action="([^"]+)"')


class LocalhostPolicy(http.cookiejar.DefaultCookiePolicy):
    """A browser treats localhost as secure and returns secure cookies over HTTP."""

    def return_ok_secure(
        self, cookie: http.cookiejar.Cookie, request: urllib.request.Request
    ) -> bool:
        return True


def new_browser() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar(LocalhostPolicy()))
    )


def sign_in(
    browser: urllib.request.OpenerDirector,
    username: str,
    password: str,
    challenge: str,
    **extra: str,
) -> tuple[str, str]:
    """Log in at the identity provider; return the address and the page that follow."""
    query = urllib.parse.urlencode(
        {
            "client_id": CLIENT,
            "redirect_uri": CALLBACK,
            "response_type": "code",
            # The scopes the OpenMetadata page asks for.
            "scope": "openid email profile",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            **extra,
        }
    )
    with browser.open(f"{REALM}/protocol/openid-connect/auth?{query}", timeout=30) as page:
        action = html.unescape(FORM_ACTION.search(page.read().decode())[1])
    form = urllib.parse.urlencode({"username": username, "password": password}).encode()
    return submit(browser, action, form)


def submit(browser: urllib.request.OpenerDirector, action: str, form: bytes) -> tuple[str, str]:
    try:
        with browser.open(action, data=form, timeout=60) as landed:
            return landed.geturl(), landed.read().decode()
    except urllib.error.HTTPError as error:
        # OpenMetadata serves its page for the callback address with status 404.
        return error.geturl(), ""


def id_token(username: str, password: str) -> str:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    browser = new_browser()
    address, _ = sign_in(browser, username, password, challenge.decode())
    code = urllib.parse.parse_qs(urllib.parse.urlparse(address).query).get("code")
    if not code:
        raise RuntimeError(f"{username} was not sent back to OpenMetadata with a code")
    exchange = urllib.parse.urlencode(
        {
            "grant_type": "authorization_code",
            "client_id": CLIENT,
            "redirect_uri": CALLBACK,
            "code": code[0],
            "code_verifier": verifier,
        }
    ).encode()
    with browser.open(f"{REALM}/protocol/openid-connect/token", data=exchange) as response:
        return json.load(response)["id_token"]


def call(path: str, token: str | None = None, body: object = None) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"{OPENMETADATA}/api/v1{path}", data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, {}


def profile(username: str, password: str) -> dict:
    token = id_token(username, password)
    status, user = call("/users/loggedInUser?fields=teams", token)
    if status == 404:
        call("/users", token, {"name": username, "email": f"{username}@example.com"})
        status, user = call("/users/loggedInUser?fields=teams", token)
    return {
        "user": username,
        "status": status,
        "seen_as": user.get("name"),
        "admin": user.get("isAdmin", False),
        "teams": sorted(team["name"] for team in user.get("teams", [])),
    }


def main() -> int:
    password = os.environ["DEMO_USER_PASSWORD"]
    print(json.dumps({"user": None, "status": call("/users")[0]}))
    for username in sys.argv[1:]:
        print(json.dumps(profile(username, password)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
