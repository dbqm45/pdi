"""AN2 krok 3: pozycja „Rollback czy naprawa do przodu?” (`incident.response`, kontrakt 0.42.0) — kiedy powstaje,
co niesie (właściciele usług, flagi z ShipScope), kto decyduje i co zapisuje decyzja."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any

import pytest
import yaml

from pdi import contract, incidents, operating_model, records, service_catalog, waiting
from pdi.impact import ShipScopeConfig
from pdi.inbox import Inbox, InvalidDecision
from pdi.registry import Registry
from tests.conftest import draft
from tests.test_incidents import CATALOG, opened, resolved, write_catalog

SHIPSCOPE_TOKEN = "shps_incident"  # noqa: S105 — token testowy
SHIPSCOPE = ShipScopeConfig(url="https://ss.example", token=SHIPSCOPE_TOKEN)

ANNA = {"name": "Anna", "id": "3f1c2a9e-5b7d-4e21-9c4a-0d8e6f1b2a37"}  # właścicielka charging-app w przykładzie
MAREK = {"name": "Marek", "id": "8a2d4c6e-1f3b-4a59-b7c8-2e9d0f4a6b13"}  # jej zastępca
OLA = {"name": "Ola Test", "id": "s-ola"}
FLAGS = {
    "flags": [
        {
            "key": "new-checkout",
            "services": ["charging-app"],
            "itemKeys": [],
            "prod": {"state": "partial", "percent": 25},
        },
        {"key": "ocpp-v2", "services": ["other-repo"], "itemKeys": ["CHG-12"], "prod": {"state": "on", "percent": 100}},
        {"key": "unrelated", "services": ["billing"], "itemKeys": ["CHG-3"], "prod": {"state": "off", "percent": 0}},
    ]
}


@pytest.fixture(autouse=True)
def _environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PDI_SUITE_ORGANIZATION", raising=False)
    monkeypatch.delenv(service_catalog.ENV_PATH, raising=False)
    monkeypatch.delenv(operating_model.ENV_PATH, raising=False)


def sev1(event_id: str = "evt-inc-1", **payload: Any) -> dict[str, Any]:
    """Incydent sev1 na charging-app (właścicielka z `id` w katalogu), bez wdrożenia usługi bez właściciela."""
    fields = {"severity": "sev1", "services": ["charging-app"], "deployment": None, **payload}
    return opened(event_id, **fields)


def with_catalog(registry: Registry) -> None:
    write_catalog(registry, CATALOG)


def write_model(registry: Registry, data: dict[str, Any]) -> None:
    (registry.root / operating_model.MODEL_FILE).write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


def decision_draft(person: dict[str, str] | None = None, **extra: Any) -> dict[str, Any]:
    who = person or OLA
    return draft(statement="Wycofujemy wdrożenie.", why="Awaria po wdrożeniu.", decided_by=who["name"],
                 decided_by_id=who["id"], **extra)  # fmt: skip


def test_a_sev1_incident_opens_a_response_item_with_the_service_owners(registry: Registry) -> None:
    with_catalog(registry)
    answer = Inbox(registry).receive(sev1())
    item = answer["item"]

    assert (answer["status"], answer["incident"]) == ("created", "INC-1")
    assert (item["id"], item["kind"], item["status"]) == ("incident-INC-1", "incident", "open")
    assert (item["decision_type"], item["incident"], item["severity"]) == ("incident.response", "INC-1", "sev1")
    assert item["summary"].startswith("Rollback czy naprawa do przodu? (INC-1, sev1: ")
    assert item["change"] == "CHG-12"
    assert item["owners"] == [{"service": "charging-app", "owner": ANNA, "deputy": MAREK}]
    assert "flags" not in item and "flags_error" not in item  # ShipScope nieustawiony: nic nie czytano
    assert Inbox(registry).get("incident-INC-1")["owners"] == item["owners"]


@pytest.mark.parametrize("severity", ["sev3", "sev4"])
def test_sev3_and_sev4_get_no_item(registry: Registry, severity: str) -> None:
    answer = Inbox(registry).receive(opened(severity=severity))
    assert answer["item"] is None
    assert Inbox(registry).items(None) == []


def test_an_incident_resolved_at_once_and_a_repeat_get_no_item(registry: Registry) -> None:
    inbox = Inbox(registry)
    assert inbox.receive(resolved(severity="sev1"))["item"] is None
    first = inbox.receive(opened("evt-a", source_id="alertmanager:a", severity="sev2"))
    again = inbox.receive(opened("evt-b", source_id="alertmanager:a", severity="sev2"))
    assert first["item"] is not None
    assert (again["status"], again["item"]) == ("duplicate", None)
    assert [i["id"] for i in inbox.items(None)] == ["incident-INC-2"]


def test_the_item_freezes_the_flags_of_its_services_and_change(registry: Registry) -> None:
    with_catalog(registry)
    seen: list[str] = []

    def get(url: str, headers: dict[str, str]) -> tuple[int, bytes]:
        seen.append(url)
        return 200, json.dumps(FLAGS).encode()

    inbox = Inbox(registry, shipscope=SHIPSCOPE, shipscope_get=get)
    item = inbox.receive(sev1())["item"]

    assert seen == ["https://ss.example/api/service/v1/flags"]
    assert item["flags"] == [
        {"key": "new-checkout", "services": ["charging-app"], "prod": {"state": "partial", "percent": 25}},
        {"key": "ocpp-v2", "services": ["other-repo"], "prod": {"state": "on", "percent": 100}},
    ]


def test_a_shipscope_failure_is_noted_and_the_item_still_opens(registry: Registry) -> None:
    inbox = Inbox(registry, shipscope=SHIPSCOPE, shipscope_get=lambda u, h: (503, b""))
    item = inbox.receive(sev1(services=None))["item"]
    assert item["flags_error"] and "t" not in item["flags_error"].split()


def test_the_flags_evidence_matches_short_and_full_repo_names() -> None:
    flags = [{"key": "a", "services": ["CK-GLOBAL/Charging-App"]}, {"key": "b", "services": ["charging-app"]}]
    rows = incidents.flags_evidence(flags, repos=["ck-global/charging-app"], change=None)
    assert [r["key"] for r in rows] == ["a", "b"]
    assert all("prod" not in r for r in rows)


def test_the_decision_records_the_response_on_the_incident(registry: Registry) -> None:
    with_catalog(registry)
    inbox = Inbox(registry)
    inbox.receive(sev1())
    result = inbox.decide("incident-INC-1", decision_draft(), outcome="rollback")
    decision = result["decision"]
    record = incidents.IncidentStore(registry).get("INC-1")

    assert (decision["kind"], decision["decision_type"]) == ("technical", "incident.response")
    assert decision["links"] == {"chg": "CHG-12"}
    assert {"incident", "incident:rollback", "incydent:INC-1", "severity:sev1"} <= set(decision["tags"])
    assert [o["option"] for o in decision["options"] if o["chosen"]] == ["rollback"]
    assert [o["option"] for o in decision["options"]] == list(incidents.RESPONSES)
    assert decision["evidence"][-1]["text"].startswith("pdi, incydent INC-1 (sev1, prod): ")
    assert (record["response"], record["decision"], record["status"]) == ("rollback", decision["id"], "open")
    assert contract.errors("incident", record) == []
    assert (result["item"]["status"], result["item"]["outcome"], result["incident"]) == ("decided", "rollback", "INC-1")


def test_the_flags_go_into_the_decision_evidence(registry: Registry) -> None:
    inbox = Inbox(
        registry,
        shipscope=SHIPSCOPE,
        shipscope_get=lambda u, h: (200, json.dumps(FLAGS).encode()),
    )
    inbox.receive(sev1(services=None))
    decision = inbox.decide("incident-INC-1", decision_draft(), outcome="flag_off")["decision"]
    assert decision["evidence"][-1] == {
        "text": "ShipScope, flagi przy otwarciu: ocpp-v2: on.",
        "epistemic_status": "observation",
    }


@pytest.mark.parametrize("outcome", [None, "approved", "rejected"])
def test_only_the_four_responses_decide(registry: Registry, outcome: str | None) -> None:
    inbox = Inbox(registry)
    inbox.receive(sev1(services=None))
    with pytest.raises(InvalidDecision, match="rollback, fix_forward, flag_off, none"):
        inbox.decide("incident-INC-1", decision_draft(), outcome=outcome)


def test_an_automation_never_decides_the_response(registry: Registry) -> None:
    inbox = Inbox(registry)
    inbox.receive(sev1(services=None))
    automation = {"agent": "tf", "policy_level": 2}
    with pytest.raises(InvalidDecision, match="człowiek"):
        inbox.decide("incident-INC-1", decision_draft(automation=automation), outcome="none")


def test_incident_response_is_protected_at_level_three() -> None:
    autonomy = contract.settings()["autonomy"]
    assert "incident.response" in autonomy["protected_types"]
    entry = next(t for t in autonomy["decision_types"] if t["decision_type"] == "incident.response")
    assert (entry["protected"], entry["default_level"]) == (True, 3)


def test_the_deadline_is_one_business_day() -> None:
    assert waiting.business_days("incident", None) == 1


# --- kto decyduje i kto dostaje „decydujesz” ---


def item_of(registry: Registry) -> dict[str, Any]:
    with_catalog(registry)
    return Inbox(registry).receive(sev1())["item"]


def test_without_an_operating_model_the_owner_is_notified_and_anyone_deciding_decides(registry: Registry) -> None:
    item = item_of(registry)
    assert operating_model.recipients(registry, item) == [ANNA]
    assert operating_model.authority(registry, item, "s-anyone") is None


def test_without_an_operating_model_the_deputy_is_notified_while_the_owner_is_away(registry: Registry) -> None:
    item = item_of(registry)
    absences = operating_model.Absences(registry.root, now=registry.now)
    today = registry.now().date()
    absences.add(person={"sub": ANNA["id"], "name": "Anna"}, start=today, end=today, by={"sub": "s-adm", "name": "A"})
    assert operating_model.recipients(registry, item) == [MAREK]


def test_with_a_model_without_a_rule_the_owner_decides_and_the_deputy_only_in_absence(registry: Registry) -> None:
    item = item_of(registry)
    write_model(registry, {"updated_at": "2026-12-01T00:00:00Z", "decider": OLA})

    assert operating_model.authority(registry, item, ANNA["id"]) == "decider"
    with pytest.raises(operating_model.NotYours, match="Decides here: Anna"):
        operating_model.authority(registry, item, OLA["id"])
    with pytest.raises(operating_model.NotYours):
        operating_model.authority(registry, item, MAREK["id"])
    today = registry.now().date()
    operating_model.Absences(registry.root, now=registry.now).add(
        person={"sub": ANNA["id"], "name": "Anna"}, start=today, end=today, by={"sub": "s-adm", "name": "A"}
    )
    assert operating_model.authority(registry, item, MAREK["id"]) == "deputy"
    assert operating_model.recipients(registry, item) == [ANNA, MAREK]


def test_a_rule_for_incident_response_wins_over_the_owner(registry: Registry) -> None:
    item = item_of(registry)
    write_model(
        registry,
        {"updated_at": "2026-12-01T00:00:00Z", "decider": ANNA, "types": {"incident.response": {"decider": OLA}}},
    )
    assert operating_model.authority(registry, item, OLA["id"]) == "decider"
    with pytest.raises(operating_model.NotYours):
        operating_model.authority(registry, item, ANNA["id"])


def test_a_service_without_an_owner_id_falls_back_to_the_default_decider(registry: Registry) -> None:
    with_catalog(registry)
    item = Inbox(registry).receive(opened(severity="sev1"))["item"]  # document-processing: Ewa bez `id`
    write_model(registry, {"updated_at": "2026-12-01T00:00:00Z", "decider": OLA})
    assert item["owners"] == [{"service": "document-processing", "owner": {"name": "Ewa"}}]
    assert operating_model.authority(registry, item, OLA["id"]) == "decider"


def test_the_owner_decision_carries_the_authority(registry: Registry) -> None:
    item = item_of(registry)
    write_model(registry, {"updated_at": "2026-12-01T00:00:00Z", "decider": OLA})
    decision = Inbox(registry).decide(item["id"], decision_draft(ANNA), outcome="fix_forward")["decision"]
    assert decision["authority"] == "decider"


# --- wpis ręczny ---


def test_the_console_and_cli_path_open_the_item_too(registry: Registry) -> None:
    draft_incident = {
        "title": "Checkout down",
        "severity": "sev2",
        "opened_at": "2026-10-23T09:00:00Z",
        "detected_by": {"kind": "person", "name": "Ola"},
    }
    answer = Inbox(registry).open_incident(draft_incident)
    assert (answer["status"], answer["incident"], answer["item"]["id"]) == ("created", "INC-1", "incident-INC-1")


def test_the_cli_open_puts_a_sev1_in_the_inbox(
    registry: Registry, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(registry.root))
    monkeypatch.delenv("PDI_SHIPSCOPE_URL", raising=False)
    monkeypatch.delenv("PDI_CHANNELS_URL", raising=False)
    records.main(["incident", "open", "--title", "Checkout down", "--severity", "sev1", "--by", "Ola"])
    out = json.loads(capsys.readouterr().out)
    assert (out["status"], out["incident"]["id"], out["item"]) == ("created", "INC-1", "incident-INC-1")


def test_links_change_only_the_links_and_check_the_contract(registry: Registry) -> None:
    store = incidents.IncidentStore(registry)
    Inbox(registry).receive(opened())
    status, record, _ = store.link("INC-1", {"change": "CHG-40", "deployment": None})
    assert status == "updated"
    assert (record["change"], "deployment" in record) == ("CHG-40", False)
    assert store.link("INC-1", {"change": "CHG-40"})[0] == "unchanged"
    with pytest.raises(incidents.InvalidIncident, match="title"):
        store.link("INC-1", {"title": "inny"})
    with pytest.raises(incidents.InvalidIncident, match="kontraktem"):
        store.link("INC-1", {"change": "zła"})


def test_open_incidents_day(registry: Registry) -> None:
    """Pozycja dostaje datę przyjęcia z zegara rejestru, jak inne pozycje skrzynki (termin liczy się od niej)."""
    item = Inbox(registry).receive(sev1(services=None))["item"]
    assert datetime.strptime(item["received_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC) == registry.now()
    assert date.fromisoformat(waiting.message(item, waiting.ChannelsConfig(url=None))["due"]) > registry.now().date()
