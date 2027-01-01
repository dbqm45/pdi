"""DV2 część 2: polityka bramek w cieniu (krok 3) i reguły włączone z oknem weta (krok 4); kontrakt 0.48.0."""

import copy
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from pdi import contract, gate_policy, receiver, records, session_inbox
from pdi.dispatch import DispatchConfig
from pdi.inbox import Inbox
from pdi.registry import InvalidDecision, Registry
from pdi.runs import RunStore

from .test_inbox import FakeGitHub, gate_event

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


# --- krok 4: reguła włączona przepuszcza bramkę po oknie weta ---

ON = {"decision": "DEC-1", "at": "2026-10-01T00:00:00Z"}


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock(datetime(2026, 10, 23, 9, 30, tzinfo=UTC))


@pytest.fixture
def live(tmp_path: Path, clock: Clock) -> Registry:
    return Registry(tmp_path / "rejestr-zegar", clock=clock)


def active_rule(**changes: Any) -> dict[str, Any]:
    return shadow_rule(mode="active", activated=ON, **changes)


def finished_run(registry: Registry, change: str, repo: str) -> None:
    store = RunStore(registry)
    store.apply({"id": f"s-{change}", "type": "run.started", "source": "tf", "occurred_at": "2026-10-20T09:00:00Z",
                 "payload": {"run": f"run-{change}", "change": change, "repo": repo}})  # fmt: skip
    store.apply({"id": f"e-{change}", "type": "run.finished", "source": "tf", "occurred_at": "2026-10-20T10:00:00Z",
                 "payload": {"run": f"run-{change}", "change": change, "outcome": "done"}})  # fmt: skip


def test_gp_13_an_active_rule_plans_a_pass_after_the_veto_window(live: Registry) -> None:
    version = write_policy(live, [active_rule()])
    inbox = Inbox(live)

    item = inbox.receive(gate_event(risk=LOW))["item"]
    asked = inbox.receive(gate_event("evt-gate-2", change="CHG-13", risk=LOW, questions=["Który wariant?"]))["item"]
    high = inbox.receive(gate_event("evt-gate-3", change="CHG-14", risk={**LOW, "level": "high"}))["item"]

    assert item["policy_pass"] == {"rule": "low-risk-intent", "version": version, "veto_window": "PT4H",
                                   "veto_until": "2026-10-23T13:30:00Z"}  # fmt: skip
    assert item["status"] == "open" and "13:30:00Z" in item["summary"]
    assert "policy_pass" not in asked and "policy_pass" not in high  # pytania i wysokie ryzyko idą do człowieka
    write_policy(live, [shadow_rule()])
    assert "policy_pass" not in inbox.receive(gate_event("evt-gate-4", change="CHG-15", risk=LOW))["item"]


def test_gp_14_after_the_window_the_gate_passes_with_authority_policy(live: Registry, clock: Clock) -> None:
    version = write_policy(live, [active_rule()])
    inbox = Inbox(live)
    item = inbox.receive(gate_event(risk=LOW))["item"]

    clock.now = datetime(2026, 10, 23, 13, 29, tzinfo=UTC)
    assert inbox.settle_policy_passes() == []
    clock.now = datetime(2026, 10, 23, 13, 31, tzinfo=UTC)
    [done] = inbox.settle_policy_passes()

    decision = live.get(done["decision"])
    assert decision["authority"] == "policy" and "decided_by_id" not in decision
    assert decision["automation"] == {"level": 2, "rule": "low-risk-intent", "policy_version": version,
                                      "veto_until": "2026-10-23T13:30:00Z"}  # fmt: skip
    assert "gate-policy:pass" in decision["tags"] and item["id"] in decision["statement"]
    event = json.loads((live.root / "outbox" / f"gate.decided-{item['id']}.json").read_text("utf-8"))
    assert event["payload"]["outcome"] == "approved"
    assert event["payload"]["policy"] == {"rule": "low-risk-intent", "version": version,
                                          "veto_until": "2026-10-23T13:30:00Z"}  # fmt: skip
    assert contract.errors("event", event) == []
    closed = inbox.get(item["id"])
    assert closed["status"] == "decided" and closed["policy_passed"]["rule"] == "low-risk-intent"
    [row] = inbox.gate_policy_report()["rules"]
    assert (row["passed"], row["vetoed"], row["pending"], row["measured"]) == (1, 0, [], 0)
    assert inbox.settle_policy_passes() == []


def test_gp_15_a_person_may_decide_in_the_window_and_a_stop_is_a_veto(
    live: Registry, clock: Clock, make_draft: Draft
) -> None:
    write_policy(live, [active_rule()])
    inbox = Inbox(live)
    approved = inbox.receive(gate_event(risk=LOW))["item"]
    stopped = inbox.receive(gate_event("evt-gate-2", change="CHG-13", risk=LOW))["item"]

    with pytest.raises(InvalidDecision, match="authority: policy"):
        inbox.decide(approved["id"], make_draft(authority="policy"), outcome="approved")
    first = inbox.decide(approved["id"], make_draft(statement="Zatwierdzam sam."), outcome="approved")
    inbox.decide(stopped["id"], make_draft(statement="Jednak nie."), outcome="changes_requested")

    assert "automation" not in first["decision"] and "policy_passed" not in inbox.get(approved["id"])
    veto = inbox.get(stopped["id"])["policy_veto"]
    assert veto == {"rule": "low-risk-intent", "version": veto["version"], "at": "2026-10-23T09:30:00Z",
                    "outcome": "changes_requested"}  # fmt: skip
    clock.now = datetime(2026, 10, 23, 14, 0, tzinfo=UTC)
    assert inbox.settle_policy_passes() == []
    [row] = inbox.gate_policy_report()["rules"]
    assert row["vetoed"] == 1 and row["suspensions"][0]["reason"] == "veto"


def test_gp_16_a_veto_suspends_the_rule_until_a_person_resumes_it(
    live: Registry, clock: Clock, make_draft: Draft
) -> None:
    write_policy(live, [active_rule()])
    inbox = Inbox(live)
    with pytest.raises(InvalidDecision, match="nie jest zawieszona"):
        inbox.propose_gate_policy_resume("low-risk-intent")
    stopped = inbox.receive(gate_event(risk=LOW))["item"]
    inbox.decide(stopped["id"], make_draft(statement="Nie."), outcome="rejected")

    clock.now = datetime(2026, 10, 23, 10, 0, tzinfo=UTC)
    blocked = inbox.receive(gate_event("evt-gate-2", change="CHG-13", risk=LOW))["item"]
    assert "policy_pass" not in blocked and blocked["policy_shadow"]["rules"][0]["verdict"] == "pass"

    item = inbox.propose_gate_policy_resume("low-risk-intent")
    assert item["action"] == "resume" and item["suspensions"][0]["change"] == "CHG-12"
    clock.now = datetime(2026, 10, 23, 10, 5, tzinfo=UTC)
    result = inbox.decide(item["id"], make_draft(statement="Wznawiam regułę."), outcome="approved")

    assert result["gate_policy"] == {"resumed": "low-risk-intent"}
    entry = gate_policy.history(live)[-1]
    assert entry["action"] == "resume" and entry["before"] == entry["after"]
    assert inbox.gate_policy_report()["rules"][0]["suspensions"] == []
    clock.now = datetime(2026, 10, 23, 10, 10, tzinfo=UTC)
    assert "policy_pass" in inbox.receive(gate_event("evt-gate-3", change="CHG-14", risk=LOW))["item"]


def test_gp_17_a_pass_is_dropped_when_the_policy_changed_in_the_window(live: Registry, clock: Clock) -> None:
    write_policy(live, [active_rule()])
    inbox = Inbox(live)
    item = inbox.receive(gate_event(risk=LOW))["item"]
    write_policy(live, [active_rule(description="Zmieniony opis.")])

    clock.now = datetime(2026, 10, 23, 14, 0, tzinfo=UTC)
    [done] = inbox.settle_policy_passes()

    assert "zmieniła się" in done["dropped"]
    kept = inbox.get(item["id"])
    assert kept["status"] == "open" and kept["policy_pass"]["dropped"]["at"] == "2026-10-23T14:00:00Z"
    assert inbox.settle_policy_passes() == []
    assert inbox.gate_policy_report()["rules"][0]["dropped"] == 1


def test_gp_18_a_missed_question_note_suspends_the_rule_for_its_gate_and_repo(live: Registry) -> None:
    write_policy(live, [active_rule()])
    loaded = gate_policy.load(live)

    def round_with(at: str, repos: list[str]) -> dict[str, Any]:
        facts = {"repos": repos, "stopped_gates": [{"gate": "B1", "asked": False}]}
        note = {"what": "x", "first_step": "B1", "category": "c", "missed_question": True, "at": at}
        return {"month": "2026-10", "changes": [{"change": "CHG-9", "facts": facts, "note": note}]}

    old = gate_policy.suspensions(live, [], [round_with("2026-09-30T00:00:00Z", ["a/b"])], loaded)
    found = gate_policy.suspensions(live, [], [round_with("2026-10-10T00:00:00Z", ["a/b"])], loaded)

    assert old == []  # sprzed włączenia reguły
    assert found[0]["reason"] == "missed_question" and found[0]["repo"] == "a/b"
    assert gate_policy.suspended(found, "low-risk-intent", "B1", "A/B") is not None
    assert gate_policy.suspended(found, "low-risk-intent", "B1", "c/d") is None
    assert gate_policy.suspended(found, "low-risk-intent", "B1", None) is not None  # nieznane repo = zawieszona
    assert gate_policy.suspended(found, "low-risk-intent", "B2", "a/b") is None


def test_gp_19_the_repo_comes_from_the_change_runs(live: Registry) -> None:
    write_policy(live, [active_rule(when={"levels": ["low"], "repos": ["dbqm45/sklep"]})])
    finished_run(live, "CHG-12", "dbqm45/sklep")
    finished_run(live, "CHG-13", "dbqm45/inne")
    inbox = Inbox(live)

    ours = inbox.receive(gate_event(risk=LOW))["item"]
    other = inbox.receive(gate_event("evt-gate-2", change="CHG-13", risk=LOW))["item"]
    unknown = inbox.receive(gate_event("evt-gate-3", change="CHG-14", risk=LOW))["item"]

    assert ours["repo"] == "dbqm45/sklep" and "policy_pass" in ours
    assert "policy_pass" not in other and "policy_pass" not in unknown


def test_gp_20_records_settle_and_propose_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path / "registry"))
    records.main(["gate-policy", "settle"])
    assert json.loads(capsys.readouterr().out) == {"settled": []}
    with pytest.raises(SystemExit) as missing:
        records.main(["gate-policy", "propose-resume"])
    assert missing.value.code == 2
    with pytest.raises(SystemExit) as refused:
        records.main(["gate-policy", "propose-resume", "low-risk-intent"])
    assert refused.value.code == 1


def test_gp_21_the_receiver_settles_every_organization(live: Registry, clock: Clock) -> None:
    write_policy(live, [active_rule()])
    inbox = Inbox(live)
    inbox.receive(gate_event(risk=LOW))

    class Orgs:
        default_inbox = inbox

        def others(self) -> list[Registry]:
            return []

    clock.now = datetime(2026, 10, 23, 14, 0, tzinfo=UTC)
    [done] = receiver.settle_policy_passes(Orgs())  # type: ignore[arg-type]

    assert done["rule"] == "low-risk-intent" and done["decision"].startswith("DEC-")


def test_gp_22_the_next_phase_and_the_session_inbox_carry_the_rule_to_tf(live: Registry, clock: Clock) -> None:
    """Krok 5 DV2: tf zapisuje w decisions.md regułę i wersję polityki (wejście `policy`, `automation` w skrzynce)."""
    version = write_policy(live, [active_rule()])
    github = FakeGitHub(status=500)
    cfg = DispatchConfig(repo="dbqm45/sklep", token="ghs_t")  # noqa: S106 — token testowy
    inbox = Inbox(live, dispatch=cfg, post=github)
    inbox.receive(gate_event(risk=LOW))
    clock.now = datetime(2026, 10, 23, 13, 31, tzinfo=UTC)

    [done] = inbox.settle_policy_passes()

    policy = {"rule": "low-risk-intent", "version": version, "veto_until": "2026-10-23T13:30:00Z"}
    assert json.loads(github.calls[0]["inputs"]["policy"]) == policy
    github.status = 204
    inbox.retry_dispatch("CHG-12")
    assert json.loads(github.calls[-1]["inputs"]["policy"]) == policy  # ponowienie niesie regułę
    [entry] = session_inbox.read(live)["decided"]
    assert entry["decision"]["id"] == done["decision"] and entry["decision"]["authority"] == "policy"
    assert entry["decision"]["automation"] == {"level": 2, "rule": "low-risk-intent", "policy_version": version,
                                               "veto_until": "2026-10-23T13:30:00Z"}  # fmt: skip


def test_gp_23_a_person_s_decision_sends_no_rule(live: Registry, make_draft: Draft) -> None:
    write_policy(live, [active_rule()])
    github = FakeGitHub()
    cfg = DispatchConfig(repo="dbqm45/sklep", token="ghs_t")  # noqa: S106 — token testowy
    inbox = Inbox(live, dispatch=cfg, post=github)
    item = inbox.receive(gate_event(risk=LOW))["item"]

    inbox.decide(item["id"], make_draft(), outcome="approved")  # człowiek w oknie weta

    assert "policy" not in github.calls[0]["inputs"]
    assert "automation" not in session_inbox.read(live)["decided"][0]["decision"]
