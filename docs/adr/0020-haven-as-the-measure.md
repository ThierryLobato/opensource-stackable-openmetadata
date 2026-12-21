# 0020 Haven as the measure, Haven+ through Argo CD

Status: Accepted (2026-12-21). What it says of policy on pods is corrected in
[0021](0021-one-overlay-for-haven-and-openshift.md).

## Context

The platform is meant to be usable by Dutch public bodies. Their standard for a
Kubernetes cluster is Haven; Haven+ adds components on top and is in beta. Haven checks
the cluster, not what runs on it, and names four conditions for an application without
checking them. Haven+ has an implementation for Flux and one for Argo CD. The one for
Argo CD installs Argo CD, cert-manager, ingress-nginx, Gateway API, CloudNativePG, Sealed
Secrets and Kyverno, and has no monitoring or authentication; it calls itself work in
progress. Where the platform stands is in [haven.md](../haven.md).

## Decision

- Haven is the measure: the platform must run on any Haven cluster, with only the
  Stackable operators added, and says where it does not meet a condition.
- Haven+ is a choice per component. Nothing in the base or in compose depends on it;
  each component replaces or adds to a part of the platform's own in an overlay.
- Where Haven+ is followed, it is the Argo CD implementation, not the one for Flux. The
  platform is offered as one Argo CD Application, the same one the OpenShift work uses:
  manifests filled in and kept in git.
- The project that Application runs in reaches the platform's namespace and creates no
  cluster-wide resource.
- The identity provider stays the platform's own Keycloak realm. It is where domains
  exist and what the access sync reads. An identity provider a cluster brings can come
  before it as a source of people, not in place of it.
- No Helm chart for now. Kustomize meets the condition; a chart is advice, and would be
  a second copy of every manifest.
- More replicas only for what keeps no state. For Postgres, object storage, Keycloak and
  Elasticsearch the reason they run once is stated.

## Alternatives that were not chosen

- **Flux.** The fuller implementation today, with monitoring. The repository already
  prepares for Argo CD on OpenShift; two ways to deploy would have to be kept alike.
- **Haven+ as the base.** Fewer parts of one's own, but compose and a local cluster
  would no longer be the same platform, and the base would rest on a beta.

## Consequences

- Alerts have nothing to follow in Haven+ for Argo CD yet.
- A cluster that enforces policy on pods refuses the platform until its pods state their
  security context. Which policies Haven+ applies has not been read.
- What Haven+ installs changes; the page is dated and has to be read again before each
  component is taken up.
