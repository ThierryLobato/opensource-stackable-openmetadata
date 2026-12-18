# 0009 k3d as a second local cluster, next to kind

Status: Accepted (2026-12-18)

## Context

The cluster setup was written for kind. kind copies every locally built image into its
node as an archive, which on a small Docker disk is the step that fails first, and its node
is heavier than the platform needs. The manifests are a Kustomize base with an overlay per
cluster, so a second kind of cluster costs an overlay and not a copy.

## Decision

`deploy/overlays/k3d` holds a k3d configuration for one k3s node with the same host ports
as kind, and `scripts/stackable.py` takes the tool as its argument (`uv run poe k3d`). What
k3s brings for traffic from outside, Traefik and its service load balancer, is switched off:
the services are reached on node ports, as on kind. The repository is mounted read-only
into the node by the script, because a path in the configuration file would have to be
absolute. Images go straight into the node (`k3d image import --mode direct`). kind stays.

## Alternatives

- A registry inside k3d instead of importing images. It would change the image names and
  the pull policy in every manifest, including the fields of the Stackable resources, for
  a difference that matters only on this small disk.
- Replacing kind. Nothing is gained by taking away what works.

## Tried

The cluster comes up with this configuration: the node is ready, the repository is there
and cannot be written to, the six ports listen on this machine only, and k3s has a default
storage class. The catalogs `landing` and `warehouse` match the schema of the Trino
operator's `generic` connector.

The first three attempts, on a Docker disk of 58 GB shared with the compose images, all
stopped on disk space:

1. With 3 GB free the operators were put off the node at once.
2. With 22 GB free the images and manifests went in, and then the kubelet, reading the
   shared disk as its own, removed the images loaded by hand and put pods off the node.
   The configuration now switches those two thresholds off, as kind does by default.
3. With the thresholds off and 22 GB free the disk filled completely.

On a disk of 88 GB with 50 GB free it came up from nothing in one run: the seven operators,
the four images and every service. All six products ran to the end, each on its own engine
and with its contract test, among them the one on Trino that reads the catalog `landing`
and the one on Postgres in the warehouse. The access check, the catalog sync and the
Superset sync passed, and the five services answer on their ports on this machine.

## Consequences

- Two local clusters to keep working; CI builds both overlays but runs neither.
- k3d runs Kubernetes 1.35 here, kind 1.37.
- The cluster takes some 26 GB of Docker disk, more than the 20 GB the README asked for.
- Not tried on k3d: the logins in a browser. Not tried on kind: the manifests as they are
  now, with the warehouse and the two Trino catalogs.
