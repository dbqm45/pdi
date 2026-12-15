"""P4 (docs/plan-przegladanie-decyzji.md): duplikaty i sprzeczności przy zapisie szkicu decyzji.

Podobne obowiązujące decyzje znajduje pdi deterministycznie (wspólne słowa, `applies_to`, ten sam projekt albo ogólne).
Sprzeczność proponuje model z dosłownym cytatem z obu decyzji; pdi sprawdza cytaty, rozstrzyga człowiek (DP3).
"""

from collections.abc import Callable
from typing import Any

import pytest

from pdi import overlap
from pdi.drafts import DecisionDrafts, DraftRefused
from pdi.registry import Registry

Draft = Callable[..., dict[str, Any]]

QUEUE = "Kolejka zadań w Postgresie (SKIP LOCKED) zamiast Redisa."
QUEUE_WHY = "Jedna baza mniej do utrzymania; obciążenie workerów jest małe."
REDIS = "Kolejka zadań workerów przechodzi na Redisa."
REDIS_WHY = "Postgres nie nadąża przy obciążeniu workerów w szczycie."


def test_o01_a_recorded_decision_in_the_same_area_is_similar(registry: Registry, make_draft: Draft) -> None:
    saved = registry.record(make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical"))
    registry.record(make_draft(statement="Stopka strony ma link do regulaminu.", why="Wymóg prawny.", kind="product"))

    [hit] = overlap.similar(registry, make_draft(statement=REDIS, why=REDIS_WHY, kind="technical"))

    assert hit["id"] == saved["id"] and hit["statement"] == QUEUE
    assert {"kolej", "redis", "worke"} <= set(hit["matched"])


def test_o02_few_shared_words_are_not_enough_but_the_same_code_is(registry: Registry, make_draft: Draft) -> None:
    scoped = make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical", applies_to={"paths": ["services/queue/**"]})
    saved = registry.record(scoped)
    lone = make_draft(statement="Kolejka maili wysyła raz na minutę.", why="Limit dostawcy.", kind="technical")

    assert overlap.similar(registry, lone) == []
    near = dict(lone, applies_to={"paths": ["services/queue/mail.py"]})
    [hit] = overlap.similar(registry, near)
    assert hit["id"] == saved["id"] and hit["matched"] == ["services/queue/**"]


def test_o03_other_projects_are_left_out_and_a_chain_leads_to_the_decision_in_force(
    registry: Registry, make_draft: Draft
) -> None:
    registry.record(make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical", project="sklep"))
    old = registry.record(
        make_draft(statement="Kolejka zadań workerów w Redisie.", why="Szybki start.", kind="technical")
    )
    new = registry.supersede(old["id"], make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical"))

    found = overlap.similar(registry, make_draft(statement=REDIS, why=REDIS_WHY, kind="technical", project="blog"))

    assert [h["id"] for h in found] == [new["id"]]
    blog = make_draft(statement=REDIS, why=REDIS_WHY, kind="technical", project="blog")
    assert overlap.similar(registry, blog, new["id"]) == []


def test_o04_at_most_three_the_closest_first(registry: Registry, make_draft: Draft) -> None:
    ids = [
        registry.record(make_draft(statement=f"{QUEUE} Wariant {n}.", why=QUEUE_WHY, kind="technical"))["id"]
        for n in range(4)
    ]
    best = registry.record(make_draft(statement=REDIS, why=REDIS_WHY, kind="technical"))

    found = overlap.similar(registry, make_draft(statement=REDIS, why=REDIS_WHY, kind="technical"))

    assert len(found) == 3 and found[0]["id"] == best["id"] and {h["id"] for h in found[1:]} <= set(ids)


@pytest.fixture
def pending(registry: Registry, make_draft: Draft) -> tuple[DecisionDrafts, dict[str, Any], dict[str, Any]]:
    saved = registry.record(make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical"))
    store = DecisionDrafts(registry)
    entry = store.present(make_draft(statement=REDIS, why=REDIS_WHY, kind="technical"), presented_by={"name": "a"})
    return store, entry, saved


def test_o05_a_contradiction_with_both_quotes_found_is_kept_on_the_draft(pending: Any) -> None:
    store, entry, saved = pending

    flagged = overlap.flag_contradiction(
        store,
        entry["id"],
        saved["id"],
        draft_quote="przechodzi na  Redisa",
        decision_quote="w Postgresie (SKIP LOCKED) zamiast Redisa",
        reasoning="Szkic wraca do Redisa, który obowiązująca decyzja odrzuciła.",
        by={"name": "agent"},
    )

    again = store.get(entry["id"])
    assert again["status"] == "pending" and again["sha256"] == entry["sha256"]
    [kept] = again["contradictions"]
    assert kept == flagged and kept["decision_id"] == saved["id"] and kept["flagged_by"] == {"name": "agent"}
    assert kept["draft_quote"] == "przechodzi na  Redisa" and kept["reasoning"].startswith("Szkic wraca")


@pytest.mark.parametrize(
    ("draft_quote", "decision_quote", "problem"),
    [
        ("zostaje na Postgresie", "zamiast Redisa w kolejce", "szkicu"),
        ("przechodzi na Redisa", "kolejka w Kafce, nie w Redisie", "decyzji"),
        ("Redisa", "zamiast Redisa", "za krótki"),
    ],
)
def test_o06_a_quote_that_is_not_there_is_refused(
    pending: Any, draft_quote: str, decision_quote: str, problem: str
) -> None:
    store, entry, saved = pending

    with pytest.raises(overlap.ContradictionRefused, match=problem):
        overlap.flag_contradiction(
            store, entry["id"], saved["id"], draft_quote=draft_quote, decision_quote=decision_quote, reasoning="x"
        )
    assert "contradictions" not in store.get(entry["id"])


def test_o07_only_a_pending_draft_against_a_decision_in_force(
    pending: Any, registry: Registry, make_draft: Draft
) -> None:
    store, entry, saved = pending
    newer = registry.supersede(saved["id"], make_draft(statement="Kolejka w Postgresie z partycjami.", why="Skala."))
    quotes = {"draft_quote": "przechodzi na Redisa", "decision_quote": "zamiast Redisa w"}

    with pytest.raises(overlap.ContradictionRefused, match=newer["id"]):
        overlap.flag_contradiction(store, entry["id"], saved["id"], reasoning="x", **quotes)
    with pytest.raises(overlap.ContradictionRefused, match="DEC-0099"):
        overlap.flag_contradiction(store, entry["id"], "DEC-0099", reasoning="x", **quotes)
    store.reject(entry["id"], entry["sha256"], by={"name": "ktoś"}, reason="nie teraz")
    with pytest.raises(overlap.ContradictionRefused, match="rejected"):
        overlap.flag_contradiction(store, entry["id"], newer["id"], reasoning="x", **quotes)


def test_o08_one_flag_per_decision_and_at_most_five(pending: Any, registry: Registry, make_draft: Draft) -> None:
    store, entry, saved = pending
    args = {"draft_quote": "przechodzi na Redisa", "decision_quote": "zamiast Redisa."}
    overlap.flag_contradiction(store, entry["id"], saved["id"], reasoning="pierwsze", **args)
    overlap.flag_contradiction(store, entry["id"], saved["id"], reasoning="drugie", **args)
    assert [c["reasoning"] for c in store.get(entry["id"])["contradictions"]] == ["drugie"]

    for n in range(5):
        other = registry.record(make_draft(statement=f"{QUEUE} Wariant {n}.", why=QUEUE_WHY, kind="technical"))
        if n < 4:
            overlap.flag_contradiction(store, entry["id"], other["id"], reasoning="r", **args)
        else:
            with pytest.raises(overlap.ContradictionRefused, match="5"):
                overlap.flag_contradiction(store, entry["id"], other["id"], reasoning="r", **args)


def test_o09_the_person_can_turn_the_draft_into_a_replacement(pending: Any, registry: Registry) -> None:
    store, entry, saved = pending

    replacement = store.approve_replacing(entry["id"], entry["sha256"], saved["id"], by={"name": "Ola"})

    assert replacement["status"] == "approved" and replacement["supersedes"] == saved["id"]
    assert replacement["decision"] == entry["decision"] and replacement["replaces_draft"] == entry["id"]
    old = store.get(entry["id"])
    assert old["status"] == "rejected" and old["replaced_by_draft"] == replacement["id"]
    assert replacement["id"] in old["rejected_reason"] and replacement["sha256"] in old["rejected_reason"]
    recorded = store.record(replacement["id"], replacement["sha256"])
    assert registry.get(saved["id"])["superseded_by"] == recorded["id"]
    with pytest.raises(DraftRefused):
        store.approve_replacing(entry["id"], entry["sha256"], saved["id"], by={"name": "Ola"})


def test_o10_the_console_draft_page_shows_both_and_the_person_chooses(
    pending: Any, registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_ask_team import people
    from tests.test_console_suite import Console, FakeIssuer

    store, entry, saved = pending
    overlap.flag_contradiction(
        store,
        entry["id"],
        saved["id"],
        draft_quote="przechodzi na Redisa",
        decision_quote="zamiast Redisa.",
        reasoning="Wraca <b>Redis</b>.",
        by={"name": "agent"},
    )
    app = Console(registry, FakeIssuer(), monkeypatch)
    try:
        s = people(app)
        _, _, page, _ = app.request("GET", f"/drafts/{entry['id']}", cookie=s["viewer"])
        assert "Similar decisions in force" in page and saved["id"] in page and "Possible contradictions" in page
        assert "Wraca &lt;b&gt;Redis&lt;/b&gt;." in page and "zamiast Redisa." in page
        assert "Approve as replacing" not in page, "viewer nie wybiera"
        form = {"sha256": entry["sha256"], "supersedes": saved["id"]}
        url = f"/drafts/{entry['id']}/replace"
        assert app.request("POST", url, cookie=s["viewer"], form=form)[0] == 403
        _, _, page, _ = app.request("GET", f"/drafts/{entry['id']}", cookie=s["ola"])
        assert f"Approve as replacing {saved['id']}" in page
        assert app.request("POST", url, cookie=s["ola"], form={**form, "supersedes": "x"})[0] == 400
        status, _, page, _ = app.request("POST", url, cookie=s["ola"], form=form)
        assert status == 200 and "DRF-2" in page
        new = store.get("DRF-2")
        assert new["supersedes"] == saved["id"] and new["approved_by"]["name"] == "Ola Test"
        assert app.request("POST", url, cookie=s["ola"], form=form)[0] == 409
    finally:
        app.close()
