# opensource-dbt-engine

A data product vending machine: an open source data platform where a team orders a data product by opening a pull request.
The pull request contains a data contract and a product definition; the platform provides
ingestion, medallion layers, contract checks and metadata registration.

**Status:** design validated by spikes, platform not built yet. See [`spikes/phase0/`](spikes/phase0/) for the working proof of the core architecture.

## Architecture

```
contract.odcs.yaml + product.yml (PR) --> vend CLI --> dbt scaffold + validation
                                              |
                                              v
                              Airflow DAG factory (one DAG per product)

source --> Airflow + dlt --> landing zone (Parquet on object storage)
                                 |
                                 v   dbt, engine chosen per product:
                                 |   DuckDB | Trino | Spark  (+ Polars in Python models)
                   bronze --> silver --> gold     Iceberg tables, one REST catalog
                                 |
                                 v
                   contract check (datacontract test) through Trino
                                 |
                                 v
     OpenMetadata: catalog, contracts, lineage, ownership, tests, domains
```

| Concern | Component |
|---|---|
| Orchestration | Apache Airflow 3 |
| Ingestion | dlt |
| Table format and catalog | Apache Iceberg, Lakekeeper (REST catalog) |
| Transformation | dbt Core 1.x with dbt-duckdb, dbt-trino and dbt-spark |
| Engines | DuckDB (default), Trino, Spark, Polars (inside dbt Python models) |
| Data contracts | Open Data Contract Standard v3.1.0, datacontract-cli |
| Metadata | OpenMetadata, fed through its Trino connector |

## License

Apache License 2.0, see [`LICENSE`](LICENSE).
