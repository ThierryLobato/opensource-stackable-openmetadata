# Architecture

The services and stores themselves are drawn in
[the infrastructure diagram](infrastructure.drawio.png); below is how data and identity
move between them.

```mermaid
flowchart TB
    subgraph order["Ordering a product"]
        files["contract.odcs.yaml + product.yml<br/>+ semantic.ossie.yaml<br/>in a pull request"]
        vend["vend CLI<br/>engine tree, scaffold, validate"]
        factory["DAG factory<br/>one DAG per product"]
        files --> vend --> factory
    end

    subgraph identity["Identity and access"]
        keycloak["Keycloak<br/>domains are groups"]
        sync["access sync<br/>every two minutes"]
        opa["OPA<br/>who reads what in Trino,<br/>column masks, row filters"]
        openfga["OpenFGA<br/>rights in the lake catalog"]
        keycloak --> sync
        sync --> opa
        sync --> openfga
    end

    subgraph run["Apache Airflow: one DAG per product"]
        ingest["ingest<br/>dlt"]
        bronze["dbt_bronze<br/>on the product's engine"]
        build["dbt_build, silver and gold<br/>on the product's engine"]
        test["contract_test, datacontract-cli<br/>on the product's engine"]
        ingest --> bronze --> build --> test
    end

    subgraph engines["Five equal engines, one chosen per product"]
        duckdb["DuckDB<br/>inside the task"]
        spark["Spark<br/>local session in the task"]
        trinobuild["Trino<br/>server"]
        pgbuild["Postgres<br/>server"]
        chbuild["ClickHouse<br/>server"]
    end

    subgraph store["Object store"]
        landing[("landing zone<br/>Parquet files per domain")]
        iceberg[("lake: bronze, silver, gold<br/>Iceberg tables")]
    end
    lakekeeper["Lakekeeper<br/>REST catalog of the lake"]
    warehouse[("warehouse<br/>Postgres database,<br/>a schema per domain and layer")]
    columns[("clickhouse<br/>ClickHouse's own tables,<br/>a database per domain and layer")]

    source["source API"] --> ingest
    factory --> run
    ingest --> landing
    bronze --> engines
    build --> engines
    test --> engines
    duckdb -- "reads landing with<br/>the domain's read key" --> landing
    spark -- "reads landing over s3a<br/>with the domain's read key" --> landing
    trinobuild -- "catalog landing" --> landing
    pgbuild -- "landing.load, pg_parquet" --> landing
    chbuild -- "s3() with the<br/>domain's read key" --> landing
    duckdb --> lakekeeper
    spark --> lakekeeper
    trinobuild --> lakekeeper
    pgbuild --> warehouse
    chbuild --> columns
    lakekeeper --- iceberg
    openfga --> lakekeeper
    sync -- "per domain: roles, identities,<br/>landing keys, a role in the warehouse<br/>and a user in ClickHouse,<br/>direct reads per gold table" --> run
    sync --> warehouse
    sync --> columns

    trino["Trino<br/>TLS, tokens only<br/>catalogs lake, landing,<br/>warehouse, clickhouse"]
    opa --> trino
    trino --> lakekeeper
    trino --> warehouse
    trino --> columns
    people["people<br/>gold of the domains they may read"] --> trino
    app["Streamlit app<br/>queries as the person logged in"]
    superset["Superset<br/>dashboards on the metrics<br/>of the semantic models"]
    people --> app --> trino
    people --> superset --> trino

    subgraph catalog["The shell: OpenMetadata"]
        catalogsync["catalog_sync DAG<br/>in Airflow"]
        openmetadata["OpenMetadata<br/>a database service per engine,<br/>contracts and results, metrics,<br/>owners, pipelines, apps, dashboards,<br/>lineage from landing zone to app"]
        catalogsync --> openmetadata
    end

    test -- "passed" --> catalogsync
    trino -- "tables in the lake" --> catalogsync
    warehouse -- "tables in the warehouse" --> catalogsync
    columns -- "tables in ClickHouse" --> catalogsync
    landing -. "described in" .-> catalogsync
    app -. "described in" .-> catalogsync
    superset -. "described in" .-> catalogsync
    keycloak -- "login" --> app
    keycloak -- "login" --> superset
    keycloak -- "teams, owners, login" --> openmetadata
    keycloak -- "login" --> run
```

A product is ordered with two files, and a third that says what its tables mean. The engine
tree in `vend` advises one of five equal engines; the team chooses. The DAG factory turns
the files into a DAG that fetches the source into the landing zone, builds bronze, silver
and gold on that engine, and tests gold against the contract on that engine too, so a
product needs no other engine than its own
([0024](adr/0024-the-contract-is-tested-on-the-engine-that-built-it.md)). DuckDB, Spark
and Trino keep their tables in the lake as Iceberg, Postgres in the database `warehouse`,
ClickHouse in its own column store
([0001](adr/0001-every-engine-builds-all-three-layers.md),
[0002](adr/0002-postgres-as-a-fourth-engine.md),
[0023](adr/0023-clickhouse-as-a-fifth-engine.md)). Each engine reads the landing zone in
its own way ([0003](adr/0003-spark-reads-landing-over-s3a.md),
[0004](adr/0004-postgres-reads-landing-with-pg-parquet.md),
[0005](adr/0005-trino-reads-landing-through-a-hive-catalog.md)).

Keycloak is the one place where domains and their members exist. The access sync carries
them to the lake catalog, to Trino's policies, to the warehouse, to ClickHouse and to Airflow. People read
through Trino only, directly or through the app and Superset, which query as them
([0006](adr/0006-people-read-postgres-products-through-trino.md)). A pipeline reads another
domain's gold table itself, in its own store, and only a table it may see whole
([0013](adr/0013-every-engine-reads-another-domain-itself.md),
[0015](adr/0015-a-direct-read-is-taken-away-from-where-it-lives.md)).

OpenMetadata is the shell around it all. Every engine is a database service there, with
the tables it built below the store they are kept in
([0014](adr/0014-a-database-service-per-engine.md)); contracts, metrics, pipelines, apps,
dashboards and the lineage between them are there too.

| Concern | Component |
|---|---|
| Orchestration | Apache Airflow 3 |
| Ingestion | dlt, into Parquet files in an S3-compatible object store |
| Table format and catalog | Apache Iceberg, Lakekeeper (REST catalog) |
| Warehouse | Postgres, with pg_parquet to load the landing zone |
| Column store | ClickHouse, the open-source server, with its own MergeTree tables |
| Transformation | dbt Core 1.x with dbt-duckdb, dbt-trino, dbt-spark, dbt-postgres and dbt-clickhouse |
| Engines | DuckDB, Trino, Spark, Postgres, ClickHouse; chosen per product |
| Query layer for people | Trino, catalogs `lake`, `landing`, `warehouse` and `clickhouse` |
| Data contracts | Open Data Contract Standard v3.1.0, datacontract-cli |
| Semantic models | Apache Ossie |
| Dashboards and apps | Apache Superset, Streamlit |
| Metadata | OpenMetadata: a database service per engine, fed by dbt's artifacts and its Trino, Postgres and ClickHouse connectors |
| Identity | Keycloak (OpenID Connect) |
| Authorization | OpenFGA for the lake catalog, Open Policy Agent for Trino, a role per domain in Postgres, a user per domain in ClickHouse |

Why each of these is as it is: [the decision records](adr/README.md).
