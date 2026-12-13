## What and why

<!-- One or two sentences. For a new or changed data product: which domain and product. -->

## Checked

- [ ] `uv run poe lint` and `uv run poe test` pass
- [ ] `uv run poe validate` passes
- [ ] `uv run poe test-policy` passes, if the access rules changed
- [ ] No secret, token or `.env` value is in this change

## For a data product

- [ ] The contract classifies every column that consumers should see
- [ ] `uv run poe validate-contracts` passes
- [ ] The domain exists in the identity provider (`uv run poe validate-domains`)
- [ ] The product's DAG ran and its contract test passed

## Access

<!-- If this adds or changes a component: which identity it runs as, what that identity may
do, and what does not hold yet. Least privilege is a requirement here. Otherwise remove. -->
