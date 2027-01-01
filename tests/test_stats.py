from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from pdi import run_review, value, value_store
from pdi.registry import Registry
from pdi.stats import _run_review_lines, _value_lines, main, summarize

Draft = Callable[..., dict[str, Any]]


def registry_at(root: Path, *moments: datetime) -> Registry:
    clock = iter(moments)
    return Registry(root, clock=lambda: next(clock))


def test_summary_counts_decisions_per_iso_week(tmp_path: Path, make_draft: Draft) -> None:
    reg = registry_at(
        tmp_path,
        datetime(2026, 10, 26, 9, tzinfo=UTC),  # poniedziałek, tydzień 44
        datetime(2026, 10, 30, 9, tzinfo=UTC),
        datetime(2026, 11, 2, 9, tzinfo=UTC),  # tydzień 45
    )
    reg.record(make_draft(statement="A."))
    reg.record(make_draft(statement="B.", drafted_by="human", kind="technical"))
    reg.record(make_draft(statement="C."))

    s = summarize(reg)

    assert s["total"] == 3
    assert s["per_week"] == {"2026-W44": 2, "2026-W45": 1}
    assert s["drafted_by"] == {"ai": 2, "human": 1}
    assert s["kinds"] == {"product": 2, "technical": 1}


def test_summary_counts_superseded_and_assumptions(tmp_path: Path, make_draft: Draft) -> None:
    reg = registry_at(tmp_path, *[datetime(2026, 10, 26, 9, tzinfo=UTC)] * 2)
    reg.record(make_draft(assumptions=[{"statement": "x", "load_bearing": True, "invalidated_if": "y"}]))
    reg.supersede("DEC-0001", make_draft(statement="Zmiana."))

    s = summarize(reg)

    assert s["superseded"] == 1
    assert s["with_load_bearing_assumptions"] == 1


def test_cli_prints_summary(
    tmp_path: Path, make_draft: Draft, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    registry_at(tmp_path, datetime(2026, 10, 26, 9, tzinfo=UTC)).record(make_draft())
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path))

    main([])

    out = capsys.readouterr().out
    assert "2026-W44: 1" in out
    assert "Razem: 1" in out
    assert "Autonomia" in out and "finding.auto_close: poziom 3" in out
    assert "Prognozy (G3): 0, z wynikiem 0" in out
    assert "Szkice z rozmów (A5): wystawione 0" in out
    assert "Wartość (AN3): " in out and ", autonomia " in out  # osiem tygodni do dziś (zegar ścienny)
    assert "baseline: jeszcze nie zamrożony" in out


def test_summary_counts_per_project(tmp_path: Path, make_draft: Draft) -> None:
    reg = registry_at(tmp_path, *[datetime(2026, 10, 26, 9, tzinfo=UTC)] * 3)
    reg.record(make_draft(statement="A.", project="sklep"))
    reg.record(make_draft(statement="B.", project="sklep"))
    reg.record(make_draft(statement="C."))

    assert summarize(reg)["projects"] == {"sklep": 2, "_ogolne": 1}


def test_the_value_section_names_the_latest_baseline_and_missing_shipscope(tmp_path: Path) -> None:
    """AN3 krok 3: sekcja „Wartość” w `pdi-stats` — miary jak na stronie /value i ostatni zamrożony baseline."""
    reg = registry_at(tmp_path, *[datetime(2026, 10, 26, 9, tzinfo=UTC)] * 3)
    measured = value.report([], [], [], None, None, now=datetime(2026, 12, 18, tzinfo=UTC), shipscope_error="brak")
    value_store.write(
        reg.root,
        value.baseline_document(
            measured, frozen_on="2026-12-14", decision="DEC-9", decided_at="2026-12-14T10:00:00Z", version="0.0.0"
        ),
    )
    lines = _value_lines(summarize(reg)["value"])
    assert lines[0].startswith("Wartość (AN3): ") and "decyzji 0" in lines[0]
    assert "  bez ShipScope (M7, M8): nie ustawiony (PDI_SHIPSCOPE_URL, PDI_SHIPSCOPE_TOKEN)" in lines
    assert lines[-1] == "  baseline: 2026-12-14 (okno 2026-10-26–2026-12-20, decyzja DEC-9)"


def test_run_review_line_counts_rounds_notes_and_categories(tmp_path: Path) -> None:
    reg = Registry(tmp_path, clock=lambda: datetime(2026, 12, 21, 12, tzinfo=UTC))
    assert _run_review_lines(summarize(reg)["run_review"]) == [
        "Przegląd przebiegów (AN9): jeszcze żadnej rundy (strona /run-review, Prepare sample)"
    ]
    store = run_review.RunReviewStore(reg)
    store.prepare("2026-11", [], [{"change": "CHG-1", "repo": "acme/api", "started_at": "2026-11-02T09:00:00Z"}])
    store.save_note("2026-11", "CHG-1", {"first_step": "plan", "what": "x", "category": "flaky test"})
    assert _run_review_lines(summarize(reg)["run_review"]) == [
        "Przegląd przebiegów (AN9): rundy 1, zmiany w próbkach 1, notatki 1, kategorie 1 (w kilku zespołach 0), "
        "brakujące pytania na bramkach 0"
    ]


def test_risk_outcome_lines_per_gate_and_level() -> None:
    from pdi.stats import _risk_outcome_lines

    assert _risk_outcome_lines({"since": None, "window": 30, "min_share": 0.95, "gates": [], "months": []}) == [
        "Ryzyko a wynik bramki (DV2): jeszcze żadnej pozycji bramki w skrzynce"
    ]
    row = {"decided": 3, "changes_requested": 1, "rejected": 0, "meets_lower_when": False}
    report = {
        "since": "2026-11-24T10:00:00Z",
        "gates": [
            {"gate": "B1", "in_policy_scope": True, "rows": [{**row, "level": "low"}, {**row, "level": "none"}]},
            {"gate": "B2", "in_policy_scope": True, "rows": [{**row, "level": "low", "meets_lower_when": True}]},
            {"gate": "B3", "in_policy_scope": False, "rows": [{**row, "level": "high", "meets_lower_when": True}]},
        ],
    }
    assert _risk_outcome_lines(report) == [
        "Ryzyko a wynik bramki (DV2, oceny ryzyka od 2026-11-24; zatrzymała = changes_requested + rejected):",
        "  B1: niskie 3, zatrzymała 1; bez oceny 3, zatrzymała 1",
        "  B2: niskie 3, zatrzymała 1 (progi obniżenia spełnione)",
        "  B3 [zawsze człowiek]: wysokie 3, zatrzymała 1",
    ]


def test_gate_policy_lines_per_rule() -> None:
    from pdi.stats import _gate_policy_lines

    assert _gate_policy_lines({"version": None, "rules": []}) == [
        "Polityka bramek (DV2): brak pliku, każda bramka idzie do człowieka"
    ]
    assert _gate_policy_lines({"error": "zły plik", "version": None, "rules": []}) == [
        "Polityka bramek (DV2): plik niepoprawny — zły plik"
    ]
    row = {"id": "low-risk-intent", "gates": ["B1", "B2"], "levels": ["low"], "mode": "shadow", "shadow_passes": 31,
           "measured": 30, "approved": 30, "rejected": 0, "ready_to_activate": True}  # fmt: skip
    on = {**row, "id": "on", "mode": "active", "passed": 4, "vetoed": 1, "pending": [{"item": "x"}], "dropped": 0,
          "suspensions": [{"rule": "on"}]}  # fmt: skip
    report = {"version": "c" * 64, "decision": "DEC-57", "rules": [row, on]}
    assert _gate_policy_lines(report) == [
        f"Polityka bramek (DV2, wersja {'c' * 12}, DEC-57):",
        "  low-risk-intent (B1, B2; low): przepuściłaby 31, z ostatnich 30 rozstrzygniętych zatwierdzono 30, "
        "odrzucono 0 — gotowa do włączenia",
        "  on (B1, B2; low): przepuściłaby 31, z ostatnich 30 rozstrzygniętych zatwierdzono 30, odrzucono 0 — włączona",
        "    przepuściła 4, weta 1, w oknie weta 1, odwołane 0, zawieszenia 1",
    ]
