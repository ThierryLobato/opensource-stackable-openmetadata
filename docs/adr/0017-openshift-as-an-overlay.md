# 0017 OpenShift as an overlay

Status: Accepted (2026-12-18). Takes in 0018 (OpenShift after review, 2026-12-19), which is
gone. The name Keycloak goes by is settled in
[0019](0019-one-name-for-the-identity-provider.md); what this overlay shares with one for
Haven is in [0021](0021-one-overlay-for-haven-and-openshift.md).

## Context

The platform ran on compose and on a local kind or k3d cluster. A local cluster mounts the
repository into the node, loads images straight into it, reaches services through ports on
the node, shares one writable volume between all task pods, and runs pods as the user an
image names. OpenShift allows none of that by default: its restricted SCC forbids host
paths and gives each pod a user and group of its own, images come from a registry, and a
browser comes in through a Route.

A team review of the first version found that it would not have worked, or not safely: the
catalog sync read artifacts from a volume the task pods no longer shared, a merge was code
that ran with the platform's own identities without a deployment, logging in failed behind
a router that ends TLS, and the script needed a cluster administrator for all of it. What
follows is the decision after that review.

## Decision

- **An overlay**, `deploy/overlays/openshift`, on the same manifests as kind and k3d.
- **Two checkouts through git-sync.** The platform's code at the commit that was deployed,
  the products from the branch. Pinning everything would have made every new product a
  deployment, which is not how a vending machine works; pinning nothing is what the review
  found. Airflow's image brings git-sync. Files a service needs at start and that belong to
  no product are ConfigMaps. Airflow finds its files under `/opt/platform` as before,
  through links into the checkouts.
- **Artifacts go through object storage, on every environment.** A run leaves them in a
  bucket `artifacts` under its domain, with a key that only writes there; the catalog sync
  fetches them with a key that only reads.
- **Pods take the user and group OpenShift gives them** (`restricted-v2`). The Stackable
  products run as Stackable sets them (`nonroot-v2`).
- **The browser's addresses come from the cluster's domain**, also in the realm. Proxy
  headers are trusted in the overlay only.
- **Images go into the cluster's own registry**, tagged with the commit. The Stackable
  operators come from OpenShift's catalog of certified operators.
- **Two roles.** `scripts/openshift.py --admin` does what only a cluster administrator may
  and stops; the rest runs as an administrator of the project.
- **Ingress into the namespace is closed**, except from the router to the routed services.
- **Keycloak runs in production mode**, with only the platform's realm on its Route.
- **The access sync survives the repository.** It keeps its checkouts on a claim and runs
  on the last ones.

## Alternatives that were not chosen

- **A Helm chart or a neutral base with three overlays.** The base is written for a local
  cluster and the OpenShift overlay takes that away again, replacing whole lists in three
  operator resources. That is the cost of leaving kind and k3d untouched. It turns when a
  second real cluster is added, or when the tests that keep the lists in step fail often:
  then the base becomes neutral and the local clusters get the overlay.
- **A shared volume for the artifacts.** It needs `ReadWriteMany` storage and one group for
  all task pods, and keeps compose and the clusters apart.
- **Code in the images** instead of git-sync. One artifact per deployment and no
  repository at run time, but a product would need a build and a rollout of Airflow.
- **Argo CD or OpenShift GitOps.** It would replace the script's apply and give rollback
  and drift for free. Left out to keep the first cluster free of another operator; the
  overlay renders with plain kustomize, so it stays possible.
- **Reencrypt Routes.** They need a certificate per service that the router trusts.

## Consequences

- One overlay to keep in step with the manifests. CI renders it and fails on anything only
  a local cluster has.
- Going back is checking out a commit and running the script; the products follow the
  branch and go back there.
- The repository must answer for a pod to start. A mirror in the cluster would end that.
- It has not run on OpenShift, only on k3d, with every image the platform runs itself under
  an arbitrary user and group 0. `docs/openshift.md` lists what that could not show.
- Object storage is still the platform's own pod. High availability, backups, a namespace
  per domain and an identity provider of the organisation are not part of this.
