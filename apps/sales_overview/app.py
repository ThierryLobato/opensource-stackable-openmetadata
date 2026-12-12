"""Sales overview: what the person looking is allowed to see of the sales gold tables."""

import identity
import streamlit as st
import trino

ORDERS = "lake.sales__gold.orders__fct_orders"
CUSTOMERS = "lake.sales__gold.customers__fct_customers"

st.set_page_config(page_title="Sales overview")
token = identity.access_token()
person = identity.username(token)

st.title("Sales overview")
st.caption(f"Signed in as {person}. Every figure is what Trino lets {person} read.")
st.button("Log out", on_click=identity.logout)

try:
    per_day = identity.query(
        token,
        f"""
        SELECT order_date, count(*) AS orders, CAST(sum(order_total) AS double) AS revenue
        FROM {ORDERS}
        GROUP BY order_date
        ORDER BY order_date
        """,
    )
    customers = identity.query(
        token, f"SELECT count(*) AS customers, count(name) AS named FROM {CUSTOMERS}"
    ).iloc[0]
except trino.exceptions.TrinoUserError as error:
    st.error(f"Trino refused the query for {person}: {error.message}")
    st.stop()

orders, revenue = int(per_day["orders"].sum()), float(per_day["revenue"].sum())
left, middle, right = st.columns(3)
left.metric("Orders", f"{orders:,}")
middle.metric("Revenue", f"${revenue:,.2f}")
right.metric("Customers", f"{int(customers['customers']):,}")

if per_day.empty:
    st.info("No orders are visible to you: you hold no group for any store.")
else:
    st.subheader("Revenue per day")
    st.line_chart(per_day, x="order_date", y="revenue", x_label="Order date", y_label="Revenue")

if customers["named"] == 0 and customers["customers"] > 0:
    st.info("Customer names are masked for you: the contract classifies them as confidential.")
