# Haven and Haven+

[Haven](https://haven.commonground.nl) is the standard of the Dutch municipalities (VNG)
for how a Kubernetes cluster is set up. [Haven+](https://havenplus.commonground.nl) is a
set of components on top of it, in beta. This page says where the platform stands against
both. Nothing here has run on a Haven cluster; it is a reading of both, dated 2026-12-21,
against the manifests in this repository. The decisions are in ADR
[0020](adr/0020-haven-as-the-measure.md) and [0021](adr/0021-one-overlay-for-haven-and-openshift.md).

## What Haven asks, and of whom

Haven's fifteen checks are on the cluster: zones, nodes, a recent Kubernetes, RBAC,
storage, certificates, log aggregation. The platform is a workload and passes or fails
none of them. Three of them it leans on:

| Check on the cluster | What the platform does with it |
|---|---|
| Automated HTTPS certificate provisioning | Seven names need one; see the gap below |
| Log aggregation is running | Every part logs to standard output; the log of a task is gone with its pod unless the cluster collects it |
| ReadWriteMany persistent volumes support | Not used; every claim is `ReadWriteOnce` |

Of an application Haven asks four things, and checks none of them:

| Condition | Here | |
|---|---|---|
| Runs in containers | Yes | Four images are built from this repository and are not published; the others are public |
| Comes with Kubernetes manifests | Yes | Kustomize, no Helm chart. Haven advises a chart so that one command installs it |
| Has an endpoint for metrics | Mostly | See [Metrics](#metrics). Postgres, ClickHouse as set up here, object storage and Elasticsearch have none |
| Scales to more replicas | Partly | Everything runs as one replica. Trino's workers, the web servers and the app can run more. Postgres, ClickHouse, object storage, Keycloak, Elasticsearch and the Airflow scheduler cannot as they are set up |

What a Haven cluster does not bring and the platform needs first: the Stackable operators
for Airflow, Trino, Superset and OPA, with their cluster-wide definitions. An
administrator installs those.

## On a Haven cluster

`deploy/overlays/haven` is the platform with only what every Kubernetes knows. It shares
`deploy/components/cluster` with the overlay for OpenShift: files from the repository
through git-sync, nothing let in from outside the namespace, volumes sized for more than
a trial. What it adds:

- An Ingress for Airflow, Superset, the app, OpenMetadata and Keycloak, each under
  `<name>-platform.<domain>` with a certificate cert-manager asks for by the annotation
  `cert-manager.io/cluster-issuer: letsencrypt-production`, the name Haven+ gives its
  issuer. No class is named, so the cluster's default ingress controller takes them.
  Keycloak is reachable on `/realms/platform` and `/resources` only.
- The ingress controller is let in to those five, from the namespace `ingress-nginx` or
  one labelled as OpenShift's router is. A controller in another namespace needs that
  line changed in the cluster's directory.
- Trino has no Ingress and the controller is not let in to it. A client presents a token
  to Trino over TLS that has to reach the pod, which an Ingress does not promise. People
  read through Superset and the app.

It has not run on a Haven cluster. On k3d it ran without an ingress controller: every
pod and job came up, products built, the services answered from inside with the headers
a controller sends, and Keycloak named itself after its Ingress whatever it was asked
as. From a namespace named `ingress-nginx` the five services were reachable and Trino,
Postgres, object storage, the catalog and the policy engine were not; from any other
namespace nothing was. The path through a controller and the certificate are untested.

### The same overlay on OpenShift

OpenShift turns an Ingress into a Route, so the overlay works there with one addition:
`deploy/components/openshift`, which takes the user and group out of every pod, as
OpenShift picks those itself and refuses a pod that names its own. A directory in
`deploy/clusters` lists it under `components`. The certificate then needs cert-manager on
OpenShift; without the secret it makes, the router creates no Route. Whoever wants Trino
reachable from outside takes [the overlay with Routes](openshift.md).

### What a pod may do

Every pod of the platform runs as a user that is not root, with the default seccomp
profile, without a way to gain privileges and with every capability dropped: the level
Kubernetes calls restricted. That holds on every cluster, local ones included; the pods
of the Stackable operators state the same for themselves. Postgres, object storage,
Lakekeeper, the app and the Superset job name their user, because their image has none or
names it by a word.

A cluster made before this has object storage's files owned by root. Once, before
applying:

```bash
kubectl -n platform exec deploy/s3 -- chown -R 1000:1000 /data
```

### Metrics

Nothing collects them; Haven+ for Argo CD has no monitoring yet. What a collector finds:

| Part | Where | Path |
|---|---|---|
| Airflow scheduler and webserver | Service `airflow-<role>-default-metrics`, port 9102 | `/metrics` |
| Superset | Service `superset-node-default-metrics`, port 9102 | `/metrics` |
| Trino | Service `trino-<role>-default-metrics`, port 8081 | `/metrics` |
| OPA | Service `opa-server-default-metrics`, port 8081 | `/metrics` |
| Keycloak | the pod, port 9000 | `/metrics` |
| OpenFGA | the pod, port 2112 | `/metrics` |
| Lakekeeper | the pod, port 9000 | `/metrics` |
| OpenMetadata | the pod, port 8586 | `/prometheus` |

The last four are on the pod only, on a port no Service or Ingress carries. The
NetworkPolicy lets no other namespace in: a collector needs a line there first.

### Argo CD

`deploy/argocd` holds one Application and the project it runs in. The project knows this
repository only and the namespace `platform` only, may create no resource that spans the
cluster, and may create only the kinds the manifests hold. The namespace and the
Stackable operators are an administrator's to make; the platform's Secrets are put in the
cluster by `scripts/openshift.py`, not by Argo CD. Nothing is pruned, so a volume that
left the manifests by mistake keeps its data. `deploy/clusters/haven` is the directory
the Application reads its manifests from, with the Jobs as sync hooks.

Among those kinds are Role and RoleBinding, for the access sync. Whoever may change the
repository can therefore give a pod any right inside the namespace; none outside it.

Not run: neither the Application nor the project has been applied to an Argo CD.

### Bring it up

An administrator installs the Stackable operators for Airflow, Trino, Superset and OPA
with their commons, secret and listener operators, and makes the namespace `platform`.
Then, logged in with `kubectl` and with `docker` logged in to a registry the cluster
pulls from:

```bash
uv run poe cluster --domain <domain> --registry <registry>
```

It builds and pushes the four images, makes the Secrets from `.env`, fills the domain,
the commit and the image names into `deploy/overlays/haven` and applies it. With
`--cluster haven` it writes the manifests for Argo CD instead and applies only the
Secrets. It is the script `poe openshift` runs; on a cluster without Routes it takes
this overlay and asks the cluster for nothing. Not run against a cluster that is not
OpenShift: a registry was not at hand.

## Gaps

- Everything runs as one replica.
- TLS ends at the ingress; inside the cluster the five services speak plain HTTP.
- Postgres, ClickHouse as set up here, object storage and Elasticsearch offer no metrics.

## Haven+ through Argo CD

Haven+ has two implementations. This repository follows the one for Argo CD,
[`gitops-argocd`](https://gitlab.com/commonground/haven/havenplus/gitops-argocd), read at
its commit of 2026-10-19. Its own description is "Work in Progress". It installs less
than the Haven+ documentation lists:

| Function | In `gitops-argocd` | Here now | What following it means |
|---|---|---|---|
| Deploying | Argo CD 9.3.4, one root application over everything in `infrastructure/` | `deploy/argocd`: one Application in a project that reaches its own namespace only | Done, not applied to an Argo CD |
| Certificates | cert-manager 1.16.2, with issuers for Let's Encrypt that have no solver yet | A certificate per name, asked for by annotation | TLS up to the pod is still to do |
| Reaching it | ingress-nginx 4.11.2 and Gateway API 1.2.0 | `deploy/overlays/haven`, an Ingress per service | Done, not run behind a controller |
| Databases | CloudNativePG 0.22.1 | One Postgres Deployment, no backup | A `Cluster` in place of it, with backup and restore |
| Secrets | Sealed Secrets 2.17.9 | A Secret per part, with only the settings that part reads, put there by the script | Sealing them, so Argo CD manages them too, is still to do |
| Policy | Kyverno 3.2.6 with its policies, in `Audit` | Every pod states the restricted level | Done |
| Monitoring | Not there | No alerts | Nothing to follow yet |
| Authentication | Not there | Keycloak, the one place where domains exist | Stays as it is |

The Haven+ documentation names Grafana, Loki, Mimir, Tempo, Keycloak, External Secrets,
Velero and more. None of those are in the Argo CD repository as read.

The repository shows a project for a tenant, `tenants/tenant-a`, bound to one namespace
but free to create any cluster-wide resource, and nothing that deploys it. How an
application of one's own is meant to be added is not documented there. For this platform
that project would be narrower: no cluster-wide resources at all.

## What comes next

Each one optional and a change of its own: sealing the secrets; Postgres through
CloudNativePG; TLS up to the pod.
Alerts wait until Haven+ for Argo CD has monitoring, or are built without it.
