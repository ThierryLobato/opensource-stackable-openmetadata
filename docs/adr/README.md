# Architecture decision records

One record per choice that shapes the platform: what was decided, why, what it costs and
which gap it leaves. A decision that changes gets a new record. When one topic is spread over
records that amend each other, or a record is superseded in full, what still holds is brought
into one and the rest is removed: this page is what holds today, and git keeps what was. A
number is never used again, so a missing one is a record that went.

| Gone | Now in |
|---|---|
| 0008 How engines and storage show in OpenMetadata | [0014](0014-a-database-service-per-engine.md), which superseded it |
| 0010 A decision tree advises the engine, the team decides | [0012](0012-engines-are-chosen-on-their-strengths.md) |
| 0011 Polars is removed | [0001](0001-every-engine-builds-all-three-layers.md) |
| 0016 The engine tree on measured facts | [0012](0012-engines-are-chosen-on-their-strengths.md) |
| 0018 OpenShift after review | [0017](0017-openshift-as-an-overlay.md) |

| Nr | Decision | Status |
|---|---|---|
| [0001](0001-every-engine-builds-all-three-layers.md) | Every engine builds bronze, silver and gold | Accepted |
| [0002](0002-postgres-as-a-fourth-engine.md) | Postgres as a fourth engine, in a `warehouse` database | Accepted |
| [0003](0003-spark-reads-landing-over-s3a.md) | Spark reads landing over s3a with the domain's temporary key | Accepted |
| [0004](0004-postgres-reads-landing-with-pg-parquet.md) | Postgres reads landing with pg_parquet | Accepted |
| [0005](0005-trino-reads-landing-through-a-hive-catalog.md) | Trino reads landing through a Hive catalog | Accepted |
| [0006](0006-people-read-postgres-products-through-trino.md) | People read Postgres products through Trino | Accepted |
| [0007](0007-a-postgres-role-per-domain.md) | A Postgres role per domain | Accepted |
| [0009](0009-k3d-next-to-kind.md) | k3d as a second local cluster, next to kind | Accepted |
| [0012](0012-engines-are-chosen-on-their-strengths.md) | Engines are equals, chosen on what each is good at | Accepted |
| [0013](0013-every-engine-reads-another-domain-itself.md) | Every engine reads another domain itself | Accepted |
| [0014](0014-a-database-service-per-engine.md) | A database service per engine in OpenMetadata | Accepted |
| [0015](0015-a-direct-read-is-taken-away-from-where-it-lives.md) | A direct read is taken away from where it lives | Accepted |
| [0017](0017-openshift-as-an-overlay.md) | OpenShift as an overlay | Accepted |
| [0019](0019-one-name-for-the-identity-provider.md) | One name for the identity provider | Accepted |
| [0020](0020-haven-as-the-measure.md) | Haven as the measure, Haven+ through Argo CD | Accepted |
| [0021](0021-one-overlay-for-haven-and-openshift.md) | One overlay for Haven and OpenShift | Accepted |
| [0022](0022-product-code-runs-in-a-pod-without-airflow.md) | Product code runs in a pod without Airflow | Accepted |
| [0023](0023-clickhouse-as-a-fifth-engine.md) | ClickHouse as a fifth engine, on its own storage | Accepted |
| [0024](0024-the-contract-is-tested-on-the-engine-that-built-it.md) | The contract is tested on the engine that built the product | Accepted |
