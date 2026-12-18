from vend.contract import ContractObject
from vend.policy import (
    GoldTable,
    direct_readers,
    reconcile,
    shareable,
    shares,
    whole_table_groups,
)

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


def obj(classifications: list[str | None], row_filter: str | None = None) -> ContractObject:
    return ContractObject.model_validate(
        {
            "name": "t",
            "properties": [
                {"name": f"c{i}", "classification": level}
                for i, level in enumerate(classifications)
            ],
            "customProperties": (
                [{"property": "rowFilter", "value": row_filter}] if row_filter else []
            ),
        }
    )


def test_a_table_is_shared_only_when_the_policy_engine_reads_it_as_written() -> None:
    assert shareable(obj(["public", "restricted"], row_filter="c0"))
    assert not shareable(obj(["public", "Restricted"]))
    assert not shareable(obj(["public", None]))
    assert not shareable(obj(["pii"]))
    assert not shareable(obj(["public"], row_filter="store_id"))


def test_a_table_nobody_may_read_whole_has_no_direct_readers() -> None:
    hidden = GoldTable("sales", "sales__gold", "t", "lake", CUSTOMERS.whole, shareable=False)
    assert direct_readers(hidden, {"finance": set(CUSTOMERS.whole)}) == set()


def test_shares_name_store_table_and_reader() -> None:
    hidden = GoldTable("sales", "sales__gold", "t", "warehouse", CUSTOMERS.whole, shareable=False)
    held = {"finance": set(CUSTOMERS.whole), "sales": set(CUSTOMERS.whole)}
    assert shares([CUSTOMERS, hidden], held) == {
        ("lake", "sales__gold", "customers__dim_customers", "finance")
    }


def test_a_right_no_contract_offers_any_more_is_taken_away() -> None:
    held = {("sales__gold", "gone", "finance"), ("sales__gold", "kept", "finance")}
    wanted = {("sales__gold", "kept", "finance"), ("sales__gold", "new", "finance")}
    assert reconcile(held, wanted, withdraw=True) == (
        {("sales__gold", "new", "finance")},
        {("sales__gold", "gone", "finance")},
    )
    assert reconcile(held, wanted, withdraw=False)[1] == set()
