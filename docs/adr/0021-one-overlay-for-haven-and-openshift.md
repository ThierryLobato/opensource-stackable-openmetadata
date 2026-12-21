# 0021 One overlay for Haven and OpenShift

Status: Accepted (2026-12-21)

Builds on [0020](0020-haven-as-the-measure.md) and [0017](0017-openshift-as-an-overlay.md).

## Context

The platform had one overlay for a cluster that is no local one, for OpenShift, with
Routes. A Haven cluster has no Routes. Most of that overlay is not about OpenShift at
all: git-sync, the NetworkPolicy, the volumes. And the overlay for Haven has to be usable
on OpenShift too, so that one set of manifests serves both.

Two things stood in the way. A pod of the platform's own stated nothing about its
rights, which OpenShift fills in and another cluster does not; at least two of them ran as root.
And OpenShift refuses a pod that names its own user, which a cluster without that rule
needs for an image that has none.

## Decision

- What both need is a kustomize component, `deploy/components/cluster`. An overlay adds
  only how the browser gets in.
- `deploy/overlays/haven` uses an Ingress and nothing a single controller or
  distribution knows. OpenShift makes Routes of it.
- Every pod states its rights in the base, at the restricted level, on every cluster.
  Where an image needs a user named, the base names it. `deploy/components/openshift`
  takes user and group out again; that component is the whole difference between the
  overlay on Haven and on OpenShift.
- The NetworkPolicy lets in the ingress controller by its namespace and OpenShift's
  router by its label, side by side. A label or namespace that is not there lets in
  nothing.
- Trino is not reachable from outside in this overlay. The overlay with Routes stays for
  whoever needs that on OpenShift.
- Argo CD gets one Application in a project bound to this repository, the namespace
  `platform`, no cluster-wide resource and the kinds the manifests hold. Nothing is
  pruned.
- Metrics are switched on where a setting does it and written down. Nothing is opened
  for a collector until there is one.

## Alternatives that were not chosen

- **Gateway API.** Haven+ installs its definitions but no gateway class, so there is
  nothing to attach a route to.
- **The security context in the overlay only.** Local clusters would keep running pods
  as root, and what is tested locally would differ from what a real cluster runs.
- **One overlay with the differences behind switches.** The three differences would be
  hidden in conditions; a component that is listed or not shows which variant runs.
- **Annotations of ingress-nginx for Trino.** Ties the overlay to one controller, which
  OpenShift's router is not.

## Consequences

- 0020 expected a cluster with Haven+ to refuse pods that state no security context.
  Read since: Haven+ applies Kyverno's policies in `Audit`, which reports and refuses
  nothing. The pods state it all the same.
- A cluster made earlier must hand object storage's files to the new user once.
- A project that may create Roles can give a pod any right inside its namespace.
- `scripts/openshift.py` still serves OpenShift only; for another cluster the manifests
  are filled in by hand.
- The certificate and the path through an ingress controller have not run.
