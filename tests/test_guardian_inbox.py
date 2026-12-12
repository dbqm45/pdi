"""Strażnik założeń, krok 3: pozycje w skrzynce, odrzucenia, budżet i decyzja (docs/plan-straznik-zalozen.md §3)."""

import json
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from pdi import contract, guardian, service_catalog
from pdi.inbox import Inbox, InvalidDecision
from pdi.registry import Registry

Draft = Callable[..., dict[str, Any]]
NOW = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)
ASSUMPTION = {
    "statement": "Ruch z płatności kartą to mniej niż 5% zamówień",
    "load_bearing": True,
    "invalidated_if": "udział płatności kartą przekroczy 5% zamówień",
}
OTHER = {
    "statement": "Bank nie pobiera opłaty za ponowienie",
    "load_bearing": True,
    "invalidated_if": "bank wprowadzi opłatę za ponowienie",
}


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: Clock) -> Registry:
    monkeypatch.delenv(service_catalog.ENV_PATH, raising=False)
    root = tmp_path / "registry"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    for key, value in (("user.email", "t@example.com"), ("user.name", "t")):
        subprocess.run(["git", "-C", str(root), "config", key, value], check=True)
    return Registry(root, clock=clock)


@pytest.fixture
def inbox(registry: Registry) -> Inbox:
    return Inbox(registry)


def record(registry: Registry, make_draft: Draft, **fields: Any) -> str:
    base = {"assumptions": [ASSUMPTION, OTHER], "links": {"chg": "CHG-12"}, "project": "sklep"}
    return str(registry.record(make_draft(**{**base, **fields}))["id"])


def metric_event(event_id: str = "evt-metric-1", value: float = 12.0) -> dict[str, Any]:
    return {
        "id": event_id,
        "type": "metric.breached",
        "occurred_at": "2026-12-12T08:00:00Z",
        "source": "tf",
        "contract_version": "0.38.0",
        "payload": {"metric": "card_payment_share", "value": value, "threshold": 5.0, "change": "CHG-12"},
    }


def proposal(decision: str, signal: str = "evt-metric-1", **fields: Any) -> dict[str, Any]:
    base = {
        "decision": decision,
        "assumption": ASSUMPTION["statement"],
        "signal_source": signal,
        "signal": "Udział płatności kartą wzrósł do 12%.",
        "quote": "card_payment_share: 12.0 wobec progu 5.0",
        "attention_level": 3,
        "reasoning": "Warunek mówi o 5%, metryka pokazuje 12%.",
    }
    return {**base, **fields}


def git_clean(registry: Registry) -> bool:
    out = subprocess.run(
        ["git", "-C", str(registry.root), "status", "--porcelain"], capture_output=True, text=True, check=True
    )
    return out.stdout == ""


def log_lines(registry: Registry) -> list[dict[str, Any]]:
    return guardian.read_log(registry)


def opened(inbox: Inbox, make_draft: Draft, registry: Registry) -> tuple[str, dict[str, Any]]:
    dec = record(registry, make_draft)
    inbox.receive(metric_event())
    answer = inbox.propose_basis_invalidated(proposal(dec))
    return dec, answer["item"]


# --- propozycja ---


def test_gi01_a_checked_proposal_opens_an_item_and_sends_the_event(
    inbox: Inbox, registry: Registry, make_draft: Draft
) -> None:
    dec = record(registry, make_draft)
    inbox.receive(metric_event())

    answer = inbox.propose_basis_invalidated(proposal(dec))

    assert answer["route"] == "inbox"
    item = answer["item"]
    assert item["kind"] == "basis_invalidated" and item["status"] == "open" and item["change"] == "CHG-12"
    assert item["decision"] == dec and item["assumption"]["statement"] == ASSUMPTION["statement"]
    assert item["attention_level"] == 3 and item["decider"] == "właściciel"
    [signal] = item["signals"]
    assert signal["source"] == "evt-metric-1" and signal["quote"] == "card_payment_share: 12.0 wobec progu 5.0"
    assert dec in item["summary"] and "Ruch z płatności" in item["summary"]
    assert inbox.get(item["id"]) == item

    event = answer["event"]
    assert event["type"] == "decision.basis_invalidated" and event["source"] == "pdi"
    assert event["payload"] == {
        "decision": dec,
        "assumption": ASSUMPTION["statement"],
        "signal": "Udział płatności kartą wzrósł do 12%.",
        "signal_source": "evt-metric-1",
        "attention_level": 3,
    }
    assert contract.errors("event", event) == []
    assert json.loads((registry.root / "outbox" / f"{event['id']}.json").read_text(encoding="utf-8")) == event
    assert [line["route"] for line in log_lines(registry)] == ["inbox"]
    assert git_clean(registry)


def test_gi02_a_refused_proposal_writes_nothing(inbox: Inbox, registry: Registry, make_draft: Draft) -> None:
    dec = record(registry, make_draft)
    inbox.receive(metric_event())

    with pytest.raises(guardian.ProposalRefused, match="nie ma w treści sygnału"):
        inbox.propose_basis_invalidated(proposal(dec, quote="udział kart wzrósł dwukrotnie"))
    with pytest.raises(guardian.ProposalRefused, match="DEC-99"):
        inbox.propose_basis_invalidated(proposal("DEC-99"))

    assert [i for i in inbox.items() if i["kind"] == "basis_invalidated"] == []
    assert log_lines(registry) == [] and len(guardian.pending(registry)) == 1


def test_gi03_level_1_and_0_are_only_logged(inbox: Inbox, registry: Registry, make_draft: Draft) -> None:
    dec = record(registry, make_draft)
    inbox.receive(metric_event())

    low = inbox.propose_basis_invalidated(proposal(dec, attention_level=1))
    none = inbox.propose_basis_invalidated(proposal(dec, assumption=OTHER["statement"], attention_level=0))

    assert low["route"] == "digest" and none["route"] == "log"
    assert low.get("item") is None and none.get("item") is None
    assert [i for i in inbox.items() if i["kind"] == "basis_invalidated"] == []
    assert [(line["route"], line["attention_level"]) for line in log_lines(registry)] == [("digest", 1), ("log", 0)]
    assert git_clean(registry)


def test_gi04_a_second_signal_on_an_open_pair_is_more_evidence(
    inbox: Inbox, registry: Registry, make_draft: Draft
) -> None:
    dec, item = opened(inbox, make_draft, registry)
    inbox.receive(metric_event("evt-metric-2", value=14.0))

    answer = inbox.propose_basis_invalidated(
        proposal(dec, "evt-metric-2", quote="card_payment_share: 14.0 wobec progu 5.0", attention_level=2)
    )

    assert answer["route"] == "attach" and answer["item"]["id"] == item["id"]
    again = inbox.get(item["id"])
    assert [s["source"] for s in again["signals"]] == ["evt-metric-1", "evt-metric-2"]
    assert again["attention_level"] == 3  # najwyższy z sygnałów
    assert len([i for i in inbox.items() if i["kind"] == "basis_invalidated"]) == 1
    assert git_clean(registry)


def test_gi05_weekly_budget_counts_items_of_the_same_decider(
    inbox: Inbox, registry: Registry, make_draft: Draft, clock: Clock
) -> None:
    decisions = [
        record(registry, make_draft, statement=f"Decyzja zmiany CHG-{20 + n}.", links={"chg": f"CHG-{20 + n}"})
        for n in range(5)
    ]
    for n, dec in enumerate(decisions[:3]):
        inbox.receive(
            {**metric_event(f"evt-m{n}"), "payload": {**metric_event()["payload"], "change": f"CHG-{20 + n}"}}
        )
        assert inbox.propose_basis_invalidated(proposal(dec, f"evt-m{n}"))["route"] == "inbox"

    inbox.receive({**metric_event("evt-m3"), "payload": {**metric_event()["payload"], "change": "CHG-23"}})
    over = inbox.propose_basis_invalidated(proposal(decisions[3], "evt-m3"))
    assert over["route"] == "digest" and any("budżet" in n for n in over["notes"])

    clock.now = NOW + timedelta(days=8)  # po tygodniu budżet znów jest
    inbox.receive({**metric_event("evt-m4"), "payload": {**metric_event()["payload"], "change": "CHG-24"}})
    assert inbox.propose_basis_invalidated(proposal(decisions[4], "evt-m4"))["route"] == "inbox"


# --- odrzucenie pary przez model i koniec kolejki ---


def test_gi10_dismissing_every_candidate_takes_the_signal_out_of_the_queue(
    inbox: Inbox, registry: Registry, make_draft: Draft
) -> None:
    first = record(registry, make_draft)
    second = record(registry, make_draft, statement="Druga decyzja tej zmiany.")
    inbox.receive(metric_event())

    inbox.guardian_dismiss("evt-metric-1", first, "Metryka dotyczy innego kanału płatności.")
    assert len(guardian.pending(registry)) == 1

    inbox.propose_basis_invalidated(proposal(second))
    assert guardian.pending(registry) == []
    lines = log_lines(registry)
    assert [(line["decision"], line["route"]) for line in lines] == [(first, "dismissed"), (second, "inbox")]
    assert lines[0]["reason"] == "Metryka dotyczy innego kanału płatności."
    assert git_clean(registry)


def test_gi11_dismiss_needs_a_reason_a_queued_signal_and_its_candidate(
    inbox: Inbox, registry: Registry, make_draft: Draft
) -> None:
    dec = record(registry, make_draft)
    inbox.receive(metric_event())

    with pytest.raises(guardian.ProposalRefused, match="reason"):
        inbox.guardian_dismiss("evt-metric-1", dec, " ")
    with pytest.raises(guardian.ProposalRefused, match="kolejce"):
        inbox.guardian_dismiss("evt-nope", dec, "powód")
    with pytest.raises(guardian.ProposalRefused, match="kandydatem"):
        inbox.guardian_dismiss("evt-metric-1", "DEC-77", "powód")


# --- decyzja człowieka ---


def test_gi20_holds_records_a_basis_review_with_evidence_and_accuracy(
    inbox: Inbox, registry: Registry, make_draft: Draft
) -> None:
    dec, item = opened(inbox, make_draft, registry)
    draft = make_draft(statement=f"Założenie {dec} nadal stoi.", why="Wzrost to jednorazowa promocja banku.")

    answer = inbox.decide(item["id"], draft, outcome="holds", accuracy="accurate")

    review = answer["decision"]
    assert review["decision_type"] == "decision.basis_review" and review["kind"] == "product"
    assert review["dependencies"] == [dec] and review["links"]["chg"] == "CHG-12"
    assert {"guardian", "guardian:holds", "accuracy:accurate"} <= set(review["tags"])
    kinds = [(e["epistemic_status"], e["text"][:6]) for e in review["evidence"]]
    assert ("observation", "Metryk") in kinds and ("ai_inference", "Warune") in kinds
    closed = answer["item"]
    assert closed["status"] == "decided" and closed["outcome"] == "holds" and closed["accuracy"] == "accurate"
    assert "problem" not in answer
    assert git_clean(registry)


def test_gi21_reconsider_opens_a_problem_report_the_guardian_does_not_watch(
    inbox: Inbox, registry: Registry, make_draft: Draft
) -> None:
    dec, item = opened(inbox, make_draft, registry)

    answer = inbox.decide(
        item["id"], make_draft(statement=f"{dec} do ponownego rozważenia."), outcome="reconsider", accuracy="accurate"
    )

    problem = answer["problem"]
    assert problem["status"] == "new" and problem["channel"] == "operate" and problem["reporter"] == "pdi-guardian"
    assert dec in problem["title"] and problem["project"] == "sklep"
    assert any(dec in e["text"] for e in problem["evidence"])
    assert guardian.pending(registry) == []  # zgłoszenie strażnika nie wraca do strażnika
    assert git_clean(registry)


@pytest.mark.parametrize(
    ("outcome", "accuracy", "message"),
    [
        (None, "accurate", "holds"),
        ("approved", "accurate", "holds"),
        ("holds", None, "accuracy"),
        ("holds", "great", "accuracy"),
    ],
)
def test_gi22_outcome_and_accuracy_are_required(
    inbox: Inbox, registry: Registry, make_draft: Draft, outcome: str | None, accuracy: str | None, message: str
) -> None:
    _, item = opened(inbox, make_draft, registry)

    with pytest.raises(InvalidDecision, match=message):
        inbox.decide(item["id"], make_draft(), outcome=outcome, accuracy=accuracy)
    assert inbox.get(item["id"])["status"] == "open"


def test_gi23_accuracy_values_are_the_four_from_the_plan() -> None:
    assert guardian.ACCURACY == ("accurate", "inaccurate", "already_known", "irrelevant")


def test_gi30_the_console_lists_a_guardian_item_without_breaking(
    inbox: Inbox, registry: Registry, make_draft: Draft
) -> None:
    import threading
    import urllib.request

    from pdi import console

    _, item = opened(inbox, make_draft, registry)
    token = "tok"  # noqa: S105 — token testowy
    server = console.make_server(console.Deps(registry, checkout=None), token=token, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        for path in ("/inbox", "/"):
            url = f"http://127.0.0.1:{server.server_port}{path}?t=tok"
            with urllib.request.urlopen(url, timeout=5) as resp:  # noqa: S310 — localhost testowy
                assert resp.status == 200
                if path == "/inbox":
                    assert item["decision"] in resp.read().decode("utf-8")
    finally:
        server.shutdown()
