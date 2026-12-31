"""DV2 część 2, krok 1: ryzyko zmiany a wynik bramki (docs/plan-dv2-polityka-bramek.md)."""

from typing import Any

from pdi import risk_outcomes


def gate(
    n: int,
    name: str,
    level: str | None,
    outcome: str | None = "approved",
    *,
    month: str = "2026-12",
    categories: tuple[str, ...] = (),
    read: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Pozycja bramki skrzynki: zamknięta z wynikiem, otwarta przy `outcome=None`."""
    item: dict[str, Any] = {
        "id": f"evt-{n}",
        "kind": "gate",
        "gate": name,
        "change": f"CHG-{n}",
        "received_at": f"{month}-01T08:00:00Z",
        "status": "open" if outcome is None else "decided",
    }
    if outcome is not None:
        item.update(outcome=outcome, decided_at=f"{month}-02T{n % 24:02d}:00:00Z")
    if level is not None:
        item["risk"] = {
            "level": level,
            "items": [{"level": level, "category": c, "reason": "r"} for c in categories],
            "files": 1,
            "base": "origin/main",
        }
    if read is not None:
        item["read"] = read
    return item


def rows(report: dict[str, Any], name: str) -> dict[str, dict[str, Any]]:
    found = next(g for g in report["gates"] if g["gate"] == name)
    return {r["level"]: r for r in found["rows"]}


def test_ro_01_counts_outcomes_per_gate_and_level() -> None:
    items = [
        gate(1, "B1", "low"),
        gate(2, "B1", "low", "changes_requested"),
        gate(3, "B1", "high", "rejected"),
        gate(4, "B1", None),
        gate(5, "B1", "low", None),
    ]
    r = rows(risk_outcomes.report(items), "B1")
    assert set(r) == {"low", "high", "none"}
    assert r["low"]["decided"] == 2 and r["low"]["approved"] == 1 and r["low"]["changes_requested"] == 1
    assert r["low"]["stopped_share"] == 0.5 and r["low"]["open"] == 1
    assert r["high"]["rejected"] == 1 and r["high"]["stopped_share"] == 1.0
    assert r["none"]["decided"] == 1 and r["none"]["approved"] == 1


def test_ro_02_a_bad_or_missing_risk_is_level_none() -> None:
    bad = gate(1, "B2", "low")
    bad["risk"] = {"level": "critical"}
    odd = gate(2, "B2", None)
    odd["risk"] = "high"
    assert risk_outcomes.level_of(bad) == "none" and risk_outcomes.level_of(odd) == "none"
    assert rows(risk_outcomes.report([bad, odd]), "B2")["none"]["decided"] == 2


def test_ro_03_gates_follow_the_flow_order_and_scope_is_marked() -> None:
    items = [gate(1, "B3", "low"), gate(2, "design-review", "low"), gate(3, "B1", "low")]
    report = risk_outcomes.report(items)
    assert [g["gate"] for g in report["gates"]] == ["B1", "B3", "design-review"]
    scope = {g["gate"]: g["in_policy_scope"] for g in report["gates"]}
    assert scope == {"B1": True, "B3": False, "design-review": True}


def test_ro_04_categories_stamps_and_superseded_items() -> None:
    items = [
        gate(1, "B1", "medium", categories=("evidence-adr", "migration")),
        gate(2, "B1", "medium", categories=("migration",), read={"seconds": 5, "words": 400}),
        gate(3, "B1", "medium", read={"seconds": 120, "words": 400}),
        {**gate(4, "B1", "medium"), "status": "superseded"},
        {**gate(5, "B1", "medium"), "kind": "decision"},
    ]
    r = rows(risk_outcomes.report(items), "B1")["medium"]
    assert r["decided"] == 3 and r["categories"] == {"evidence-adr": 1, "migration": 2}
    assert r["measured_approvals"] == 2 and r["stamped"] == 1


def test_ro_05_months_and_since() -> None:
    items = [
        gate(1, "B1", None, month="2026-10"),
        gate(2, "B1", "low", month="2026-11"),
        gate(3, "B2", "high", "changes_requested", month="2026-11"),
        gate(4, "B1", "low", None, month="2026-12"),
    ]
    report = risk_outcomes.report(items)
    assert report["since"] == "2026-11-01T08:00:00Z"
    months = {m["month"]: m for m in report["months"]}
    assert list(months) == ["2026-10", "2026-11"]
    assert months["2026-10"]["none"] == {"decided": 1, "stopped": 0}
    assert months["2026-11"]["low"] == {"decided": 1, "stopped": 0}
    assert months["2026-11"]["high"] == {"decided": 1, "stopped": 1}


def test_ro_06_meets_lower_when_needs_a_full_window_without_rejections() -> None:
    report = risk_outcomes.report([])
    size, share = report["window"], report["min_share"]
    assert report == {"since": None, "window": size, "min_share": share, "gates": [], "months": []}
    clean = [gate(n, "B1", "low") for n in range(size)]
    assert rows(risk_outcomes.report(clean), "B1")["low"]["meets_lower_when"] is True
    few = clean[: size - 1]
    assert rows(risk_outcomes.report(few), "B1")["low"]["meets_lower_when"] is False
    rejected = clean[1:] + [gate(999, "B1", "low", "rejected")]
    assert rows(risk_outcomes.report(rejected), "B1")["low"]["meets_lower_when"] is False


def test_ro_07_the_window_takes_the_latest_decisions() -> None:
    size = risk_outcomes.report([])["window"]
    old = [gate(100 + n, "B1", "low", "changes_requested", month="2026-10") for n in range(5)]
    recent = [gate(n, "B1", "low", month="2026-12") for n in range(size)]
    r = rows(risk_outcomes.report(old + recent), "B1")["low"]
    assert r["decided"] == size + 5 and r["meets_lower_when"] is True
