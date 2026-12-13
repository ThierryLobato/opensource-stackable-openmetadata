import polars as pl


def model(dbt, session):
    # Python models ignore the project-wide materialization, so it is set here.
    dbt.config(materialized="iceberg_table")
    items: pl.DataFrame = dbt.ref("order_items__items").pl()
    # The menu is another product, built by Spark; the shared catalog makes it readable here.
    menu: pl.DataFrame = dbt.ref("menu__fct_products").pl()
    return items.join(menu, on="sku", how="left").select(
        pl.col("id").alias("item_id"),
        "order_id",
        "sku",
        "product_name",
        "product_type",
        "price",
        "_loaded_at",
    )
