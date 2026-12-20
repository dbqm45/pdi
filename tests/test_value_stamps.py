"""AN8 krok 3: M11 „zatwierdzenia szybsze niż czytanie” w pomiarze wartości (plan-an8-zmeczenie-zatwierdzaniem.md)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pdi import value, value_views
from pdi.changes import ChangeStore
from pdi.inbox import Inbox
from pdi.registry import Registry
from pdi.stats import _value_lines

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)  # piątek tygodnia 2026-W51


def decided(at: str, outcome: str = "approved", read: dict[str, int] | None = None, gate: str = "B2") -> dict[str, Any]:
    entry: dict[str, Any] = {"at": at, "what": "gate.decided", "gate": gate, "outcome": outcome, "decision": "DEC-1"}
    if read is not None:
        entry["read"] = read
    return entry


def change(id_: str, history: list[dict[str, Any]]) -> dict[str, Any]:
    return {"change": id_, "status": "done", "approved": {}, "waiting": [], "history": history}


def week(r: dict[str, Any], name: str) -> dict[str, Any]:
    return next(w for w in r["weeks"] if w["week"] == name)


HISTORY = [
    decided("2026-12-08T09:00:00Z", read={"seconds": 5, "words": 900}),  # pieczątka: próg 90 s
    decided("2026-12-09T09:00:00Z", read={"seconds": 120, "words": 900}),  # przeczytane
    decided("2026-12-10T09:00:00Z", read={"seconds": 20}),  # pieczątka: próg minimalny 30 s
    decided("2026-12-10T10:00:00Z", outcome="rejected", read={"seconds": 3}),  # odrzucenie: poza podstawą
    decided("2026-12-11T09:00:00Z"),  # bez pomiaru (agenda, sprzed AN8): poza podstawą
    {"at": "2026-12-11T10:00:00Z", "what": "gate.requested", "gate": "B3"},
    decided("2026-12-15T09:00:00Z", read={"seconds": 600, "words": 100}, gate="B5"),
]


def test_an8_m11_share_of_measured_approvals_faster_than_reading_per_week() -> None:
    r = value.report([], [change("CHG-1", HISTORY)], [], None, None, now=NOW)
    assert week(r, "2026-W50")["stamped"] == {"value": 0.67, "basis": 3}
    assert week(r, "2026-W51")["stamped"] == {"value": 0.0, "basis": 1}
    assert r["total"]["stamped"] == {"value": 0.5, "basis": 4}


def test_an8_m11_without_measured_approvals_is_empty_never_zero_percent() -> None:
    states = [
        change("CHG-1", [decided("2026-12-08T09:00:00Z"), decided("2026-12-09T09:00:00Z", "rejected", {"seconds": 1})])
    ]
    r = value.report([], states, [], None, None, now=NOW)
    assert all(w["stamped"] == {"value": None, "basis": 0} for w in r["weeks"])
    assert "zatwierdzenia szybsze niż czytanie" not in value.describe(r)


def test_an8_m11_counts_the_whole_organization_even_with_a_project_filter() -> None:
    decisions = [{"id": "DEC-1", "decided_at": "2026-12-08", "project": "other"}]
    r = value.report(decisions, [change("CHG-1", HISTORY)], [], None, None, now=NOW, project="shop")
    assert r["total"]["decisions"] == 0 and r["total"]["stamped"] == {"value": 0.5, "basis": 4}


def test_an8_m11_in_the_description_pdi_stats_and_the_baseline_evidence_use() -> None:
    r = value.report([], [change("CHG-1", HISTORY)], [], None, None, now=NOW)
    assert "zatwierdzenia szybsze niż czytanie 50% (podstawa 4)" in value.describe(r)
    lines = _value_lines({"report": r, "baseline": None})
    assert "zatwierdzenia szybsze niż czytanie 50% (podstawa 4)" in lines[0]
    doc = value.baseline_document(
        r, frozen_on="2026-12-14", decision="DEC-9", decided_at="2026-12-14T10:00:00Z", version="0"
    )
    assert doc["total"]["stamped"] == {"value": 0.5, "basis": 4}


def test_an8_m11_row_on_the_value_page_and_a_dash_for_an_older_baseline() -> None:
    r = value.report([], [change("CHG-1", HISTORY)], [], None, None, now=NOW)
    older = {"baseline": "2026-12-01", "decision": "DEC-2", "window": {}, "total": {"decisions": 3}}
    page = value_views.page_html(r, older, None, decides=False, token="", today="2026-12-18")
    row = page.split("M11 Approvals faster than reading</th>", 1)[1].split("</tr>", 1)[0]
    cells = row.split("<td>")[1:]
    assert len(cells) == 10  # 8 tygodni, całe okno, baseline
    assert cells[6].startswith("67%") and "of 3" in cells[6]
    assert "<strong>50%" in cells[8] and cells[9].startswith("—")
    assert "for the whole organization" in page


def test_an8_m11_through_the_inbox_from_saved_change_states(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "registry")
    registry.root.mkdir(parents=True)
    ChangeStore(registry).save(change("CHG-3", HISTORY))
    r = Inbox(registry).value_report(now=NOW)
    assert r["total"]["stamped"] == {"value": 0.5, "basis": 4}
