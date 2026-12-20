"""AN8 krok 1 (docs/plan-an8-zmeczenie-zatwierdzaniem.md): czas od pierwszego pokazania formularza decyzji do zapisu
i liczba słów artefaktu, w pozycji skrzynki i we wpisie `gate.decided` historii zmiany."""

from __future__ import annotations

import hashlib
import json
import re
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from pdi import console, reading
from pdi.inbox import Inbox
from pdi.registry import InvalidDecision, Registry
from tests.test_console import TOKEN, _get, _post, _write_change, _write_inbox_gate, checkout, registry  # noqa: F401

T0 = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
KEY = reading.key_from("sekret-konsoli")


# --- reguły czyste ---


def test_words_counts_runs_of_non_space() -> None:
    assert reading.words(b"# Plan\n\n- one two\n") == 5
    assert reading.words("") == 0


def test_signed_field_round_trip_and_refusals() -> None:
    value = reading.sign(KEY, "evt-1", T0)
    assert reading.verify(KEY, "evt-1", value, now=T0 + timedelta(minutes=5)) == T0
    assert reading.verify(KEY, "evt-2", value, now=T0) is None  # podpis z inną pozycją
    assert reading.verify(reading.key_from("inny"), "evt-1", value, now=T0) is None  # inny klucz (restart)
    assert reading.verify(KEY, "evt-1", "123.abc", now=T0) is None
    assert reading.verify(KEY, "evt-1", "", now=T0) is None
    future = reading.sign(KEY, "evt-1", T0 + timedelta(minutes=10))
    assert reading.verify(KEY, "evt-1", future, now=T0) is None  # chwila z przyszłości


def test_measure_rounds_and_caps() -> None:
    assert reading.measure(T0, T0 + timedelta(seconds=44.6), 120) == {"seconds": 45, "words": 120}
    assert reading.measure(T0, T0 + timedelta(hours=3)) == {"seconds": reading.MAX_SECONDS}
    assert reading.measure(T0, T0 - timedelta(seconds=5)) == {"seconds": 0}


@pytest.mark.parametrize(
    "bad",
    [{"words": 3}, {"seconds": -1}, {"seconds": 3601}, {"seconds": "4"}, {"seconds": True}, {"seconds": 4, "who": "x"}],
)
def test_checked_refuses_a_bad_shape(bad: Any) -> None:
    with pytest.raises(reading.InvalidReading):
        reading.checked(bad)


def test_first_shown_keeps_the_earliest_and_forgets_on_take() -> None:
    seen = reading.FirstShown(limit=2)
    assert seen.shown("a", T0) == T0
    assert seen.shown("a", T0 + timedelta(minutes=1)) == T0
    seen.shown("b", T0)
    seen.shown("c", T0)  # ponad limit: najstarsza pozycja wypada
    assert seen.peek("a") is None
    assert seen.take("b") == T0 and seen.peek("b") is None


def test_viewer_role_does_not_start_the_clock(registry: Registry) -> None:  # noqa: F811
    deps = console.Deps(registry, checkout=None)
    assert console._shown_field(deps, "evt-1", SimpleNamespace(access="read"), T0) == ""
    assert deps.first_shown.peek("evt-1") is None
    assert 'name="shown"' in console._shown_field(deps, "evt-1", SimpleNamespace(access="decide"), T0)
    assert deps.first_shown.peek("evt-1") == T0


def test_inbox_refuses_a_bad_reading(registry: Registry) -> None:  # noqa: F811
    _write_change(registry, "CHG-1", waiting=["B2"])
    _write_inbox_gate(registry)
    draft = {"statement": "s", "why": "w", "decided_by": "t", "decided_at": "2026-12-20", "kind": "other"}
    with pytest.raises(InvalidDecision):
        Inbox(registry).decide("evt-1", draft, outcome="approved", read={"seconds": -3})  # type: ignore[arg-type]


# --- konsola ---


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


def _serve_at(deps: console.Deps, clock: Clock) -> tuple[console.ThreadedHTTPServer, str]:
    server = console.make_server(deps, token=TOKEN, port=0, clock=clock)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


PLAN = b"# plan\n"  # plan.md z gałęzi fazy w klonie z test_console


def _pinned(registry: Registry) -> dict[str, Any]:  # noqa: F811
    _write_change(registry, "CHG-1", waiting=["B3"])
    item = _write_inbox_gate(registry, item_id="evt-pin", gate="B3")
    item.update(
        artifact="docs/project/changes/CHG-1/plan.md",
        artifact_sha256=hashlib.sha256(PLAN).hexdigest(),
        artifact_commit="abc1234",
    )
    (registry.root / "inbox" / "evt-pin.yaml").write_text(json.dumps(item), encoding="utf-8")
    return item


def _decide(url: str, item: dict[str, Any], **extra: str) -> int:
    form = {"t": TOKEN, "loaded_at": item["received_at"], "statement": "Plan przyjęty.", "why": "Zgodny z celami."}
    form.setdefault("outcome", "approved")
    form.update(extra)
    return _post(f"{url}/inbox/{item['id']}/decide?t={TOKEN}", form)[0]


def _shown_value(page: str) -> str:
    found = re.search(r'name="shown" value="([^"]+)"', page)
    assert found is not None
    return found.group(1)


def test_time_on_the_gate_page_goes_to_the_item_and_the_change_history(
    registry: Registry,  # noqa: F811
    checkout: Path,  # noqa: F811
) -> None:
    item = _pinned(registry)
    clock = Clock()
    server, url = _serve_at(console.Deps(registry, checkout=checkout), clock)
    try:
        assert _get(f"{url}/gate/evt-pin?t={TOKEN}")[0] == 200
        clock.now = T0 + timedelta(seconds=10)
        _get(f"{url}/gate/evt-pin?t={TOKEN}")  # przeładowanie nie przesuwa pierwszego pokazania
        clock.now = T0 + timedelta(seconds=45)
        assert _decide(url, item) == 200
    finally:
        server.shutdown()
    decided = Inbox(registry).get("evt-pin")
    assert decided["read"] == {"seconds": 45, "words": reading.words(PLAN)}
    history = yaml.safe_load((registry.root / "changes" / "CHG-1.yaml").read_text(encoding="utf-8"))["history"]
    entry = next(h for h in history if h["what"] == "gate.decided")
    assert entry["read"] == decided["read"]
    assert "read" not in registry.get(decided["decision"])  # rejestr decyzji i zdarzenie bez pomiaru
    sent = [json.loads(p.read_text(encoding="utf-8")) for p in (registry.root / "outbox").glob("*.json")]
    assert all("read" not in e["payload"] for e in sent)


def test_inbox_card_starts_the_clock_and_the_earliest_wins(registry: Registry) -> None:  # noqa: F811
    _write_change(registry, "CHG-1", waiting=["B2"])
    item = _write_inbox_gate(registry)
    deps = console.Deps(registry, checkout=None)
    deps.inbox._check_pr = lambda item: None  # type: ignore[method-assign]
    clock = Clock()
    server, url = _serve_at(deps, clock)
    try:
        assert 'name="shown"' in _get(f"{url}/inbox?t={TOKEN}")[1].decode("utf-8")
        clock.now = T0 + timedelta(seconds=20)
        _get(f"{url}/gate/evt-1?t={TOKEN}")
        clock.now = T0 + timedelta(seconds=90)
        assert _decide(url, item) == 200
    finally:
        server.shutdown()
    assert Inbox(registry).get("evt-1")["read"] == {"seconds": 90}  # bez artefaktu: tylko sekundy


def test_signed_field_survives_a_console_restart(registry: Registry) -> None:  # noqa: F811
    _write_change(registry, "CHG-1", waiting=["B2"])
    item = _write_inbox_gate(registry)
    clock = Clock()
    first, url = _serve_at(console.Deps(registry, checkout=None), clock)
    try:
        shown = _shown_value(_get(f"{url}/gate/evt-1?t={TOKEN}")[1].decode("utf-8"))
    finally:
        first.shutdown()
    deps = console.Deps(registry, checkout=None)  # nowy proces: pusta pamięć, ten sam token, więc ten sam klucz
    deps.inbox._check_pr = lambda item: None  # type: ignore[method-assign]
    clock.now = T0 + timedelta(seconds=300)
    second, url = _serve_at(deps, clock)
    try:
        assert _decide(url, item, shown=shown) == 200
    finally:
        second.shutdown()
    assert Inbox(registry).get("evt-1")["read"] == {"seconds": 300}


def test_no_measurement_without_a_valid_start(registry: Registry) -> None:  # noqa: F811
    _write_change(registry, "CHG-1", waiting=["B2"])
    item = _write_inbox_gate(registry)
    deps = console.Deps(registry, checkout=None)
    deps.inbox._check_pr = lambda item: None  # type: ignore[method-assign]
    forged = reading.sign(reading.key_from("cudzy klucz"), "evt-1", T0)
    server, url = _serve_at(deps, Clock())
    try:
        assert _decide(url, item, shown=forged) == 200
    finally:
        server.shutdown()
    assert "read" not in Inbox(registry).get("evt-1")


def test_agenda_decision_is_not_measured(registry: Registry) -> None:  # noqa: F811
    _write_change(registry, "CHG-1", waiting=["B2"])
    item = _write_inbox_gate(registry)
    deps = console.Deps(registry, checkout=None)
    deps.inbox._check_pr = lambda item: None  # type: ignore[method-assign]
    clock = Clock()
    server, url = _serve_at(deps, clock)
    try:
        _get(f"{url}/gate/evt-1?t={TOKEN}")
        clock.now = T0 + timedelta(seconds=5)
        assert _decide(url, item, via="agenda") == 200
    finally:
        server.shutdown()
    assert "read" not in Inbox(registry).get("evt-1")
    assert deps.first_shown.peek("evt-1") is None  # pozycja zamknięta: pamięć zapomina


def test_flow_shows_too_fast_to_read_per_gate_and_warns_at_b5(registry: Registry) -> None:  # noqa: F811
    """AN8 krok 2: kolumna „Too fast to read” per bramka; przy B5 ostrzeżenie zamiast propozycji."""
    from pdi.changes import ChangeStore

    history: list[dict[str, Any]] = []
    for day in range(1, 13):
        history.append({"at": f"2026-12-{day:02d}T08:00:00Z", "what": "gate.requested", "gate": "B5"})
        history.append({"at": f"2026-12-{day:02d}T08:05:00Z", "what": "gate.decided", "gate": "B5",
                        "outcome": "approved", "decision": "DEC-1", "read": {"seconds": 5, "words": 600}})  # fmt: skip
    history.append({"at": "2026-12-13T08:00:00Z", "what": "gate.requested", "gate": "B2"})
    history.append({"at": "2026-12-13T09:00:00Z", "what": "gate.decided", "gate": "B2", "outcome": "approved",
                    "decision": "DEC-2", "read": {"seconds": 400}})  # fmt: skip
    ChangeStore(registry).save({"change": "CHG-7", "status": "done", "approved": {}, "waiting": [], "history": history})
    server, url = _serve_at(console.Deps(registry, checkout=None), Clock())
    try:
        page = _get(f"{url}/flow?t={TOKEN}")[1].decode("utf-8")
    finally:
        server.shutdown()
    gates = page.split("<h2>Gates</h2>", 1)[1].split("</table>", 1)[0]
    assert "<th>Too fast to read</th>" in gates
    b5 = gates.split("<td>B5</td>", 1)[1].split("</tr>", 1)[0]
    assert "12 of 12" in b5 and "never simplified automatically" in b5
    b2 = gates.split("<td>B2</td>", 1)[1].split("</tr>", 1)[0]
    assert "0 of 1" in b2 and "too few to judge" in b2
    assert "never per person" in gates
