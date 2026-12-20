"""AN2 krok 3: strona „Incidents” konsoli — zgłoszenie każdej roli, rozwiązanie i powiązania dla editor i admin,
pozycja „Rollback czy naprawa do przodu?” na stronie bramki."""

from __future__ import annotations

from typing import Any

import pytest

from pdi import console, incidents, operating_model, service_catalog
from pdi.inbox import Inbox
from pdi.registry import Registry
from tests.test_ask_team import sign_in
from tests.test_console import TOKEN, _get, _post, _serve
from tests.test_console_suite import Console, FakeIssuer
from tests.test_incidents import CATALOG, opened, write_catalog


@pytest.fixture(autouse=True)
def _environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PDI_SUITE_ORGANIZATION", raising=False)
    monkeypatch.delenv(service_catalog.ENV_PATH, raising=False)
    monkeypatch.delenv(operating_model.ENV_PATH, raising=False)
    monkeypatch.delenv("PDI_DECIDED_BY", raising=False)


def report(**fields: str) -> dict[str, Any]:
    return {"t": TOKEN, "title": "Checkout returns 500", "severity": "sev1", "environment": "prod", **fields}


def test_the_page_lists_open_and_resolved_incidents(registry: Registry) -> None:
    inbox = Inbox(registry)
    inbox.receive(opened())
    inbox.receive(opened("evt-2", source_id="alertmanager:b", severity="sev3", title="Slow <search>"))
    inbox.incidents.resolve("INC-2", resolved_at="2026-12-19T10:12:00Z")
    server, url = _serve(console.Deps(registry, checkout=None, inbox=inbox))
    try:
        status, body, _ = _get(f"{url}/incidents?t={TOKEN}")
    finally:
        server.shutdown()
    page = body.decode()
    assert status == 200
    open_part, resolved_part = page.split("Report an incident", 1)
    assert "INC-1" in open_part and "Waiting for a decision" in open_part
    assert "/gate/incident-INC-1" in open_part
    assert "Slow &lt;search&gt;" in resolved_part and "<search>" not in page
    assert "1 h 00 min" in resolved_part  # 09:12 → 10:12
    assert 'aria-current="page" href="/incidents' in page or 'href="/incidents?t=' in page


def test_reporting_opens_the_incident_and_the_response_item(registry: Registry) -> None:
    write_catalog(registry, CATALOG)
    deps = console.Deps(registry, checkout=None)
    server, url = _serve(deps)
    try:
        status, body = _post(f"{url}/incidents?t={TOKEN}", report(services="charging-app", change="chg-7"))
        gate_status, gate, _ = _get(f"{url}/gate/incident-INC-1?t={TOKEN}")
    finally:
        server.shutdown()
    record = incidents.IncidentStore(registry).get("INC-1")
    assert status == 200 and "INC-1 · Checkout returns 500" in body.decode()
    assert (record["severity"], record["services"], record["change"]) == ("sev1", ["charging-app"], "CHG-7")
    assert record["detected_by"] == {"kind": "person", "name": "console"}
    assert deps.inbox.get("incident-INC-1")["owners"][0]["owner"]["name"] == "Anna"
    page = gate.decode()
    assert gate_status == 200
    assert "Incident response" in page and "Rollback czy naprawa do przodu?" in page
    for label in ("Roll back", "Fix forward", "Turn the flag off", "No action"):
        assert label in page
    assert "Service owners (service catalog)" in page and "Anna" in page
    assert "DI Release is not connected" in page
    assert "Anna <small>(service owner, notified;" in page


def test_a_bad_report_comes_back_with_the_reason(registry: Registry) -> None:
    server, url = _serve(console.Deps(registry, checkout=None))
    try:
        status, body = _post(f"{url}/incidents?t={TOKEN}", report(title=" ", severity="sev9", services_text="Bad Name"))
    finally:
        server.shutdown()
    page = body.decode()
    assert status == 400 and "Not reported." in page
    assert "Choose a severity." in page and "Not a service name: Bad, Name" in page
    assert incidents.IncidentStore(registry).all() == []


def test_resolving_and_linking_from_the_incident_page(registry: Registry) -> None:
    inbox = Inbox(registry)
    inbox.receive(opened())
    server, url = _serve(console.Deps(registry, checkout=None, inbox=inbox))
    try:
        linked, _ = _post(
            f"{url}/incidents/INC-1/links?t={TOKEN}",
            {"t": TOKEN, "services_text": "document-processing", "change": "CHG-40", "environment": "prod",
             "deployment_service": "document-processing", "deployment_version": "2.14.1",
             "deployed_at": "2026-12-19 08:50"},
        )  # fmt: skip
        bad, bad_body = _post(f"{url}/incidents/INC-1/resolve?t={TOKEN}", {"t": TOKEN, "resolved_at": "wczoraj"})
        done, body = _post(f"{url}/incidents/INC-1/resolve?t={TOKEN}", {"t": TOKEN, "resolved_at": ""})
    finally:
        server.shutdown()
    record = inbox.incidents.get("INC-1")
    assert linked == 200 and done == 200
    assert record["change"] == "CHG-40"
    assert record["deployment"] == {
        "service": "document-processing",
        "version": "2.14.1",
        "deployed_at": "2026-12-19T08:50:00Z",
    }
    assert bad == 400 and "Resolved at is YYYY-MM-DD HH:MM" in bad_body.decode()
    assert record["status"] == "resolved" and "Mark resolved" not in body.decode()


def test_deciding_the_response_on_the_gate_page(registry: Registry, monkeypatch: pytest.MonkeyPatch) -> None:
    inbox = Inbox(registry)
    inbox.receive(opened())
    deps = console.Deps(registry, checkout=None, inbox=inbox)
    server, url = _serve(deps)
    try:
        status, _ = _post(
            f"{url}/inbox/incident-INC-1/decide?t={TOKEN}",
            {"t": TOKEN, "outcome": "flag_off", "statement": "Wyłączamy flagę.", "why": "Najszybciej."},
        )
        _, page, _ = _get(f"{url}/incidents/INC-1?t={TOKEN}")
    finally:
        server.shutdown()
    record = inbox.incidents.get("INC-1")
    assert status in (200, 303)
    assert record["response"] == "flag_off" and record["decision"].startswith("DEC-")
    assert "Turn the flag off" in page.decode() and f"/decisions/{record['decision']}" in page.decode()


# --- tryb suity: role ---


@pytest.fixture
def app(registry: Registry, monkeypatch: pytest.MonkeyPatch) -> Any:
    console_app = Console(registry, FakeIssuer(), monkeypatch)
    yield console_app
    console_app.close()


def form(**fields: str) -> dict[str, str]:
    return {"title": "Login fails", "severity": "sev2", "environment": "prod", **fields}


def test_a_viewer_reports_but_does_not_resolve(app: Console, registry: Registry) -> None:
    viewer = sign_in(app, "s-3", "Trzecia Osoba", ["viewer"])
    status, headers, _, _ = app.request("POST", "/incidents", cookie=viewer, form=form())
    record = incidents.IncidentStore(registry).get("INC-1")
    assert (status, headers["location"]) == (303, "/incidents/INC-1")
    assert record["detected_by"] == {"kind": "person", "name": "Trzecia Osoba", "id": "s-3"}

    page_status, _, page, _ = app.request("GET", "/incidents/INC-1", cookie=viewer)
    assert page_status == 200 and "Mark resolved" not in page and "An editor or admin resolves" in page
    for action in ("resolve", "links"):
        refused, _, _, _ = app.request("POST", f"/incidents/INC-1/{action}", cookie=viewer, form={"change": "CHG-1"})
        assert refused == 403
    assert incidents.IncidentStore(registry).get("INC-1")["status"] == "open"


def test_an_editor_resolves(app: Console, registry: Registry) -> None:
    editor = sign_in(app, "s-ola", "Ola Test", ["editor"])
    app.request("POST", "/incidents", cookie=editor, form=form())
    page_status, _, page, _ = app.request("GET", "/incidents/INC-1", cookie=editor)
    assert page_status == 200 and "Mark resolved" in page and "Save links" in page
    status, headers, _, _ = app.request("POST", "/incidents/INC-1/resolve", cookie=editor, form={"resolved_at": ""})
    assert (status, headers["location"]) == (303, "/incidents/INC-1")
    assert incidents.IncidentStore(registry).get("INC-1")["status"] == "resolved"


def test_a_report_from_another_site_is_refused(app: Console, registry: Registry) -> None:
    viewer = sign_in(app, "s-3", "Trzecia Osoba", ["viewer"])
    status, _, _, _ = app.request("POST", "/incidents", cookie=viewer, form=form(), origin_value="https://evil.example")
    assert status == 403
    assert incidents.IncidentStore(registry).all() == []


def test_the_incident_page_of_an_unknown_number_is_404(app: Console) -> None:
    viewer = sign_in(app, "s-3", "Trzecia Osoba", ["viewer"])
    assert app.request("GET", "/incidents/INC-99", cookie=viewer)[0] == 404
