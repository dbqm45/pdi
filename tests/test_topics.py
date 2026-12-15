"""P6 (docs/plan-przegladanie-decyzji.md; DP2): tematy decyzji przez `tags`, bez zmiany kontraktu.

Temat decyzji to jej tag (małe litery). Decyzji zapisanej się nie przepisuje, więc temat dla decyzji bez tagów
proponuje model (`propose_topics`), zatwierdza człowiek w konsoli, a przypisanie leży w `decision-topics.json`.
"""

from collections.abc import Callable
from typing import Any

import pytest

from pdi import decision_views, topics
from pdi.registry import Registry

Draft = Callable[..., dict[str, Any]]
OLA = {"name": "Ola Test", "sub": "s-ola"}


def test_t01_a_topic_is_a_tag_folded_to_lower_case(registry: Registry, make_draft: Draft) -> None:
    tagged = registry.record(make_draft(tags=["Dostawa", "ceny"]))
    bare = registry.record(make_draft(statement="Zwroty 30 dni."))

    every = topics.of_all(registry)

    assert every[tagged["id"]] == ["ceny", "dostawa"] and every[bare["id"]] == []
    assert topics.normalize("  Koszty   dostawy ") == "koszty dostawy"
    with pytest.raises(topics.TopicRefused):
        topics.normalize("x" * 41)


def test_t02_the_model_sees_untagged_decisions_and_the_topics_in_use(registry: Registry, make_draft: Draft) -> None:
    registry.record(make_draft(tags=["dostawa"]))
    bare = registry.record(make_draft(statement="Zwroty 30 dni.", project="sklep"))
    old = registry.record(make_draft(statement="Zwroty 14 dni."))
    registry.supersede(old["id"], make_draft(statement="Zwroty 21 dni.", tags=["zwroty"]))

    found = topics.untagged(registry)

    assert [d["id"] for d in found["decisions"]] == [bare["id"]]
    assert found["vocabulary"] == {"dostawa": 1, "zwroty": 1}
    assert topics.untagged(registry, project="blog")["decisions"] == []


def test_t03_a_proposal_waits_for_a_person_and_never_changes_the_decision(
    registry: Registry, make_draft: Draft
) -> None:
    bare = registry.record(make_draft(statement="Zwroty 30 dni."))
    before = registry.get(bare["id"])

    proposal = topics.propose(registry, bare["id"], ["Zwroty", "obsługa klienta"], reasoning="O zwrotach.", by=OLA)

    assert proposal["topics"] == ["zwroty", "obsługa klienta"]
    assert topics.of_all(registry)[bare["id"]] == [], "propozycja to jeszcze nie temat"
    assert [p["decision_id"] for p in topics.proposals(registry)] == [bare["id"]]
    assert topics.untagged(registry)["decisions"] == [], "czeka na człowieka — nie proponuj drugi raz"
    assigned = topics.approve(registry, bare["id"], ["zwroty"], by=OLA)
    assert assigned["topics"] == ["zwroty"] and topics.of_all(registry)[bare["id"]] == ["zwroty"]
    assert topics.proposals(registry) == [] and registry.get(bare["id"]) == before


@pytest.mark.parametrize(
    ("names", "problem"),
    [([], "1–3"), (["a", "b", "c", "d"], "1–3"), (["  "], "pusty")],
)
def test_t04_bad_proposals_are_refused(registry: Registry, make_draft: Draft, names: list[str], problem: str) -> None:
    bare = registry.record(make_draft())
    with pytest.raises(topics.TopicRefused, match=problem):
        topics.propose(registry, bare["id"], names, reasoning="x", by=OLA)


def test_t05_only_decisions_in_force_and_reject_drops_the_proposal(registry: Registry, make_draft: Draft) -> None:
    old = registry.record(make_draft(statement="Zwroty 14 dni."))
    new = registry.supersede(old["id"], make_draft(statement="Zwroty 21 dni."))
    with pytest.raises(topics.TopicRefused, match=new["id"]):
        topics.propose(registry, old["id"], ["zwroty"], reasoning="x", by=OLA)
    with pytest.raises(topics.TopicRefused, match="DEC-0404"):
        topics.propose(registry, "DEC-0404", ["zwroty"], reasoning="x", by=OLA)

    topics.propose(registry, new["id"], ["zwroty"], reasoning="x", by=OLA)
    topics.reject(registry, new["id"], by=OLA)
    assert topics.proposals(registry) == []
    with pytest.raises(topics.TopicRefused):
        topics.reject(registry, new["id"], by=OLA)


def test_t06_the_register_filters_and_groups_by_topic(registry: Registry, make_draft: Draft) -> None:
    a = registry.record(make_draft(statement="Próg 199 zł.", tags=["dostawa"]))
    b = registry.record(make_draft(statement="Zwroty 30 dni."))
    c = registry.record(make_draft(statement="Kurier X.", tags=["dostawa", "partnerzy"]))
    topics.propose(registry, b["id"], ["zwroty"], reasoning="x", by=OLA)
    topics.approve(registry, b["id"], ["zwroty"], by=OLA)

    f = decision_views.Filters.parse({"topic": "Dostawa", "view": "topic"})
    listed = decision_views.listing(registry, f)

    assert {d["id"] for d in listed["decisions"]} == {a["id"], c["id"]}
    assert listed["facets"]["topics"] == ["dostawa", "partnerzy", "zwroty"]
    assert listed["decisions"][0]["topics"]
    page = decision_views.register_html(registry, decision_views.Filters.parse({"view": "topic"}), "")
    assert page.index(">dostawa <") < page.index(">partnerzy <") < page.index(">zwroty <")
    assert decision_views.decision_html(registry, b["id"], "") is not None
    assert "zwroty" in str(decision_views.decision_html(registry, b["id"], ""))


def test_t07_the_console_shows_proposals_and_a_decider_approves(
    registry: Registry, make_draft: Draft, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_ask_team import people
    from tests.test_console_suite import Console, FakeIssuer

    bare = registry.record(make_draft(statement="Zwroty <b>30</b> dni."))
    other = registry.record(make_draft(statement="Kurier X."))
    topics.propose(registry, bare["id"], ["zwroty"], reasoning="Mowa o <i>zwrotach</i>.", by={"name": "agent"})
    topics.propose(registry, other["id"], ["kurierzy"], reasoning="x", by={"name": "agent"})
    app = Console(registry, FakeIssuer(), monkeypatch)
    try:
        s = people(app)
        status, _, page, _ = app.request("GET", "/decisions/topics", cookie=s["viewer"])
        assert status == 200 and bare["id"] in page and "Mowa o &lt;i&gt;zwrotach" in page
        assert "/approve" not in page, "viewer nie zatwierdza"
        url = f"/decisions/topics/{bare['id']}/approve"
        assert app.request("POST", url, cookie=s["viewer"], form={"topics": "zwroty"})[0] == 403
        _, _, page, _ = app.request("GET", "/decisions", cookie=s["ola"])
        assert "/decisions/topics" in page and "2 topic proposals" in page
        assert app.request("POST", url, cookie=s["ola"], form={"topics": ""})[0] == 400
        assert app.request("POST", url, cookie=s["ola"], form={"topics": "zwroty, Obsługa klienta"})[0] == 303
        assert topics.of_all(registry)[bare["id"]] == ["obsługa klienta", "zwroty"]
        reject = f"/decisions/topics/{other['id']}/reject"
        assert app.request("POST", reject, cookie=s["ola"], form={})[0] == 303
        assert topics.proposals(registry) == []
    finally:
        app.close()
