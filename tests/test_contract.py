import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from pdi import contract

EXAMPLES = sorted((contract.CONTRACT_DIR / "examples").glob("*.json"))
EVENT_TYPES = [
    "problem.accepted",
    "gate.requested",
    "gate.decided",
    "readiness.changed",
    "feature.released",
    "metric.breached",
    "decision.basis_invalidated",
    "release.stage_changed",
    "decision.proposed",
    "decision.auto_applied",
    "decision.vetoed",
    "run.progress",
    "decision.recorded",
    "run.started",
    "run.finished",
]


def example(name: str) -> dict[str, Any]:
    data = json.loads((contract.CONTRACT_DIR / "examples" / f"{name}.json").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def schema_for(path: Path) -> str:
    if path.stem.startswith("event-"):
        return "event"
    # Warianty jednego schematu: `release-plan.json` i `release-plan-ai.json` oba do `release_plan`.
    if path.stem.startswith("release-plan"):
        return "release_plan"
    return path.stem.replace("-", "_")


@pytest.mark.parametrize("name", contract.SCHEMA_NAMES)
def test_schema_is_valid_json_schema_2020_12(name: str) -> None:
    Draft202012Validator.check_schema(contract.load(name))


def test_settings_define_version_key_pattern_and_default_prefixes() -> None:
    settings = contract.settings()

    assert settings["version"] == contract.CONTRACT_VERSION == "0.48.0"
    assert settings["prefixes"] == {"problem": "PRB", "change": "CHG", "task": "TSK", "decision": "DEC"}
    assert settings["key_pattern"] == "^[A-Z][A-Z0-9]+-[0-9]+$"


def test_every_schema_and_event_type_has_an_example() -> None:
    names = {schema_for(p) for p in EXAMPLES if not p.stem.startswith("event-")}
    stems = {p.stem for p in EXAMPLES}

    assert set(contract.SCHEMA_NAMES) - {"event"} == names
    assert {"story", "release_plan", "autonomy", "triage_recommendation"} <= set(contract.SCHEMA_NAMES)
    assert {f"event-{t}" for t in EVENT_TYPES} <= stems


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_examples_are_valid(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))

    assert contract.errors(schema_for(path), data) == []


def test_event_examples_carry_current_contract_version() -> None:
    for t in EVENT_TYPES:
        assert example(f"event-{t}")["contract_version"] == contract.CONTRACT_VERSION


def test_unknown_schema_name_is_reported() -> None:
    with pytest.raises(KeyError, match="nie ma schematu"):
        contract.load("invoice")


# --- zgłoszenie (PRB) ---


@pytest.mark.parametrize(
    "patch",
    [
        pytest.param({"status": "rejected"}, id="odrzucone-bez-powodu"),
        pytest.param({"status": "rejected", "rejection_reason": "bo-tak"}, id="powod-spoza-listy"),
        pytest.param({"status": "parked"}, id="odlozone-bez-progu"),
        pytest.param({"status": "duplicate"}, id="duplikat-bez-oryginalu"),
        pytest.param({"status": "accepted"}, id="przyjete-bez-zmiany"),
        pytest.param({"status": "needs-triage"}, id="stan-tf-zamiast-pdi"),
        pytest.param({"id": "prb-12"}, id="klucz-malymi-literami"),
        pytest.param({"channel": "fax"}, id="kanal-spoza-listy"),
    ],
)
def test_invalid_problems_are_rejected(patch: dict[str, Any]) -> None:
    base = {**{k: v for k, v in example("problem").items() if k not in {"change", "triage_decision"}}, "status": "new"}
    assert contract.errors("problem", base) == []  # każdy przypadek psuje dokładnie jedną rzecz

    assert contract.errors("problem", {**base, **patch}) != []


@pytest.mark.parametrize(
    "patch",
    [
        pytest.param({"status": "rejected", "rejection_reason": "out_of_strategy"}, id="odrzucone"),
        pytest.param({"status": "parked", "return_when": "3 nowe zgłoszenia albo incydent"}, id="odlozone"),
        pytest.param({"status": "duplicate", "duplicate_of": "PRB-7"}, id="duplikat"),
        pytest.param({"status": "clarifying"}, id="doprecyzowanie"),
    ],
)
def test_problem_states_with_required_details_are_valid(patch: dict[str, Any]) -> None:
    base = {k: v for k, v in example("problem").items() if k not in {"change", "status"}}

    assert contract.errors("problem", {**base, **patch}) == []


# --- artefakt zmiany (CHG) ---


def test_change_header_may_carry_the_report_date_of_its_source() -> None:
    assert contract.errors("change", {**example("change"), "source_reported_at": "2026-10-20"}) == []


def test_change_header_is_flat_yaml_compatible_with_tf() -> None:
    header = example("change")

    assert all(
        isinstance(v, str | int) or (isinstance(v, list) and all(isinstance(i, str) for i in v))
        for v in header.values()
    )


@pytest.mark.parametrize(
    "patch",
    [
        pytest.param({"artifact": "spec"}, id="artefakt-spoza-listy"),
        pytest.param({"change": "chg12"}, id="zmiana-z-kluczem-niepoprawnym"),
        pytest.param({"status": "approved"}, id="status-spoza-tf"),
        pytest.param({"version": 0}, id="wersja-od-1"),
        pytest.param({"tasks": [{"id": "TSK-1"}]}, id="zagniezdzone-obiekty"),
        pytest.param({"source_reported_at": "wczoraj"}, id="data-zgloszenia-nie-data"),
    ],
)
def test_invalid_change_headers_are_rejected(patch: dict[str, Any]) -> None:
    assert contract.errors("change", {**example("change"), **patch}) != []


def test_change_header_requires_change_id() -> None:
    header = {k: v for k, v in example("change").items() if k != "change"}

    assert any("change" in e for e in contract.errors("change", header))


# --- cięcie (TSK) ---


def test_task_requires_parent_change() -> None:
    task = {k: v for k, v in example("task").items() if k != "parent"}

    assert any("parent" in e for e in contract.errors("task", task))


# --- zdarzenia ---


def test_event_type_outside_list_is_rejected() -> None:
    assert contract.errors("event", {**example("event-gate.decided"), "type": "gate.closed"}) != []


@pytest.mark.parametrize("event_type", EVENT_TYPES)
def test_event_payload_must_match_its_type(event_type: str) -> None:
    other = "metric.breached" if event_type != "metric.breached" else "gate.decided"
    mismatched = {**example(f"event-{event_type}"), "payload": example(f"event-{other}")["payload"]}

    assert contract.errors("event", mismatched) != []


def test_event_requires_contract_version_and_utc_timestamp() -> None:
    event = example("event-feature.released")

    assert contract.errors("event", {k: v for k, v in event.items() if k != "contract_version"}) != []
    assert contract.errors("event", {**event, "occurred_at": "2026-10-23 10:00"}) != []


def test_basis_invalidated_attention_level_is_0_to_3() -> None:
    event = example("event-decision.basis_invalidated")

    assert contract.errors("event", {**event, "payload": {**event["payload"], "attention_level": 4}}) != []


# --- decyzja: wspólny wzorzec klucza ---


def test_decision_schema_uses_shared_key_pattern() -> None:
    assert contract.load("decision")["properties"]["id"]["pattern"] == contract.settings()["key_pattern"]


# --- kontrakt 0.4.0: historyjka (story) ---


def story_with_scenario(scenario: dict[str, Any]) -> dict[str, Any]:
    return {**example("story"), "scenarios": [scenario]}


@pytest.mark.parametrize(
    "scenario",
    [
        pytest.param({"id": "AC-1", "format": "gwt", "given": ["x"], "when": "y"}, id="gwt-bez-then"),
        pytest.param({"id": "AC-1", "format": "gwt", "then": ["z"]}, id="gwt-bez-when"),
        pytest.param({"id": "AC-1", "format": "ears", "when": "y"}, id="ears-bez-then"),
        pytest.param({"id": "AC-1", "format": "free"}, id="wolny-tekst-bez-tresci"),
        pytest.param({"id": "1", "format": "free", "text": "x"}, id="id-nie-ac"),
        pytest.param({"id": "AC-1", "format": "bdd", "text": "x"}, id="format-spoza-listy"),
    ],
)
def test_invalid_story_scenarios_are_rejected(scenario: dict[str, Any]) -> None:
    assert contract.errors("story", story_with_scenario(scenario)) != []


@pytest.mark.parametrize(
    "scenario",
    [
        pytest.param({"id": "AC-2", "format": "gwt", "when": "y", "then": ["z"]}, id="gwt-bez-given"),
        pytest.param({"id": "AC-2", "format": "ears", "then": ["the system shall log out"]}, id="ears-wszechobecne"),
        pytest.param({"id": "AC-2", "format": "free", "text": "Klient widzi potwierdzenie."}, id="wolny-tekst"),
    ],
)
def test_valid_story_scenarios(scenario: dict[str, Any]) -> None:
    assert contract.errors("story", story_with_scenario(scenario)) == []


def test_story_requires_actor_and_capability() -> None:
    for field in ("actor", "capability"):
        story = {k: v for k, v in example("story").items() if k != field}
        assert any(field in e for e in contract.errors("story", story))


# --- kontrakt 0.4.0: plan wydania ---


@pytest.mark.parametrize(
    "patch",
    [
        pytest.param({"releases": [{"id": "MVP", "tasks": ["TSK-1"]}]}, id="linia-nie-rn"),
        pytest.param({"change": "chg12"}, id="zly-klucz-zmiany"),
        pytest.param({"flags": [{"key": "x", "remove_by": "31.12.2026"}]}, id="data-usuniecia-nie-iso"),
        pytest.param({"flags": [{"key": "x", "rollout": [{"stage": "10%", "min_days": -1}]}]}, id="ujemne-dni"),
        pytest.param({"mvp": {"release": "R1", "metric": {"name": "x"}}}, id="metryka-bez-celu"),
    ],
)
def test_invalid_release_plans_are_rejected(patch: dict[str, Any]) -> None:
    assert contract.errors("release_plan", {**example("release-plan"), **patch}) != []


def test_release_plan_requires_change_and_releases() -> None:
    for field in ("change", "releases"):
        plan = {k: v for k, v in example("release-plan").items() if k != field}
        assert any(field in e for e in contract.errors("release_plan", plan))


def test_flag_without_rollout_plan_is_valid_schema_but_rule_material() -> None:
    plan = {**example("release-plan"), "flags": [{"key": "payment-retry"}]}

    assert contract.errors("release_plan", plan) == []  # brak etapów wykrywa REL-007, nie schemat


# --- kontrakt 0.4.0: nowe pola cięcia i zdarzeń ---


@pytest.mark.parametrize(
    "patch",
    [
        pytest.param({"kind": "layer"}, id="rodzaj-spoza-listy"),
        pytest.param({"release": "MVP"}, id="linia-nie-rn"),
        pytest.param({"unblocks": ["tsk-1"]}, id="zly-klucz-odblokowania"),
        pytest.param({"skeleton": "tak"}, id="szkielet-nie-bool"),
    ],
)
def test_invalid_task_extensions_are_rejected(patch: dict[str, Any]) -> None:
    assert contract.errors("task", {**example("task"), **patch}) != []


def test_task_extensions_are_optional_and_valid() -> None:
    task = {
        **example("task"),
        "kind": "slice",
        "release": "R1",
        "flag": "payment-retry",
        "unblocks": [],
        "skeleton": True,
    }

    assert contract.errors("task", task) == []


def test_feature_released_may_name_release_line() -> None:
    event = example("event-feature.released")
    with_line = {**event, "payload": {**event["payload"], "release": "R1"}}

    assert contract.errors("event", with_line) == []
    assert contract.errors("event", {**event, "payload": {**event["payload"], "release": "MVP"}}) != []


def test_stage_changed_rollout_is_percent() -> None:
    event = example("event-release.stage_changed")

    assert contract.errors("event", {**event, "payload": {**event["payload"], "rollout": 120}}) != []


def test_conventions_hold_defaults_for_undecided_choices() -> None:
    conventions = contract.settings()["conventions"]

    assert conventions["acceptance_criteria"]["default_format"] == "gwt"
    assert conventions["jira"]["release_line"] == {"mode": "label", "prefix": "release:"}
    assert conventions["repo"]["release_plan_file"] == "release.yaml"


# --- kontrakt 0.5.0: poziomy autonomii (A0, decyzje DA1 i DA2) ---

PROTECTED = [
    "triage",
    "scope.r1",
    "release.go",
    "outcome.assessment",
    "review.sensitive",
    "migration",
    "incident.response",
    "policy.gates",
]
CANDIDATES = [
    "finding.auto_close",
    "ac.format_rewrite",
    "flag.stage_advance",
    "flag.removal_pr",
    "dependency.update",
    "review.light",
]


def test_autonomy_defaults_follow_da2() -> None:
    autonomy = contract.settings()["autonomy"]

    assert autonomy["default_level"] == 3
    assert autonomy["lower_when"] == {"last_decisions": 30, "min_unedited_share": 0.95}
    assert autonomy["raise_when"] == {"max_edited_share": 0.10}
    assert autonomy["protected_types"] == PROTECTED
    assert [t["decision_type"] for t in autonomy["decision_types"]] == CANDIDATES + PROTECTED
    assert all(t["default_level"] == 3 for t in autonomy["decision_types"])


def test_catalog_types_match_decision_type_pattern() -> None:
    pattern = contract.load("decision")["properties"]["decision_type"]["pattern"]
    for t in contract.settings()["autonomy"]["decision_types"]:
        assert contract.errors("decision", {**example("decision"), "decision_type": t["decision_type"]}) == [], pattern


def test_protected_types_in_policy_schema_match_catalog() -> None:
    schema = contract.load("autonomy")
    rule = schema["$defs"]["entry"]["allOf"][0]

    assert rule["if"]["properties"]["decision_type"]["enum"] == contract.settings()["autonomy"]["protected_types"]


def policy_with(entry: dict[str, Any]) -> dict[str, Any]:
    return {**example("autonomy"), "policy": [entry]}


@pytest.mark.parametrize("decision_type", PROTECTED)
def test_protected_type_cannot_be_lowered(decision_type: str) -> None:
    assert (
        contract.errors("autonomy", policy_with({"decision_type": decision_type, "level": 2, "veto_window": "PT4H"}))
        != []
    )
    assert contract.errors("autonomy", policy_with({"decision_type": decision_type, "level": 3})) == []


@pytest.mark.parametrize(
    "entry",
    [
        pytest.param({"decision_type": "flag.stage_advance", "level": 2}, id="poziom-2-bez-okna-weta"),
        pytest.param({"decision_type": "flag.stage_advance", "level": 4}, id="poziom-spoza-0-3"),
        pytest.param({"decision_type": "Flag Stage", "level": 3}, id="typ-nie-klucz"),
        pytest.param({"decision_type": "flag.stage_advance", "level": 2, "veto_window": "4h"}, id="okno-nie-iso-8601"),
        pytest.param(
            {
                "decision_type": "review.light",
                "level": 3,
                "lower_when": {"last_decisions": 30, "min_unedited_share": 1.5},
            },
            id="udzial-ponad-1",
        ),
    ],
)
def test_invalid_policy_entries_are_rejected(entry: dict[str, Any]) -> None:
    assert contract.errors("autonomy", policy_with(entry)) != []


@pytest.mark.parametrize(
    "patch",
    [
        pytest.param({"automation": {"level": 3}}, id="poziom-3-to-czlowiek-nie-automat"),
        pytest.param({"automation": {"level": 2, "rule": "x"}}, id="poziom-2-bez-veto-until"),
        pytest.param({"drafted_by": "human", "draft_edited": True}, id="draft-edited-bez-szkicu-ai"),
        pytest.param({"decision_type": "Flag.Stage"}, id="typ-z-wielkimi-literami"),
        pytest.param({"source": {"kind": "teams"}}, id="zrodlo-spoza-listy"),
    ],
)
def test_invalid_decision_autonomy_fields_are_rejected(patch: dict[str, Any]) -> None:
    assert contract.errors("decision", {**example("decision"), **patch}) != []


@pytest.mark.parametrize(
    "patch",
    [
        pytest.param(
            {"decision_type": "flag.stage_advance", "automation": {"level": 1, "rule": "kryteria wyjścia spełnione"}},
            id="automat-z-logiem",
        ),
        pytest.param(
            {"automation": {"level": 2, "rule": "x", "veto_until": "2026-10-27T10:00:00Z", "vetoed_by": "dbqm45"}},
            id="zawetowane",
        ),
        pytest.param({"drafted_by": "ai", "draft_edited": False}, id="szkic-ai-bez-zmian"),
        pytest.param({"source": {"kind": "console"}}, id="zrodlo-konsola"),
    ],
)
def test_valid_decision_autonomy_fields(patch: dict[str, Any]) -> None:
    assert contract.errors("decision", {**example("decision"), **patch}) == []


def test_decision_without_autonomy_fields_stays_valid() -> None:
    plain = {k: v for k, v in example("decision").items() if k not in {"decision_type", "automation", "draft_edited"}}

    assert contract.errors("decision", plain) == []


def test_proposed_level_2_requires_veto_until() -> None:
    event = example("event-decision.proposed")
    payload = {k: v for k, v in event["payload"].items() if k != "veto_until"}

    assert contract.errors("event", {**event, "payload": {**payload, "level": 2}}) != []
    assert contract.errors("event", {**event, "payload": {**payload, "level": 3}}) == []


def test_auto_applied_cannot_be_level_3() -> None:
    event = example("event-decision.auto_applied")

    assert contract.errors("event", {**event, "payload": {**event["payload"], "level": 3}}) != []


def test_run_progress_status_and_cost() -> None:
    event = example("event-run.progress")

    assert contract.errors("event", {**event, "payload": {**event["payload"], "status": "paused"}}) != []
    assert contract.errors("event", {**event, "payload": {**event["payload"], "cost_usd": -1}}) != []


def test_events_from_contract_0_4_0_are_still_valid() -> None:
    for t in EVENT_TYPES[:8]:  # typy istniejące w 0.4.0
        assert contract.errors("event", {**example(f"event-{t}"), "contract_version": "0.4.0"}) == []


def test_events_from_contract_0_5_0_are_still_valid() -> None:
    for t in EVENT_TYPES[:12]:  # typy istniejące w 0.5.0 i 0.6.0
        assert contract.errors("event", {**example(f"event-{t}"), "contract_version": "0.5.0"}) == []


def test_schema_titles_carry_current_contract_version() -> None:
    for name in contract.SCHEMA_NAMES:
        # Tytuły w di-contract: „… (kontrakt suity 0.15.1)”; liczy się bieżąca wersja na końcu.
        assert contract.load(name)["title"].endswith(f" {contract.CONTRACT_VERSION})")


# --- kontrakt 0.6.0: rekomendacja triażu (F3; schemat przeniesiony z tf) ---

# Tabela „Stany zgłoszenia i mapowanie na tf” z contract/README.md.
TF_STATE = {
    "clarifying": {"needs-info"},
    "accepted": {"ready-for-agent", "ready-for-human"},
    "rejected": {"wontfix"},
    "parked": {"needs-triage"},
    "duplicate": {"wontfix"},
}
REC_BASE = {"problem": "PRB-34", "contract_version": "0.6.0", "rationale": "uzasadnienie", "drafted_by": "ai"}
REC_VALID = {
    "clarifying": {"tf_state": "needs-info", "questions": ["Ile ładowarek naraz?"]},
    "accepted": {"tf_state": "ready-for-agent", "brief": "operacja zbiorcza", "executor": "agent"},
    "rejected": {"tf_state": "wontfix", "rejection_reason": "works_as_designed"},
    "parked": {"tf_state": "needs-triage", "tf_labels": ["deferred"], "return_when": "3 nowe zgłoszenia"},
    "duplicate": {"tf_state": "wontfix", "duplicate_of": "PRB-7"},
}


def recommendation(status: str, **patch: Any) -> dict[str, Any]:
    return {**REC_BASE, "recommended_status": status, **REC_VALID[status], **patch}


def enum(name: str, *path: str) -> list[str]:
    node: Any = contract.load(name)["properties"]
    for key in path:
        node = node[key]
    values: list[str] = node["enum"]
    return values


@pytest.mark.parametrize("status", list(REC_VALID))
def test_recommendation_for_each_status_is_valid(status: str) -> None:
    assert contract.errors("triage_recommendation", recommendation(status)) == []


@pytest.mark.parametrize(
    ("status", "patch", "drop"),
    [
        pytest.param("clarifying", {}, "questions", id="doprecyzowanie-bez-pytan"),
        pytest.param("clarifying", {"tf_state": "needs-triage"}, None, id="doprecyzowanie-zly-stan-tf"),
        pytest.param("accepted", {}, "brief", id="przyjete-bez-briefu"),
        pytest.param("accepted", {}, "executor", id="przyjete-bez-wykonawcy"),
        pytest.param("accepted", {"executor": "robot"}, None, id="wykonawca-spoza-listy"),
        pytest.param("accepted", {"executor": "human"}, None, id="czlowiek-a-stan-tf-dla-agenta"),
        pytest.param("rejected", {}, "rejection_reason", id="odrzucone-bez-powodu"),
        pytest.param("rejected", {"rejection_reason": "bo-tak"}, None, id="powod-spoza-listy"),
        pytest.param("rejected", {"rejection_reason": "out_of_scope_recorded"}, None, id="poza-zakresem-bez-pliku"),
        pytest.param("rejected", {"tf_state": "needs-info"}, None, id="odrzucone-zly-stan-tf"),
        pytest.param("parked", {}, "return_when", id="odlozone-bez-progu"),
        pytest.param("duplicate", {}, "duplicate_of", id="duplikat-bez-oryginalu"),
        pytest.param("duplicate", {"duplicate_of": "prb-7"}, None, id="duplikat-zly-klucz"),
        pytest.param("accepted", {"recommended_status": "new"}, None, id="stan-wejscia"),
        pytest.param("accepted", {"tf_state": "approved"}, None, id="stan-tf-spoza-listy"),
        pytest.param("accepted", {"change": "CHG-12"}, None, id="zmiane-tworzy-pdi"),
        pytest.param(
            "accepted", {"evidence": [{"text": "x", "epistemic_status": "guess"}]}, None, id="zly-status-dowodu"
        ),
    ],
)
def test_invalid_recommendations_are_rejected(status: str, patch: dict[str, Any], drop: str | None) -> None:
    rec = {k: v for k, v in recommendation(status, **patch).items() if k != drop}

    assert contract.errors("triage_recommendation", rec) != []


def test_human_executor_maps_to_ready_for_human() -> None:
    rec = recommendation("accepted", executor="human", tf_state="ready-for-human")

    assert contract.errors("triage_recommendation", rec) == []


def test_out_of_scope_rejection_names_the_recorded_file() -> None:
    rec = recommendation(
        "rejected", rejection_reason="out_of_scope_recorded", out_of_scope_file=".out-of-scope/bulk.md"
    )

    assert contract.errors("triage_recommendation", rec) == []


def test_recommendation_uses_problem_states_and_lists() -> None:
    rec_states = set(enum("triage_recommendation", "recommended_status"))

    assert rec_states == set(enum("problem", "status")) - {"new", "ready_for_triage"} == set(TF_STATE)
    assert enum("triage_recommendation", "rejection_reason") == enum("problem", "rejection_reason")
    assert enum("triage_recommendation", "category") == enum("problem", "category")
    assert enum("triage_recommendation", "evidence", "items", "properties", "epistemic_status") == enum(
        "problem", "evidence", "items", "properties", "epistemic_status"
    )
    assert set(enum("triage_recommendation", "tf_state")) == set().union(*TF_STATE.values())


@pytest.mark.parametrize("status", list(TF_STATE))
def test_tf_state_follows_mapping_table(status: str) -> None:
    for tf_state in enum("triage_recommendation", "tf_state"):
        patch = {"executor": "human"} if tf_state == "ready-for-human" else {}
        ok = contract.errors("triage_recommendation", recommendation(status, tf_state=tf_state, **patch)) == []
        assert ok == (tf_state in TF_STATE[status]), (status, tf_state)


# --- kontrakt 0.7.0: decyzja zapisana w aplikacji nadawcy (A2b, decyzja D-A2) ---


def recorded(**payload: Any) -> dict[str, Any]:
    event = example("event-decision.recorded")
    return {**event, "payload": {**event["payload"], **payload}}


def test_decision_recorded_example_is_a_human_decision_on_an_ai_draft() -> None:
    p = example("event-decision.recorded")["payload"]

    assert (p["decision_type"], p["drafted_by"], p["draft_edited"]) == ("finding.auto_close", "ai", False)
    assert "automation" not in p


@pytest.mark.parametrize("field", ["decision_type", "ref", "statement", "decided_by", "drafted_by"])
def test_decision_recorded_requires(field: str) -> None:
    event = example("event-decision.recorded")
    payload = {k: v for k, v in event["payload"].items() if k != field}

    assert contract.errors("event", {**event, "payload": payload}) != []


def test_decision_recorded_by_automation_has_no_human_edit_flag() -> None:
    auto = {"level": 1, "rule": "odpowiedź znaleziona w źródle, z cytatem"}

    ok = recorded(automation=auto)
    del ok["payload"]["draft_edited"]
    assert contract.errors("event", ok) == []
    assert contract.errors("event", recorded(automation=auto)) != [], "automation wyklucza draft_edited"
    assert contract.errors("event", recorded(automation={"level": 2, "rule": "x"})) != [], "poziom 2 wymaga veto_until"


def test_decision_recorded_checks_keys_and_evidence() -> None:
    assert contract.errors("event", recorded(supersedes="dec-1")) != []
    assert contract.errors("event", recorded(change="CHG-12", problem="PRB-3", supersedes="DEC-4")) == []
    assert contract.errors("event", recorded(evidence=[{"source_url": "https://x"}])) != [], "cytat bez tekstu"
    assert contract.errors("event", recorded(unknown=1)) != []


def test_decision_source_kind_includes_ci_for_sdlc() -> None:
    assert "ci_for_sdlc" in enum("decision", "source", "properties", "kind")


# --- kontrakt 0.8.0: eksport rekonstrukcji z kodu (F2; format tf → ci_for_sdlc) ---


def test_reconstruction_example_is_a_tf_export() -> None:
    rec = example("reconstruction")

    assert "reconstruction" in contract.SCHEMA_NAMES
    assert rec["format"] == "tf-reconstruction" and rec["format_version"] == 1
    assert contract.errors("reconstruction", rec) == []
    assert rec["rules"] and rec["requirements"] and rec["domain"]


def _first_rule(rec: dict[str, Any]) -> dict[str, Any]:
    rule: dict[str, Any] = rec["rules"][0]
    return rule


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda r: r.update(format="other"), id="zly-format"),
        pytest.param(lambda r: r.update(format_version=2), id="nieznana-wersja-formatu"),
        pytest.param(lambda r: r.pop("rules"), id="brak-regul"),
        pytest.param(lambda r: _first_rule(r).update(status="maybe"), id="nieznany-status"),
        pytest.param(lambda r: _first_rule(r).pop("evidence"), id="brak-dowodow"),
        pytest.param(lambda r: _first_rule(r)["evidence"][0].update(line=0), id="linia-od-1"),
    ],
)
def test_invalid_reconstructions_are_rejected(mutate: Any) -> None:
    rec = json.loads(json.dumps(example("reconstruction")))
    assert _first_rule(rec)["evidence"], "przykład musi mieć regułę z dowodem"

    mutate(rec)

    assert contract.errors("reconstruction", rec) != []


# --- kontrakt 0.10.0: decyzja ze spotkania (A5) ---


def test_decision_source_kind_includes_meeting() -> None:
    kinds = enum("decision", "source", "properties", "kind")

    assert {"slack", "meeting"} <= set(kinds)


# --- kontrakt 0.11.0: odpowiedzi na pytania bramki (Z1, PRB-3) ---


def _decision_with(answers: object) -> dict:
    return {**example("decision"), "answers": answers}


def test_decision_may_carry_answers_to_gate_questions() -> None:
    answers = [{"question": "Czy config/build.json zostaje w repo?", "answer": "Nie — generuje go build (DEC-0003)."}]

    assert contract.errors("decision", _decision_with(answers)) == []
    assert contract.errors("decision", example("decision")) == []  # pole jest opcjonalne


@pytest.mark.parametrize(
    "answers",
    [
        [{"question": "Q?"}],
        [{"question": "", "answer": "A"}],
        [{"question": "Q?", "answer": ""}],
        [{"question": "Q?", "answer": "A", "by": "x"}],
        "Q? A",
    ],
)
def test_answers_need_a_question_and_an_answer(answers: object) -> None:
    assert contract.errors("decision", _decision_with(answers)) != []


# --- kontrakt 0.12.0: cele zmiany `targets` i `targets_status` (Z7b-1a, DZ6, DZ7) ---


def _targets_full() -> dict[str, Any]:
    return {
        "coverage": {"kind": "changed_lines", "min_percent": 90, "tool": "pytest-cov"},
        "mutation": {"kind": "changed_lines", "tool": "mutmut", "min_score": 70},
        "performance": [{"name": "p95_login", "metric": "response_time_p95_ms", "limit": "<= 400"}],
        "evaluations": [{"name": "rag", "dataset": "eval/rag.jsonl", "metric": "faithfulness", "min": 0.9}],
    }


def test_release_plan_without_targets_remains_valid() -> None:
    plan = example("release-plan")
    without_targets = {k: v for k, v in plan.items() if k != "targets"}

    assert contract.errors("release_plan", without_targets) == []


def test_release_plan_with_full_targets_is_valid() -> None:
    plan = {**example("release-plan"), "targets": _targets_full()}

    assert contract.errors("release_plan", plan) == []


def test_release_plan_ai_example_is_valid() -> None:
    assert contract.errors("release_plan", example("release-plan-ai")) == []


@pytest.mark.parametrize(
    "patch",
    [
        pytest.param({"coverage": {"min_percent": 120}}, id="pokrycie-ponad-100"),
        pytest.param({"coverage": {"min_percent": -1}}, id="pokrycie-ujemne"),
        pytest.param({"coverage": {"kind": "all", "min_percent": 90}}, id="rodzaj-spoza-listy"),
        pytest.param({"coverage": {}}, id="pokrycie-bez-progu"),
        pytest.param(
            {"coverage": {"min_percent": 90, "exclusions": [{"pattern": "src/x"}]}},
            id="wyjatek-bez-powodu",
        ),
        pytest.param({"mutation": {"min_score": 101}}, id="mutacje-ponad-100"),
        pytest.param({"mutation": {"tool": "mutmut"}}, id="mutacje-bez-progu"),
        pytest.param(
            {"performance": [{"name": "p95", "metric": "ms"}]},
            id="wydajnosc-bez-limitu",
        ),
        pytest.param(
            {"evaluations": [{"name": "r", "metric": "f", "min": 0.9}]},
            id="ewaluacja-bez-zbioru",
        ),
        pytest.param({"unknown": True}, id="pole-nieznane-w-targets"),
    ],
)
def test_invalid_targets_are_rejected(patch: dict[str, Any]) -> None:
    plan = {**example("release-plan"), "targets": {**_targets_full(), **patch}}

    assert contract.errors("release_plan", plan) != []


def test_targets_leaves_room_for_future_optional_fields() -> None:
    """`additionalProperties: false` nie blokuje kolejnych opcjonalnych pól w minorach (Z10a slo, Z10e accessibility).

    Pola `slo` i `accessibility` dziś jeszcze nie są deklarowane i wchodzą tą samą drogą co `targets` — nowym
    opcjonalnym polem w kolejnej wersji minor. Ten test pilnuje, że wartości dla `slo` i `accessibility` są dziś
    odrzucane: dokładamy je dopiero wtedy, gdy ich kształt zostanie zapisany.
    """
    plan = {
        **example("release-plan"),
        "targets": {**_targets_full(), "slo": {"sli": "ok", "target": 99.5}},
    }
    assert contract.errors("release_plan", plan) != []  # dziś slo jeszcze nie ma — nie wślizgnie się po cichu


def test_readiness_changed_without_targets_status_remains_valid() -> None:
    event = example("event-readiness.changed")
    without_status = {**event, "payload": {k: v for k, v in event["payload"].items() if k != "targets_status"}}

    assert contract.errors("event", without_status) == []


def test_readiness_changed_with_targets_status_is_valid() -> None:
    event = example("event-readiness.changed")

    assert contract.errors("event", event) == []
    assert event["payload"]["targets_status"]["overall"] in ("met", "not_met", "unknown")


@pytest.mark.parametrize(
    "patch",
    [
        pytest.param({"overall": "maybe"}, id="overall-spoza-listy"),
        pytest.param({"checked_at": "2026-10-23"}, id="data-bez-godziny"),
        pytest.param(
            {"details": [{"name": "c", "kind": "coverage"}]},
            id="pozycja-bez-stanu",
        ),
        pytest.param(
            {"details": [{"name": "c", "kind": "foo", "status": "met"}]},
            id="pozycja-rodzaj-spoza-listy",
        ),
        pytest.param({"unknown": True}, id="pole-nieznane-w-stanie"),
    ],
)
def test_invalid_targets_status_is_rejected(patch: dict[str, Any]) -> None:
    event = example("event-readiness.changed")
    payload = {**event["payload"], "targets_status": {**event["payload"]["targets_status"], **patch}}
    bad = {**event, "payload": payload}

    assert contract.errors("event", bad) != []


# --- kontrakt 0.13.0: streszczenie drugiego przeglądu `second_review` w `gate.requested` (N1) ---


def _gate_with_review(review: object) -> dict[str, Any]:
    event = example("event-gate.requested")
    event["payload"] = {**event["payload"], "gate": "B2", "second_review": review}
    return event


def test_gate_request_without_second_review_remains_valid() -> None:
    assert contract.errors("event", example("event-gate.requested")) == []


@pytest.mark.parametrize(
    "review",
    [
        pytest.param(
            {
                "status": "ok",
                "provider": "claude",
                "model": "reviewer-model",
                "same_vendor": True,
                "cost_usd": 0.12,
                "findings_total": 3,
                "blocking": 1,
                "contradictions": 0,
            },
            id="przeglad-wykonany",
        ),
        pytest.param({"status": "unavailable", "reason": "not_run"}, id="przeglad-nieuruchomiony"),
        pytest.param(
            {"status": "unavailable", "reason": "no_key", "provider": None, "model": None},
            id="brak-dostawcy",
        ),
    ],
)
def test_gate_request_accepts_second_review_sent_by_tf(review: object) -> None:
    assert contract.errors("event", _gate_with_review(review)) == []


@pytest.mark.parametrize(
    "review",
    [
        pytest.param({"provider": "claude"}, id="bez-statusu"),
        pytest.param({"status": "ok", "blocking": -1}, id="ujemna-liczba"),
        pytest.param({"status": "ok", "same_vendor": "yes"}, id="zly-typ"),
        pytest.param("ok", id="nie-obiekt"),
    ],
)
def test_gate_request_rejects_malformed_second_review(review: object) -> None:
    assert contract.errors("event", _gate_with_review(review)) != []


# --- kontrakt 0.14.0: Decision Record (znacznik w nagłówku, DR1) i pola z MADR (DR4) ---


def test_decision_example_is_a_decision_record() -> None:
    d = example("decision")

    assert (d["record"], d["contract_version"]) == ("decision", contract.CONTRACT_VERSION)
    assert d["schema"].endswith("/contract/decision.schema.json")
    assert {c["effect"] for c in d["consequences"]} <= {"good", "bad", "neutral"}
    assert d["confirmation"]["how"]
    assert contract.errors("decision", d) == []


def test_decision_without_record_fields_is_still_valid() -> None:
    new = ("record", "schema", "contract_version", "consequences", "confirmation")
    d = {k: v for k, v in example("decision").items() if k not in new}

    assert contract.errors("decision", d) == []


@pytest.mark.parametrize(
    "patch",
    [
        pytest.param({"record": "adr"}, id="record-inny"),
        pytest.param({"schema": "decision.schema.json"}, id="schema-bez-https"),
        pytest.param({"contract_version": "0.14"}, id="wersja-nie-semver"),
        pytest.param({"consequences": [{"text": "x", "effect": "great"}]}, id="effect-spoza-listy"),
        pytest.param({"consequences": [{"effect": "good"}]}, id="skutek-bez-tekstu"),
        pytest.param({"confirmation": {"kind": "test"}}, id="confirmation-bez-how"),
        pytest.param({"confirmation": {"how": "x", "kind": "vibes"}}, id="kind-spoza-listy"),
        pytest.param({"confirmation": {"how": "x", "extra": 1}}, id="nieznane-pole"),
    ],
)
def test_decision_record_fields_reject_bad_values(patch: dict[str, Any]) -> None:
    assert contract.errors("decision", {**example("decision"), **patch}) != []


def test_events_from_contract_0_13_0_are_still_valid() -> None:
    for t in EVENT_TYPES:
        assert contract.errors("event", {**example(f"event-{t}"), "contract_version": "0.13.0"}) == []
