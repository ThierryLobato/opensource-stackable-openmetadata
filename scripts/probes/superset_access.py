"""What Superset lets each kind of person see, and as whom it asks Trino.

Runs inside Superset. It gives the example people the token their own login would,
then asks through Superset's own connection and dataset. The people stay behind as
Superset users, exactly as their first login would leave them; their tokens do not.
"""

import datetime
import os
import sys

import requests
from superset.app import create_app

app = create_app()
app.app_context().push()

from superset import db, security_manager  # noqa: E402
from superset.connectors.sqla.models import SqlaTable  # noqa: E402
from superset.exceptions import OAuth2RedirectError  # noqa: E402
from superset.models.core import Database, DatabaseUserOAuth2Tokens  # noqa: E402
from superset.utils.core import override_user  # noqa: E402

REVENUE = "orders__fct_revenue_per_day"
CUSTOMERS = "lake.sales__gold.customers__dim_customers"
CONSUMER = ["domain-sales-consumer"]
PRODUCTS = "sales__orders and sales__customers"


def token(name: str) -> str:
    response = requests.post(
        os.environ["OIDC_REALM_URL"] + "/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "trino-cli",
            "username": name,
            "password": os.environ["DEMO_USER_PASSWORD"],
            "scope": "openid trino",
        },
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["access_token"]


def person(database: Database, name: str, groups: list[str], signed_in: bool) -> object:
    """The Superset user a login with these groups gives, with or without a Trino token."""
    roles = security_manager._oauth_calculate_user_roles({"role_keys": groups})
    user = security_manager.find_user(name)
    if user is None:
        user = security_manager.add_user(name, name, "example", f"{name}@example.com", roles)
    user.roles = roles
    tokens = db.session.query(DatabaseUserOAuth2Tokens)
    tokens.filter_by(user_id=user.id, database_id=database.id).delete()
    if signed_in:
        db.session.add(
            DatabaseUserOAuth2Tokens(
                user_id=user.id,
                database_id=database.id,
                access_token=token(name),
                access_token_expiration=datetime.datetime.now() + datetime.timedelta(minutes=4),
                refresh_token=None,
            )
        )
    db.session.commit()
    return user


def main() -> int:
    database = db.session.query(Database).filter_by(database_name="Trino").one()
    revenue = db.session.query(SqlaTable).filter_by(table_name=REVENUE).one_or_none()
    if revenue is None:
        # A platform on which no product ran yet has nothing to look at.
        print(f"not checked: run the DAGs {PRODUCTS} once, then the Superset sync")
        return 0
    metrics = {metric.metric_name: metric.expression for metric in revenue.metrics}
    by_store = (
        f"SELECT COUNT(DISTINCT store_id) AS stores, {metrics['net_revenue']} AS net_revenue "
        f"FROM lake.{revenue.schema}.{revenue.table_name}"
    )
    names = f"SELECT COUNT(customer_name) AS names FROM {CUSTOMERS}"
    failures = []

    def expect(what: str, holds: bool) -> None:
        if not holds:
            failures.append(what)

    anna = person(database, "anna", CONSUMER, signed_in=True)
    with override_user(anna):
        expect("anna may open the dataset", security_manager.can_access_datasource(revenue))
        try:
            seen = database.get_df(by_store).to_dict("records")[0]
        except Exception as error:
            if "does not exist" not in str(error):
                raise
            seen = None
        if seen:
            expect("anna sees the revenue of exactly her one store", seen["stores"] == 1)
            expect("anna gets a figure from the metric", seen["net_revenue"] is not None)
            expect("anna sees no customer names", database.get_df(names)["names"][0] == 0)

    if seen:
        frank = person(database, "frank", CONSUMER, signed_in=True)
        with override_user(frank):
            seen = database.get_df(by_store).to_dict("records")[0]
            expect("frank sees no revenue of a store that is not his", seen["stores"] == 0)
    else:
        print(f"partly checked: run the DAGs {PRODUCTS} once to check what people see")

    anna = person(database, "anna", CONSUMER, signed_in=False)
    with override_user(anna):
        try:
            database.get_df(by_store)
            expect("without a token of her own anna gets nothing", False)
        except OAuth2RedirectError:
            pass

    carol = person(database, "carol", [], signed_in=False)
    with override_user(carol):
        expect(
            "someone outside the domain may not open the dataset",
            not security_manager.can_access_datasource(revenue),
        )

    for failure in failures:
        print(f"not true: {failure}")
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
