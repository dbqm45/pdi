"""Strażnik założeń, krok 6: miary (trafność, szum, obciążenie, „już wiedziałem”, sygnały z kandydatami) i kryterium
zatrzymania DM9 (docs/plan-straznik-zalozen.md §Miary)."""

import json
from datetime import timedelta
from typing import Any

import pytest

from pdi import guardian, records, stats
from pdi.inbox import Inbox
from pdi.registry import Registry
from tests.test_guardian_inbox import NOW, Draft, metric_event, proposal, record
from tests.test_guardian_inbox import clock as _clock
from tests.test_guardian_inbox import inbox as _inbox
from tests.test_guardian_inbox import registry as _registry

clock = _clock
registry = _registry
inbox = _inbox


def closed(n: int, accuracy: str, *, start: int = 0, day: str = "2026-12-01", **fields: Any) -> list[dict[str, Any]]:
    return [
        {
            "id": f"guardian-{start + i}",
            "kind": guardian.KIND,
            "status": "decided",
            "accuracy": accuracy,
            "decider": "Ola",
            "received_at": f"{day}T08:00:00Z",
            "decided_at": f"{day}T{(start + i) // 60 % 24:02d}:{(start + i) % 60:02d}:00Z",
            **fields,
        }
        for i in range(n)
    ]


def measures(items: list[dict[str, Any]], log: list[dict[str, Any]] | None = None, queued: int = 0) -> dict[str, Any]:
    return guardian.measures(items, log or [], now=NOW, queued=queued)


# --- miary ---


def test_gm01_accuracy_noise_and_already_known_from_rated_items() -> None:
    items = (
        closed(6, "accurate")
        + closed(2, "inaccurate", start=6)
        + closed(1, "irrelevant", start=8)
        + closed(3, "already_known", start=9)
    )
    items.append({"id": "other", "kind": "gate", "status": "decided", "accuracy": "accurate"})
    items.append({"id": "open", "kind": guardian.KIND, "status": "open", "received_at": "2026-12-11T08:00:00Z"})

    m = measures(items)

    assert m["rated"] == 12 and m["counts"] == {"accurate": 6, "inaccurate": 2, "already_known": 3, "irrelevant": 1}
    assert m["accuracy"] == 0.5 and m["noise"] == 0.25 and m["already_known"] == round(3 / 9, 3)
    assert m["open"] == 1
    assert m["targets"] == {"accuracy": 0.6, "noise": 0.25, "load": guardian.WEEKLY_BUDGET}


def test_gm02_only_the_last_thirty_rated_items_count() -> None:
    items = closed(10, "inaccurate") + closed(30, "accurate", start=10)

    m = measures(items)

    assert m["rated"] == 30 and m["accuracy"] == 1.0 and m["noise"] == 0.0
    assert m["closed_total"] == 40


def test_gm03_no_rated_items_gives_no_shares() -> None:
    m = measures([])

    assert m["rated"] == 0 and m["accuracy"] is None and m["noise"] is None and m["already_known"] is None
    assert m["stopped"] is None


def test_gm04_load_counts_items_per_decider_in_the_last_week() -> None:
    week_ago = (NOW - timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%SZ")
    items = [
        {
            "id": f"o{i}",
            "kind": guardian.KIND,
            "status": "open",
            "decider": "Ola",
            "received_at": "2026-12-10T08:00:00Z",
        }
        for i in range(4)
    ]
    items += [
        {"id": "a", "kind": guardian.KIND, "status": "open", "decider": "Adam", "received_at": "2026-12-11T08:00:00Z"}
    ]
    items += [{"id": "old", "kind": guardian.KIND, "status": "open", "decider": "Adam", "received_at": week_ago}]

    load = measures(items)["load"]

    assert load == {"days": 7, "per_decider": {"Ola": 4, "Adam": 1}, "max": 4, "warn": True}


def test_gm05_share_of_signals_with_candidates() -> None:
    log = [{"route": "no_candidates", "signal_source": f"evt-{i}"} for i in range(3)]

    signals = measures([], log, queued=1)["signals"]

    assert signals == {"with_candidates": 1, "without_candidates": 3, "share": 0.25}


# --- kryterium zatrzymania (DM9) ---


def test_gm10_below_thirty_rated_items_the_guardian_never_stops() -> None:
    assert guardian.stop_reason(closed(29, "inaccurate"), []) is None


def test_gm11_low_accuracy_after_thirty_items_stops_the_guardian() -> None:
    items = closed(11, "accurate") + closed(19, "already_known", start=11)

    reason = guardian.stop_reason(items, [])

    assert reason is not None and "trafność 37%" in reason and "40%" in reason


def test_gm12_high_noise_stops_the_guardian_even_with_fair_accuracy() -> None:
    items = closed(17, "accurate") + closed(13, "irrelevant", start=17)

    reason = guardian.stop_reason(items, [])

    assert reason is not None and "szum 43%" in reason


def test_gm13_a_resume_counts_only_items_closed_after_it() -> None:
    items = closed(30, "inaccurate") + closed(5, "accurate", start=30, day="2026-12-10")
    log = [{"route": "resumed", "at": "2026-12-05T00:00:00Z", "reason": "nowa instrukcja oceny"}]

    assert guardian.stop_reason(items, []) is not None
    assert guardian.stop_reason(items, log) is None


# --- skrzynka, CLI i pdi-stats ---


def stop(registry: Registry) -> None:
    (registry.root / "inbox").mkdir(parents=True, exist_ok=True)
    for item in closed(30, "inaccurate"):
        (registry.root / "inbox" / f"{item['id']}.yaml").write_text(json.dumps(item), encoding="utf-8")


def test_gm20_a_stopped_guardian_opens_no_item(inbox: Inbox, registry: Registry, make_draft: Draft) -> None:
    stop(registry)
    dec = record(registry, make_draft)
    inbox.receive(metric_event())

    answer = inbox.propose_basis_invalidated(proposal(dec))

    assert answer["route"] == "log" and answer["attention_level"] == 0 and "item" not in answer
    assert any("tryb tylko-log" in n for n in answer["notes"])
    assert guardian.pending_report(registry)["stopped"] is not None


def test_gm21_resume_writes_the_log_and_opens_items_again(
    inbox: Inbox, registry: Registry, make_draft: Draft, clock: Any
) -> None:
    stop(registry)
    clock.now = NOW + timedelta(hours=1)
    answer = inbox.guardian_resume("Przegląd metody: nowa instrukcja oceny.")
    assert answer["resumed_at"] == "2026-12-12T10:00:00Z"
    assert guardian.read_log(registry)[-1]["route"] == "resumed"
    dec = record(registry, make_draft)
    inbox.receive(metric_event())

    assert inbox.propose_basis_invalidated(proposal(dec))["route"] == "inbox"
    assert guardian.pending_report(registry)["stopped"] is None


def test_gm22_resume_needs_a_reason(inbox: Inbox) -> None:
    with pytest.raises(ValueError, match="powodu"):
        inbox.guardian_resume("  ")


def test_gm23_a_signal_without_candidates_is_counted(inbox: Inbox, registry: Registry, make_draft: Draft) -> None:
    record(registry, make_draft, links={"chg": "CHG-99"})

    inbox.receive(metric_event())

    [line] = guardian.read_log(registry)
    assert line["route"] == "no_candidates" and line["signal_source"] == "evt-metric-1"
    assert guardian.report(registry, now=NOW)["signals"] == {
        "with_candidates": 0,
        "without_candidates": 1,
        "share": 0.0,
    }


def test_gm24_pdi_stats_shows_the_guardian(
    registry: Registry, make_draft: Draft, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stop(registry)
    record(registry, make_draft)

    summary = stats.summarize(registry)
    assert summary["guardian"]["rated"] == 30 and summary["guardian"]["stopped"] is not None

    monkeypatch.setenv("PDI_REGISTRY_PATH", str(registry.root))
    stats.main([])
    out = capsys.readouterr().out
    assert "Strażnik założeń" in out and "trafność 0%" in out and "tryb tylko-log" in out


def test_gm25_the_cli_resumes_and_reports(
    registry: Registry, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stop(registry)
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(registry.root))

    records.main(["guardian", "measures"])
    assert json.loads(capsys.readouterr().out)["stopped"] is not None

    records.main(["guardian", "resume", "--reason", "Przegląd metody."])
    assert json.loads(capsys.readouterr().out)["resumed_at"]
    assert guardian.read_log(Registry(registry.root))[-1]["reason"] == "Przegląd metody."
