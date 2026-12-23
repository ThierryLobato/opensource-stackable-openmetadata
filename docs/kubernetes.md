# On Kubernetes with Stackable

The same platform runs on a local Kubernetes cluster, with the
[Stackable](https://stackable.tech) operators running Trino, the policy engine, Airflow and Superset.
Compose stays the default. On OpenShift, see [On OpenShift](openshift.md). OpenMetadata is the shell here too: the same products, lineage,
pipelines and contracts show up in it.

```mermaid
flowchart LR
    subgraph stackable["Run by Stackable operators"]
        direction TB
        s_airflow["Airflow<br/>one pod per task,<br/>DuckDB and Spark run in it"]
        s_trino["Trino"]
        s_opa["OPA"]
        s_superset["Superset"]
        s_secret["secret operator<br/>TLS certificates"]
    end

    subgraph plain["Plain manifests"]
        direction TB
        p_keycloak["Keycloak"]
        p_lakekeeper["Lakekeeper + OpenFGA"]
        p_storage["Postgres, ClickHouse,<br/>object storage"]
        p_om["OpenMetadata + Elasticsearch"]
        p_app["Streamlit app"]
        p_sync["access sync<br/>CronJob"]
    end

    repo["this repository<br/>DAGs, dbt, products, rules"] -- "mounted read-only" --> s_airflow
    env[".env"] -- "scripts/stackable.py" --> secrets["Kubernetes Secrets"]
    p_sync -- "policy data as a ConfigMap" --> s_opa
    p_sync -- "roles and connections" --> s_airflow
    s_opa --> s_trino
    s_secret --> s_trino
    s_airflow --> s_trino
    s_airflow --> p_lakekeeper
    s_trino --> p_lakekeeper
    s_airflow -- "catalog_sync" --> p_om
    p_app --> s_trino
    p_keycloak -- "login and tokens" --> stackable
```

It needs Docker with 16 GB of memory and some 30 GB of free disk, and `kind`, `kubectl`
and `stackablectl` on the path. It was built with kind 0.33, a cluster on Kubernetes 1.37
(the node image is pinned in `deploy/overlays/kind/cluster.yaml`) and stackablectl 1.5. Stop the
compose stack first, because both use the same ports, and run from the repository root:

```bash
uv run poe stackable
```

That makes the cluster, installs the Stackable operators (release 26.11.0), creates `.env`
if there is none, builds the four images and loads them into the cluster, applies the
manifests and waits until everything runs. The first run takes some twenty minutes, most
of it downloading images. It is safe to repeat: after a change to a manifest, the access
rules or an image, run it again.

What a second run does and does not do by itself:

- An image that was built anew reaches its pods: the script keeps which build every pod
  was given, in the ConfigMap `local-images`, and restarts what runs another one. The
  tag stays `local`, so without that nothing would notice.
- An image whose build every node already holds is not loaded again; `uv run poe k3d
  --reload` (or `stackable --reload`) loads all four anyway. Builds that lost their tag to
  a later one are removed from the nodes first.
- It stops before building when Docker's disk has less than 12 GB free, because a full
  disk stops Postgres. `docker image prune` and `docker builder prune` make room.
- An init job that still runs, from a run started a moment ago, is waited for, five
  minutes at most. After that the script stops and names the command to remove it.
- A changed value in `.env` reaches the Secret but not a pod that already runs: restart
  what reads it, `kubectl rollout restart deployment/<name> -n platform`.

`uv run poe k3d` does the same on a k3d cluster (k3d 5.9, Kubernetes 1.35,
`deploy/overlays/k3d`), on the same addresses; `k3d cluster stop platform` pauses it and
`k3d cluster delete platform` removes it. Why there are two is in
[ADR 0009](adr/0009-k3d-next-to-kind.md).

The services are on fixed addresses on the host, and log in through Keycloak:

| Service | Address |
|---|---|
| Airflow | <http://localhost:8080> |
| OpenMetadata | <http://localhost:8585> |
| Sales overview (Streamlit) | <http://localhost:8501> |
| Superset | <http://localhost:8088> |
| Keycloak | <http://localhost:9082> |
| Trino | `https://localhost:9443`; its certificate names the cluster address, not localhost |

Start the DAGs in Airflow as usual. Every task runs in a pod of Airflow, and for a product
that pod only starts and follows a second one, `<domain>--<product>-<task>-…`, in which the
product's code runs without anything of Airflow. A pod that fails is kept, to read. After the DAGs
`sales__customers` and `sales__orders` have run, the same access check as on compose runs
with:

```bash
kubectl apply -f deploy/stackable/access-check.yaml && kubectl -n platform logs -f job/access-check
```

The same file starts `job/product-task-check`: it stands where a product's code does and
tries to reach Airflow, Postgres, ClickHouse, the Kubernetes API and the rest that must be out of reach.

| What | Where | How |
|---|---|---|
| Trino 483, where compose runs 484: the newest the operator release offers. OPA 1.20, as on compose | `deploy/stackable/trino.yaml` | Stackable operators; TLS from the secret operator, tokens from Keycloak through a config override |
| The pod of a product's task: its account, what it may reach, its template | `deploy/stackable/product-task.yaml`, `deploy/stackable/product-task/pod.yaml` | plain manifests; the DAG factory adds the command and the Secrets per task |
| Airflow 3.3, where compose runs 3.4: the newest the operator release offers | `deploy/stackable/airflow.yaml` | Stackable operator with the image from `platform/airflow/Dockerfile.stackable`; Kubernetes executor; the same DAG factory and login |
| Postgres, object storage, Keycloak, OpenFGA, Lakekeeper | `deploy/stackable/platform.yaml` | plain manifests, same images and init scripts as compose. Postgres holds the warehouse too |
| ClickHouse | `deploy/stackable/clickhouse.yaml` | plain manifest, since Stackable has no operator for it; the image and settings of compose. Only a task that builds or tests on ClickHouse reaches it |
| Trino catalogs `landing`, `warehouse` and `clickhouse` | `deploy/stackable/trino.yaml` | the operator's generic connector, with the settings of compose; the keys come from the Secret |
| OpenMetadata, Elasticsearch | `deploy/stackable/openmetadata.yaml` | plain manifests, same login as compose |
| Streamlit app | `deploy/stackable/dashboard.yaml` | plain manifest; queries Trino as the person logged in |
| Superset 6.1, as on compose | `deploy/stackable/superset.yaml` | Stackable operator with its own image; the configuration of compose is appended to the operator's, so login, roles and queries as the person are the same. A Job loads the datasets and dashboards. The operator requires a local administrator; its password is made anew on every run and kept nowhere, there is no form to log in with it, and the Job switches the account off |
| Access sync | `deploy/stackable/access-sync.yaml` | a CronJob; writes the policy data and how its last round ended to ConfigMaps, the service identities and landing zone keys to Secrets, those of the platform's own tasks to Airflow connections, and the domain roles to Airflow |

The manifests are a Kustomize base in `deploy/stackable`, the same for every cluster; what
differs per cluster is an overlay under `deploy/overlays`: `kind` and `k3d` are the local ones.

Secrets go from `.env` into Kubernetes Secrets, one per part of the platform with only the
settings that part reads (`env-<name>`), and are never written into a manifest. The
pods read files straight from the repository, which is mounted into the node, so this
setup is for a local cluster only. All data lives inside the cluster's one node, a Docker
container: there is no backup, and deleting the cluster deletes the data.

```bash
docker stop platform-control-plane
```

pauses the cluster and keeps everything; `docker start platform-control-plane` brings it
back.

```bash
kind delete cluster --name platform
```

removes the cluster and all its data. The Spark product runs Spark inside its task pod, as in
compose, not through the Stackable Spark operator. The log of a task is gone with its pod.
