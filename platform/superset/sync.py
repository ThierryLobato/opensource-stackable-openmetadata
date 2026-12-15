"""Bring Superset in line with the files assets.py wrote: the Trino connection, a
dataset per gold table with the metrics its product defines, and a role per domain.

Runs inside Superset's own image, against Superset's own database. It asks Trino
nothing: the columns come from the contracts.
"""

import os
import sys
from pathlib import Path

import yaml
from superset.app import create_app

# Superset's models can only be imported once the app exists.
app = create_app()
app.app_context().push()

from marshmallow import ValidationError  # noqa: E402
from sqlalchemy.sql import delete, insert  # noqa: E402
from superset import db, security_manager  # noqa: E402
from superset.charts.schemas import ImportV1ChartSchema  # noqa: E402
from superset.commands.chart.importers.v1.utils import import_chart  # noqa: E402
from superset.commands.dashboard.importers.v1.utils import (  # noqa: E402
    find_chart_uuids,
    import_dashboard,
    update_id_refs,
)
from superset.commands.database.importers.v1.utils import import_database  # noqa: E402
from superset.commands.dataset.importers.v1.utils import import_dataset  # noqa: E402
from superset.commands.utils import update_chart_config_dataset  # noqa: E402
from superset.connectors.sqla.models import SqlaTable  # noqa: E402
from superset.dashboards.schemas import ImportV1DashboardSchema  # noqa: E402
from superset.databases.schemas import ImportV1DatabaseSchema  # noqa: E402
from superset.datasets.schemas import ImportV1DatasetSchema  # noqa: E402
from superset.models.core import Database  # noqa: E402
from superset.models.dashboard import Dashboard, dashboard_slices  # noqa: E402
from superset.models.slice import Slice  # noqa: E402
from trino.exceptions import HttpError  # noqa: E402

DOMAIN_ROLE = "domain-"
GOLD = "__gold"
DASHBOARDS = Path(__file__).parent / "dashboards"
LOCAL_ADMIN = os.environ.get("SUPERSET_LOCAL_ADMIN")


def load(files: dict[str, str]) -> Database:
    """Create or update the connection and the datasets, owned by nobody.

    The same steps as Superset's own import, without a person: that import makes the
    person running it the owner, and these datasets belong to the products.
    """
    documents = {path: yaml.safe_load(content) for path, content in files.items()}
    try:
        [connection] = [
            ImportV1DatabaseSchema().load(document)
            for path, document in documents.items()
            if path.startswith("databases/")
        ]
        datasets = [
            ImportV1DatasetSchema().load(document)
            for path, document in documents.items()
            if path.startswith("datasets/")
        ]
    except ValidationError as error:
        raise SystemExit(f"superset refuses the files: {error.normalized_messages()}") from error
    try:
        import_database(dict(connection), overwrite=True, ignore_permissions=True)
    except HttpError as error:
        # After saving the connection Superset lists Trino's schemas, and Trino refuses:
        # Superset has no identity of its own there. Nothing here needs that list.
        if "401" not in str(error):
            raise
    database = db.session.query(Database).filter_by(uuid=connection["uuid"]).one()
    for dataset in datasets:
        dataset["database_id"] = database.id
        import_dataset(dataset, overwrite=True, ignore_permissions=True)
    db.session.commit()
    return database


def show(source: Path) -> None:
    """Create or update the charts and dashboards kept as files, owned by nobody."""
    documents = [
        (path.parent.name, yaml.safe_load(path.read_text()))
        for path in sorted(source.rglob("*.yaml"))
    ]
    try:
        charts = [ImportV1ChartSchema().load(d) for kind, d in documents if kind == "charts"]
        dashboards = [
            ImportV1DashboardSchema().load(d) for kind, d in documents if kind == "dashboards"
        ]
    except ValidationError as error:
        raise SystemExit(f"superset refuses {source}: {error.normalized_messages()}") from error
    datasets = {
        str(table.uuid): {
            "datasource_id": table.id,
            "datasource_type": table.datasource_type,
            "datasource_name": table.table_name,
        }
        for table in db.session.query(SqlaTable)
    }
    chart_ids = {}
    for chart in charts:
        dataset = datasets.get(str(chart["dataset_uuid"]))
        if dataset is None:
            raise SystemExit(f"chart {chart['slice_name']}: no product stands behind its dataset")
        saved = import_chart(
            update_chart_config_dataset(chart, dataset), overwrite=True, ignore_permissions=True
        )
        db.session.flush()
        chart_ids[str(saved.uuid)] = saved.id
    for dashboard in dashboards:
        saved = import_dashboard(
            update_id_refs(dashboard, chart_ids, datasets), overwrite=True, ignore_permissions=True
        )
        db.session.flush()
        on_it = [
            {"dashboard_id": saved.id, "slice_id": chart_ids[uuid]}
            for uuid in find_chart_uuids(dashboard["position"])
        ]
        db.session.execute(
            delete(dashboard_slices).where(dashboard_slices.c.dashboard_id == saved.id)
        )
        db.session.execute(insert(dashboard_slices).values(on_it))
    kept = {str(item["uuid"]) for item in (*charts, *dashboards)}
    # Only what came from files goes with its file; what people made themselves stays.
    for model in (Dashboard, Slice):
        for item in db.session.query(model).filter_by(is_managed_externally=True):
            if str(item.uuid) not in kept:
                print(f"removed {model.__name__.lower()} {item}")
                db.session.delete(item)
    db.session.commit()
    print(f"superset: {len(dashboards)} dashboards with {len(charts)} charts in place")


def remove_other_datasets(database: Database, kept: set[str]) -> None:
    """A dataset no product stands behind any more goes; charts on it would mislead."""
    for table in db.session.query(SqlaTable).filter_by(database_id=database.id):
        if str(table.uuid) not in kept:
            print(f"removed dataset {table.schema}.{table.table_name}")
            db.session.delete(table)
    db.session.commit()


def switch_off(username: str) -> None:
    """The Stackable operator insists on a local administrator. People come from the
    identity provider, so nobody should be able to be that account."""
    user = security_manager.find_user(username)
    if user and user.active:
        user.active = False
        db.session.commit()
        print(f"switched off the local account {username}")


def domain_roles(database: Database) -> None:
    """A role per domain that shows the datasets in that domain's gold schema."""
    by_domain: dict[str, list[SqlaTable]] = {}
    for table in db.session.query(SqlaTable).filter_by(database_id=database.id):
        if table.schema.endswith(GOLD):
            by_domain.setdefault(table.schema.removesuffix(GOLD), []).append(table)
    for domain, tables in sorted(by_domain.items()):
        name = f"{DOMAIN_ROLE}{domain}"
        role = security_manager.find_role(name) or security_manager.add_role(name)
        wanted = [
            security_manager.add_permission_view_menu("datasource_access", table.perm)
            for table in tables
        ]
        role.permissions = [permission for permission in wanted if permission]
        db.session.commit()
        print(f"role {name}: {len(role.permissions)} datasets")


def main(source: Path) -> int:
    files = {
        path.relative_to(source).as_posix(): path.read_text()
        for path in sorted(source.rglob("*.yaml"))
    }
    datasets = {
        yaml.safe_load(content)["uuid"]
        for path, content in files.items()
        if path.startswith("datasets/")
    }
    database = load(files)
    remove_other_datasets(database, datasets)
    show(DASHBOARDS)
    domain_roles(database)
    if LOCAL_ADMIN:
        switch_off(LOCAL_ADMIN)
    print(f"superset: {len(datasets)} datasets in place")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
