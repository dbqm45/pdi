"""DV1: bramki do uproszczenia — pomiar z osi zmian DV4 i szkice decyzji w skrzynce (docs/plan-dv1-…)."""

from datetime import UTC, datetime
from typing import Any

from pdi import process
from pdi.changes import ChangeStore
from pdi.inbox import Inbox
from pdi.registry import Registry
from tests.conftest import draft

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)


def change(n: int, gate: str, outcomes: list[str], day: int = 1) -> dict[str, Any]:
    """Zmiana CHG-n z kolejnymi rundami bramki `gate`: prośba o 8:00, decyzja o 12:00 kolejnych dni listopada."""
    history: list[dict[str, Any]] = []
    for i, outcome in enumerate(outcomes):
        d = f"2026-11-{day + i:02d}"
        history.append({"at": f"{d}T08:00:00Z", "what": "gate.requested", "gate": gate})
        history.append(
            {"at": f"{d}T12:00:00Z", "what": "gate.decided", "gate": gate, "outcome": outcome, "decision": "DEC-1"}
        )
    return {"change": f"CHG-{n}", "status": "open", "history": history}


def clean(gate: str, count: int) -> list[dict[str, Any]]:
    return [change(n, gate, ["approved"]) for n in range(1, count + 1)]


def row(rows: list[dict[str, Any]], gate: str) -> dict[str, Any]:
    return next(r for r in rows if r["gate"] == gate)


def test_dv1_01_a_gate_that_never_stops_a_change_is_challenged() -> None:
    r = row(process.report(clean("B1", 30), now=NOW), "B1")
    assert r["measured"] == 30 and r["passed"] == 30 and r["stopped"] == 0 and r["passed_share"] == 1.0
    assert r["median_hours"] == 4.0
    assert r["recommendation"]["action"] == "challenge" and "30/30" in r["recommendation"]["reason"]


def test_dv1_02_too_few_decisions_or_a_gate_that_stops_changes_is_kept() -> None:
    few = row(process.report(clean("B1", 12), now=NOW), "B1")
    assert few["recommendation"] == {"action": "keep", "reason": "za mało danych: 12/30"}
    stopping = clean("B2", 26) + [change(100 + n, "B2", ["changes_requested", "approved"]) for n in range(2)]
    r = row(process.report(stopping, now=NOW), "B2")
    assert r["measured"] == 30 and r["stopped"] == 2 and r["recommendation"]["action"] == "keep"


def test_dv1_03_the_window_takes_the_latest_decisions() -> None:
    old = [change(200 + n, "B1", ["changes_requested"], day=1) for n in range(5)]
    recent = [change(n, "B1", ["approved"], day=10) for n in range(1, 31)]
    r = row(process.report(old + recent, now=NOW), "B1")
    assert r["measured"] == 30 and r["stopped"] == 0 and r["decided"] == 35


def test_dv1_04_a_protected_gate_is_never_challenged() -> None:
    r = row(process.report(clean("B5", 30), now=NOW), "B5")
    assert r["protected"] is True and r["recommendation"]["action"] == "keep"


def seed(registry: Registry, states: list[dict[str, Any]]) -> None:
    store = ChangeStore(registry)
    for s in states:
        store.save(s)


def test_dv1_05_inbox_opens_one_proposal_per_gate_and_records_the_decision(registry: Registry) -> None:
    seed(registry, clean("B1", 30))
    inbox = Inbox(registry)
    first = inbox.propose_process_changes()
    assert [i["gate"] for i in first] == ["B1"] and first[0]["kind"] == "process"
    assert "B1" in first[0]["summary"] and "uprości" in first[0]["summary"]
    assert inbox.propose_process_changes() == []  # otwarta już jest
    result = inbox.decide(first[0]["id"], draft(statement="B1 zostaje.", kind="process"), outcome="rejected")
    d = result["decision"]
    assert d["kind"] == "process" and d["decision_type"] == process.GATE_CHANGE_TYPE
    assert "process" in d["tags"] and "bramka:B1" in d["tags"]
    assert any("30/30" in e["text"] for e in d["evidence"])
    assert inbox.propose_process_changes() == []  # po decyzji: dopiero po nowym pełnym oknie


def test_dv1_06_a_new_full_window_after_the_decision_opens_a_new_proposal(registry: Registry) -> None:
    seed(registry, clean("B1", 30))
    inbox = Inbox(registry)
    item = inbox.propose_process_changes()[0]
    inbox.decide(item["id"], draft(statement="B1 zostaje.", kind="process"), outcome="rejected")
    seed(registry, [change(n, "B1", ["approved"], day=10) for n in range(31, 61)])
    again = inbox.propose_process_changes()
    assert [i["gate"] for i in again] == ["B1"] and again[0]["id"] != item["id"]


# --- AN8: pieczątki (docs/plan-an8-zmeczenie-zatwierdzaniem.md, krok 2) ---


def timed(n: int, gate: str, outcomes: list[str], seconds: int, words: int | None = 600) -> dict[str, Any]:
    """Jak `change`, ale każda decyzja ma pomiar `read` z konsoli."""
    state = change(n, gate, outcomes)
    read = {"seconds": seconds, **({"words": words} if words is not None else {})}
    for h in state["history"]:
        if h["what"] == "gate.decided":
            h["read"] = dict(read)
    return state


def test_an8_01_threshold_is_thirty_seconds_or_ten_words_a_second() -> None:
    assert process.read_threshold(None) == 30 and process.read_threshold(120) == 30
    assert process.read_threshold(900) == 90 and process.read_threshold(901) == 91
    assert process.is_stamp({"outcome": "approved", "read": {"seconds": 59, "words": 600}})
    assert not process.is_stamp({"outcome": "approved", "read": {"seconds": 60, "words": 600}})
    assert not process.is_stamp({"outcome": "changes_requested", "read": {"seconds": 2}})
    assert not process.is_stamp({"outcome": "approved"})  # bez pomiaru nigdy


def test_an8_02_stamps_strengthen_a_challenge() -> None:
    states = [timed(n, "B1", ["approved"], seconds=12) for n in range(1, 31)]
    r = row(process.report(states, now=NOW), "B1")
    assert r["measured_approvals"] == 30 and r["stamped"] == 30 and r["stamped_share"] == 1.0
    assert r["median_read_seconds"] == 12
    assert r["recommendation"]["action"] == "challenge"
    assert "30/30 zmierzonych zatwierdzeń szybciej, niż da się przeczytać" in r["recommendation"]["reason"]


def test_an8_03_a_gate_that_stops_changes_but_is_stamped_gets_reduce() -> None:
    stamped = [timed(n, "B2", ["approved"], seconds=10) for n in range(1, 26)]
    stops = [timed(100 + n, "B2", ["changes_requested"], seconds=400) for n in range(5)]
    r = row(process.report(stamped + stops, now=NOW), "B2")
    assert r["stopped"] == 5 and r["stamped"] == 25 and r["recommendation"]["action"] == "reduce"
    assert "zmniejszyć liczbę pytań" in r["recommendation"]["reason"] and "nie usuwać" in r["recommendation"]["reason"]
    found = process.proposals(stamped + stops, now=NOW)
    assert [(p["gate"], p["action"]) for p in found] == [("B2", "reduce")]
    assert "zmniejszyć liczbę pytań w tej bramce?" in found[0]["summary"]
    assert found[0]["measurement"]["stamped"] == 25


def test_an8_04_read_approvals_and_too_few_measurements_change_nothing() -> None:
    read = [timed(n, "B2", ["approved"], seconds=600) for n in range(1, 26)]
    stops = [timed(100 + n, "B2", ["changes_requested"], seconds=400) for n in range(5)]
    r = row(process.report(read + stops, now=NOW), "B2")
    assert r["stamped"] == 0 and r["recommendation"]["action"] == "keep"
    few = [timed(n, "B2", ["approved"], seconds=5) for n in range(1, 10)]
    rest = [change(50 + n, "B2", ["approved"]) for n in range(16)] + stops
    r = row(process.report(few + rest, now=NOW), "B2")
    assert r["measured_approvals"] == 9 and r["stamped_share"] is None and r["recommendation"]["action"] == "keep"


def test_an8_05_protected_gate_only_warns() -> None:
    states = [timed(n, "B5", ["approved"], seconds=4) for n in range(1, 13)]
    r = row(process.report(states, now=NOW), "B5")
    assert r["recommendation"]["action"] == "keep" and "chronionej" in r["recommendation"]["warning"]
    assert process.proposals(states, now=NOW) == []


def test_an8_06_reduce_proposal_goes_to_the_inbox_with_stamps_as_evidence(registry: Registry) -> None:
    stamped = [timed(n, "B2", ["approved"], seconds=10) for n in range(1, 26)]
    stops = [timed(100 + n, "B2", ["changes_requested"], seconds=400) for n in range(5)]
    seed(registry, stamped + stops)
    inbox = Inbox(registry)
    [item] = inbox.propose_process_changes()
    assert item["action"] == "reduce" and item["gate"] == "B2"
    result = inbox.decide(item["id"], draft(statement="B2: mniej pytań.", kind="process"), outcome="approved")
    assert any("Pieczątki (AN8): 25/25" in e["text"] for e in result["decision"]["evidence"])
