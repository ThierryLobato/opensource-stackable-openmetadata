# On OpenShift

The same platform as on [a local cluster](kubernetes.md), on Red Hat OpenShift. The overlay
`deploy/overlays/openshift` changes only what OpenShift does differently; why is in
[ADR 0017](adr/0017-openshift-as-an-overlay.md).

> It has not yet run on OpenShift. The overlay has run on k3d, and every image the platform
> runs itself has run under an arbitrary user and group 0, as OpenShift starts it.

## What the cluster needs

- An OpenShift version that Stackable 26.11 supports, without FIPS mode: neither the
  Stackable operators nor the Apache products are FIPS-compliant.
- Room in one namespace, `platform`. Its quota asks at most 12 CPU and 24 GiB of memory
  requested, 48 GiB of memory as limit, and 40 GiB of storage. A single node of 16 vCPU
  and 48 GB is the least to try it on.
- A default storage class for `ReadWriteOnce` claims.
- The image registry exposed with a route (`defaultRoute: true`), so images can be pushed.
- Access from the cluster to the Git repository, without credentials, and to the image
  registries of Stackable, Elastic, OpenMetadata, Keycloak, Lakekeeper and OpenFGA.

## Bring it up

```bash
oc login --server https://api.<cluster>:6443
```

Once per cluster, as cluster administrator: subscribe to the Stackable operators. Only
the install plans of release 26.11.0 are approved.

```bash
uv run poe openshift --operators
```

Then, as a user who may create the project:

```bash
uv run poe openshift
```

The script:

1. Refuses a working tree with changes or a commit that is not pushed. The images are
   built from the working tree; the pods take the files from the branch.
2. Builds the four images for `linux/amd64` and pushes them into the registry, tagged with
   the commit.
3. Makes the Secrets from `.env`, as on a local cluster.
4. Renders the overlay, fills in the cluster's domain and the images, and applies it.
5. Waits until everything runs, and prints the addresses.

The branch is in `deploy/overlays/openshift/kustomization.yaml` (`repo-source`).

## What differs from a local cluster

| Local cluster | OpenShift |
|---|---|
| The repository mounted into the node | git-sync from the branch; the realm and init scripts as ConfigMaps |
| Images loaded into the node | Images in the cluster's registry, tagged with the commit |
| Ports on the node | A Route per service; the router ends TLS, Trino keeps its own |
| One volume for what tasks write, shared | What a task writes stays in its pod |
| Pods run as the user of the image | Pods take the user and group OpenShift gives; Stackable's products run under `nonroot-v2` |
| One Trino node | A coordinator and a worker, 4 GiB each, heap at half |
| Operators from `stackablectl` | Operators from the certified catalog, through OLM |

The Airflow scheduler keeps syncing the branch every minute. A task pod, the webserver,
Superset, the app and the jobs take the branch as it is when they start.

## Not covered

- `poe health` and the access checks run against compose only.
- A client outside the cluster must be told which name Trino's certificate holds, as on a
  local cluster.
- Object storage is the platform's own pod, on a claim. The cluster's S3 (OpenShift Data
  Foundation) has not been measured: the landing zone needs temporary keys per domain.
- One Secret holds the values of `.env`. Every container takes only its own keys from
  it, and no identity in the namespace may read Secrets, so a split would mostly narrow
  what an administrator of the namespace sees.
- DuckDB loads its extensions from the home of user 1000. A task pod runs as that user
  under Stackable's SCC; under any other user it cannot load them.
- High availability, backups, a namespace per domain and an identity provider of the
  organisation.
