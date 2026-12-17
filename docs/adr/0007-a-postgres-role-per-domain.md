# 0007 A Postgres role per domain

Status: Accepted (2026-12-17)

## Context

Least privilege is a requirement: a domain's tasks may touch only that domain's data. In
the lake that identity is a client in the identity provider, and the catalog enforces it.
Postgres does not take those tokens.

## Decision

Every domain gets a Postgres role that owns the three schemas of that domain and nothing
else. The role is created by the same job that grants a domain its rights elsewhere, from
the same list of domains. Its password is generated and reaches only the tasks of that
domain. Trino and the catalog each get a role of their own: read on gold, and read on
metadata.

## Consequences

- Gap: these roles are not identities from the identity provider. Removing a domain there
  does not by itself remove its role; the job that creates the roles must also retire them.
- A password per domain to store and rotate.
