"""Odbiornik dla kilku organizacji (docs/plan-wielodostepnosc.md, krok 6; decyzje 5 i 8; kontrakt 0.44.0).

Sekret trzyma firma (tf, ShipScope, DI Quality, monitoring): organizację wskazuje sekret, którym zgadza się podpis, a
pole `organization`, jeśli jest, musi się z nim zgadzać. Sekret trzyma aplikacja suity (DI Definition, DI Channels):
organizację podaje podpisane pole, brak pola to organizacja domyślna. Niezgodna, nieznana i nieobsługiwana organizacja
dają tę samą odpowiedź 403, bez aliasów i bez zapisu.
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from pdi import agent_audit, agents_pause, connections, contract, receiver, suite_connections, tenancy
from pdi.inbox import Inbox
from tests.test_inbox import gate_event, sign

NOW = datetime(2026, 10, 23, 9, 30, tzinfo=UTC)
TS = str(int(NOW.timestamp()))
ENV = {"tf": "tf-acme-0123456789", "shipscope": "ss-acme-0123456789", "ci_for_sdlc": "ci-app-0123456789"}
GLOBEX = {"tf": "tf-globex-0123456789", "shipscope": "ss-globex-0123456789"}
CONSOLE_SECRET = "console-0123456789"  # noqa: S105 — sekret testowy


@pytest.fixture
def tenants(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tenancy.Tenants:
    monkeypatch.setenv("PDI_SUITE_ORGANIZATION", "acme")
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path / "registry"))
    monkeypatch.setenv("PDI_REGISTRIES_PATH", str(tmp_path / "registries"))
    monkeypatch.setenv(connections.KEY_ENV, base64.b64encode(b"k" * 32).decode())
    monkeypatch.setenv("PDI_TF_SIGNING_SECRET", ENV["tf"])
    (tmp_path / "registries").mkdir()
    found = tenancy.Tenants.from_env()
    found.default.root.mkdir(parents=True)
    found.create("globex")
    found.create("initech")  # rejestr bez sekretów nadawców
    found.store("globex").set("senders", {}, GLOBEX)
    found.check()
    return found


def _serve(tenants: tenancy.Tenants | None, inbox: Inbox) -> Iterator[Any]:
    orgs = receiver.Organizations(inbox, dict(ENV), tenants=tenants, organization="acme")
    srv = receiver.make_server(
        inbox, dict(ENV), port=0, clock=lambda: NOW, organization="acme", organizations=orgs,
        console=suite_connections.ConsoleLink(organization="acme", secret=CONSOLE_SECRET),
    )  # fmt: skip
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def server(tenants: tenancy.Tenants) -> Iterator[Any]:
    yield from _serve(tenants, Inbox(tenants.default))


def call(
    srv: Any, method: str, path: str, body: bytes = b"", *, secret: str, event: str, prefix: str = "x-pdi",
    signed: bytes | None = None,
) -> tuple[int, dict[str, Any], str]:  # fmt: skip
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
    over = body if signed is None else signed
    headers = {f"{prefix}-timestamp": TS, f"{prefix}-signature": sign(TS, over, secret), f"{prefix}-event": event}
    if method == "POST":
        headers["content-type"] = "application/json"
    conn.request(method, path, body=body or None, headers=headers)
    response = conn.getresponse()
    raw = response.read().decode()
    conn.close()
    return response.status, json.loads(raw) if raw else {}, raw


def send(srv: Any, event: dict[str, Any], *, secret: str, sender: str = "tf") -> tuple[int, dict[str, Any], str]:
    return call(srv, "POST", f"/events/{sender}", json.dumps(event).encode(), secret=secret, event=event["type"])


def items(tenants: tenancy.Tenants, alias: str) -> list[str]:
    return [i["id"] for i in Inbox(tenants.of(alias)).items(None)]


def sums(root: Path) -> dict[str, str]:
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


def test_ro01_the_secret_of_a_company_picks_its_organization(server: Any, tenants: tenancy.Tenants) -> None:
    status, answer, _ = send(server, gate_event(), secret=GLOBEX["tf"])
    assert status == 202 and answer["item"] == "evt-gate-1"
    assert items(tenants, "globex") == ["evt-gate-1"] and items(tenants, "acme") == []

    status, _, _ = send(server, gate_event(), secret=ENV["tf"])
    assert status == 202  # to samo `id` w drugiej organizacji to drugie zdarzenie
    assert items(tenants, "acme") == ["evt-gate-1"]
    status, _, _ = send(server, {**gate_event("evt-gate-2"), "organization": "globex"}, secret=GLOBEX["tf"])
    assert status == 202 and set(items(tenants, "globex")) == {"evt-gate-1", "evt-gate-2"}


@pytest.mark.parametrize(
    ("field", "secret", "sender"),
    [
        ("acme", GLOBEX["tf"], "tf"),  # pole niezgodne z sekretem firmy
        ("globex", ENV["tf"], "tf"),  # sekret acme podpisuje zdarzenie jako globex
        ("initech", ENV["ci_for_sdlc"], "ci_for_sdlc"),  # aplikacja suity pisze do każdej organizacji z rejestrem
        ("nieznana", ENV["ci_for_sdlc"], "ci_for_sdlc"),  # organizacji nie ma
    ],
)
def test_ro02_a_wrong_organization_gets_the_same_refusal_and_writes_nothing(
    server: Any, tenants: tenancy.Tenants, field: str, secret: str, sender: str, capfd: pytest.CaptureFixture[str]
) -> None:
    before = {a: sums(tenants.of(a).root) for a in ("acme", "globex", "initech")}
    event = {**gate_event(source=sender), "organization": field}
    status, answer, raw = send(server, event, secret=secret, sender=sender)
    if field == "initech":  # aplikacja suity może pisać do każdej organizacji z rejestrem
        assert status == 202 and items(tenants, "initech") == ["evt-gate-1"]
        return
    assert status == 403 and answer == {"error": receiver.REFUSED}
    assert not any(alias in raw for alias in ("acme", "globex", "initech", "nieznana"))
    assert {a: sums(tenants.of(a).root) for a in ("acme", "globex", "initech")} == before
    out = capfd.readouterr()
    assert "globex" not in out.err and "nieznana" not in out.err


def test_ro03_a_suite_application_names_the_organization_in_the_event(server: Any, tenants: tenancy.Tenants) -> None:
    event = {**gate_event(source="ci_for_sdlc"), "organization": "globex"}
    assert send(server, event, secret=ENV["ci_for_sdlc"], sender="ci_for_sdlc")[0] == 202
    assert items(tenants, "globex") == ["evt-gate-1"]
    assert send(server, gate_event("evt-gate-9", source="ci_for_sdlc"), secret=ENV["ci_for_sdlc"],
                sender="ci_for_sdlc")[0] == 202  # fmt: skip
    assert items(tenants, "acme") == ["evt-gate-9"]  # bez pola: organizacja domyślna
    # Sekret firmy nie podpisuje zdarzeń aplikacji suity.
    assert send(server, event, secret=GLOBEX["tf"], sender="ci_for_sdlc")[0] == 401


def test_ro04_the_agent_log_the_switch_and_the_ping_follow_the_secret(server: Any, tenants: tenancy.Tenants) -> None:
    example = json.loads((Path(contract.__file__).parents[2] / "contract" / "examples" / "agent-audit-event.json")
                         .read_text(encoding="utf-8"))  # fmt: skip
    batch = json.dumps({"records": [{**example, "organization": "globex"}]}).encode()
    status, answer, _ = call(server, "POST", "/audit/tf", batch, secret=GLOBEX["tf"], event="agent.audit")
    assert status == 200 and answer["accepted"] == 1
    assert len(list(agent_audit.records(tenants.of("globex")))) == 1
    assert list(agent_audit.records(tenants.default)) == []
    status, answer, _ = call(server, "POST", "/audit/tf", batch, secret=ENV["tf"], event="agent.audit")
    assert answer["accepted"] == 0  # wpis globex podpisany sekretem acme nie wchodzi do acme

    agents_pause.pause(tenants.of("globex"), by="Ola", reason="test")
    path = "/agents/status"
    status, answer, _ = call(server, "GET", path, secret=GLOBEX["tf"], event="agents.status", signed=path.encode())
    assert status == 200 and answer["paused"] is True
    status, answer, _ = call(server, "GET", path, secret=ENV["tf"], event="agents.status", signed=path.encode())
    assert status == 200 and answer["paused"] is False

    ping = call(server, "GET", "/events/shipscope", secret=GLOBEX["shipscope"], event="ping", prefix="x-shipscope")
    assert ping[0] == 200 and "globex" not in ping[2]


def test_ro05_the_model_is_remembered_per_organization(tenants: tenancy.Tenants) -> None:
    from pdi import suite_login, suite_model

    link = suite_model.ModelLink(
        config=suite_login.SuiteConfig("https://id.example", "di-decision", "s", "acme"),
        url="https://id.example/api/suite/model-connection", model_client_id="m", model_client_secret=None,
    )  # fmt: skip
    orgs = receiver.Organizations(Inbox(tenants.default), {}, tenants=tenants, organization="acme", model=link)
    default = suite_model.SuiteModel(link)
    globex = orgs.suite_model("globex", default)
    assert orgs.suite_model("acme", default) is default
    assert globex is not None and globex is not default and globex.link.config.organization == "globex"
    assert orgs.suite_model("globex", default) is globex


def test_ro06_admin_console_asks_about_an_organization_with_a_registry(server: Any) -> None:
    path = f"{suite_connections.SUMMARY_PATH}?organization=globex"
    status, answer, _ = call(server, "GET", path, secret=CONSOLE_SECRET, event="", prefix="x-di", signed=path.encode())
    assert status == 200 and answer["organization"] == "globex" and len(answer["connections"]) == 1
    path = f"{suite_connections.SUMMARY_PATH}?organization=nieznana"
    status, answer, _ = call(server, "GET", path, secret=CONSOLE_SECRET, event="", prefix="x-di", signed=path.encode())
    assert status == 200 and answer["connections"] == []  # jak dotąd dla obcej organizacji


def test_ro07_a_sender_secret_reused_in_another_organization_stops_the_start(
    tenants: tenancy.Tenants, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenants.store("initech").set("senders", {}, {"tf": ENV["tf"]})  # sekret z PDI_TF_SIGNING_SECRET
    with pytest.raises(tenancy.TenancyError, match="PDI_TF_SIGNING_SECRET"):
        tenants.check()


def test_ro08_with_one_organization_an_event_of_another_is_refused(tmp_path: Path) -> None:
    from pdi.registry import Registry

    inbox = Inbox(Registry(tmp_path, organization="acme"))
    for srv in _serve(None, inbox):
        assert send(srv, gate_event(), secret=ENV["tf"])[0] == 202  # bez pola: jak dotąd
        assert send(srv, {**gate_event("evt-gate-2"), "organization": "acme"}, secret=ENV["tf"])[0] == 202
        status, answer, _ = send(srv, {**gate_event("evt-gate-3"), "organization": "globex"}, secret=ENV["tf"])
        assert status == 403 and answer == {"error": receiver.REFUSED}
        assert [i["id"] for i in inbox.items(None)] == ["evt-gate-1", "evt-gate-2"]


def test_ro09_the_contract_takes_the_organization_in_the_envelope() -> None:
    assert contract.CONTRACT_VERSION == "0.44.0"
    assert contract.rules_broken("event", {**gate_event(), "organization": "globex"}) == []
    assert contract.rules_broken("event", {**gate_event(), "organization": "Globex!"}) != []
