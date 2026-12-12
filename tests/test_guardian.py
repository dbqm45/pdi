"""Strażnik założeń, krok 1: parowanie sygnałów z decyzjami i kolejka (docs/plan-straznik-zalozen.md §1 p. 1)."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from pdi import guardian, service_catalog
from pdi.inbox import Inbox
from pdi.problems import ProblemStore
from pdi.registry import Registry

Draft = Callable[..., dict[str, Any]]
CONTRACT_DIR = Path(__file__).resolve().parent.parent / "contract"
CATALOG = json.loads((CONTRACT_DIR / "examples" / "service-catalog.json").read_text(encoding="utf-8"))

LOAD_BEARING = {
    "statement": "Ruch z płatności kartą to mniej niż 5% zamówień",
    "load_bearing": True,
    "invalidated_if": "udział płatności kartą przekroczy 5% zamówień",
}
SIDE_NOTE = {"statement": "Zespół wsparcia ma czas na ręczne zwroty", "load_bearing": False, "invalidated_if": "x"}


def decision(decision_id: str = "DEC-1", **fields: Any) -> dict[str, Any]:
    """Wpis rejestru w kształcie, w jakim zwraca go `Registry.decisions()`."""
    base: dict[str, Any] = {
        "id": decision_id,
        "status": "recorded",
        "statement": "Płatność kartą zostaje bez ponawiania.",
        "decided_at": "2026-11-12",
        "assumptions": [LOAD_BEARING],
    }
    return {**base, **fields}


def metric_signal(**fields: Any) -> dict[str, Any]:
    return guardian.signal_from_event(metric_event(**fields)) or {}


def metric_event(event_id: str = "evt-metric-1", **payload: Any) -> dict[str, Any]:
    return {
        "id": event_id,
        "type": "metric.breached",
        "occurred_at": "2026-12-12T08:00:00Z",
        "source": "tf",
        "contract_version": "0.38.0",
        "payload": {"metric": "card_payment_share", "value": 12.0, "threshold": 5.0, "window": "7d", **payload},
    }


def quality_event(event_id: str = "evt-tests-1", outcome: str = "failed", **payload: Any) -> dict[str, Any]:
    return {
        "id": event_id,
        "type": "tests.completed",
        "occurred_at": "2026-12-12T08:00:00Z",
        "source": "di-quality",
        "contract_version": "0.38.0",
        "payload": {
            "execution_id": f"exec-{event_id}",
            "outcome": outcome,
            "counts": {"total": 24, "passed": 22, "failed": 2, "skipped": 0, "errored": 0},
            "subject": {"repo": "ck-global/charging-app", "commit": "4f2c9e1a7b3d", "environment": "qa"},
            "scope": "full",
            "started_at": "2026-12-12T07:58:00Z",
            "finished_at": "2026-12-12T08:00:00Z",
            "fingerprint": "sha256:" + "3" * 64,
            "failures": [{"test": "checkout.retry", "classification": "assertion", "message": "Spinner stayed."}],
            **payload,
        },
    }


def problem(**fields: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "PRB-7",
        "kind": "problem",
        "category": "bug",
        "title": "Karta wygasa w trakcie zamówienia",
        "who": "Klienci z kartą kończącą ważność",
        "cannot": "Dokończyć zamówienia",
        "impact": "Porzucone koszyki",
        "reported_at": "2026-12-12",
        "status": "new",
        "project": "sklep",
        "reporter": "operator-1",
        "channel": "form",
    }
    return {**base, **fields}


def ids(found: list[dict[str, Any]]) -> list[str]:
    return [c["decision"] for c in found]


# --- sygnały ---


def test_g01_metric_breach_becomes_a_signal_with_its_text() -> None:
    signal = guardian.signal_from_event(metric_event(service="checkout", change="CHG-12", diagnosis="Nowy bank."))

    assert signal is not None
    assert signal["id"] == "evt-metric-1" and signal["type"] == "metric.breached" and signal["source"] == "tf"
    assert signal["change"] == "CHG-12" and signal["services"] == ["checkout"]
    assert signal["metric"] == "card_payment_share"
    assert "card_payment_share" in signal["text"] and "12.0" in signal["text"] and "Nowy bank." in signal["text"]


def test_g02_only_tests_that_did_not_pass_are_signals() -> None:
    assert guardian.signal_from_event(quality_event(outcome="passed")) is None
    for outcome in ("failed", "error"):
        signal = guardian.signal_from_event(quality_event(outcome=outcome, change="CHG-12"))
        assert signal is not None and signal["change"] == "CHG-12"
        assert signal["repos"] == ["ck-global/charging-app"]
        assert outcome in signal["text"] and "Spinner stayed." in signal["text"]


def test_g02a_counts_without_optional_fields_still_make_a_signal() -> None:
    event = quality_event(counts={"total": 3, "passed": 2, "failed": 1})

    signal = guardian.signal_from_event(event)
    assert signal is not None and "1 nie przeszło, z 3" in signal["text"]


def test_g03_other_events_are_not_signals() -> None:
    assert guardian.signal_from_event({**metric_event(), "type": "run.started"}) is None


def test_g04_a_problem_report_is_a_signal_with_its_project() -> None:
    signal = guardian.signal_from_problem(problem())

    assert signal["id"] == "PRB-7" and signal["type"] == "problem" and signal["project"] == "sklep"
    assert signal["change"] is None
    assert "Karta wygasa" in signal["text"] and "Porzucone koszyki" in signal["text"]


# --- kandydaci ---


def test_g10_same_change_links_a_decision() -> None:
    found = guardian.candidates(
        metric_signal(change="CHG-12", metric="other"),
        [decision(links={"chg": "CHG-12"}), decision("DEC-2", links={"chg": "CHG-99"})],
    )

    assert ids(found) == ["DEC-1"] and found[0]["via"] == ["change"]
    assert found[0]["assumptions"] == [
        {"statement": LOAD_BEARING["statement"], "invalidated_if": LOAD_BEARING["invalidated_if"]}
    ]


def test_g11_named_service_links_dependencies_and_components_without_case() -> None:
    found = guardian.candidates(
        metric_signal(service="Checkout", metric="other"),
        [
            decision("DEC-1", dependencies=["checkout"]),
            decision("DEC-2", applies_to={"components": ["CHECKOUT"]}),
            decision("DEC-3", dependencies=["billing"]),
        ],
    )

    assert ids(found) == ["DEC-2", "DEC-1"]  # ta sama siła powiązania: nowsze ID pierwsze przy tej samej dacie
    assert all(c["via"] == ["service:checkout"] for c in found)


def test_g12_repo_of_the_signal_maps_to_services_through_the_catalog() -> None:
    signal = guardian.signal_from_event(quality_event()) or {}

    found = guardian.candidates(signal, [decision(dependencies=["charging-app"])], catalog=CATALOG)
    assert ids(found) == ["DEC-1"] and found[0]["via"] == ["service:charging-app"]
    assert guardian.candidates(signal, [decision(dependencies=["charging-app"])], catalog=None) == []


def test_g13_metric_links_by_success_metric_or_by_name_in_a_load_bearing_assumption() -> None:
    by_name = {**LOAD_BEARING, "invalidated_if": "card_payment_share przekroczy 5%"}
    found = guardian.candidates(
        metric_signal(),
        [
            decision("DEC-1", success_metric={"metric": "Card_Payment_Share", "target": "< 5%"}),
            decision("DEC-2", assumptions=[by_name]),
            decision("DEC-3", assumptions=[{**SIDE_NOTE, "invalidated_if": "card_payment_share > 5%"}, LOAD_BEARING]),
            decision("DEC-4", assumptions=[{**LOAD_BEARING, "invalidated_if": "my_card_payment_share_v2 > 5%"}]),
        ],
    )

    # DEC-3: nazwa tylko w założeniu nienośnym; DEC-4: nazwa jako część innego słowa
    assert ids(found) == ["DEC-2", "DEC-1"] and all(c["via"] == ["metric"] for c in found)


def test_g14_signal_paths_link_by_applies_to() -> None:
    signal = {**metric_signal(metric="other"), "paths": ["services/auth/token.py"]}

    found = guardian.candidates(signal, [decision(applies_to={"paths": ["services/auth/**"]})])
    assert ids(found) == ["DEC-1"] and found[0]["via"] == ["path:services/auth/token.py"]


def test_g15_project_links_only_problem_reports() -> None:
    decisions = [decision(project="sklep"), decision("DEC-2", project="inny")]

    found = guardian.candidates(guardian.signal_from_problem(problem()), decisions)
    assert ids(found) == ["DEC-1"] and found[0]["via"] == ["project"]
    assert guardian.candidates({**metric_signal(metric="other"), "project": "sklep"}, decisions) == []


def test_g16_only_decisions_in_force_with_a_load_bearing_assumption_are_candidates() -> None:
    linked = {"links": {"chg": "CHG-12"}}
    found = guardian.candidates(
        metric_signal(change="CHG-12", metric="other"),
        [
            decision("DEC-1", **linked),
            decision("DEC-2", status="superseded", **linked),
            decision("DEC-3", assumptions=[SIDE_NOTE], **linked),
            decision("DEC-4", **linked, assumptions=[]),
            {k: v for k, v in decision("DEC-5", **linked).items() if k != "assumptions"},
        ],
    )

    assert ids(found) == ["DEC-1"]


def test_g17_strongest_link_first_and_every_link_named() -> None:
    found = guardian.candidates(
        metric_signal(change="CHG-12", service="checkout"),
        [
            decision("DEC-1", success_metric={"metric": "card_payment_share", "target": "< 5%"}),
            decision("DEC-2", dependencies=["checkout"], decided_at="2026-12-01"),
            decision("DEC-3", links={"chg": "CHG-12"}, dependencies=["checkout"]),
            decision("DEC-4", dependencies=["checkout"], decided_at="2026-10-01"),
        ],
    )

    assert ids(found) == ["DEC-3", "DEC-2", "DEC-4", "DEC-1"]
    assert found[0]["via"] == ["change", "service:checkout"]


def test_g18_no_link_means_no_candidates_and_the_list_is_capped() -> None:
    assert guardian.candidates(metric_signal(metric="other"), [decision(dependencies=["checkout"])]) == []

    many = [decision(f"DEC-{n}", links={"chg": "CHG-12"}) for n in range(1, 30)]
    found = guardian.candidates(metric_signal(change="CHG-12"), many)
    assert len(found) == guardian.MAX_CANDIDATES


# --- kolejka i przyjęcie sygnałów ---


@pytest.fixture
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Registry:
    monkeypatch.delenv(service_catalog.ENV_PATH, raising=False)
    return Registry(tmp_path / "registry")


def record(registry: Registry, make_draft: Draft, **fields: Any) -> str:
    return str(registry.record(make_draft(assumptions=[LOAD_BEARING], **fields))["id"])


def queued(registry: Registry) -> list[dict[str, Any]]:
    return guardian.pending(registry)


def test_g20_watch_queues_a_signal_with_candidates_once(registry: Registry, make_draft: Draft) -> None:
    dec = record(registry, make_draft, links={"chg": "CHG-12"})
    signal = metric_signal(change="CHG-12")

    path = guardian.watch(registry, signal)
    assert path is not None and path.parent == registry.root / "guardian" / "pending"
    [entry] = queued(registry)
    assert entry["signal"] == signal and [c["decision"] for c in entry["candidates"]] == [dec]
    assert entry["queued_at"]

    assert guardian.watch(registry, signal) is None  # ten sam sygnał drugi raz
    assert len(queued(registry)) == 1


def test_g21_a_signal_without_candidates_is_not_queued(registry: Registry, make_draft: Draft) -> None:
    record(registry, make_draft, links={"chg": "CHG-99"})

    path = guardian.watch(registry, metric_signal(change="CHG-12"))
    assert path == registry.root / guardian.LOG_FILE, "only a log line, counted in the measures (step 6)"
    assert queued(registry) == []
    assert guardian.read_log(registry)[0]["route"] == "no_candidates"


def test_g22_queue_file_name_is_safe_for_any_signal_id(registry: Registry, make_draft: Draft) -> None:
    record(registry, make_draft, links={"chg": "CHG-12"})

    path = guardian.watch(registry, {**metric_signal(change="CHG-12"), "id": "../evt/slack 1.0"})
    assert path is not None and path.parent == registry.root / "guardian" / "pending"
    assert "/" not in path.name and not path.name.startswith(".")


def test_g23_change_repos_from_tf_runs_reach_services(registry: Registry, make_draft: Draft) -> None:
    (registry.root).mkdir(parents=True, exist_ok=True)
    (registry.root / service_catalog.CATALOG_FILE).write_text(yaml.safe_dump(CATALOG), encoding="utf-8")
    inbox = Inbox(registry)
    inbox.receive(
        {
            "id": "evt-run-1",
            "type": "run.started",
            "occurred_at": "2026-12-06T09:00:00Z",
            "source": "tf",
            "contract_version": "0.33.0",
            "payload": {
                "run": "run-1",
                "change": "CHG-12",
                "phase": "delivery",
                "trigger": "manual",
                "repo": "ck-global/charging-app",
                "started_by": {"name": "Ola", "kind": "human"},
            },
        }
    )
    dec = record(registry, make_draft, dependencies=["charging-app"])

    assert guardian.watch(registry, metric_signal(change="CHG-13", metric="other")) == registry.root / guardian.LOG_FILE
    assert guardian.watch(registry, metric_signal(change="CHG-12", metric="other")) is not None
    [entry] = queued(registry)
    assert entry["candidates"][0]["decision"] == dec and entry["candidates"][0]["via"] == ["service:charging-app"]


def test_g24_a_broken_catalog_does_not_stop_the_guardian(registry: Registry, make_draft: Draft) -> None:
    registry.root.mkdir(parents=True, exist_ok=True)
    (registry.root / service_catalog.CATALOG_FILE).write_text("services: [nie: ok", encoding="utf-8")
    record(registry, make_draft, links={"chg": "CHG-12"})

    assert guardian.watch(registry, metric_signal(change="CHG-12")) is not None


def test_g30_metric_breach_received_by_the_inbox_is_queued(registry: Registry, make_draft: Draft) -> None:
    record(registry, make_draft, links={"chg": "CHG-12"})

    answer = Inbox(registry).receive(metric_event(change="CHG-12"))

    assert answer["status"] == "created"  # pozycja „nowy problem do triażu” jak dotąd
    [entry] = queued(registry)
    assert entry["signal"]["id"] == "evt-metric-1"
    assert Inbox(registry).receive(metric_event(change="CHG-12"))["status"] == "duplicate"
    assert len(queued(registry)) == 1


def test_g31_failed_tests_received_by_the_inbox_are_queued_passed_are_not(
    registry: Registry, make_draft: Draft
) -> None:
    record(registry, make_draft, links={"chg": "CHG-12"})
    inbox = Inbox(registry)

    inbox.receive(quality_event("evt-ok", outcome="passed", change="CHG-12"))
    assert queued(registry) == []

    inbox.receive(quality_event("evt-bad", change="CHG-12"))
    assert [e["signal"]["id"] for e in queued(registry)] == ["evt-bad"]


def test_g32_a_new_problem_report_is_queued(registry: Registry, make_draft: Draft) -> None:
    dec = record(registry, make_draft, project="sklep")
    draft = {k: v for k, v in problem().items() if k not in ("id", "reported_at", "status")}

    saved = ProblemStore(registry).record(draft)

    [entry] = queued(registry)
    assert entry["signal"]["id"] == saved["id"] and entry["candidates"][0]["decision"] == dec


def test_g33_queue_is_committed_with_the_signal(registry: Registry, make_draft: Draft) -> None:
    import subprocess

    registry.root.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(registry.root)], check=True)
    for key, value in (("user.email", "t@example.com"), ("user.name", "t")):
        subprocess.run(["git", "-C", str(registry.root), "config", key, value], check=True)
    record(registry, make_draft, links={"chg": "CHG-12"})

    Inbox(registry).receive(metric_event(change="CHG-12"))

    status = subprocess.run(
        ["git", "-C", str(registry.root), "status", "--porcelain"], capture_output=True, text=True, check=True
    )
    assert status.stdout == ""


# --- sprawdzenie propozycji modelu (krok 2, plan §1 p. 3 i §2) ---

NUMERIC = {
    "statement": "Koszt paczki to 11,80 zł",
    "load_bearing": True,
    "invalidated_if": "koszt paczki wzrośnie powyżej 12 zł",
}


def entry_for(signal: dict[str, Any], *decisions: dict[str, Any]) -> dict[str, Any]:
    return {"signal": signal, "candidates": guardian.candidates(signal, decisions), "queued_at": "2026-12-12T08:00:00Z"}


def proposal(**fields: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "decision": "DEC-1",
        "assumption": LOAD_BEARING["statement"],
        "signal_source": "evt-metric-1",
        "signal": "Udział płatności kartą wzrósł do 12%.",
        "quote": "card_payment_share: 12.0 wobec progu 5.0",
        "attention_level": 3,
        "reasoning": "Warunek mówi o 5%, metryka pokazuje 12%.",
    }
    return {**base, **fields}


def check(prop: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    dec = kwargs.pop("decision", decision(links={"chg": "CHG-12"}))
    signal = kwargs.pop("signal", metric_signal(change="CHG-12"))
    entry = kwargs.pop("entry", entry_for(signal, dec))
    return guardian.check_proposal(prop, entry=entry, decision=dec, **kwargs)


def refusal(prop: dict[str, Any], **kwargs: Any) -> str:
    with pytest.raises(guardian.ProposalRefused) as e:
        check(prop, **kwargs)
    return str(e.value)


def test_g40_a_good_proposal_goes_to_the_inbox_with_the_full_assumption() -> None:
    checked = check(proposal())

    assert checked["route"] == "inbox" and checked["attention_level"] == 3
    assert checked["assumption"] == {
        "statement": LOAD_BEARING["statement"],
        "invalidated_if": LOAD_BEARING["invalidated_if"],
    }
    assert checked["decision"] == "DEC-1" and checked["signal_source"] == "evt-metric-1"
    assert checked["signal_text"] == metric_signal(change="CHG-12")["text"]
    assert checked["notes"] == []


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("decision", "", "decision"),
        ("assumption", " ", "assumption"),
        ("signal", "", "signal"),
        ("signal", "x" * 301, "signal"),
        ("reasoning", "", "reasoning"),
        ("attention_level", 4, "attention_level"),
        ("attention_level", "3", "attention_level"),
        ("attention_level", True, "attention_level"),
        ("quote", "12.0", "za krótki"),
    ],
)
def test_g41_missing_or_wrong_fields_are_refused(field: str, value: Any, reason: str) -> None:
    assert reason in refusal(proposal(**{field: value}))


def test_g42_signal_must_be_in_the_queue_and_the_decision_its_candidate() -> None:
    assert "kolejce" in refusal(proposal(), entry=None)
    other = decision("DEC-2", links={"chg": "CHG-12"})
    assert "kandydat" in refusal(
        proposal(decision="DEC-2"), decision=other, entry=entry_for(metric_signal(change="CHG-12"), decision())
    )
    assert "evt-metric-1" in refusal(proposal(signal_source="evt-other"))


def test_g43_decision_must_still_be_in_force() -> None:
    gone = decision(links={"chg": "CHG-12"}, status="superseded", superseded_by="DEC-9")
    entry = entry_for(metric_signal(change="CHG-12"), decision(links={"chg": "CHG-12"}))

    assert "DEC-9" in refusal(proposal(), decision=gone, entry=entry)


def test_g44_assumption_must_exist_verbatim_and_be_load_bearing() -> None:
    dec = decision(links={"chg": "CHG-12"}, assumptions=[LOAD_BEARING, SIDE_NOTE])

    assert "nie ma" in refusal(proposal(assumption="Ruch z kart to mniej niż 5%"), decision=dec)
    assert "nośne" in refusal(proposal(assumption=SIDE_NOTE["statement"]), decision=dec)
    # białe znaki i cudzysłowy bez znaczenia, jak w cytatach A5
    spaced = "  Ruch z płatności   kartą to mniej niż 5% zamówień "
    assert check(proposal(assumption=spaced), decision=dec)["assumption"]["statement"] == LOAD_BEARING["statement"]


def test_g45_quote_must_be_in_the_signal_text() -> None:
    assert "nie ma w treści sygnału" in refusal(proposal(quote="udział kart wzrósł dwukrotnie"))


def test_g46_level_decides_the_route() -> None:
    assert check(proposal(attention_level=2))["route"] == "inbox"
    assert check(proposal(attention_level=1))["route"] == "digest"
    assert check(proposal(attention_level=0))["route"] == "log"


def test_g47_an_open_pair_takes_the_signal_as_more_evidence() -> None:
    pair = ("DEC-1", LOAD_BEARING["statement"])

    checked = check(proposal(), open_pairs={pair: "guardian-DEC-1-abc"})
    assert checked["route"] == "attach" and checked["attach_to"] == "guardian-DEC-1-abc"


def test_g48_small_deviation_from_the_assumed_number_is_at_most_level_1() -> None:
    dec = decision(links={"chg": "CHG-12"}, assumptions=[NUMERIC])
    signal = {**metric_signal(change="CHG-12"), "text": "Nowy cennik przewoźnika: 12,50 zł za paczkę."}
    kwargs = {"decision": dec, "entry": entry_for(signal, dec)}
    base = proposal(assumption=NUMERIC["statement"], quote="12,50 zł za paczkę")

    small = check({**base, "deviation": {"assumed": 11.8, "observed": 12.5}}, **kwargs)  # +5,9%
    assert small["attention_level"] == 1 and small["route"] == "digest"
    assert small["deviation"]["ratio"] == pytest.approx(0.0593, abs=1e-3)
    assert any("20%" in n for n in small["notes"])

    signal = {**signal, "text": "Nowy cennik przewoźnika: 14,90 zł za paczkę."}
    big = check(
        {**base, "quote": "14,90 zł za paczkę", "deviation": {"assumed": 11.8, "observed": 14.9}},
        decision=dec,
        entry=entry_for(signal, dec),
    )
    assert big["attention_level"] == 3 and big["route"] == "inbox"


def test_g49_deviation_numbers_must_come_from_the_assumption_and_the_signal() -> None:
    dec = decision(links={"chg": "CHG-12"}, assumptions=[NUMERIC])
    signal = {**metric_signal(change="CHG-12"), "text": "Nowy cennik przewoźnika: 14,90 zł za paczkę."}
    kwargs = {"decision": dec, "entry": entry_for(signal, dec)}
    base = proposal(assumption=NUMERIC["statement"], quote="14,90 zł za paczkę")

    assert "założeni" in refusal({**base, "deviation": {"assumed": 10, "observed": 14.9}}, **kwargs)
    assert "sygnał" in refusal({**base, "deviation": {"assumed": 11.8, "observed": 15}}, **kwargs)
    assert "deviation" in refusal({**base, "deviation": {"assumed": "11,8"}}, **kwargs)
    # 12 z warunku invalidated_if też jest liczbą z założenia
    assert check({**base, "deviation": {"assumed": 12, "observed": 14.9}}, **kwargs)["route"] == "inbox"


def test_g50_weekly_budget_sends_the_rest_to_the_digest() -> None:
    within = check(proposal(), recent_for_decider=guardian.WEEKLY_BUDGET - 1)
    assert within["route"] == "inbox"

    over = check(proposal(), recent_for_decider=guardian.WEEKLY_BUDGET)
    assert over["route"] == "digest" and over["attention_level"] == 3
    assert any("budżet" in n for n in over["notes"])
    # poziom 1 nie liczy się do budżetu i nie dostaje dopisku
    assert check(proposal(attention_level=1), recent_for_decider=99)["notes"] == []


def test_g51_values_from_the_plan_are_the_start_values() -> None:
    assert guardian.DEVIATION_THRESHOLD == 0.20 and guardian.WEEKLY_BUDGET == 3  # DM9
