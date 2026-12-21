# Haven and Haven+

[Haven](https://haven.commonground.nl) is the standard of the Dutch municipalities (VNG)
for how a Kubernetes cluster is set up. [Haven+](https://havenplus.commonground.nl) is a
set of components on top of it, in beta. This page says where the platform stands against
both. Nothing here has run on a Haven cluster; it is a reading of both, dated 2026-12-21,
against the manifests in this repository. The decisions are in
[ADR 0020](adr/0020-haven-as-the-measure.md).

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
| Has an endpoint for metrics | No | None is switched on or documented, though several parts can offer one |
| Scales to more replicas | Partly | Everything runs as one replica. Trino's workers, the web servers and the app can run more. Postgres, object storage, Keycloak, Elasticsearch and the Airflow scheduler cannot as they are set up |

What a Haven cluster does not bring and the platform needs first: the Stackable operators
for Airflow, Trino, Superset and OPA, with their cluster-wide definitions. An
administrator installs those.

## Gaps on a Haven cluster

- There is no overlay for one. `deploy/overlays/openshift` is the closest and uses
  Routes; a Haven cluster wants an Ingress or a Gateway with a certificate.
- No pod names the user it runs as, drops capabilities or sets a seccomp profile. On
  OpenShift the cluster fills that in; on a cluster that enforces it through policy, as
  Haven+ does with Kyverno, the pods would be refused. Which policies Haven+ applies was
  not read.
- Metrics and more replicas, as in the table above.

## Haven+ through Argo CD

Haven+ has two implementations. This repository follows the one for Argo CD,
[`gitops-argocd`](https://gitlab.com/commonground/haven/havenplus/gitops-argocd), read at
its commit of 2026-10-19. Its own description is "Work in Progress". It installs less
than the Haven+ documentation lists:

| Function | In `gitops-argocd` | Here now | What following it means |
|---|---|---|---|
| Deploying | Argo CD 9.3.4, one root application over everything in `infrastructure/` | `poe openshift --cluster` writes filled-in manifests for Argo CD; not run on a cluster | One Application for the platform, in a project that reaches its own namespace only |
| Certificates | cert-manager 1.16.2, with issuers for Let's Encrypt | TLS ends at the router on OpenShift | A certificate per name, and TLS up to the pod |
| Reaching it | ingress-nginx 4.11.2 and Gateway API 1.2.0 | Routes, or a NodePort locally | An overlay with an Ingress |
| Databases | CloudNativePG 0.22.1 | One Postgres Deployment, no backup | A `Cluster` in place of it, with backup and restore |
| Secrets | Sealed Secrets 2.17.9 | One Secret holding all of `.env` | A sealed secret per component, in git |
| Policy | Kyverno 3.2.6 with its policies | None on the pods | Pods that state what the policies ask |
| Monitoring | Not there | No alerts | Nothing to follow yet |
| Authentication | Not there | Keycloak, the one place where domains exist | Stays as it is |

The Haven+ documentation names Grafana, Loki, Mimir, Tempo, Keycloak, External Secrets,
Velero and more. None of those are in the Argo CD repository as read.

The repository shows a project for a tenant, `tenants/tenant-a`, bound to one namespace
but free to create any cluster-wide resource, and nothing that deploys it. How an
application of one's own is meant to be added is not documented there. For this platform
that project would be narrower: no cluster-wide resources at all.

## What comes next

In this order, each one optional and each a change of its own: an overlay for a Haven
cluster with an Ingress and a certificate; pods that state their security context; one
Argo CD Application and project; sealed secrets per component; Postgres through
CloudNativePG. Alerts wait until Haven+ for Argo CD has monitoring, or are built without
it.
