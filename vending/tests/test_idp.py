from pathlib import Path

from vend import codeowners, idp


def test_only_owner_groups_make_a_domain() -> None:
    groups = ["domain-sales-owner", "domain-sales-consumer", "domain-hr-consumer", "staff"]
    assert idp.domains_in(groups) == {"sales"}


def test_codeowners_names_the_owner_group(repo: Path, product_dir: Path) -> None:
    domain = product_dir.parent.name
    content = codeowners.render(repo / "products", "acme")
    assert f"/products/{domain}/ @acme/domain-{domain}-owner" in content
    assert f"/dbt/models/{domain}/ @acme/domain-{domain}-owner" in content
