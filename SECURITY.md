# Security

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private reporting: the "Report a
vulnerability" button under the repository's Security tab. Say what you found, how to
reproduce it and what it lets someone do. You will get an answer there.

## What this project is, and is not

The stack in this repository is for local development and for showing how the parts fit.
It is not hardened for production, and some things are known not to hold:

- On compose Airflow is one zone of trust: the tasks of every domain run as the same user,
  next to Airflow's own database address and encryption key. A product's code that goes
  looking can reach the identity of another domain. On Kubernetes it runs in a pod of its
  own, without Airflow and with the keys of its own domain only.
- Trino reaches the catalog with rights on the whole warehouse; the policy engine is the
  only thing between a Trino user and every table.
- In ClickHouse a product can make a view that shows gold of another domain through Trino,
  until the next round of the access sync, at most two minutes later.
- The access sync can read the secret of every client in the realm.
- Keycloak runs in development mode over plain HTTP.
- Everyone who can log in to OpenMetadata sees the metadata of every domain.
- A row filter or column mask on a table does not carry over to the products built from it.
- On the local Kubernetes setup, one Secret holds every secret of the stack, pods read
  files from the repository through the node, and only the pods of product tasks have a
  network policy.

The README and the pages under `docs/` list these where they apply. A report that one of them exists is not news; a
way around a control that is supposed to hold is.

## What is supposed to hold

- Every component has its own identity and only the rights it needs, with the exceptions
  listed above.
- A domain's keys for the landing zone, its user in ClickHouse and its contract test
  identities stop at that domain.
- Domains and their members come from the identity provider and nowhere else.
- People reach data through Trino only, with a token; the policy engine decides per domain,
  column and row.
- No secret is in the repository: `.env` is generated locally and ignored by git.

## Supported versions

Only the `main` branch.
