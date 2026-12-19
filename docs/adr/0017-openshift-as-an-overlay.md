# 0017 OpenShift as an overlay

Status: Accepted (2026-12-18). Supplemented by [0018](0018-openshift-after-review.md), which
changes how the repository is taken, where a task's artifacts go and how the script runs.

## Context

The platform ran on compose and on a local kind or k3d cluster. A local cluster mounts the
repository into the node, loads images straight into it, reaches services through ports on
the node, shares one writable volume between all task pods, and runs pods as the user an
image names. OpenShift allows none of that by default: its restricted SCC forbids host
paths and gives each pod a user and group of its own, images come from a registry, and a
browser comes in through a Route.

## Decision

- OpenShift is an overlay, `deploy/overlays/openshift`, on the same manifests as kind and
  k3d. The manifests themselves do not change, so the local clusters stay as they were.
- Pods take the repository's files through git-sync, from the branch the overlay names.
  The Airflow scheduler keeps syncing, so a merged product reaches it without a new image;
  a task pod and the other pods take the branch as it is when they start. Airflow's image
  brings git-sync, so no other image is needed for it. Files a service needs at start
  and that belong to no product (the realm, the init scripts) are ConfigMaps.
- Airflow finds its files under `/opt/platform` as before, through links into the
  checkout, so DAGs, dbt and scripts read the same paths everywhere.
- What dbt and the contract test write stays in the task's own pod.
- Every pod the platform runs itself takes the user and group OpenShift gives it
  (`restricted-v2`). The Stackable products run as Stackable sets them (`nonroot-v2`).
  Where an image needed it, the overlay gives it a place to write (Postgres's data in a
  directory of its own, OpenMetadata's logs).
- The browser's addresses come from the cluster's domain, also in the realm, which takes
  them from the environment with localhost as default.
- Images are built for the cluster and pushed into its own registry, tagged with the
  commit. The Stackable operators come from OpenShift's catalog of certified operators,
  at the release the manifests are written for.
- `scripts/openshift.py` (`poe openshift`) does all of this as the logged-in user. A
  cluster administrator adds `--operators`.

## Consequences

- One overlay to keep in step with the manifests. CI renders it and fails on anything
  only a local cluster has.
- What was tested is the overlay applied to k3d, and every image this platform runs
  itself under an arbitrary user and group 0. It has not run on OpenShift.
- Object storage is still the platform's own pod. Whether the cluster's S3 gives each
  domain its temporary keys, as the landing zone needs, is not yet measured.
- High availability, backups, a namespace per domain and an identity provider of the
  organisation are not part of this.
