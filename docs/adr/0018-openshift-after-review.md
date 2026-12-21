# 0018 OpenShift after review

Status: Accepted (2026-12-19). The name Keycloak goes by, left open here, is settled in
[0019](0019-one-name-for-the-identity-provider.md).

Supplements [0017](0017-openshift-as-an-overlay.md), which stays as it is apart from the
points named here.

## Context

A team review of the overlay found that it would not have worked, or not safely:

- The catalog sync read dbt's artifacts and the contract test's outcome from a volume all
  task pods shared. 0017 gave each task pod a directory of its own, so the catalog would
  have lost lineage and contract status without an error.
- Every pod took all of the repository from the branch. A merge was thereby code that
  runs with the platform's own identities, without a deployment. The plan had been to pin
  the commit; 0017 did not record that it was dropped.
- Logging in would have failed behind a router that ends TLS: nothing told Airflow,
  Superset or Keycloak which address the browser had used.
- The script needed a cluster administrator for all of it.
- No NetworkPolicy; Keycloak in development mode with its admin console on a Route.
- The repository was a dependency at run time: without it the access sync stopped, and
  with it the rights and the hourly keys.

0017 also named no alternatives.

## Decision

- **Artifacts go through object storage, on every environment.** A run leaves them in a
  bucket `artifacts` under its domain, with a key that only writes there; the catalog
  sync fetches them with a key that only reads. A shared volume would have needed
  `ReadWriteMany` storage and one group for all task pods, and would have kept compose
  and the clusters apart.
- **Two checkouts.** The platform's code at the commit that was deployed, the products
  from the branch. Pinning everything would have made every new product a deployment,
  which is not how a vending machine works; pinning nothing is what the review found.
- **Proxy headers are trusted in the overlay only.** The applications that name the
  identity provider's address themselves also name the scheme.
- **Two roles.** `--admin` does what only a cluster administrator may and stops; the rest
  runs as an administrator of the project and can be told what it may not look up.
- **Ingress into the namespace is closed**, except from the router to the routed
  services. Egress and traffic inside the namespace are not limited.
- **Keycloak runs in production mode** and only the platform's realm is on its Route. It
  keeps naming itself after the address it is asked on. The plan was a fixed name; that
  changes the issuer of every token, which Trino, the catalog and the policy engine check
  against the address inside the cluster, on every environment. It is left for a record
  of its own.
- **The access sync survives the repository.** It keeps its checkouts on a claim and runs
  on the last ones. Every checkout retries, and takes credentials or a proxy from an
  optional Secret.

## Alternatives that were not chosen

- **A Helm chart or a neutral base with three overlays.** The base is written for a local
  cluster and the OpenShift overlay takes that away again, replacing whole lists in three
  operator resources. That is the cost of leaving kind and k3d untouched. It turns when a
  second real cluster is added, or when the tests that keep the lists in step fail often:
  then the base becomes neutral and the local clusters get the overlay.
- **Code in the images** instead of git-sync. One artifact per deployment and no
  repository at run time, but a product would need a build and a rollout of Airflow.
- **Argo CD or OpenShift GitOps.** It would replace the script's apply and give rollback
  and drift for free. Left out to keep the first cluster free of another operator; the
  overlay renders with plain kustomize, so it stays possible.
- **Reencrypt Routes.** They need a certificate per service that the router trusts.

## Consequences

- Compose and the local clusters change too: one more bucket, one more storage identity
  and two more kinds of key from the access sync. A stack that runs needs its init job for
  storage once more, which bringing it up does.
- Going back is checking out a commit and running the script; the products follow the
  branch and go back there.
- The repository must answer for a pod to start. A mirror in the cluster would end that.
- Still not run on OpenShift. `docs/openshift.md` lists what k3d could not show.
