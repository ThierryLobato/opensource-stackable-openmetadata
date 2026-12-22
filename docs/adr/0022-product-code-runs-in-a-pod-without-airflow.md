# 0022 Product code runs in a pod without Airflow

Status: Proposed (2026-12-22)

Builds on [0007](0007-a-postgres-role-per-domain.md) and
[0013](0013-every-engine-reads-another-domain-itself.md).

## Context

Each domain has its own identity in the lake, the warehouse and object storage, and the
DAG factory hands a task only the keys of its own domain. But the tasks of every domain
run in the same kind of pod, next to Airflow. A dbt model is code the platform runs, so
the question is what that code can reach when it goes looking.

Measured on the local cluster on 2026-12-22, with Airflow 3.3.2:

| Question | Answer |
|---|---|
| Does Airflow give a task a connection of another domain? | Yes: `domain_finance` and `warehouse_finance` to a DAG that is no part of finance. Airflow's own code allows every task every connection and says so |
| Can a task start a pod that holds the Secret of another domain? | Yes, by a dry run: the pod has a Kubernetes token that may create pods |
| Can a task write the artifacts of another domain? | Yes, on the volume all task pods share |
| Can a command read Airflow's database password or signing secret from the process that started it? | No, the system refuses that; but both are set in the pod, and the database is reachable |
| Can a pod with only the Secrets of sales, no Airflow setting and no Kubernetes token build `sales__orders`? | Yes: bronze, silver, gold and publishing its artifacts, with the image that is there |

## Decision

On Kubernetes every task of a product runs in a pod of its own that has nothing of Airflow.

- The task in Airflow only starts that pod, follows it and passes on how it ended. The
  code that does so is the platform's, not a product's.
- The pod gets the Secrets of its domain that its task needs, by name, and the settings
  that say where things are. The access sync writes those Secrets already.
- It runs under one service account for all products, `product-task`, without any right
  and without a token. What tells domains apart is their client in the identity provider,
  not a name in Kubernetes; an account per domain would add no right and would oblige the
  access sync to create accounts.
- A NetworkPolicy lets it reach what a task needs, and neither Airflow nor the Kubernetes
  API.
- The access sync no longer stores the keys of a domain in Airflow on Kubernetes, and
  removes the ones that are there. Airflow keeps the connections of the platform's own DAG.
- The volume shared by the tasks goes. Artifacts already travel by the bucket, where a
  domain can write only its own part.
- All four tasks and all four engines move alike; only which Secrets a pod gets differs.
- Compose keeps running tasks inside the scheduler, for local development only.

## Alternatives that were not chosen

- **Shape Airflow's own task pod per domain.** The smaller change, but the pod keeps
  talking to Airflow, and Airflow gives any task any connection.
- **Take the token and the shared volume away and leave the rest.** Closes two of the
  three ways, and leaves the easiest one.
- **An Airflow per domain.** A real wall too, at the price of a scheduler, a web server and
  a database for each domain.
- **A wall on compose as well.** Starting containers from the scheduler takes the Docker
  socket, which is the right to do anything on the machine.

## Consequences

- A task costs a second pod: the one that follows and the one that works. A task that took
  some ten seconds on the local cluster takes about thirty.
- Airflow gets one right more, to list the events in the namespace: the operator that
  follows a pod reads them, and a task fails without.
- What a task fetched from the internet unnoticed now fails. DuckDB's `iceberg` extension
  needs `avro`, which was not in the image, so every DuckDB task downloaded it. It is in
  the image now, and only the ingest reaches the internet.
- On a cluster that is no local one every pod fetches the repository, so there all four
  tasks reach the internet on port 443.
- The log of a product's task comes through the pod that follows it.
- The connections of a domain are no longer visible in Airflow on Kubernetes; the Secrets
  `identity-*` are where to look.
- The factory has two ways to run a task, one for compose and one for Kubernetes. The
  commands are the same; the tests cover both.

## What stays open

- Airflow's scheduler and whoever may create pods in the namespace can still reach every
  Secret in it. That is the platform's code and its administrators.
- Compose stays one zone of trust.
- Measured with DuckDB only. Spark, Trino, Postgres and the contract test are proven when
  this is built, before this record is accepted.
- OpenShift and Haven are rendered, not run.
