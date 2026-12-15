"""Dziennik działań agentów (AN15, kontrakt 0.39.0): zapis, idempotencja, odmowy, polecenie, trasa odbiornika."""

from __future__ import annotations

import copy
import http.client
import io
import json
import threading
from collections.abc import Iterator
from http.server import HTTPServer
from pathlib import Path
from typing import Any

import pytest
import yaml

from pdi import agent_audit, ai_inventory, records
from pdi.contract import CONTRACT_DIR
from pdi.inbox import Inbox
from pdi.receiver import AUDIT_EVENT, AUDIT_PATH, MAX_AUDIT_BODY, make_server
from pdi.registry import Registry
from tests.test_receiver import NOW, TF_SECRET, post

EXAMPLE = json.loads((CONTRACT_DIR / "examples" / "agent-audit-event.json").read_text(encoding="utf-8"))
INVENTORY = json.loads((CONTRACT_DIR / "examples" / "ai-inventory.json").read_text(encoding="utf-8"))


def record(n: int = 1, **changes: Any) -> dict[str, Any]:
    out = copy.deepcopy(EXAMPLE)
    out["id"] = f"audit-record-{n:04d}"
    out.update(changes)
    return out


@pytest.fixture
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Registry:
    monkeypatch.delenv(ai_inventory.ENV_PATH, raising=False)
    monkeypatch.delenv("PDI_SERVICE_CATALOG", raising=False)
    monkeypatch.delenv("PDI_SUITE_ORGANIZATION", raising=False)
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path / "registry"))
    return Registry(tmp_path / "registry")


def test_au1_batch_is_written_by_month_and_repeats_are_skipped(registry: Registry) -> None:
    batch = [record(1), record(2, at="2026-11-30T23:59:59Z")]

    first = agent_audit.record_batch(registry, batch, organization="ck-global")
    again = agent_audit.record_batch(registry, batch, organization="ck-global")

    assert first == {"accepted": 2, "duplicates": 0, "unknown_ai_system": 0, "refused": []}
    assert again == {"accepted": 0, "duplicates": 2, "unknown_ai_system": 0, "refused": []}
    folder = agent_audit.audit_dir(registry)
    assert sorted(p.name for p in folder.glob("*.jsonl")) == ["2026-11.jsonl", "2026-12.jsonl"]
    lines = (folder / "2026-12.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line) for line in lines] == [batch[0]]


def test_au2_bad_records_are_refused_one_by_one_without_their_values(registry: Registry) -> None:
    no_owner = record(2)
    del no_owner["agent"]["owner"]
    with_prompt = record(3, prompt="tajny prompt z kluczem sk-123")
    batch = [record(1), no_owner, with_prompt, "nie obiekt", record(5, organization="other-org")]

    result = agent_audit.record_batch(registry, batch, organization="ck-global")

    assert result["accepted"] == 1
    assert [r["index"] for r in result["refused"]] == [1, 2, 3, 4]
    assert "agent: 'owner' is a required property" in result["refused"][0]["reason"]
    assert "sk-123" not in json.dumps(result) and "tajny" not in json.dumps(result)
    assert result["refused"][3]["reason"] == "organization: ta instalacja DI Decision obsługuje inną organizację"


def test_au3_without_an_organization_any_is_accepted_and_the_batch_shape_is_checked(registry: Registry) -> None:
    assert agent_audit.record_batch(registry, [record(1, organization="other-org")], organization=None)["accepted"] == 1
    with pytest.raises(agent_audit.BadBatch, match="oczekiwana lista"):
        agent_audit.record_batch(registry, {"id": "x"}, organization=None)
    with pytest.raises(agent_audit.BadBatch, match="najwyżej"):
        agent_audit.record_batch(registry, [record(1)] * (agent_audit.MAX_BATCH + 1), organization=None)


def test_au4_a_system_outside_the_inventory_is_kept_and_counted(registry: Registry) -> None:
    (registry.root).mkdir(parents=True, exist_ok=True)
    (registry.root / ai_inventory.INVENTORY_FILE).write_text(yaml.safe_dump(INVENTORY), encoding="utf-8")

    result = agent_audit.record_batch(registry, [record(1), record(2, ai_system="not-in-inventory")], organization=None)

    assert (result["accepted"], result["unknown_ai_system"]) == (2, 1)


def test_au5_show_filters_newest_first(registry: Registry) -> None:
    other = record(3, at="2026-12-15T10:00:00Z", change="CHG-13")
    other["agent"] = {**other["agent"], "name": "ola", "id": "agent-ola"}
    agent_audit.record_batch(registry, [record(1), record(2, at="2026-11-02T08:00:00Z"), other], organization=None)
    with (agent_audit.audit_dir(registry) / "2026-12.jsonl").open("a", encoding="utf-8") as month:
        month.write("uszkodzony wiersz\n")

    newest_first = ["audit-record-0003", "audit-record-0001", "audit-record-0002"]
    assert [r["id"] for r in agent_audit.show(registry)] == newest_first
    assert [r["id"] for r in agent_audit.show(registry, agent="jan")] == ["audit-record-0001", "audit-record-0002"]
    assert [r["id"] for r in agent_audit.show(registry, agent="agent-ola")] == ["audit-record-0003"]
    assert [r["id"] for r in agent_audit.show(registry, change="CHG-12", month="2026-11")] == ["audit-record-0002"]
    assert len(agent_audit.show(registry, limit=1)) == 1


def test_au6_cli_import_and_show(
    registry: Registry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PDI_SUITE_ORGANIZATION", "ck-global")
    export = tmp_path / "audit.jsonl"
    export.write_text("\n".join(json.dumps(record(n)) for n in range(1, 4)) + "\n\n", encoding="utf-8")

    records.main(["audit", "import", str(export)])
    assert json.loads(capsys.readouterr().out) == {
        "accepted": 3, "duplicates": 0, "unknown_ai_system": 0, "refused": []
    }  # fmt: skip

    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(record(1)) + "\n{zły json\n"))
    with pytest.raises(SystemExit) as refused:
        records.main(["audit", "import", "-"])
    answer = json.loads(capsys.readouterr().out)
    assert refused.value.code == 1 and (answer["duplicates"], answer["refused"][0]["index"]) == (1, 1)

    records.main(["audit", "show", "--limit", "2"])
    assert len(json.loads(capsys.readouterr().out)["records"]) == 2

    with pytest.raises(SystemExit) as no_file:
        records.main(["audit", "import"])
    assert no_file.value.code == 2


# --- trasa odbiornika ---


@pytest.fixture
def server(registry: Registry) -> Iterator[HTTPServer]:
    srv = make_server(Inbox(registry), {"tf": TF_SECRET}, port=0, clock=lambda: NOW, organization="ck-global")
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def send(server: HTTPServer, body: bytes, **kwargs: Any) -> tuple[int, dict[str, Any]]:
    options: dict[str, Any] = {"path": AUDIT_PATH, "event": AUDIT_EVENT, "prefix": "x-pdi", "secret": TF_SECRET}
    return post(server, body, **{**options, **kwargs})


def test_au7_signed_batch_is_recorded(server: HTTPServer, registry: Registry) -> None:
    body = json.dumps({"records": [record(1), record(2, organization="other-org")]}).encode()

    status, answer = send(server, body)

    assert status == 200 and answer["accepted"] == 1 and answer["refused"][0]["index"] == 1
    assert [r["id"] for r in agent_audit.show(registry)] == ["audit-record-0001"]


def test_au8_refusals_of_the_route(server: HTTPServer) -> None:
    body = json.dumps({"records": [record(1)]}).encode()

    assert send(server, body, signature="v1=00")[0] == 401
    assert send(server, body, event="run.started")[0] == 400
    assert send(server, b"[]")[0] == 400
    assert send(server, json.dumps({"records": [], "extra": 1}).encode())[0] == 400
    assert send(server, json.dumps({"records": {}}).encode())[0] == 400
    assert send(server, b"{")[0] == 400
    # Odbiornik odmawia po samym nagłówku, więc wysyłamy tylko nagłówki: zapis 512 KB po odpowiedzi to zerwany potok.
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    conn.putrequest("POST", AUDIT_PATH)
    conn.putheader("X-PDI-Event", AUDIT_EVENT)
    conn.putheader("Content-Length", str(MAX_AUDIT_BODY + 1))
    conn.endheaders()
    assert conn.getresponse().status == 413
    conn.close()


def test_au9_without_the_tf_secret_the_route_is_404(registry: Registry) -> None:
    srv = make_server(Inbox(registry), {"shipscope": "s"}, port=0, clock=lambda: NOW)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        assert send(srv, json.dumps({"records": []}).encode())[0] == 404
    finally:
        srv.shutdown()
        srv.server_close()
