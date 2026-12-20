"""AN2 krok 4: MTTR (M10) i liczba incydentów w pomiarze wartości, kolumny incydentów w „Queue and quality”
i podsumowanie w `pdi-stats` (docs/plan-an2-incydenty.md, decyzja 7)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pdi import quality, stats, value, value_views

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)  # niedziela tygodnia 2026-W51


def incident(n: int, opened: str, resolved: str | None = None, **fields: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "id": f"INC-{n}",
        "organization": "local",
        "title": f"Awaria {n}",
        "severity": "sev2",
        "status": "resolved" if resolved else "open",
        "opened_at": opened,
        "detected_by": {"kind": "person", "name": "Ola"},
        "updated_at": resolved or opened,
    }
    if resolved:
        record["resolved_at"] = resolved
    return {**record, **fields}


INCIDENTS = [
    incident(1, "2026-12-14T09:00:00Z", "2026-12-14T11:00:00Z"),  # 2 h, W51
    incident(2, "2026-12-15T09:00:00Z", "2026-12-15T09:30:00Z", environment="prod",
             deployment={"service": "checkout", "version": "2.1.0"}),  # 0,5 h, W51, po wdrożeniu na PROD
    incident(3, "2026-12-13T22:00:00Z", "2026-12-14T04:00:00Z"),  # otwarty w W50, rozwiązany w W51: 6 h
    incident(4, "2026-12-16T08:00:00Z", environment="prod", deployment={"service": "search", "version": "1.0"}),
    incident(5, "2026-12-16T08:00:00Z", environment="qa", deployment={"service": "search", "version": "1.0"}),
]  # fmt: skip


def measured(incidents: list[dict[str, Any]] = INCIDENTS) -> dict[str, Any]:
    return value.report([], [], [], None, None, now=NOW, incidents=incidents)


def test_mttr_is_the_median_of_incidents_restored_in_the_week() -> None:
    weeks = {w["week"]: w for w in measured()["weeks"]}
    assert weeks["2026-W51"]["mttr_hours"] == {"value": 2.0, "basis": 3}  # 0,5 h, 2 h, 6 h
    assert weeks["2026-W51"]["incidents"] == 4
    assert weeks["2026-W50"]["incidents"] == 1 and weeks["2026-W50"]["mttr_hours"] == {"value": None, "basis": 0}
    assert measured()["total"]["mttr_hours"] == {"value": 2.0, "basis": 3}


def test_without_incidents_there_is_no_mttr_and_no_zero() -> None:
    total = measured([])["total"]
    assert total["incidents"] == 0 and total["mttr_hours"] == {"value": None, "basis": 0}
    assert "incydentów" not in value.describe(measured([]))


def test_the_description_and_the_page_show_mttr() -> None:
    assert "incydentów 5, mediana godzin do przywrócenia 2.0 (podstawa 3)" in value.describe(measured())
    page = value_views.page_html(measured(), None, None, decides=False, token="", today="2026-12-20")
    assert "M10 Median time to restore (hours)" in page and "Incidents opened" in page


def test_the_detection_time_does_not_count() -> None:
    late = incident(9, "2026-12-14T10:00:00Z", "2026-12-14T11:00:00Z", detected_at="2026-12-14T06:00:00Z")
    assert measured([late])["total"]["mttr_hours"] == {"value": 1.0, "basis": 1}


def test_queue_and_quality_counts_incidents_and_those_after_a_prod_deployment() -> None:
    weeks = {w["week"]: w for w in quality.report([], [], None, now=NOW, incidents=INCIDENTS)["weeks"]}
    assert (weeks["2026-W51"]["incidents"], weeks["2026-W51"]["incidents_after_prod_deployment"]) == (4, 2)
    assert (weeks["2026-W50"]["incidents"], weeks["2026-W50"]["incidents_after_prod_deployment"]) == (1, 0)
    assert weeks["2026-W51"]["cfr"] is None  # CFR zostaje z ShipScope (decyzja 7)


def test_the_stats_summary() -> None:
    summary = stats.incident_summary([*INCIDENTS, incident(6, "2026-12-17T08:00:00Z", severity="sev4")])
    assert summary == {
        "total": 6,
        "open": 3,
        "severity": {"sev2": 5, "sev4": 1},
        "response": {},
        "mttr_hours": 2.0,
        "resolved": 3,
        "without_report": ["INC-1", "INC-2", "INC-3"],
    }
    lines = stats._incident_lines(summary)
    assert lines[0].startswith("Incydenty (AN2): 6, otwarte 3") and "MTTR (mediana, rozwiązane 3) 2.0 h" in lines[0]
    assert lines[1] == "  sev1–sev2 bez raportu po incydencie: INC-1, INC-2, INC-3"
    assert stats._incident_lines(stats.incident_summary([]))[0].startswith("Incydenty (AN2): jeszcze żadnego")
