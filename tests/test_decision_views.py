"""P1 (docs/plan-przegladanie-decyzji.md): rejestr dla człowieka — filtry, obszary, oś czasu, łańcuch zastąpień."""

from collections.abc import Callable
from typing import Any

import pytest

from pdi import decision_views as views
from pdi.registry import Registry

Draft = Callable[..., dict[str, Any]]


@pytest.fixture
def filled(registry: Registry, make_draft: Draft) -> dict[str, str]:
    q = registry.record(
        make_draft(
            statement="Kolejka zadań w Postgresie zamiast Redisa.",
            why="Jedna baza mniej.",
            kind="technical",
            project="sklep",
            decided_at="2026-09-03",
            applies_to={"components": ["jobs"], "paths": ["src/jobs/**"]},
        )
    )
    price = registry.record(
        make_draft(
            statement="Próg darmowej dostawy 199 zł.",
            project="sklep",
            decision_type="pricing.threshold",
            decided_at="2026-10-22",
        )
    )
    general = registry.record(make_draft(statement="Przeglądy kodu w dwie osoby.", kind="process"))
    newer = registry.supersede(price["id"], make_draft(statement="Próg darmowej dostawy 249 zł.", project="sklep"))
    return {"queue": q["id"], "price": price["id"], "general": general["id"], "newer": newer["id"]}


def ids(rows: list[dict[str, Any]]) -> list[str]:
    return [r["id"] for r in rows]


def test_v01_filters_narrow_by_project_kind_type_status_period_and_words(
    registry: Registry, filled: dict[str, str]
) -> None:
    every = registry.decisions()

    def pick(**raw: str) -> list[str]:
        return ids(views.select(every, views.Filters.parse(raw)))

    assert set(pick()) == set(filled.values())  # bez filtrów — wszystkie, także zastąpione
    assert set(pick(project="sklep")) == {filled["queue"], filled["price"], filled["newer"]}
    assert pick(kind="technical") == [filled["queue"]]
    assert pick(type="pricing.threshold") == [filled["price"]]
    assert pick(status="superseded") == [filled["price"]]
    assert set(pick(status="recorded", project="sklep")) == {filled["queue"], filled["newer"]}
    assert pick(**{"from": "2026-09", "to": "2026-09"}) == [filled["queue"]]
    assert pick(q="darmowej 249") == [filled["newer"]]  # wszystkie słowa
    assert pick(q="kolej") == [filled["queue"]]  # fragment słowa też
    assert pick(project="Sklep ") == pick(project="sklep")  # jak w rejestrze: slug projektu


def test_v02_bad_filters_are_refused_with_the_reason() -> None:
    for raw in ({"from": "wczoraj"}, {"status": "reverted"}, {"kind": "x"}, {"view": "graph"}, {"q": "x" * 301}):
        with pytest.raises(views.BadFilter):
            views.Filters.parse(raw)
    assert views.Filters.parse({"from": "2026-09-03", "to": "2026"}).to == "2026"


def test_v03_area_groups_project_then_component_type_or_kind(registry: Registry, filled: dict[str, str]) -> None:
    rows = views.select(registry.decisions(), views.Filters.parse({"status": "recorded"}))

    groups = views.by_area(rows)

    assert [g[0] for g in groups] == ["General", "sklep"]
    sklep = dict(groups[1][1])
    assert ids(sklep["jobs"]) == [filled["queue"]] and ids(sklep["product"]) == [filled["newer"]]
    assert ids(dict(groups[0][1])["process"]) == [filled["general"]]


def test_v04_timeline_by_month_newest_first(registry: Registry, filled: dict[str, str]) -> None:
    months = views.by_month(views.select(registry.decisions(), views.Filters.parse({})))

    assert [m for m, _ in months] == ["2026-10", "2026-09"]
    assert ids(months[1][1]) == [filled["queue"]]


def test_v05_chain_shows_what_it_replaced_and_what_replaced_it(
    registry: Registry, make_draft: Draft, filled: dict[str, str]
) -> None:
    third = registry.supersede(filled["newer"], make_draft(statement="Próg darmowej dostawy 299 zł.", project="sklep"))
    third_id = third["id"]

    middle = views.chain(registry, filled["newer"])
    last = views.chain(registry, third_id)

    assert middle == {"replaces": [filled["price"]], "replaced_by": [third_id]}
    assert last == {"replaces": [filled["price"], filled["newer"]], "replaced_by": []}


def test_v06_listing_for_other_apps_carries_facets_and_a_cap(registry: Registry, filled: dict[str, str]) -> None:
    listing = views.listing(registry, views.Filters.parse({"project": "sklep"}), limit=2)

    assert listing["count"] == 3 and len(listing["decisions"]) == 2 and listing["truncated"] is True
    assert listing["decisions"][0]["id"] == filled["newer"]  # najnowsze najpierw
    assert listing["facets"]["projects"] == ["sklep"] and "technical" in listing["facets"]["kinds"]
    assert "pricing.threshold" in listing["facets"]["types"]
    assert "why" in listing["decisions"][0] and "text" not in listing["decisions"][0]  # skrót, nie plik


def test_v07_one_decision_with_its_chain(registry: Registry, filled: dict[str, str]) -> None:
    one = views.one(registry, filled["price"])

    assert one["id"] == filled["price"] and one["chain"] == {"replaces": [], "replaced_by": [filled["newer"]]}
    assert views.one(registry, "DEC-9999") is None and views.one(registry, "nie-id") is None
