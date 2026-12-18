# What the tables mean

The contract says which columns a table has; `semantic.ossie.yaml` beside it says what they
measure: the metrics, the dimensions and how tables join. It is written in
[Apache Ossie](https://ossie.apache.org/) (incubating), an open format for semantic models,
so a BI tool or an assistant can read the same definitions instead of each making its own.

```yaml
# products/sales/orders/semantic.ossie.yaml
datasets:
  - name: orders__fct_revenue_per_day
    source: lake.sales__gold.orders__fct_revenue_per_day
    fields:
      - name: order_date
        expression: {sql: order_date}
        dimension: {is_time: true}
    metrics:
      - name: net_revenue
        description: Revenue before tax, in dollars.
        expression: {sql: SUM(net_revenue)}
```

The file is optional, and it describes the gold table, so it reads the same whichever engine
built that table. `vend validate` holds it to the format and to a few rules of this platform:

- A field is a column of the contract, under its own name. A calculation belongs in the gold
  model, where it is tested; the contract stays the one place a column is defined.
- A metric aggregates fields of its dataset, is defined by the product that owns the table,
  and has one definition: a name used by two products is refused.
- A model may name a table of another product to join to it, once that product's contract is
  past draft, and defines no metric on it.
- An expression is written once, as portable SQL, with none for a single dialect.

With the catalog switched on, every metric appears in OpenMetadata with its expression, its
owner and the table it is computed from, and a metric that no model defines any more is
removed there.

Ossie is a draft (`0.3.0.dev0`) and may change. The schema it is checked against is a copy
in `vending/vend/schemas/`, pinned on a commit; nothing updates it by itself.
