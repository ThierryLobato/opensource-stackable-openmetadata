# On OpenShift

The same platform as on [a local cluster](kubernetes.md), on Red Hat OpenShift. The overlay
`deploy/overlays/openshift` adds Routes to what every cluster needs,
`deploy/components/cluster`, and leaves the choice of user to OpenShift
(`deploy/components/openshift`). [The overlay for Haven](haven.md) runs on OpenShift too,
with an Ingress in place of Routes. This one changes only what OpenShift does differently; why is in ADR
[0017](adr/0017-openshift-as-an-overlay.md) and [0018](adr/0018-openshift-after-review.md).

> It has not yet run on OpenShift. The overlay has run on k3d, and every image the platform
> runs itself has run under an arbitrary user and group 0, as OpenShift starts it. What
> that leaves untested is listed [below](#not-tested).

## What the cluster needs

- An OpenShift version that Stackable 26.11 supports, without FIPS mode: neither the
  Stackable operators nor the Apache products are FIPS-compliant.
- Nodes of one architecture: the images are built for the one the nodes report.
- Room in one namespace, `platform`. Its quota asks at most 12 CPU and 24 GiB of memory
  requested, 48 GiB of memory as limit, and 40 GiB of storage. A single node of 16 vCPU
  and 48 GB is the least to try it on.
- A default storage class for `ReadWriteOnce` claims that can be mounted by a pod with
  any user: 36 GiB in four claims.
- A network plugin that enforces NetworkPolicy, and the default router, whose namespace
  carries the label `policy-group.network.openshift.io/ingress`.
- The image registry exposed with a route (`defaultRoute: true`), so images can be pushed.
- Access from the cluster to the Git repository and to the image registries of
  Stackable, Elastic, OpenMetadata, Keycloak, Lakekeeper and OpenFGA.

## Bring it up

```bash
oc login --server https://api.<cluster>:6443
```

Once per cluster, as cluster administrator:

```bash
uv run poe openshift --admin
```

That subscribes to the Stackable operators and approves only the install plans that hold
nothing but release 26.11.0, makes the project, and sets its quota and limit range
(`deploy/overlays/openshift/admin`). Then it stops. The administrator gives the deployer
the role `admin` on the project.

Then, as an administrator of the project:

```bash
uv run poe openshift --domain apps.<cluster> --registry <the registry's route>
```

Without the two flags the script looks both up, which a cluster may refuse to a project
administrator. The script:

1. Refuses a working tree with changes, and a commit that is not in the branch of the
   repository the overlay names: it asks the repository itself.
2. Builds the four images for the architecture of the nodes and pushes them into the
   registry. An image is tagged after what it is built from, so one that did not change
   keeps its name and its pods are left alone.
3. Makes the Secrets from `.env`, as on a local cluster.
4. Renders the overlay and fills in the cluster's domain, the images and the commit. It
   applies nothing while a placeholder is left.
5. Waits until every pod of the new revision runs and every job has succeeded, and prints
   the addresses.

The repository and the branch are in `deploy/components/cluster/kustomization.yaml`
(`repo-source`).

### For a cluster Argo CD deploys to

Not yet run on a cluster. With `--cluster <name>` the script takes
`deploy/clusters/<name>` in place of the overlay, builds and pushes the images, makes the
Secrets, and writes the manifests, filled in, to `deploy/clusters/<name>/rendered`. It
applies nothing: commit and push that file, and Argo CD deploys what the repository holds.
`deploy/clusters/crc` is the one for OpenShift Local: no Trino worker, and jobs that Argo
CD runs anew on every sync.

### Which code runs

A pod takes two checkouts of the repository:

| Checkout | Holds | At |
|---|---|---|
| `platform` | the DAG factory, ingestion, `vend`, the catalog and access sync, Superset's and Airflow's configuration | the commit the script deployed |
| `products` | `products/`, `dbt/`, `apps/` | the branch, as it is |

So a merge to the branch brings a new or changed product within a minute, and changes the
code that runs with the platform's own identities only when someone deploys. A product is
still code: its dbt models and its app run with the rights of its domain.

### Going back

Check out the commit to go back to and run the script again; it must still be in the
branch. The images, the manifests and the platform's code go back together. The products
do not: they follow the branch, so revert there what must go back. Data is not touched.

### A repository that needs credentials or a proxy

Every checkout takes its environment from an optional Secret `repo-access`. Give it
git-sync's own variables, for instance `GITSYNC_USERNAME` and `GITSYNC_PASSWORD`, or
`HTTPS_PROXY`:

```bash
oc create secret generic repo-access -n platform --from-literal=HTTPS_PROXY=http://proxy:3128
```

## What differs from a local cluster

| Local cluster | OpenShift |
|---|---|
| The repository mounted into the node | git-sync, in two checkouts; the realm and init scripts as ConfigMaps |
| Images loaded into the node | Images in the cluster's registry, tagged after their content |
| Ports on the node | A Route per service; the router ends TLS, Trino keeps its own |
| One volume for what tasks write, shared | What a task writes stays in its pod |
| Pods run as the user of the image | Pods take the user and group OpenShift gives; Stackable's products run under `nonroot-v2` |
| Every pod reaches every pod | Nothing comes in from outside the namespace but the router, to the six routed services |
| Keycloak in development mode, all of it on a port | Keycloak in production mode; the Route serves the platform's realm only |
| One Trino node | A coordinator and a worker, 4 GiB each, heap at half |
| Claims of 2 and 5 GiB | Postgres 10 GiB, object storage 20 GiB, Elasticsearch 5 GiB with its disk threshold on |
| Operators from `stackablectl` | Operators from the certified catalog, through OLM |

On every environment a run leaves dbt's artifacts and the outcome of its contract test in
a bucket, where the catalog sync fetches them; see [Access and secrets](access.md).

Airflow and Superset trust the router's headers here, and only here, so a login returns to
the address the browser used. Keycloak names itself after its Route in every token,
whatever address a request comes in on. Its admin console is not on the Route; it expects
to be reached on this port:

```bash
oc port-forward -n platform svc/keycloak 18080:8080
```

## When the repository cannot be reached

- The Airflow scheduler goes on with the products it has; its sidecar keeps trying.
- The access sync keeps its checkouts on a claim of its own and runs a round on the last
  ones, so rights and the hourly keys do not lapse. Its very first round needs the
  repository.
- A pod that starts, a task pod too, tries for half a minute and then fails; Airflow
  retries a task as the product says. Nothing new starts until the repository answers.

## Not tested

Nothing has run on OpenShift. On k3d, which has neither Routes, SCCs, OLM nor an image
registry of this kind, the following did run: the overlay without its Routes, a product
through all four tasks and the catalog sync after it, the NetworkPolicies from another
namespace, the addresses Airflow, Superset and Keycloak hand out when asked with the
router's headers, the one issuer in a token fetched inside the cluster, and the access sync with the repository gone. Not tested at all:

- `scripts/openshift.py` beyond its pure functions: the login, the build,
  the push, the operators' subscription, whose package names and channel are unverified.
- A login in a browser through a Route, and the router's own behaviour: path-based Routes
  for Keycloak, passthrough for Trino.
- The pods under the SCCs, Postgres's larger claim, a claim that must grow.

## Not covered

- TLS ends at the router: between the router and a pod the traffic is plain, inside the
  cluster's network. Trino is the exception.
- Inside the namespace every pod reaches every other, but for the pod that runs a product's
  code: that one reaches Keycloak, the catalog, object storage and Trino, and Postgres when
  the product builds there. Because it fetches the repository it also reaches the internet
  on port 443, in every task and not in the ingest alone.
- Out of the namespace a pod reaches the name service and nothing else. Two kinds of pods
  reach more. Those that fetch the repository or a product's source, which are Airflow,
  the tasks of products, Superset, the app, the access sync and the two jobs that run the repository's code,
  reach the internet on port 443 and no private address: no other namespace, no node,
  no metadata service of a cloud. A repository or a source on a private address, or a
  source over plain HTTP, needs a policy of the cluster's own. Airflow's scheduler,
  webserver and own task pods and the access sync reach the Kubernetes API; its address differs per
  cluster, so they reach port 443 and 6443 anywhere, private addresses included.
  Narrowing that to the API's address is the cluster's to do.
- On the local clusters, kind and k3d, only the pods of product tasks have a network policy.
- The repository is fetched at every pod start. A mirror inside the cluster would take
  that dependency away.
- The realm that is imported holds demo users with one password from `.env`, and it turns
  on brute-force protection only when it is first imported. Use an identity provider of
  the organisation for anything real.
- Task logs stay with the pod and go when it goes. There are no alerts, on a failed sync
  or a full disk either.
- `poe health` and the access checks run against compose only.
- A client outside the cluster must be told which name Trino's certificate holds, as on a
  local cluster.
- Object storage is the platform's own pod, on a claim. The cluster's S3 (OpenShift Data
  Foundation) has not been measured: the landing zone needs temporary keys per domain.
- Every part has a Secret of its own with only the settings it reads. No identity is
  granted reading Secrets, but who may create a pod in the namespace can still mount any
  of them: Airflow may, to start task pods, and so may the access sync, which
  may also write any ConfigMap and Secret. The split limits what one Secret gives away,
  not who can reach them all.
- DuckDB loads its extensions from `/stackable` in the image. The pod of a product's task
  gets a user from OpenShift, which may read there because its group is 0; tried on k3d
  with such a user, not on OpenShift.
- High availability, backups, a second environment, a namespace per domain and an
  identity provider of the organisation.
