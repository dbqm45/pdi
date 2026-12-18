"""AN3: miary wartości tydzień po tygodniu (docs/plan-an3-pomiar-wartosci.md)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pdi import value

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)  # piątek tygodnia 2026-W51


def decision(id_: str, at: str, **extra: Any) -> dict[str, Any]:
    return {"id": id_, "decided_at": at, "status": "recorded", "drafted_by": "human", **extra}


def run(id_: str, **extra: Any) -> dict[str, Any]:
    return {"run": id_, "status": "done", **extra}


def change(id_: str, history: list[dict[str, Any]]) -> dict[str, Any]:
    return {"change": id_, "status": "done", "history": history}


def reviewed(at: str, outcome: str) -> dict[str, Any]:
    return {"at": at, "what": "impact.reviewed", "decision": "DEC-9", "outcome": outcome}


def week(r: dict[str, Any], name: str) -> dict[str, Any]:
    return next(w for w in r["weeks"] if w["week"] == name)


def report(**kw: Any) -> dict[str, Any]:
    args: dict[str, Any] = {"decisions": [], "states": [], "runs": [], "flow": None, "days": None}
    args.update(kw)
    return value.report(
        args.pop("decisions"), args.pop("states"), args.pop("runs"), args.pop("flow"), args.pop("days"), now=NOW, **args
    )


def test_v01_eight_iso_weeks_oldest_first_ending_with_the_current_one() -> None:
    r = report()
    assert [w["week"] for w in r["weeks"]] == [f"2026-W{n}" for n in range(44, 52)]
    assert week(r, "2026-W51")["current"] is True and week(r, "2026-W50")["current"] is False
    assert week(r, "2026-W51")["from"] == "2026-12-14" and week(r, "2026-W51")["to"] == "2026-12-20"


def test_v02_no_data_is_none_with_a_zero_basis_never_zero_percent() -> None:
    w = week(report(), "2026-W50")
    for key in ("autonomy", "intervention", "drafts_unedited", "not_met", "needs_human"):
        assert w[key] == {"value": None, "basis": 0}, key


def test_v03_m1_autonomy_share_of_decisions_taken_by_automation() -> None:
    decisions = [
        decision("DEC-1", "2026-12-08", automation={"level": 2}, decision_type="flag.stage_advance"),
        decision("DEC-2", "2026-12-09", decision_type="gate.b1"),
        decision("DEC-3", "2026-12-10", decision_type="gate.b1"),
        decision("DEC-4", "2026-12-11", automation={"level": 1}, decision_type="flag.stage_advance"),
    ]
    r = report(decisions=decisions)
    assert week(r, "2026-W50")["autonomy"] == {"value": 0.5, "basis": 4}
    by_type = {t["decision_type"]: t for t in r["by_type"]}
    assert by_type["flag.stage_advance"] == {
        "decision_type": "flag.stage_advance",
        "decisions": 2,
        "automated": 2,
        "autonomy": 1.0,
    }
    assert by_type["gate.b1"]["autonomy"] == 0.0


def test_v04_m2_intervention_counts_automated_decisions_a_human_superseded() -> None:
    decisions = [
        decision("DEC-1", "2026-12-08", automation={"level": 2}, status="superseded", superseded_by="DEC-5"),
        decision("DEC-2", "2026-12-08", automation={"level": 2}, status="superseded", superseded_by="DEC-6"),
        decision("DEC-3", "2026-12-09", automation={"level": 2}),
        decision("DEC-5", "2026-12-10"),  # człowiek
        decision("DEC-6", "2026-12-10", automation={"level": 2}),  # automat zastąpił automat: nie interwencja
    ]
    assert week(report(decisions=decisions), "2026-W50")["intervention"] == {"value": 0.25, "basis": 4}


def test_v05_m3_unedited_ai_drafts_only_where_draft_edited_is_known() -> None:
    decisions = [
        decision("DEC-1", "2026-12-08", drafted_by="ai", draft_edited=False),
        decision("DEC-2", "2026-12-08", drafted_by="ai", draft_edited=False),
        decision("DEC-3", "2026-12-08", drafted_by="ai", draft_edited=True),
        decision("DEC-4", "2026-12-08", drafted_by="ai"),  # nieznane: poza podstawą
        decision("DEC-5", "2026-12-08", drafted_by="human", draft_edited=False),
    ]
    assert week(report(decisions=decisions), "2026-W50")["drafts_unedited"] == {"value": 0.67, "basis": 3}


def test_v06_project_filter_keeps_only_that_project_decisions() -> None:
    decisions = [
        decision("DEC-1", "2026-12-08", automation={"level": 2}, project="shop"),
        decision("DEC-2", "2026-12-08", project="billing"),
    ]
    r = report(decisions=decisions, project="shop")
    assert week(r, "2026-W50")["autonomy"] == {"value": 1.0, "basis": 1}
    assert r["project"] == "shop"


def test_v07_m4_not_met_among_known_outcomes_with_unknown_apart() -> None:
    states = [
        change("CHG-1", [reviewed("2026-12-08T10:00:00Z", "met")]),
        change("CHG-2", [reviewed("2026-12-09T10:00:00Z", "not_met")]),
        change("CHG-3", [reviewed("2026-12-10T10:00:00Z", "unknown")]),
        change("CHG-4", [reviewed("2026-12-01T10:00:00Z", "not_met")]),  # W49
    ]
    w = week(report(states=states), "2026-W50")
    assert w["not_met"] == {"value": 0.5, "basis": 2}
    assert w["outcome_unknown"] == 1


def test_v08_m5_pr_handed_to_a_human_and_the_ai_verdicts() -> None:
    runs = [
        run(
            "r1",
            finished_at="2026-12-08T10:00:00Z",
            review={"url": "u1", "status": "needs_human", "ai_verdict": "needs_attention"},
        ),
        run(
            "r2", finished_at="2026-12-09T10:00:00Z", review={"url": "u2", "status": "green", "ai_verdict": "approved"}
        ),
        run(
            "r3", finished_at="2026-12-09T11:00:00Z", review={"url": "u3", "status": "merged", "ai_verdict": "approved"}
        ),
        run("r4", finished_at="2026-12-09T12:00:00Z"),  # bez PR: poza podstawą
    ]
    w = week(report(runs=runs), "2026-W50")
    assert w["needs_human"] == {"value": 0.33, "basis": 3}
    assert w["ai_verdicts"] == {"approved": 2, "needs_attention": 1}


def test_v09_m6_cost_per_change_in_the_week_its_last_run_finished() -> None:
    runs = [
        run("r1", change="CHG-1", cost_usd=1.5, finished_at="2026-12-01T10:00:00Z"),
        run("r2", change="CHG-1", cost_usd=2.5, finished_at="2026-12-08T10:00:00Z"),  # CHG-1: 4.0 w W50
        run("r3", change="CHG-2", cost_usd=1.0, finished_at="2026-12-09T10:00:00Z"),
        run("r4", change="CHG-3", cost_usd=3.0, finished_at="2026-12-10T10:00:00Z"),
        run("r5", cost_usd=0.75, finished_at="2026-12-10T11:00:00Z"),  # bez zmiany: osobno
        run("r6", change="CHG-4", cost_usd=9.0, status="running"),  # niezakończony: pominięty
    ]
    w = week(report(runs=runs), "2026-W50")
    assert w["cost_per_change"] == {"value": 3.0, "basis": 3}
    assert w["cost_without_change"] == 0.75
    assert week(report(runs=runs), "2026-W49")["cost_per_change"] == {"value": None, "basis": 0}


def test_v10_m7_flow_days_median_by_week_of_first_prod() -> None:
    flow = {
        "items": [
            {"key": "A", "firstProdAt": "2026-12-08T10:00:00.000Z", "flowDays": 2.0},
            {"key": "B", "firstProdAt": "2026-12-09T10:00:00.000Z", "flowDays": 6.0},
            {"key": "C", "firstProdAt": "2026-12-10T10:00:00.000Z", "flowDays": 4.0},
        ],
        "changes": [],
    }
    r = report(flow=flow)
    assert week(r, "2026-W50")["flow_days"] == {"value": 4.0, "basis": 3}
    assert r["shipscope"] == {"on": True, "error": None}


def test_v11_m8_cfr_as_in_g7_and_none_without_shipscope() -> None:
    days = [{"date": "2026-12-08", "deployments": 3, "failedDeployments": 1, "rollbacks": 1}]
    assert week(report(days=days, flow={"items": [], "changes": []}), "2026-W50")["cfr"] == {"value": 0.5, "basis": 4}
    r = report(shipscope_error="ShipScope odpowiedział 401 na metryki PROD")
    w = week(r, "2026-W50")
    assert w["cfr"] is None and w["flow_days"] is None
    assert r["shipscope"] == {"on": False, "error": "ShipScope odpowiedział 401 na metryki PROD"}


def test_v12_m9_changes_in_several_repos_against_changes_in_one() -> None:
    runs = []
    for n in range(1, 6):  # pięć zmian w jednym repo, każda 1 USD, jedna oddana człowiekowi
        status = "needs_human" if n == 1 else "green"
        runs.append(
            run(
                f"a{n}",
                change=f"CHG-{n}",
                repo="dbqm45/pdi",
                cost_usd=1.0,
                finished_at="2026-12-08T10:00:00Z",
                review={"url": f"u{n}", "status": status},
            )
        )
    runs += [  # jedna zmiana w dwóch repo
        run("b1", change="CHG-9", repo="dbqm45/pdi", cost_usd=2.0, finished_at="2026-12-09T10:00:00Z"),
        run(
            "b2",
            change="CHG-9",
            repo="dbqm45/tf",
            cost_usd=3.0,
            finished_at="2026-12-09T11:00:00Z",
            review={"url": "u9", "status": "needs_human"},
        ),
    ]
    states = [
        change("CHG-9", [reviewed("2026-12-10T10:00:00Z", "not_met")]),
        change("CHG-2", [reviewed("2026-12-10T10:00:00Z", "met")]),
    ]
    m9 = report(runs=runs, states=states)["multi_repo"]
    assert m9["single"] == {
        "changes": 5,
        "enough": True,
        "not_met": {"value": 0.0, "basis": 1},
        "needs_human": {"value": 0.2, "basis": 5},
        "median_cost_usd": 1.0,
    }
    assert m9["multi"] == {
        "changes": 1,
        "enough": False,
        "not_met": {"value": 1.0, "basis": 1},
        "needs_human": {"value": 1.0, "basis": 1},
        "median_cost_usd": 5.0,
    }
    assert m9["share"] == {"value": 0.17, "basis": 6}


def test_v13_runs_and_decisions_outside_the_eight_weeks_are_left_out() -> None:
    decisions = [decision("DEC-1", "2026-09-01", automation={"level": 2})]
    runs = [run("r1", change="CHG-1", repo="x/y", cost_usd=1.0, finished_at="2026-09-01T10:00:00Z")]
    r = report(decisions=decisions, runs=runs)
    assert all(w["autonomy"]["basis"] == 0 for w in r["weeks"])
    assert r["multi_repo"]["share"] == {"value": None, "basis": 0}
    assert r["by_type"] == []


def test_v14_the_window_matches_the_shipscope_query() -> None:
    assert value.window(NOW) == ("2026-10-26", "2026-12-20")
