# Security

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private reporting: the "Report a
vulnerability" button under the repository's Security tab. Say what you found, how to
reproduce it and what it lets someone do. You will get an answer there.

## What this project is, and is not

The stack in this repository is for local development and for showing how the parts fit.
It is not hardened for production, and some things are known not to hold:

- Keycloak runs in development mode over plain HTTP.
- Everyone who can log in to OpenMetadata sees the metadata of every domain.
- A row filter on a table does not carry over to the products built from it.
- On the local Kubernetes setup, one Secret holds every secret of the stack, pods read
  files from the repository through the node, and there are no network policies.

The README lists these where they apply. A report that one of them exists is not news; a
way around a control that is supposed to hold is.

## What is supposed to hold

- Every component has its own identity and only the rights it needs.
- Domains and their members come from the identity provider and nowhere else.
- People reach data through Trino only, with a token; the policy engine decides per domain,
  column and row.
- No secret is in the repository: `.env` is generated locally and ignored by git.

## Supported versions

Only the `main` branch.
