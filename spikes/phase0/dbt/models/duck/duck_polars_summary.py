import polars as pl


def model(dbt, session):
    dbt.config(materialized="iceberg_table")
    orders: pl.DataFrame = dbt.source("spike_spark", "spark_orders").pl()
    return (
        orders.group_by("written_by")
        .agg(
            pl.len().alias("order_count"),
            pl.col("order_total").sum().alias("total"),
        )
        .with_columns(pl.lit("polars").alias("computed_by"))
    )
