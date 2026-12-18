# Architecture

```mermaid
flowchart TB
    subgraph order["Ordering a product"]
        files["contract.odcs.yaml + product.yml<br/>in a pull request"]
        vend["vend CLI<br/>scaffold and validate"]
        factory["DAG factory<br/>one DAG per product"]
        files --> vend --> factory
    end

    subgraph identity["Identity and access"]
        keycloak["Keycloak<br/>domains are groups"]
        sync["access sync<br/>every two minutes"]
        opa["OPA<br/>who reads what,<br/>column masks, row filters"]
        openfga["OpenFGA<br/>rights in the catalog"]
        keycloak --> sync
        sync --> opa
        sync --> openfga
    end

    subgraph run["Apache Airflow: one DAG per product"]
        ingest["ingest<br/>dlt"]
        bronze["dbt_bronze<br/>DuckDB"]
        build["dbt_build, silver and gold<br/>DuckDB, Trino or Spark<br/>Polars in Python models"]
        test["contract_test<br/>datacontract-cli"]
        ingest --> bronze --> build --> test
    end

    subgraph lake["The lake"]
        landing[("landing zone<br/>Parquet files per domain")]
        iceberg[("bronze, silver, gold<br/>Iceberg tables")]
        lakekeeper["Lakekeeper<br/>REST catalog"]
        lakekeeper --- iceberg
    end

    source["source API"] --> ingest
    factory --> run
    ingest --> landing
    landing --> bronze
    bronze -- "as the product's domain" --> lakekeeper
    build -- "as the product's domain" --> lakekeeper
    openfga --> lakekeeper
    sync -- "per domain: roles, identities<br/>and landing zone keys" --> run

    trino["Trino<br/>TLS, tokens only"]
    opa --> trino
    trino --> lakekeeper
    test --> trino
    people["people<br/>gold of their domain"] --> trino
    app["Streamlit app<br/>queries as the person logged in"]
    people --> app --> trino

    subgraph catalog["The shell: OpenMetadata"]
        catalogsync["catalog_sync DAG<br/>in Airflow"]
        openmetadata["OpenMetadata<br/>tables with their engine, contracts and results,<br/>owners, pipelines, apps, and lineage<br/>from landing zone to app"]
        catalogsync --> openmetadata
    end

    test -- "passed" --> catalogsync
    trino --> catalogsync
    landing -. "described in" .-> catalogsync
    app -. "described in" .-> catalogsync
    keycloak -- "login" --> app
    keycloak -- "teams, owners, login" --> openmetadata
    keycloak -- "login" --> run
```

A product is ordered with two files. The DAG factory turns them into a DAG that fetches
the source into the landing zone, builds bronze, silver and gold as Iceberg tables with
the engine the product chose, and tests gold against the contract. Keycloak is the one
place where domains and their members exist; the access sync carries them to the catalog,
to Trino's policies and to Airflow. People read through Trino only, directly or through an
app that queries as them. OpenMetadata is the shell around it all: every table, pipeline,
contract, app and the lineage between them is visible there.

| Concern | Component |
|---|---|
| Orchestration | Apache Airflow 3 |
| Ingestion | dlt |
| Table format and catalog | Apache Iceberg, Lakekeeper (REST catalog) |
| Transformation | dbt Core 1.x with dbt-duckdb, dbt-trino and dbt-spark |
| Engines | DuckDB (default), Trino, Spark, Polars (inside dbt Python models) |
| Data contracts | Open Data Contract Standard v3.1.0, datacontract-cli |
| Metadata | OpenMetadata, fed through its Trino connector |
| Identity | Keycloak (OpenID Connect) |
| Authorization | OpenFGA for the catalog, Open Policy Agent for Trino |
