# 0019 One name for the identity provider

Status: Accepted (2026-12-21)

Settles the point the review of [0017](0017-openshift-as-an-overlay.md) left open.

## Context

Keycloak named itself after the address a request came in on. A token fetched inside the
network carried `http://keycloak:8080/...` as issuer, one fetched by a browser the
browser's address. So every environment had two issuers, and Superset and the app set a
`Host` header themselves to have a person's token refreshed under the name it was issued
under. Whoever could send a request with a `Host` header of their choice decided what a
token and a link said.

Measured before deciding, on Keycloak 26.8.2, OpenFGA 1.14 and Lakekeeper 0.15.3:

| Part | Checks the issuer | With a fixed name |
|---|---|---|
| Keycloak | | the same issuer under every `Host`; token and key addresses still follow the request |
| Lakekeeper | yes | refuses until the name is an additional issuer; then accepts |
| OpenFGA | yes | refuses until the name is an issuer alias; then accepts |
| Trino | no, the signature only | unchanged |
| OpenMetadata | yes, the browser's name already | unchanged |
| Airflow, Superset | the signature only | unchanged |

## Decision

- Keycloak has one name on every environment, the one the browser uses: `KC_HOSTNAME`.
  On compose and a local cluster that is the localhost address, on OpenShift the Route.
- Traffic inside the network stays inside: with `KC_HOSTNAME_BACKCHANNEL_DYNAMIC` a
  service fetches tokens and keys at `http://keycloak:8080`, and only the issuer in the
  token is the fixed name. No pod goes out through a router and back.
- Lakekeeper and OpenFGA keep fetching keys inside the network and accept the fixed name
  as an issuer beside it.
- Superset and the app no longer set a `Host` header.
- On OpenShift the admin console has a name of its own, the address of a port-forward,
  since it is not on the Route.

## Alternatives that were not chosen

- **Only on OpenShift.** Smaller, but the overlay would then behave unlike anything that
  can be tested locally, and the `Host` header would stay in the applications.
- **Every service asks under the public name.** One issuer and one address, but every pod
  would depend on the router and on trusting its certificate to fetch a key.

## Consequences

- A session or token from before the change is refused; people log in again. Nothing
  stored changes: the name is a setting, not data.
- A check in `poe health` asks the identity provider under three names and expects one
  issuer.
- Lakekeeper and OpenFGA still also accept a token that names the address inside the
  network. Keycloak no longer issues one.
- A login in a browser and a session that outlives its token were not tested by the
  check; the person who can log in tests those.
