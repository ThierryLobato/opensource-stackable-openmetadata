# Changelog

What changed for someone who runs or builds on the platform. There is no release yet, so
everything is under Unreleased.

A line that starts with **Fresh start** changes something a running stack keeps in its
volumes. After pulling it, run `uv run poe clean` and `uv run poe up` (compose), or delete
and recreate the cluster; both throw the data away.

## Unreleased

### Changed

- **Fresh start.** The gold tables of `customers`, `stores` and `menu` are dimensions and
  are named `<product>__dim_<resource>`. The old `__fct_` tables stay behind in a lake that
  is not started fresh.
- **Fresh start.** `customers` has typed columns `customer_id` and `customer_name`;
  `order_items` has `list_price` instead of `price`, gains `store_id` and `order_date`, and
  holds only the lines of orders in the orders product.
- `product.yml` starts with `apiVersion: v1`. Add that line to existing product files.
- Silver holds the latest load only, so a record that is gone at the source disappears.
  Ingestion fails when the source answers with no rows.
- Every gold table has `_loaded_at`, and all engines work in UTC.
- Base images are pinned on digest, the Iceberg jars are checked against their checksum
  and GitHub Actions are pinned on commit.

### Added

- `orders__fct_revenue_per_day`: net and gross revenue per store per day, defined once.
- `vend new --kind dim|fct` and `--key resource=column`.
- `vend validate` holds a product to its contract: a dbt test for every column the contract
  calls required or unique, no `SELECT *` in gold once the contract is past draft, and a
  contract past draft says what a consumer needs. A product reads another product only
  through its contract, and another domain only on Trino. An app reads active contracts.
- CI builds the images, parses the dbt project on every engine and imports the DAGs.
- Renovate configuration for lockfiles, images, actions and the Stackable release.
