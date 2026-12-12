"""Log in to Airflow as the example people and report which DAGs each one sees.

Runs on the host, like a browser would: Airflow sends the person to the identity
provider, which sends them back with a code. Prints one line per person as JSON.
"""

import html
import http.cookiejar
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

AIRFLOW = os.environ.get("AIRFLOW_URL", "http://localhost:8080")
FORM_ACTION = re.compile(r'<form[^>]+action="([^"]+)"')


class LocalhostPolicy(http.cookiejar.DefaultCookiePolicy):
    """A browser treats localhost as secure and returns secure cookies over HTTP."""

    def return_ok_secure(
        self, cookie: http.cookiejar.Cookie, request: urllib.request.Request
    ) -> bool:
        return True


def visible_dags(username: str, password: str) -> list[str]:
    cookies = http.cookiejar.CookieJar(LocalhostPolicy())
    browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookies))
    with browser.open(f"{AIRFLOW}/auth/login/keycloak", timeout=30) as page:
        action = html.unescape(FORM_ACTION.search(page.read().decode())[1])
    form = urllib.parse.urlencode({"username": username, "password": password}).encode()
    browser.open(action, data=form, timeout=60).close()
    token = next((cookie.value for cookie in cookies if cookie.name == "_token"), None)
    if token is None:
        raise RuntimeError(f"{username} got no Airflow session")
    request = urllib.request.Request(
        f"{AIRFLOW}/api/v2/dags?limit=1000", headers={"Authorization": f"Bearer {token}"}
    )
    try:
        with browser.open(request, timeout=30) as response:
            return sorted(dag["dag_id"] for dag in json.load(response)["dags"])
    except urllib.error.HTTPError as error:
        # Someone without a single DAG is refused the list altogether.
        if error.code == 403:
            return []
        raise


def main() -> int:
    password = os.environ["DEMO_USER_PASSWORD"]
    for username in sys.argv[1:]:
        print(json.dumps({"user": username, "dags": visible_dags(username, password)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
