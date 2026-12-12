"""Print a short-lived access token for the identity in LAKE_CLIENT_ID and LAKE_CLIENT_SECRET.

For tools that take a ready-made token instead of fetching one themselves.
"""

import os

import requests


def main() -> None:
    response = requests.post(
        os.environ["LAKE_TOKEN_URI"],
        data={
            "grant_type": "client_credentials",
            "client_id": os.environ["LAKE_CLIENT_ID"],
            "client_secret": os.environ["LAKE_CLIENT_SECRET"],
        },
        timeout=30,
    )
    response.raise_for_status()
    print(response.json()["access_token"])


if __name__ == "__main__":
    main()
