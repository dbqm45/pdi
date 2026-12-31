"""DV2 część 2, krok 3: polityka bramek w cieniu (docs/plan-dv2-polityka-bramek.md, kontrakt 0.48.0)."""

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from pdi import contract, gate_policy, records
from pdi.inbox import Inbox
from pdi.registry import InvalidDecision, Registry

from .test_inbox import gate_event

Draft = Callable[..., dict[str, Any]]
LOW = {"level": "low", "items": [], "files": 2, "base": "origin/main"}


def example() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((contract.CONTRACT_DIR / "examples" / "gate-policy.json").read_text("utf-8"))
    return data


def shadow_rule(**changes: Any) -> dict[str, Any]:
    rule = copy.deepcopy(example()["rules"][0])
    return {**rule, **changes}


def write_policy(registry: Registry, rules: list[dict[str, Any]]) -> str:
    policy = {**example(), "rules": rules}
    registry.root.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(policy, sort_keys=False, allow_unicode=True)
    gate_policy.policy_path(registry).write_text(text, encoding="utf-8")
    return gate_policy.version_of(text)


def proposed_text(rules: list[dict[str, Any]]) -> str:
    body = {k: v for k, v in example().items() if k not in ("decision", "updated_at")}
    return yaml.safe_dump({**body, "rules": rules}, sort_keys=False, allow_unicode=True)


# --- werdykt: te same wyniki co wzorcowa implementacja kontraktu ---


def test_gp_01_shared_cases_of_the_contract_give_the_expected_verdict() -> None:
    rules = {r["id"]: r for r in example()["rules"]}
    cases = json.loads((contract.CONTRACT_DIR / "fixtures/gate-policy/cases.json").read_text("utf-8"))["cases"]

    assert len(cases) >= 17
    for case in cases:
        got = gate_policy.verdict(rules[case["rule"]], case["gate"], case.get("risk"), case.get("repo"))
        assert got == case["expected"], case["why"]


def test_gp_02_the_example_passes_and_the_suite_set_stays_with_a_person() -> None:
    assert gate_policy.problems(example()) == []
    gates = {e["gate"] for e in gate_policy.SUITE_MUST_STAY_HUMAN}
    assert {"B3", "approve-for-implementation", "B4", "B5", "B1", "B2", "design-review"} <= gates
    widest = shadow_rule(gates=["B1", "B2", "design-review"], when={"levels": ["low", "medium"]})
    for case in gate_policy.SUITE_MUST_STAY_HUMAN:
        assert gate_policy.verdict(widest, case["gate"], case.get("risk"), case.get("repo")) == "human", case["why"]


def test_gp_03_a_rule_that_lets_its_own_example_through_is_refused() -> None:
    leaky = shadow_rule(must_stay_human=[{"gate": "B1", "risk": LOW, "why": "nie powinna przejść"}])

    with pytest.raises(gate_policy.InvalidPolicy, match="must_stay_human"):
        gate_policy.check({**example(), "rules": [leaky]})
    with pytest.raises(gate_policy.InvalidPolicy, match="więcej niż raz"):
        gate_policy.check({**example(), "rules": [shadow_rule(), shadow_rule()]})
    with pytest.raises(gate_policy.InvalidPolicy, match="kontraktem"):
        gate_policy.check({**example(), "rules": [shadow_rule(gates=["B3"])]})


def test_gp_04_version_is_the_sha256_of_the_file_with_lf() -> None:
    assert gate_policy.version_of("a: 1\r\nb: 2\r\n") == gate_policy.version_of("a: 1\nb: 2\n")
    assert len(gate_policy.version_of("x")) == 64


# --- cień przy prośbie o bramkę ---


def test_gp_05_a_gate_request_records_the_shadow_verdict_without_touching_the_gate(registry: Registry) -> None:
    version = write_policy(registry, [shadow_rule()])
    inbox = Inbox(registry)

    item = inbox.receive(gate_event(risk=LOW))["item"]
    other = inbox.receive(gate_event("evt-gate-2", gate="B3", risk=LOW))["item"]

    assert item["policy_shadow"] == {
        "version": version,
        "rules": [{"rule": "low-risk-intent", "mode": "shadow", "verdict": "pass", "veto_window": "PT4H"}],
    }
    assert item["status"] == "open" and gate_policy.passing(item)
    assert other["policy_shadow"]["rules"][0]["verdict"] == "human"


def test_gp_06_without_a_policy_nothing_is_recorded_and_a_bad_file_is_noted(registry: Registry) -> None:
    inbox = Inbox(registry)
    assert "policy_shadow" not in inbox.receive(gate_event(risk=LOW))["item"]

    gate_policy.policy_path(registry).write_text("rules: [1]\n", encoding="utf-8")
    item = inbox.receive(gate_event("evt-gate-2", risk=LOW))["item"]

    assert "kontraktem" in item["policy_shadow"]["error"] and item["status"] == "open"


# --- zmiana polityki tylko decyzją człowieka ---


def test_gp_07_a_proposed_policy_is_written_only_when_a_person_approves(registry: Registry, make_draft: Draft) -> None:
    inbox = Inbox(registry)
    item = inbox.propose_gate_policy(proposed_text([shadow_rule()]))

    assert item["kind"] == "gate_policy" and item["action"] == "replace" and item["base_version"] is None
    with pytest.raises(InvalidDecision, match="czeka na decyzję"):
        inbox.propose_gate_policy(proposed_text([shadow_rule()]))
    with pytest.raises(InvalidDecision, match="automation"):
        inbox.decide(item["id"], make_draft(automation={"level": 2, "rule": "x", "veto_until": "2026-12-31T00:00:00Z"}),
                     outcome="approved")  # fmt: skip

    result = inbox.decide(item["id"], make_draft(statement="Reguła low w cieniu."), outcome="approved")

    decision = result["decision"]
    assert (decision["kind"], decision["decision_type"]) == ("process", "policy.gates")
    assert "gate-policy:approved" in decision["tags"]
    loaded = gate_policy.load(registry)
    assert loaded is not None and loaded["policy"]["decision"] == decision["id"]
    [entry] = gate_policy.history(registry)
    assert entry["before"] is None and entry["after"] == loaded["version"] and entry["decision"] == decision["id"]


def test_gp_08_rejecting_keeps_the_file_and_a_stale_proposal_cannot_be_approved(
    registry: Registry, make_draft: Draft
) -> None:
    inbox = Inbox(registry)
    first = inbox.propose_gate_policy(proposed_text([shadow_rule()]))
    inbox.decide(first["id"], make_draft(statement="Jeszcze nie."), outcome="rejected")
    assert gate_policy.load(registry) is None

    stale = inbox.propose_gate_policy(proposed_text([shadow_rule(description="Inny opis.")]))
    write_policy(registry, [shadow_rule()])  # plik zmienił się obok skrzynki
    before = len(registry.decisions())

    with pytest.raises(InvalidDecision, match="zmieniła się"):
        inbox.decide(stale["id"], make_draft(statement="Przyjmuję."), outcome="approved")
    assert len(registry.decisions()) == before


def test_gp_09_a_replacement_cannot_turn_a_rule_on(registry: Registry) -> None:
    on = shadow_rule(mode="active", activated={"decision": "DEC-9", "at": "2026-12-31T12:00:00Z"})

    with pytest.raises(InvalidDecision, match="osobna decyzja"):
        Inbox(registry).propose_gate_policy(proposed_text([on]))


# --- pomiar cienia i propozycja włączenia (decyzja 5) ---


def decided_gates(inbox: Inbox, version: str, outcomes: list[str]) -> None:
    for n, outcome in enumerate(outcomes):
        item = {
            "id": f"evt-past-{n}",
            "kind": "gate",
            "status": "decided",
            "outcome": outcome,
            "change": f"CHG-{n}",
            "gate": "B1",
            "source": "tf",
            "release": None,
            "summary": "B1",
            "received_at": f"2026-12-01T{n % 24:02d}:00:00Z",
            "risk": LOW,
            "policy_shadow": {
                "version": version,
                "rules": [{"rule": "low-risk-intent", "mode": "shadow", "verdict": "pass", "veto_window": "PT4H"}],
            },
        }
        inbox._dir.mkdir(parents=True, exist_ok=True)
        inbox._write(item, overwrite=False)


def test_gp_10_thirty_approved_shadow_passes_propose_turning_the_rule_on(registry: Registry, make_draft: Draft) -> None:
    version = write_policy(registry, [shadow_rule()])
    inbox = Inbox(registry)
    decided_gates(inbox, version, ["approved"] * 30)

    [row] = inbox.gate_policy_report()["rules"]
    assert (row["shadow_passes"], row["measured"], row["approved"], row["ready_to_activate"]) == (30, 30, 30, True)
    [item] = inbox.propose_gate_policy_activations()
    assert item["action"] == "activate" and item["rule"] == "low-risk-intent" and "30/30" in item["summary"]
    assert inbox.propose_gate_policy_activations() == []  # jedna otwarta propozycja naraz

    result = inbox.decide(item["id"], make_draft(statement="Włączam regułę low."), outcome="approved")

    loaded = gate_policy.load(registry)
    assert loaded is not None
    [rule] = loaded["policy"]["rules"]
    assert rule["mode"] == "active" and rule["activated"]["decision"] == result["decision"]["id"]
    assert gate_policy.history(registry)[-1]["action"] == "activate"


@pytest.mark.parametrize(
    "outcomes",
    [
        pytest.param(["approved"] * 29, id="za-malo"),
        pytest.param(["approved"] * 29 + ["rejected"], id="odrzucona"),
        pytest.param(["approved"] * 28 + ["changes_requested"] * 2, id="93%"),
    ],
)
def test_gp_11_no_proposal_below_the_thresholds(registry: Registry, outcomes: list[str]) -> None:
    version = write_policy(registry, [shadow_rule()])
    inbox = Inbox(registry)
    decided_gates(inbox, version, outcomes)

    assert inbox.gate_policy_report()["rules"][0]["ready_to_activate"] is False
    assert inbox.propose_gate_policy_activations() == []


# --- pdi-records gate-policy ---


def test_gp_12_records_check_and_propose(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path / "registry"))
    file = tmp_path / "proposed.yaml"
    file.write_text(proposed_text([shadow_rule()]), encoding="utf-8")

    with pytest.raises(SystemExit) as missing:
        records.main(["gate-policy", "check"])
    assert missing.value.code == 2

    records.main(["gate-policy", "check", str(file)])
    assert "reguł 1" in capsys.readouterr().out

    records.main(["gate-policy", "propose", str(file)])
    assert json.loads(capsys.readouterr().out)["item"].startswith("gate-policy-")

    file.write_text(proposed_text([shadow_rule(gates=["B5"])]), encoding="utf-8")
    with pytest.raises(SystemExit) as bad:
        records.main(["gate-policy", "check", str(file)])
    assert bad.value.code == 1
