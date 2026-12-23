# 0015 A direct read is taken away from where it lives

Status: Accepted (2026-12-18)

Refines how [0013](0013-every-engine-reads-another-domain-itself.md) withdraws a direct
read; what a domain may read stays as 0013 decided.

## Context

A team review of the access sync found that a right to read another domain's table
directly could outlive the reason it was given:

- The sync looked only at tables of products that load. A right on a table of a product
  that was deleted, whose definition broke, or that moved between the lake and the
  warehouse was never looked at again, and stayed.
- Nothing was withdrawn in a round in which any domain failed. One domain with a missing
  client stopped every withdrawal, for every domain, for as long as it lasted. Trino closed
  within a round; the direct read stayed open.
- A column with a classification the policy engine does not know, such as `Restricted` or
  none, is masked for everyone in Trino. The sharing rule ignored it, so a domain with only
  the consumer group got the whole table directly.
- Postgres kept `USAGE` on a gold schema after the last table in it was withdrawn.

## Decision

- What a domain holds is read from the lake and the warehouse themselves: every user right
  on every table in a gold namespace of the catalog, every `SELECT` and schema `USAGE` of a
  domain's role in a gold schema of Postgres. What the contracts and the identity provider
  do not call for is taken away, whatever the table.
- A direct read is withdrawn in every round, also when a domain failed. It needs only the
  identity provider's answer, which the round has in full, and it comes back in the next
  round. Only the brake for a sudden loss of most domains holds it back.
- A table whose contract the policy engine would not read as written, a classification it
  does not know or a row filter on a column the table lacks, is read directly by nobody.
- Each table is handled on its own, and each store; a failure is reported with the table
  and fails the round. A `REVOKE` in Postgres that takes nothing away, because someone else
  than the owner gave the right, is read back and reported the same way.

## Alternatives

- Keep a list of what the sync gave and withdraw from that. Simpler, but a right given by
  anyone else, or lost from the list, is never seen.
- Give a direct read an expiry, as the policy data has. The catalog has no such thing for
  grants; it would have to be built.

## Consequences

- A right on a table outside every contract goes in the next round. Measured on k3d: a
  right on a table without a contract, given by the owning domain, was withdrawn; one
  given by the superuser was reported and failed the round.
- A domain whose definition breaks loses its direct readers until it loads again, as its
  consumers lose its rows in Trino.
- A round lists every gold table in the catalog, so it grows with the number of tables.
- Since 2026-12-23 a round also goes on when a whole store is down. The brake compares with
  the roles in the lake's catalog, so while that catalog does not answer direct reads in the
  other stores are withdrawn without it, as Trino's rights always are. Holding them back
  would keep a right standing for as long as the outage lasts.
