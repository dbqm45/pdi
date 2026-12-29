"""AN9 krok 1 (docs/plan-an9-analiza-bledow.md): próbka przebiegów, plik rundy, notatki i kategorie."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from pdi import run_review
from pdi.registry import Registry
from pdi.run_review import AlreadyPrepared, InvalidRound, RoundClosed, RoundNotFound, RunReviewStore

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
MONTH = "2026-12"


def run(change: str | None, *, at: str = "2026-12-10T10:00:00Z", **extra: Any) -> dict[str, Any]:
    r: dict[str, Any] = {"run": f"r-{change}-{at}", "status": "done", "started_at": at, "finished_at": at}
    if change:
        r["change"] = change
    r.update(extra)
    return r


def state(change: str, history: list[dict[str, Any]]) -> dict[str, Any]:
    return {"change": change, "status": "open", "approved": {}, "waiting": [], "history": history}


def decided(outcome: str, at: str = "2026-12-05T09:00:00Z", gate: str = "B2") -> dict[str, Any]:
    return {"at": at, "what": "gate.decided", "gate": gate, "outcome": outcome, "decision": "DEC-1"}


def reviewed(outcome: str, at: str) -> dict[str, Any]:
    return {"at": at, "what": "impact.reviewed", "decision": "DEC-2", "outcome": outcome}


def store(tmp_path: Path) -> RunReviewStore:
    return RunReviewStore(Registry(tmp_path / "registry", clock=lambda: NOW))


# --- fakty ---


def test_facts_count_only_this_months_signals_and_leave_out_runs_without_a_change() -> None:
    runs = [
        run("CHG-1", cost_usd=1.5, repo="acme/api"),
        run("CHG-1", cost_usd=0.5, repo="acme/web", status="failed"),
        run("CHG-2", at="2026-11-30T10:00:00Z", cost_usd=9.0),  # poprzedni miesiąc
        run(None, cost_usd=5.0),  # sesja bez zmiany
        run("CHG-3", review={"status": "needs_human", "ai_verdict": "changes"}),
    ]
    states = [
        state("CHG-1", [decided("changes_requested"), decided("rejected", at="2026-11-02T09:00:00Z")]),
        state("CHG-4", [reviewed("not_met", "2026-10-01T09:00:00Z"), reviewed("not_met", "2026-12-03T09:00:00Z")]),
        state("CHG-5", [reviewed("not_met", "2026-12-01T09:00:00Z"), reviewed("met", "2026-11-03T09:00:00Z")]),
        state("CHG-6", [decided("approved", at="2026-11-02T09:00:00Z")]),  # nic w tym miesiącu
    ]
    incidents = [
        {"id": "INC-1", "change": "CHG-7", "opened_at": "2026-12-12T08:00:00Z"},
        {"id": "INC-2", "change": "CHG-1", "opened_at": "2026-11-12T08:00:00Z"},  # poprzedni miesiąc
    ]

    found = run_review.facts(MONTH, states, runs, incidents)

    assert sorted(found) == ["CHG-1", "CHG-3", "CHG-4", "CHG-5", "CHG-7"]
    assert found["CHG-1"] == {"gate_stops": 1, "not_met": 0, "incidents": 0, "failed_runs": 1, "cost_usd": 2.0,
                              "repos": ["acme/api", "acme/web"],
                              "stopped_gates": [{"gate": "B2", "asked": None}]}  # fmt: skip
    assert found["CHG-3"]["failed_runs"] == 1
    assert found["CHG-4"]["not_met"] == 2
    assert found["CHG-5"]["not_met"] == 1  # ostatnia ocena not_met w tym miesiącu, ale tylko jedna
    assert found["CHG-7"]["incidents"] == 1  # incydent po wydaniu czyni zmianę aktywną


def test_facts_reject_a_month_that_is_not_a_month() -> None:
    with pytest.raises(InvalidRound):
        run_review.facts("2026-13", [], [])


# --- próbka ---


def blank(**signals: Any) -> dict[str, Any]:
    f: dict[str, Any] = {"gate_stops": 0, "not_met": 0, "incidents": 0, "failed_runs": 0, "cost_usd": 0.0, "repos": []}
    f.update(signals)
    return f


def test_sample_takes_each_reason_up_to_its_limit_then_two_random_changes() -> None:
    found = {f"CHG-{n}": blank(gate_stops=n) for n in range(1, 5)}  # cztery zatrzymane, limit 3
    found |= {f"CHG-{n}": blank() for n in range(10, 16)}  # sześć spokojnych

    picked = run_review.sample(MONTH, found)

    assert [(p["change"], p["reasons"]) for p in picked[:3]] == [
        ("CHG-4", ["gate_stopped"]),
        ("CHG-3", ["gate_stopped"]),
        ("CHG-2", ["gate_stopped"]),
    ]  # trzy najmocniejsze; CHG-1 spełnia powód, ale wypadł poza limit
    lucky = picked[3:]
    assert len(lucky) == run_review.RANDOM_COUNT and all(p["reasons"][-1] == "random" for p in lucky)
    assert all(p["reasons"] == ["gate_stopped", "random"] for p in lucky if p["change"] == "CHG-1")
    assert all(p["note"] is None for p in picked)


def test_sample_is_the_same_for_the_same_month() -> None:
    found = {f"CHG-{n}": blank() for n in range(1, 30)}
    assert run_review.sample(MONTH, found) == run_review.sample(MONTH, dict(reversed(found.items())))


def test_sample_records_every_reason_a_change_meets_and_caps_signals_at_eight() -> None:
    found = {
        "CHG-1": blank(gate_stops=2, not_met=3, incidents=1, failed_runs=1, cost_usd=50.0),
        "CHG-2": blank(cost_usd=40.0),
        "CHG-3": blank(cost_usd=1.0),  # trzeci koszt: nie „wśród najdroższych”
    }
    found |= {f"CHG-{n}": blank(gate_stops=1) for n in range(10, 13)}
    found |= {f"CHG-{n}": blank(not_met=2) for n in range(20, 23)}
    found |= {f"CHG-{n}": blank(incidents=1) for n in range(30, 33)}
    found |= {f"CHG-{n}": blank(failed_runs=1) for n in range(40, 43)}

    picked = run_review.sample(MONTH, found)
    signals = [p for p in picked if "random" not in p["reasons"]]

    first = picked[0]
    assert first["change"] == "CHG-1"
    assert first["reasons"] == ["gate_stopped", "not_met_rounds", "incident", "failed_run", "top_cost"]
    assert len(signals) <= run_review.SIGNAL_LIMIT
    assert len(picked) <= run_review.SIGNAL_LIMIT + run_review.RANDOM_COUNT
    cost3 = next((p for p in picked if p["change"] == "CHG-3"), None)
    assert cost3 is None or cost3["reasons"] == ["random"]
    assert len({p["change"] for p in picked}) == len(picked)


def test_sample_of_a_quiet_month_is_empty() -> None:
    assert run_review.sample(MONTH, {}) == []


# --- runda w rejestrze ---


def test_prepare_writes_the_round_once_without_people(tmp_path: Path) -> None:
    s = store(tmp_path)
    runs = [run("CHG-1", started_by="a.kowalska", cost_usd=2.0, repo="acme/api")]
    states = [state("CHG-2", [decided("rejected")])]

    record, warning = s.prepare(MONTH, states, runs)

    assert warning is None
    text = (tmp_path / "registry" / "run-review" / "2026-12.yaml").read_text(encoding="utf-8")
    assert "kowalska" not in text and "started_by" not in text
    assert yaml.safe_load(text) == record
    assert record["month"] == MONTH and record["seed"] == "run-review-2026-12" and record["closed_at"] is None
    assert record["prepared_at"] == "2026-12-21T12:00:00Z"
    assert {c["change"] for c in record["changes"]} == {"CHG-1", "CHG-2"}
    with pytest.raises(AlreadyPrepared):
        s.prepare(MONTH, states, runs)
    assert s.all() == [record]


def test_prepare_refuses_a_month_that_has_not_started_and_keeps_an_empty_month(tmp_path: Path) -> None:
    s = store(tmp_path)
    with pytest.raises(InvalidRound):
        s.prepare("2027-01", [], [])
    record, _ = s.prepare("2026-11", [], [])
    assert record["changes"] == []
    assert s.get("2026-11") == record


def test_prepare_commits_the_round_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = store(tmp_path)
    calls: list[tuple[list[Path], str]] = []
    monkeypatch.setattr(Registry, "commit", lambda self, paths, message: calls.append((paths, message)) or "boom")

    _, warning = s.prepare(MONTH, [], [run("CHG-1")])

    assert warning == "boom"
    assert calls == [([tmp_path / "registry" / "run-review" / "2026-12.yaml"], "przegląd przebiegów: próbka 2026-12")]


def test_notes_are_saved_corrected_and_refused_after_closing(tmp_path: Path) -> None:
    s = store(tmp_path)
    s.prepare(MONTH, [], [run("CHG-1"), run("CHG-2")])

    record, _ = s.save_note(MONTH, "CHG-1", {"what": "  Plan   missed the migration ", "first_step": "plan",
                                             "category": "Missing  Migration", "fix": ""})  # fmt: skip
    note = next(c for c in record["changes"] if c["change"] == "CHG-1")["note"]
    assert note == {"what": "Plan missed the migration", "first_step": "plan", "category": "missing migration",
                    "at": "2026-12-21T12:00:00Z"}  # fmt: skip

    record, _ = s.save_note(MONTH, "CHG-1", {"first_step": "None"})
    assert next(c for c in record["changes"] if c["change"] == "CHG-1")["note"]["first_step"] == "none"

    with pytest.raises(InvalidRound):
        s.save_note(MONTH, "CHG-9", {"first_step": "none"})
    s.close(MONTH)
    with pytest.raises(RoundClosed):
        s.save_note(MONTH, "CHG-2", {"first_step": "none"})
    with pytest.raises(RoundClosed):
        s.close(MONTH)
    with pytest.raises(RoundNotFound):
        s.save_note("2026-11", "CHG-1", {"first_step": "none"})


@pytest.mark.parametrize(
    ("note", "field"),
    [
        ({}, "first_step"),
        ({"first_step": "build"}, "what"),
        ({"first_step": "build", "what": "Tests were skipped"}, "category"),
        ({"first_step": "build", "what": "x" * 1001, "category": "c"}, "what"),
        ({"first_step": "build", "what": "w", "category": "c" * 61}, "category"),
    ],
)
def test_a_note_needs_a_step_and_when_something_broke_what_and_a_category(note: dict[str, Any], field: str) -> None:
    with pytest.raises(InvalidRound, match=f"^{field}:"):
        run_review.check_note(note)


# --- kategorie ---


def item(change: str, repos: list[str], note: dict[str, Any] | None) -> dict[str, Any]:
    return {"change": change, "reasons": ["random"], "facts": blank(repos=repos), "note": note}


ROUNDS = [
    {"month": "2026-12", "changes": [
        item("CHG-5", ["acme/web"], {"what": "w", "first_step": "build", "category": "flaky test", "fix": "retry"}),
        item("CHG-6", ["acme/api"], {"what": "w", "first_step": "plan", "category": "missing migration"}),
        item("CHG-7", [], {"first_step": "none", "what": "", "category": ""}),
        item("CHG-8", ["acme/api"], None),
    ]},
    {"month": "2026-11", "changes": [
        item("CHG-1", ["acme/api"], {"what": "w", "first_step": "build", "category": "flaky test"}),
        item("CHG-2", ["acme/api"], {"what": "w", "first_step": "build", "category": "flaky test"}),
    ]},
]  # fmt: skip


def test_categories_count_notes_rounds_and_teams() -> None:
    cats = run_review.categories(ROUNDS)

    assert [c["category"] for c in cats] == ["flaky test", "missing migration"]
    flaky = cats[0]
    assert flaky["notes"] == 3 and flaky["rounds"] == 2
    assert flaky["repos"] == ["acme/api", "acme/web"] and flaky["across_teams"] is True
    assert flaky["fixes"] == ["retry"]
    assert {"month": "2026-11", "change": "CHG-1"} in flaky["changes"]
    assert cats[1]["across_teams"] is False


def test_suggestions_and_summary() -> None:
    assert run_review.suggestions(ROUNDS) == ["flaky test", "missing migration"]
    assert run_review.summary(ROUNDS) == {"rounds": 2, "changes": 6, "notes": 5, "categories": 2, "across_teams": 1,
                                          "missed_questions": 0}  # fmt: skip


# --- krok 3: do fabryki i odczyt ---


def test_run_urls_keep_only_https_links_per_change_without_repeats() -> None:
    runs = [
        run("CHG-5", url="https://ci.example/r/1"),
        run("CHG-5", url="https://ci.example/r/1"),
        run("CHG-5", url="http://ci.example/r/2"),
        run("CHG-6", url="https://ci.example/r/3"),
        run(None, url="https://ci.example/r/4"),
    ]
    assert run_review.run_urls(runs) == {"CHG-5": ["https://ci.example/r/1"], "CHG-6": ["https://ci.example/r/3"]}


def test_factory_draft_describes_the_category_with_its_changes_and_no_note_authors() -> None:
    draft = run_review.factory_problem_draft(
        ROUNDS, "flaky test", reporter="Ola Test", run_urls={"CHG-5": ["https://ci.example/r/5"]}
    )

    assert draft["channel"] == "postmortem" and draft["kind"] == "problem"
    assert draft["title"] == "Powtarzający się błąd przebiegów agentów: flaky test"
    assert "acme/api, acme/web" in draft["who"] and "w kilku zespołach" in draft["impact"]
    assert draft["impact"].startswith("3 notatek w 2 rundach")
    assert draft["proposed_solution"] == "retry" and draft["source_url"] == "https://ci.example/r/5"
    marker, *changes = draft["evidence"]
    assert marker["text"] == run_review.factory_marker("flaky test")
    assert [e["text"].split(" ", 1)[0] for e in changes] == ["CHG-5", "CHG-1", "CHG-2"]
    assert changes[0] == {"text": "CHG-5 (2026-12), krok build: w", "epistemic_status": "observation",
                          "source_url": "https://ci.example/r/5"}  # fmt: skip


@pytest.mark.parametrize(("category", "message"), [("missing migration", "no fix yet"), ("unknown", "No notes")])
def test_factory_draft_needs_a_category_with_a_fix(category: str, message: str) -> None:
    with pytest.raises(InvalidRound, match=message):
        run_review.factory_problem_draft(ROUNDS, category, reporter="Ola Test")


def test_factory_problem_is_found_by_its_marker() -> None:
    problems = [
        {"id": "PRB-3", "evidence": [{"text": "something else", "epistemic_status": "observation"}]},
        {"id": "PRB-4", "evidence": [{"text": run_review.factory_marker("flaky test"), "epistemic_status": "x"}]},
    ]
    assert run_review.factory_problem(problems, "flaky test") == "PRB-4"
    assert run_review.factory_problem(problems, "missing migration") is None
    assert run_review.factory_reports(problems, ROUNDS) == {"flaky test": "PRB-4"}


def test_report_for_agents_lists_rounds_notes_and_categories_with_their_report() -> None:
    problems = [{"id": "PRB-4", "evidence": [{"text": run_review.factory_marker("flaky test")}]}]
    rounds = [{**r, "changes": list(r["changes"]), "prepared_at": "2026-12-01T09:00:00Z", "closed_at": None}
              for r in ROUNDS]  # fmt: skip
    noted = rounds[0]["changes"][0]
    rounds[0]["changes"][0] = {**noted, "note": {**noted["note"], "at": "2026-12-02T09:00:00Z"}}  # „at” nie wychodzi

    full = run_review.report(rounds, problems)
    one = run_review.report(rounds, problems, "2026-11")

    assert full["summary"]["notes"] == 5 and [r["month"] for r in full["rounds"]] == ["2026-12", "2026-11"]
    first = full["rounds"][0]["changes"][0]
    assert first["note"] == {"what": "w", "first_step": "build", "category": "flaky test", "fix": "retry"}
    assert full["rounds"][0]["changes"][3]["note"] is None
    assert [(c["category"], c["factory_problem"]) for c in full["categories"]] == [
        ("flaky test", "PRB-4"), ("missing migration", None)]  # fmt: skip
    assert [r["month"] for r in one["rounds"]] == ["2026-11"] and len(one["categories"]) == 2
    with pytest.raises(InvalidRound):
        run_review.report(rounds, problems, "2026-13")


# --- AN10 krok 2: brakujące pytania na bramkach ---


def gate_item(change: str, gate: str, questions: list[str]) -> dict[str, Any]:
    return {"id": f"evt-{change}-{gate}", "kind": "gate", "change": change, "gate": gate, "questions": questions}


def test_facts_say_whether_the_stopped_gate_was_asked_with_questions() -> None:
    states = [
        state("CHG-1", [decided("changes_requested", gate="B2"), decided("rejected", gate="B3")]),
        state("CHG-2", [decided("approved", gate="B2")]),
    ]
    items = [gate_item("CHG-1", "B2", []), gate_item("CHG-1", "B3", ["Which tenant first?"]),
             {"kind": "value", "change": "CHG-1", "gate": "B2", "questions": ["x"]}]  # fmt: skip

    found = run_review.facts(MONTH, states, [], gate_items=items)

    assert found["CHG-1"]["stopped_gates"] == [{"gate": "B2", "asked": False}, {"gate": "B3", "asked": True}]
    assert found["CHG-2"]["stopped_gates"] == []


@pytest.mark.parametrize(
    ("facts", "gates"),
    [
        pytest.param({"stopped_gates": [{"gate": "B2", "asked": False}]}, ["B2"], id="bez-pytan"),
        pytest.param({"stopped_gates": [{"gate": "B2", "asked": True}]}, [], id="z-pytaniami"),
        pytest.param({"stopped_gates": [{"gate": "B2", "asked": None}]}, ["B2"], id="prosby-nie-ma"),
        pytest.param({"gate_stops": 1}, [run_review.UNKNOWN_GATE], id="runda-sprzed-an10"),
        pytest.param({"not_met": 2, "stopped_gates": []}, [run_review.IMPACT_REVIEW], id="dwa-not-met"),
        pytest.param({"not_met": 1, "stopped_gates": []}, [], id="jeden-not-met"),
    ],
)
def test_missed_question_gates(facts: dict[str, Any], gates: list[str]) -> None:
    assert run_review.missed_question_gates({"change": "CHG-1", "facts": blank(**facts)}) == gates


def test_missed_question_note_only_where_the_agent_could_have_asked(tmp_path: Path) -> None:
    s = store(tmp_path)
    states = [state("CHG-1", [decided("changes_requested")]), state("CHG-2", [decided("changes_requested")])]
    s.prepare(MONTH, states, [run("CHG-1", repo="acme/api")],
              gate_items=[gate_item("CHG-1", "B2", []), gate_item("CHG-2", "B2", ["Ask?"])])  # fmt: skip
    broke = {"what": "Picked the tenant alone", "first_step": "design", "category": "scope guess"}

    record, _ = s.save_note(MONTH, "CHG-1", {**broke, "missed_question": "1"})
    assert next(c for c in record["changes"] if c["change"] == "CHG-1")["note"]["missed_question"] is True
    with pytest.raises(InvalidRound, match="^missed_question:"):
        s.save_note(MONTH, "CHG-2", {**broke, "missed_question": "1"})  # prośba miała pytania
    with pytest.raises(InvalidRound, match="only when something went wrong"):
        s.save_note(MONTH, "CHG-1", {"first_step": "none", "missed_question": "1"})
    record, _ = s.save_note(MONTH, "CHG-2", broke)  # bez zaznaczenia notatka jest zwykła
    assert "missed_question" not in next(c for c in record["changes"] if c["change"] == "CHG-2")["note"]


MISSED = [
    {"month": "2026-12", "changes": [
        {"change": "CHG-1", "facts": blank(repos=["acme/api"], stopped_gates=[{"gate": "B2", "asked": False}]),
         "note": {"what": "w", "first_step": "design", "category": "scope guess", "fix": "ask about tenants",
                  "missed_question": True}},
        {"change": "CHG-2", "facts": blank(repos=["acme/api", "acme/web"], not_met=2,
                                           stopped_gates=[{"gate": "B2", "asked": False}]),
         "note": {"what": "w", "first_step": "design", "category": "scope guess", "missed_question": True}},
        {"change": "CHG-3", "facts": blank(repos=["acme/web"], stopped_gates=[{"gate": "B3", "asked": False}]),
         "note": {"what": "w", "first_step": "plan", "category": "scope guess"}},
    ]},
]  # fmt: skip


def test_missed_questions_count_per_gate_and_repository_never_people() -> None:
    found = run_review.missed_questions(MISSED)

    assert [(m["gate"], m["repo"], m["count"]) for m in found] == [
        ("B2", "acme/api", 2),
        ("B2", "acme/web", 1),
        ("impact review", "acme/api", 1),
        ("impact review", "acme/web", 1),
    ]
    assert found[0]["changes"] == [{"month": "2026-12", "change": "CHG-1"}, {"month": "2026-12", "change": "CHG-2"}]
    assert run_review.summary(MISSED)["missed_questions"] == 2
    report = run_review.report(MISSED, [])
    assert report["missed_questions"] == found
    assert report["rounds"][0]["changes"][0]["note"]["missed_question"] is True


def test_factory_draft_names_the_missing_question() -> None:
    draft = run_review.factory_problem_draft(MISSED, "scope guess", reporter="pdi")

    assert draft["proposed_solution"] == "ask about tenants\nDodać pytanie do prośby o bramkę: B2, impact review"
    assert "brakujące pytanie na bramce B2" in draft["evidence"][1]["text"]
    assert "brakujące" not in draft["evidence"][3]["text"]


def test_rounds_without_missed_questions_read_as_before() -> None:
    assert run_review.missed_questions(ROUNDS) == []
    assert run_review.factory_problem_draft(ROUNDS, "flaky test", reporter="x")["proposed_solution"] == "retry"
