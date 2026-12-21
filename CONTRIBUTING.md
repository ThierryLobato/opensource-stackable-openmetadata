# Contributing

Thanks for looking. This project is a data platform that hands out data products the way a
vending machine does: a team opens a pull request with a data contract and a product
definition, and the platform does the rest.

## Getting set up

You need Docker with Compose v2 and [uv](https://docs.astral.sh/uv/). uv is the only thing
that manages Python packages here.

```bash
uv sync
```

```bash
uv run poe setup
```

```bash
uv run poe up
```

`uv run poe` lists every task. The README's Quickstart has the details.

## Ordering or changing a data product

```bash
uv run vend new <domain> <product> --base-url <url> --resource <name>
```

asks which engine fits (or takes `--engine`), and writes the contract, the product definition and the dbt models. Edit them, then:

```bash
uv run poe validate
```

Open a pull request with the result. The issue form "New data product" is there if you want
help first.

## Changing the platform

- Every change reaches `main` through a pull request, the maintainer's own included. It
  merges when the check `CI passed` is green, which stands for every job of CI.
- Keep a change small and say in the pull request what it is for.
- Before you push: `uv run poe lint`, `uv run poe test`, and `uv run poe test-policy` if you
  touched the access rules; it needs Docker but not a running stack. For a product, also
  `uv run poe validate-contracts`, which lints the contract as CI does. CI runs lint and
  tests on Linux and Windows, the tests of the access rules, and builds the images to parse
  the dbt project and import the DAGs in them. It also starts the platform as the
  quickstart does and runs `uv run poe health` against it. What it does not do is listed
  in [What CI covers](docs/development.md#what-ci-covers).
- With the stack up, `uv run poe health` checks every service and what each identity can
  reach.
- After changing a `pyproject.toml`: `uv run poe lock`.
- Add a line to `CHANGELOG.md` for anything someone who runs the platform will notice, and
  start it with **Fresh start** when a running stack needs `uv run poe clean` after it.
- Versions are kept current by Renovate (`renovate.json`): lockfiles, images, actions and
  the Stackable release. The checksums of the Iceberg jars in the two Airflow Dockerfiles
  are not; change them by hand together with `ICEBERG_VERSION`.

## Rules of the house

- **Least privilege.** A new component gets its own identity with the narrowest rights it
  can work with, from the first commit. If something does not hold yet, say so in the pull
  request and in the documentation; an unnamed gap is worse than a known one.
- **Domains come from the identity provider.** Nothing else decides who belongs to a domain.
- **No secrets in the repository.** `.env` is generated and ignored; manifests and compose
  files only refer to it.
- **Style.** Python is formatted and linted by ruff, with type hints on every function. SQL
  has uppercase keywords and lowercase identifiers. Comments say why, not what.
- **Tested claims.** Say what you ran and what you did not.

## Reporting a problem

Bugs and ideas go in an issue. For anything that touches security, follow
[SECURITY.md](SECURITY.md) instead.

By taking part you agree to the [code of conduct](CODE_OF_CONDUCT.md). Contributions are
licensed under the [Apache License 2.0](LICENSE).
