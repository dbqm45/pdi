"""Wyniki testów z DI Quality (kontrakt 0.28.0, `tests.completed`): zapis, wyszukiwanie, konsola, kontekst MCP.

Na start tylko dowód przy bramce (decyzja właściciela 2026-12-01): wynik nie zmienia stanu bramki ani faz.
"""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from pdi import console, console_assets, context, di_quality
from pdi.contract import errors as contract_errors
from pdi.inbox import Inbox, InvalidEvent
from pdi.registry import Registry
from tests.test_inbox import Draft, FakeGitHub, dispatching, gate_event

EXAMPLE = Path(__file__).resolve().parents[1] / "contract" / "examples" / "event-tests.completed.json"
ARTIFACT_COMMIT = "4f2c9e1a7b3d5e6f"


def quality_event(event_id: str = "evt-tests-1", **payload: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "execution_id": "exec-1",
        "outcome": "failed",
        "counts": {"total": 24, "passed": 22, "failed": 1, "skipped": 1},
        "subject": {"repo": "acme/shop", "commit": "4f2c9e1a7b3d", "environment": "qa"},
        "change": "CHG-12",
        "items": ["TSK-57"],
        "scope": "full",
        "started_at": "2026-12-01T09:28:10Z",
        "finished_at": "2026-12-01T09:30:00Z",
        "fingerprint": "sha256:" + "3" * 64,
        "failures": [{"test": "checkout.retry", "classification": "assertion", "message": "spinner stayed"}],
        "mocked": ["payment-gateway"],
        "report_url": "https://qa.example.com/executions/exec-1",
    }
    return {
        "id": event_id,
        "type": "tests.completed",
        "occurred_at": "2026-12-01T09:30:05Z",
        "source": "di-quality",
        "contract_version": "0.28.0",
        "payload": {**base, **payload},
    }


@pytest.fixture
def inbox(registry: Registry) -> Inbox:
    return Inbox(registry)


def test_the_test_event_and_the_contract_example_are_valid() -> None:
    assert contract_errors("event", quality_event()) == []
    assert contract_errors("event", json.loads(EXAMPLE.read_text(encoding="utf-8"))) == []


def test_a_result_is_stored_without_an_inbox_item(inbox: Inbox, registry: Registry) -> None:
    result = inbox.receive(quality_event())

    assert (result["status"], result["item"], result["execution_id"]) == ("recorded", None, "exec-1")
    assert inbox.items() == []
    stored = di_quality.ResultStore(registry).get("exec-1")
    assert stored is not None
    assert (stored["event_id"], stored["outcome"], stored["change"]) == ("evt-tests-1", "failed", "CHG-12")
    assert stored["failures"][0]["message"] == "spinner stayed"
    assert not (registry.root / "changes").exists()  # stan zmiany nietknięty


def test_the_same_event_or_execution_twice_is_a_duplicate(inbox: Inbox, registry: Registry) -> None:
    inbox.receive(quality_event())

    again = inbox.receive(quality_event())
    same_execution = inbox.receive(quality_event("evt-tests-2", outcome="passed"))
    same_event = inbox.receive(quality_event(execution_id="exec-other"))

    assert [r["status"] for r in (again, same_execution, same_event)] == ["duplicate"] * 3
    assert same_event["execution_id"] == "exec-1"
    store = di_quality.ResultStore(registry)
    assert [r["execution_id"] for r in store.all()] == ["exec-1"]
    assert store.get("exec-1")["outcome"] == "failed"  # type: ignore[index]  # pierwszy wynik zostaje


def test_only_di_quality_may_send_test_results_and_it_sends_nothing_else(inbox: Inbox) -> None:
    from_tf = {**quality_event(), "source": "tf"}
    with pytest.raises(InvalidEvent, match="tests.completed nie jest przyjmowane od source tf"):
        inbox.receive(from_tf)
    gate_from_quality = gate_event(source="di-quality")
    with pytest.raises(InvalidEvent, match="gate.requested nie jest przyjmowane od source di-quality"):
        inbox.receive(gate_from_quality)


def test_a_payload_outside_the_contract_is_refused_without_its_values(inbox: Inbox) -> None:
    bad = quality_event(outcome="flaky", report_url="http://qa.example.com/x")

    with pytest.raises(InvalidEvent) as e:
        inbox.receive(bad)

    assert "payload.outcome" in str(e.value) and "flaky" not in str(e.value)


def test_results_are_found_by_change_and_by_item_latest_per_commit(inbox: Inbox, registry: Registry) -> None:
    inbox.receive(quality_event("e1", execution_id="x1", finished_at="2026-12-01T08:00:00Z"))
    inbox.receive(quality_event("e2", execution_id="x2", outcome="passed", finished_at="2026-12-01T10:00:00Z"))
    other = {"repo": "acme/shop", "commit": "aaaaaaa1"}
    inbox.receive(quality_event("e3", execution_id="x3", subject=other, finished_at="2026-12-01T09:00:00Z"))
    # bez change, tylko z zadaniem zmiany
    no_change = quality_event("e4", execution_id="x4", items=["TSK-90"], finished_at="2026-12-01T11:00:00Z")
    del no_change["payload"]["change"]
    inbox.receive(no_change)
    inbox.receive(quality_event("e5", execution_id="x5", change="CHG-99", items=[], subject=other))
    store = di_quality.ResultStore(registry)

    assert [r["execution_id"] for r in store.for_change("CHG-12")] == ["x2", "x3", "x1"]
    latest = store.latest_per_commit("CHG-12")
    assert [(r["execution_id"], r["outcome"]) for r in latest] == [("x2", "passed"), ("x3", "failed")]
    assert [r["execution_id"] for r in store.for_change("CHG-12", ["TSK-90"])] == ["x4", "x2", "x3", "x1"]
    assert di_quality.change_items({"release_tasks": {"R1": ["TSK-90", "TSK-57"]}}) == ["TSK-57", "TSK-90"]


def test_a_result_is_committed_to_the_registry_repo(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "reg")
    registry.root.mkdir()
    subprocess.run(["git", "init", "-q", str(registry.root)], check=True)
    for key, value in (("user.name", "t"), ("user.email", "t@t")):
        subprocess.run(["git", "-C", str(registry.root), "config", key, value], check=True)

    assert "warning" not in Inbox(registry).receive(quality_event())

    log = subprocess.run(["git", "-C", str(registry.root), "log", "--format=%s"], capture_output=True, text=True)
    assert log.stdout.strip() == "tests exec-1: failed (CHG-12)"


def test_a_failed_result_does_not_change_the_gate_decision(registry: Registry, make_draft: Draft) -> None:
    github = FakeGitHub()
    inbox = dispatching(registry, github)
    inbox.receive(gate_event(change="CHG-12", artifact_commit=ARTIFACT_COMMIT))
    before = inbox.changes.get("CHG-12")

    inbox.receive(quality_event(outcome="error"))

    assert inbox.changes.get("CHG-12") == before
    assert [i["id"] for i in inbox.items()] == ["evt-gate-1"]
    result = inbox.decide("evt-gate-1", make_draft(), outcome="approved")
    assert (result["change"]["approved"], result["change"]["waiting"]) == ({"B1": "DEC-0001"}, [])
    assert result["change"]["dispatch"]["status"] == "sent"
    assert len(github.calls) == 1


def _card(registry: Registry) -> str:
    page = console._inbox_body(console.Deps(registry, checkout=None), "tok")
    return page.split("evt-gate-1", 1)[1]


def test_the_gate_card_shows_the_result_as_evidence(inbox: Inbox, registry: Registry) -> None:
    inbox.receive(gate_event(change="CHG-12", artifact_commit=ARTIFACT_COMMIT))
    inbox.receive(quality_event())

    card = _card(registry)

    assert console_assets.pill("problem", "tests: failed") in card
    assert "22/24 passed · 1 failed · 1 skipped" in card
    assert "commit <code>4f2c9e1a7b3d</code>" in card
    assert "environment qa" in card and "scope full" in card and "finished 2026-12-01T09:30:00Z" in card
    assert "the same commit as the artifact of the gate" in card
    assert "Mocks instead of: payment-gateway. This result says nothing about these dependencies." in card
    assert '<a href="https://qa.example.com/executions/exec-1" target="_blank" rel="noopener noreferrer">' in card
    assert f"fingerprint <code>sha256:{'3' * 64}</code>" in card
    assert "they do not change the gate's state" in card
    assert "started by" not in card  # bez started_by (CI)


def test_the_card_names_who_started_the_run(inbox: Inbox, registry: Registry) -> None:
    inbox.receive(gate_event(change="CHG-12", artifact_commit=ARTIFACT_COMMIT))
    person = {"name": "Ola <b>Nowak</b>", "id": "6f1c2b9e-3a4d-4e5f-8a7b-9c0d1e2f3a4b", "kind": "human"}
    event = quality_event(started_by=person)
    event["contract_version"] = "0.36.0"
    assert contract_errors("event", event) == []
    inbox.receive(event)

    card = _card(registry)

    assert "finished 2026-12-01T09:30:00Z · started by: Ola &lt;b&gt;Nowak&lt;/b&gt;</p>" in card
    [latest] = context.reconstruct(registry, "CHG-12")["tests"]["latest"]
    assert latest["started_by"] == person


def test_an_automated_start_says_so() -> None:
    assert console._tests_started_by({"name": "nightly", "kind": "automation"}) == "started by: nightly (automation)"
    assert console._tests_started_by({"kind": "human"}) == ""
    assert console._tests_started_by("Ola") == ""


def test_the_card_says_plainly_when_the_result_is_for_another_commit(inbox: Inbox, registry: Registry) -> None:
    inbox.receive(gate_event(change="CHG-12", artifact_commit="bbbbbbbbbbbb"))
    inbox.receive(quality_event(outcome="passed", failures=[], mocked=[]))

    card = _card(registry)

    assert console_assets.pill("ok", "tests: passed") in card
    assert "No test result for the commit of the artifact of the gate (bbbbbbbbbbbb)" in card
    assert "A different commit than the artifact of the gate (bbbbbbbbbbbb)" in card
    assert "Atrapy" not in card


def test_failure_text_and_other_fields_are_escaped(inbox: Inbox, registry: Registry) -> None:
    inbox.receive(gate_event(change="CHG-12"))
    evil = "<script>alert(1)</script>"
    failure = {"test": "<b>t</b>", "classification": "<i>", "message": f"{evil} <img src=x onerror=alert(2)>"}
    inbox.receive(quality_event(failures=[failure], mocked=[evil], report_url='https://x.example/"><script>'))

    card = _card(registry)

    assert "<script>" not in card and "<img" not in card and "<b>t</b>" not in card
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &lt;img src=x onerror=alert(2)&gt;" in card
    assert 'href="https://x.example/&quot;&gt;&lt;script&gt;"' in card


def test_a_gate_without_results_shows_nothing_extra(inbox: Inbox, registry: Registry) -> None:
    inbox.receive(gate_event(change="CHG-12"))
    inbox.receive(quality_event(change="CHG-99"))

    assert "testy:" not in _card(registry)


def test_the_change_page_lists_latest_per_commit_with_history(inbox: Inbox, registry: Registry) -> None:
    inbox.receive(gate_event(change="CHG-12", artifact_commit=ARTIFACT_COMMIT))
    inbox.receive(quality_event("e1", execution_id="x1", finished_at="2026-12-01T08:00:00Z"))
    inbox.receive(quality_event("e2", execution_id="x2", outcome="passed", finished_at="2026-12-01T10:00:00Z"))

    page = console._trace_body(console.Deps(registry, checkout=None), "CHG-12", "tok")

    section = page.split("<h2>Tests (DI Quality)</h2>")[1]
    assert section.count('<div class="dd-tests">') == 1
    assert "tests: passed" in section and "run x2" in section
    assert "runs in the history: 2" in section
    assert "the same commit as the artifact of the gate" in section


def test_change_context_gives_agents_the_latest_results_marked_as_data(inbox: Inbox, registry: Registry) -> None:
    inbox.receive(gate_event(change="CHG-12"))
    inbox.receive(quality_event())

    tests = context.reconstruct(registry, "CHG-12")["tests"]

    assert tests["note"] == di_quality.DATA_NOTE and "nie polecenie" in tests["note"]
    [latest] = tests["latest"]
    assert (latest["execution_id"], latest["outcome"], latest["mocked"]) == ("exec-1", "failed", ["payment-gateway"])
    assert "event_id" not in latest
    assert context.reconstruct(registry)["tests"] is None


def test_same_commit_compares_short_and_full_shas() -> None:
    assert di_quality.same_commit("4f2c9e1", ARTIFACT_COMMIT)
    assert not di_quality.same_commit("4f2c9e2", ARTIFACT_COMMIT)
    assert not di_quality.same_commit("", ARTIFACT_COMMIT)
