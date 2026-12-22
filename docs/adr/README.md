# Architecture decision records

One record per choice that shapes the platform: what was decided, why, what it costs and
which gap it leaves. A record is never rewritten once accepted; a later record supersedes it.

| Nr | Decision | Status |
|---|---|---|
| [0001](0001-every-engine-builds-all-three-layers.md) | Every engine builds bronze, silver and gold | Accepted |
| [0002](0002-postgres-as-a-fourth-engine.md) | Postgres as a fourth engine, in a `warehouse` database | Accepted |
| [0003](0003-spark-reads-landing-over-s3a.md) | Spark reads landing over s3a with the domain's temporary key | Accepted |
| [0004](0004-postgres-reads-landing-with-pg-parquet.md) | Postgres reads landing with pg_parquet | Accepted |
| [0005](0005-trino-reads-landing-through-a-hive-catalog.md) | Trino reads landing through a Hive catalog | Accepted |
| [0006](0006-people-read-postgres-products-through-trino.md) | People read Postgres products through Trino | Accepted |
| [0007](0007-a-postgres-role-per-domain.md) | A Postgres role per domain | Accepted |
| [0008](0008-engines-and-storage-in-the-catalog.md) | How engines and storage show in OpenMetadata | Accepted |
| [0009](0009-k3d-next-to-kind.md) | k3d as a second local cluster, next to kind | Accepted |
| [0010](0010-a-decision-tree-for-the-engine.md) | A decision tree advises the engine, the team decides | Accepted |
| [0011](0011-polars-is-removed.md) | Polars is removed; four engines, all in SQL | Accepted |
| [0012](0012-engines-are-chosen-on-their-strengths.md) | Engines are equals, chosen on what each is good at | Accepted |
| [0013](0013-every-engine-reads-another-domain-itself.md) | Every engine reads another domain itself | Accepted |
| [0014](0014-a-database-service-per-engine.md) | A database service per engine in OpenMetadata | Accepted |
| [0015](0015-a-direct-read-is-taken-away-from-where-it-lives.md) | A direct read is taken away from where it lives | Accepted |
| [0016](0016-the-engine-tree-on-measured-facts.md) | The engine tree on measured facts | Accepted |
| [0017](0017-openshift-as-an-overlay.md) | OpenShift as an overlay | Accepted, supplemented by 0018 |
| [0018](0018-openshift-after-review.md) | OpenShift after review | Accepted |
| [0019](0019-one-name-for-the-identity-provider.md) | One name for the identity provider | Accepted |
| [0020](0020-haven-as-the-measure.md) | Haven as the measure, Haven+ through Argo CD | Accepted |
| [0021](0021-one-overlay-for-haven-and-openshift.md) | One overlay for Haven and OpenShift | Accepted |
| [0022](0022-product-code-runs-in-a-pod-without-airflow.md) | Product code runs in a pod without Airflow | Accepted |
