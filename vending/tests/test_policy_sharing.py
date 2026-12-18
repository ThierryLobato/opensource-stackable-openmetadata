from vend.policy import GoldTable, direct_readers, whole_table_groups

CUSTOMERS = GoldTable(
    "sales",
    "sales__gold",
    "customers__dim_customers",
    "lake",
    frozenset(whole_table_groups("sales", {"name": "confidential", "id": "internal"}, "store_id")),
)


def test_the_whole_table_takes_every_group_that_shows_it() -> None:
    assert CUSTOMERS.whole == {
        "domain-sales-consumer",
        "domain-sales-confidential",
        "domain-sales-store_id-all",
    }


def test_a_domain_reads_directly_only_with_the_right_to_the_whole_table() -> None:
    held = {
        "finance": {"domain-finance-owner", *CUSTOMERS.whole},
        "marketing": {"domain-sales-consumer", "domain-sales-confidential"},
        "sales": {"domain-sales-owner", *CUSTOMERS.whole},
    }
    assert direct_readers(CUSTOMERS, held) == {"finance"}
