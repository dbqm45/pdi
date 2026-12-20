"""Incydenty (AN2, kontrakt 0.41.0): rekord INC-n, idempotencja po source_id, odbiornik /events/monitor, CLI."""

from __future__ import annotations

import copy
import json
import subprocess
import threading
from collections.abc import Iterator
from http.server import HTTPServer
from pathlib import Path
from typing import Any

import pytest
import yaml

from pdi import incidents, records, service_catalog
from pdi.contract import CONTRACT_DIR
from pdi.contract import errors as contract_errors
from pdi.inbox import Inbox, InvalidEvent
from pdi.receiver import make_server
from pdi.registry import Registry
from tests.test_receiver import NOW, TF_SECRET, encode, post

EXAMPLES = CONTRACT_DIR / "examples"
OPENED = json.loads((EXAMPLES / "event-incident.opened.json").read_text(encoding="utf-8"))
CATALOG = json.loads((EXAMPLES / "service-catalog.json").read_text(encoding="utf-8"))
MONITOR_SECRET = "s-monitor"  # noqa: S105 — sekret testowy


@pytest.fixture(autouse=True)
def _environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PDI_SUITE_ORGANIZATION", raising=False)
    monkeypatch.delenv(service_catalog.ENV_PATH, raising=False)


@pytest.fixture
def inbox(registry: Registry) -> Inbox:
    return Inbox(registry)


def opened(event_id: str = "evt-inc-1", **payload: Any) -> dict[str, Any]:
    event = copy.deepcopy(OPENED)
    event["id"] = event_id
    event["payload"].update(payload)
    event["payload"] = {k: v for k, v in event["payload"].items() if v is not None}
    return event


def resolved(event_id: str = "evt-inc-2", resolved_at: str = "2026-12-19T10:03:00Z", **payload: Any) -> dict[str, Any]:
    event = opened(event_id, resolved_at=resolved_at, **payload)
    event["type"] = "incident.resolved"
    return event


def write_catalog(registry: Registry, data: dict[str, Any]) -> None:
    registry.root.mkdir(parents=True, exist_ok=True)
    (registry.root / service_catalog.CATALOG_FILE).write_text(yaml.safe_dump(data), encoding="utf-8")


def test_the_test_events_and_the_contract_examples_are_valid() -> None:
    assert contract_errors("event", opened()) == []
    assert contract_errors("event", resolved()) == []
    assert contract_errors("incident", json.loads((EXAMPLES / "incident.json").read_text(encoding="utf-8"))) == []


def test_an_opened_incident_gets_the_next_number(inbox: Inbox, registry: Registry) -> None:
    first = inbox.receive(opened())
    second = inbox.receive(opened("evt-inc-9", source_id="alertmanager:other"))
    saved = incidents.IncidentStore(registry).get(first["incident"])

    assert (first["status"], first["incident"], second["incident"]) == ("created", "INC-1", "INC-2")
    assert (saved["status"], saved["organization"], saved["severity"]) == ("open", "local", "sev2")
    assert saved["deployment"] == {"service": "document-processing", "version": "2.14.0",
                                   "deployed_at": "2026-12-19T08:55:00Z"}  # fmt: skip
    assert (saved["change"], saved["updated_at"]) == ("CHG-12", "2026-10-23T09:30:00Z")
    assert contract_errors("incident", saved) == []
    assert [i["id"] for i in inbox.items(None)] == ["incident-INC-1", "incident-INC-2"]  # sev2: decyzja o reakcji
    assert (registry.root / "incidents" / "INC-1.json").is_file()


def test_the_same_source_id_twice_is_one_incident(inbox: Inbox, registry: Registry) -> None:
    first = inbox.receive(opened())
    again = inbox.receive(opened("evt-inc-repeat", title="Uploads still failing"))

    assert (again["status"], again["incident"]) == ("duplicate", first["incident"])
    assert len(incidents.IncidentStore(registry).all()) == 1
    assert incidents.IncidentStore(registry).get("INC-1")["title"] == OPENED["payload"]["title"]


def test_resolving_closes_the_open_incident_and_a_repeat_changes_nothing(inbox: Inbox, registry: Registry) -> None:
    inbox.receive(opened())
    done = inbox.receive(resolved())
    again = inbox.receive(resolved("evt-inc-3", resolved_at="2026-12-19T11:00:00Z"))
    saved = incidents.IncidentStore(registry).get("INC-1")

    assert (done["status"], done["incident"], again["status"]) == ("resolved", "INC-1", "duplicate")
    assert (saved["status"], saved["resolved_at"]) == ("resolved", "2026-12-19T10:03:00Z")
    assert incidents.restore_minutes(saved) == 51
    assert contract_errors("incident", saved) == []


def test_resolved_without_an_opening_is_recorded_as_resolved(inbox: Inbox, registry: Registry) -> None:
    result = inbox.receive(resolved())
    saved = incidents.IncidentStore(registry).get(result["incident"])

    assert (result["status"], saved["status"], saved["opened_at"]) == ("created", "resolved", "2026-12-19T09:12:00Z")
    assert incidents.commit_message("created", saved) == "incident INC-1: recorded as resolved (sev2)"


def test_resolved_before_opened_is_refused(inbox: Inbox, registry: Registry) -> None:
    with pytest.raises(InvalidEvent, match="przed otwarciem"):
        inbox.receive(resolved(resolved_at="2026-12-19T09:00:00Z"))
    assert incidents.IncidentStore(registry).all() == []


@pytest.mark.parametrize(
    ("field", "value"), [("incident", "INC-7"), ("response", "rollback"), ("report", "incidents/INC-7.md")]
)
def test_the_monitor_does_not_send_what_pdi_or_a_person_sets(inbox: Inbox, field: str, value: str) -> None:
    with pytest.raises(InvalidEvent, match=field):
        inbox.receive(resolved(**{field: value}))


def test_only_incident_events_come_from_the_monitor_and_only_from_it(inbox: Inbox) -> None:
    with pytest.raises(InvalidEvent):
        inbox.receive({**opened(), "source": "tf"})


def test_a_service_outside_the_catalog_is_refused(inbox: Inbox, registry: Registry) -> None:
    write_catalog(registry, CATALOG)

    with pytest.raises(InvalidEvent, match="spoza katalogu usług: billing"):
        inbox.receive(opened(services=["document-processing", "billing"]))
    with pytest.raises(InvalidEvent, match="spoza katalogu usług: billing"):
        inbox.receive(opened(deployment={"service": "billing", "version": "1.0.0"}))
    assert incidents.IncidentStore(registry).all() == []


def test_with_the_catalog_the_incident_takes_its_organization(inbox: Inbox, registry: Registry) -> None:
    write_catalog(registry, CATALOG)

    result = inbox.receive(opened())

    assert incidents.IncidentStore(registry).get(result["incident"])["organization"] == "ck-global"


def test_a_catalog_of_another_organization_is_refused(
    inbox: Inbox, registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_catalog(registry, CATALOG)
    monkeypatch.setenv("PDI_SUITE_ORGANIZATION", "acme")

    with pytest.raises(InvalidEvent, match="organizacji „ck-global”, a ta instalacja „acme”"):
        inbox.receive(opened())
    assert incidents.IncidentStore(registry).all() == []


def test_the_configured_organization_is_on_the_record(
    inbox: Inbox, registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PDI_SUITE_ORGANIZATION", "acme")

    result = inbox.receive(opened())

    assert incidents.IncidentStore(registry).get(result["incident"])["organization"] == "acme"


def test_numbers_skip_a_file_written_meanwhile(registry: Registry) -> None:
    store = incidents.IncidentStore(registry)
    store.open({k: OPENED["payload"][k] for k in ("title", "severity", "opened_at", "detected_by")})
    taken = registry.root / "incidents" / "INC-2.json"
    original = store.all

    def stale() -> list[dict[str, Any]]:  # another writer took INC-2 after the store looked
        found = original()
        taken.write_text(json.dumps({**found[0], "id": "INC-2"}), encoding="utf-8")
        return found

    store.all = stale  # type: ignore[method-assign]
    _, record, _ = store.open({k: OPENED["payload"][k] for k in ("title", "severity", "opened_at", "detected_by")})

    assert record["id"] == "INC-3"


def test_mttr_is_the_median_of_resolved_incidents() -> None:
    def one(opened_at: str, resolved_at: str | None) -> dict[str, Any]:
        status = "resolved" if resolved_at else "open"
        return {"status": status, "opened_at": opened_at, **({"resolved_at": resolved_at} if resolved_at else {})}

    found = [
        one("2026-12-01T10:00:00Z", "2026-12-01T10:30:00Z"),
        one("2026-12-02T10:00:00Z", "2026-12-02T12:00:00Z"),
        one("2026-12-03T10:00:00Z", "2026-12-03T10:10:00Z"),
        one("2026-12-04T10:00:00Z", None),
    ]

    assert incidents.mttr_minutes(found) == 30
    assert incidents.mttr_minutes(found[3:]) is None


def test_an_incident_is_committed_to_the_registry_repo(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "reg")
    registry.root.mkdir()
    subprocess.run(["git", "init", "-q", str(registry.root)], check=True)
    for key, value in (("user.name", "t"), ("user.email", "t@t")):
        subprocess.run(["git", "-C", str(registry.root), "config", key, value], check=True)
    inbox = Inbox(registry)

    assert "warning" not in inbox.receive(opened())
    assert "warning" not in inbox.receive(resolved())
    inbox.receive(resolved("evt-inc-3"))

    log = subprocess.run(["git", "-C", str(registry.root), "log", "--format=%s"], capture_output=True, text=True)
    assert log.stdout.split("\n")[:2] == ["incident INC-1: resolved (sev2)", "incident INC-1: opened (sev2)"]
    assert len(log.stdout.strip().split("\n")) == 2


# --- odbiornik ---


@pytest.fixture
def monitor_server(registry: Registry) -> Iterator[HTTPServer]:
    srv = make_server(Inbox(registry), {"tf": TF_SECRET, "monitor": MONITOR_SECRET}, port=0, clock=lambda: NOW)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def post_incident(server: HTTPServer, event: dict[str, Any], **kwargs: Any) -> tuple[int, dict[str, Any]]:
    options: dict[str, Any] = {"path": "/events/monitor", "event": event["type"], "prefix": "x-pdi"}
    return post(server, encode(event), **{**options, "secret": MONITOR_SECRET, **kwargs})


def test_the_receiver_answers_202_with_the_number_and_200_on_a_repeat(monitor_server: HTTPServer) -> None:
    status, answer = post_incident(monitor_server, opened())
    again, again_answer = post_incident(monitor_server, opened("evt-inc-other-delivery"))
    closed, closed_answer = post_incident(monitor_server, resolved())

    assert (status, answer["status"], answer["incident"]) == (202, "created", "INC-1")
    assert (again, again_answer["status"], again_answer["incident"]) == (200, "duplicate", "INC-1")
    assert (closed, closed_answer["status"], closed_answer["incident"]) == (200, "resolved", "INC-1")


def test_the_receiver_needs_the_monitor_signature(monitor_server: HTTPServer, registry: Registry) -> None:
    wrong_secret, _ = post_incident(monitor_server, opened(), secret=TF_SECRET)
    bad_signature, _ = post_incident(monitor_server, opened(), signature="v1=00")
    old, _ = post_incident(monitor_server, opened(), timestamp=str(int(NOW.timestamp()) - 3600))

    assert (wrong_secret, bad_signature, old) == (401, 401, 401)
    assert incidents.IncidentStore(registry).all() == []


def test_the_receiver_refuses_an_incident_sent_on_another_path(monitor_server: HTTPServer) -> None:
    status, _ = post(monitor_server, encode(opened()), path="/events/tf", event="incident.opened", prefix="x-pdi",
                     secret=TF_SECRET)  # fmt: skip

    assert status == 400


def test_the_monitor_path_without_a_secret_is_404(registry: Registry) -> None:
    srv = make_server(Inbox(registry), {"tf": TF_SECRET}, port=0, clock=lambda: NOW)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        status, _ = post_incident(srv, opened())
    finally:
        srv.shutdown()
        srv.server_close()

    assert status == 404


# --- pdi-records incident ---


def run_records(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    try:
        records.main(argv)
        code = 0
    except SystemExit as e:
        code = int(e.code or 0)
    out, err = capsys.readouterr()
    return code, out, err


def test_the_cli_opens_resolves_and_lists_incidents(
    registry: Registry, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(registry.root))
    argv = ["incident", "open", "--title", "Checkout down", "--severity", "sev1", "--by", "Ola Nowak",
            "--service", "charging-app", "--environment", "prod", "--deployment", "charging-app@3.1.0",
            "--opened-at", "2026-12-19T09:00:00Z"]  # fmt: skip
    code, out, _ = run_records(argv, capsys)
    opened_record = json.loads(out)["incident"]

    assert (code, opened_record["id"], opened_record["detected_by"]) == (0, "INC-1", {"kind": "person",
                                                                                     "name": "Ola Nowak"})  # fmt: skip
    assert opened_record["deployment"] == {"service": "charging-app", "version": "3.1.0"}

    code, out, _ = run_records(["incident", "resolve", "INC-1", "--resolved-at", "2026-12-19T09:45:00Z"], capsys)
    assert (code, json.loads(out)["status"]) == (0, "resolved")

    code, out, _ = run_records(["incident", "list", "--status", "resolved"], capsys)
    listed = json.loads(out)
    assert ([i["id"] for i in listed["incidents"]], listed["mttr_minutes"]) == (["INC-1"], 45)


def test_the_cli_refuses_what_the_contract_refuses(
    registry: Registry, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(registry.root))

    missing, _, missing_err = run_records(["incident", "open", "--severity", "sev3"], capsys)
    bad_url, _, bad_url_err = run_records(["incident", "open", "--title", "T", "--severity", "sev3", "--by", "A",
                                           "--url", "http://x.example"], capsys)  # fmt: skip
    unknown, _, unknown_err = run_records(["incident", "resolve", "INC-5"], capsys)

    assert (missing, "--title, --by" in missing_err) == (2, True)
    assert (bad_url, "url" in bad_url_err) == (1, True)
    assert (unknown, "INC-5" in unknown_err) == (1, True)
    assert incidents.IncidentStore(registry).all() == []
