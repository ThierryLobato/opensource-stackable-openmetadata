"""Sales overview: what the person looking is allowed to see of the sales gold tables."""

import identity
import streamlit as st
import trino

REVENUE = "lake.sales__gold.orders__fct_revenue_per_day"
CUSTOMERS = "lake.sales__gold.customers__dim_customers"
# Built by Postgres and kept in the warehouse; read through Trino like the others.
SUPPLIES = "warehouse.sales__gold.supplies__dim_supplies"

st.set_page_config(page_title="Sales overview")
token = identity.access_token()
person = identity.username(token)

st.title("Sales overview")
st.caption(f"Signed in as {person}. Every figure is what Trino lets {person} read.")
st.button("Log out", on_click=identity.logout)

try:
    # Revenue is defined in the orders contract; this only adds up the stores the person sees.
    per_day = identity.query(
        token,
        f"""
        SELECT
            order_date,
            sum(order_count) AS orders,
            CAST(sum(net_revenue) AS double) AS net_revenue,
            CAST(sum(gross_revenue) AS double) AS gross_revenue
        FROM {REVENUE}
        GROUP BY order_date
        ORDER BY order_date
        """,
    )
    covered = identity.query(
        token,
        f"""
        SELECT count(DISTINCT store_id) AS stores, min(order_date) AS first, max(order_date) AS last
        FROM {REVENUE}
        """,
    ).iloc[0]
    customers = identity.query(
        token, f"SELECT count(*) AS customers, count(customer_name) AS named FROM {CUSTOMERS}"
    ).iloc[0]
    supplies = identity.query(
        token,
        f"""
        SELECT count(*) AS supplies, count_if(is_perishable) AS perishable, count(cost) AS priced
        FROM {SUPPLIES}
        """,
    ).iloc[0]
except trino.exceptions.TrinoUserError as error:
    st.error(f"Trino refused the query for {person}: {error.message}")
    st.stop()

orders, net, gross, customers_seen = st.columns(4)
orders.metric("Orders", f"{int(per_day['orders'].sum()):,}")
net.metric("Net revenue", f"${float(per_day['net_revenue'].sum()):,.2f}")
gross.metric("Gross revenue", f"${float(per_day['gross_revenue'].sum()):,.2f}")
customers_seen.metric("Customers", f"{int(customers['customers']):,}")

if per_day.empty:
    st.info("No orders are visible to you: you hold no group for any store.")
else:
    st.caption(
        f"Covers {int(covered['stores'])} store(s), {covered['first']} to {covered['last']}. "
        "Net revenue is before tax, gross revenue is what was charged."
    )
    st.subheader("Gross revenue per day")
    st.line_chart(
        per_day, x="order_date", y="gross_revenue", x_label="Order date", y_label="Gross revenue"
    )

if customers["named"] == 0 and customers["customers"] > 0:
    st.info("Customer names are masked for you: the contract classifies them as confidential.")

st.subheader("Supplies")
in_stock, perishable = st.columns(2)
in_stock.metric("Supplies", f"{int(supplies['supplies']):,}")
perishable.metric("Perishable", f"{int(supplies['perishable']):,}")
if supplies["priced"] == 0 and supplies["supplies"] > 0:
    st.info("Supply costs are masked for you: the contract classifies them as confidential.")
