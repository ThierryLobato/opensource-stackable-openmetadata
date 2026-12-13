import polars as pl


def model(dbt, session):
    # Python models ignore the project-wide materialization, so it is set here.
    dbt.config(materialized="iceberg_table")
    items: pl.DataFrame = dbt.ref("order_items__items").pl()
    # Two other products, one built by Spark; the shared catalog makes both readable here.
    menu: pl.DataFrame = dbt.ref("menu__dim_products").pl()
    orders: pl.DataFrame = dbt.ref("orders__fct_orders").pl()
    # The source sends every line it has, the orders product a window of orders; a line
    # is kept when its order is in that window.
    return (
        items.join(orders.select("order_id", "store_id", "order_date"), on="order_id")
        .join(
            menu.select("sku", "product_name", "product_type", pl.col("price").alias("list_price")),
            on="sku",
            how="left",
        )
        .select(
            "item_id",
            "order_id",
            "store_id",
            "order_date",
            "sku",
            "product_name",
            "product_type",
            "list_price",
            "_loaded_at",
        )
    )
