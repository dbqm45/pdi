"""Wyłącznik agentów organizacji (AN6, docs/plan-an6-wylacznik-agentow.md): stan w rejestrze, polecenie, odbiornik."""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from pdi import agents_pause, records
from pdi.changes import ChangeStore
from pdi.flow import new_state
from pdi.inbox import Inbox
from pdi.receiver import make_server
from pdi.registry import Registry

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
SECRET = "tf-secret"  # noqa: S105 - sekret testowy


@pytest.fixture
def registry(tmp_path: Path) -> Registry:
    return Registry(tmp_path / "registry", clock=lambda: NOW)


def test_ap01_running_by_default(registry: Registry) -> None:
    assert agents_pause.status(registry) == {"paused": False, "change_paused": None}


def test_ap02_pause_and_resume_keep_who_when_why(registry: Registry) -> None:
    paused = agents_pause.pause(registry, by="Ola", reason="koszt modelu poza budżetem")
    assert paused["paused"] is True
    assert (paused["by"], paused["since"], paused["reason"]) == (
        "Ola",
        "2026-11-30T12:00:00Z",
        "koszt modelu poza budżetem",
    )
    assert agents_pause.status(registry)["paused"] is True
    resumed = agents_pause.resume(registry, by="Ola")
    assert resumed == {"paused": False, "change_paused": None}
    history = agents_pause.history(registry)
    assert [(h["action"], h["by"]) for h in history] == [("pause", "Ola"), ("resume", "Ola")]


def test_ap03_pause_needs_a_person_and_a_reason(registry: Registry) -> None:
    with pytest.raises(ValueError, match="kto"):
        agents_pause.pause(registry, by=" ", reason="x")
    with pytest.raises(ValueError, match="powód"):
        agents_pause.pause(registry, by="Ola", reason="")


def test_ap04_status_names_the_paused_change(registry: Registry) -> None:
    state = new_state("CHG-12")
    state["paused"] = {"since": "2026-11-29T08:00:00Z", "item": "abc", "reason": "decyzja po 2 × terminie (OM1)"}
    ChangeStore(registry).save(state)
    got = agents_pause.status(registry, change="CHG-12")
    assert got["paused"] is False
    assert got["change_paused"] == state["paused"]
    assert agents_pause.status(registry, change="CHG-99")["change_paused"] is None
    with pytest.raises(ValueError, match="klucz"):
        agents_pause.status(registry, change="../etc")


def test_ap05_cli(registry: Registry, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(registry.root))
    records.main(["agents", "pause", "--by", "Ola", "--reason", "wyciek klucza"])
    assert json.loads(capsys.readouterr().out)["paused"] is True
    records.main(["agents", "status"])
    assert json.loads(capsys.readouterr().out)["reason"] == "wyciek klucza"
    records.main(["agents", "resume", "--by", "Ola"])
    assert json.loads(capsys.readouterr().out)["paused"] is False


def test_ap06_no_new_phase_while_agents_are_paused(registry: Registry) -> None:
    inbox = Inbox(registry)
    assert inbox.agents_paused() is None
    agents_pause.pause(registry, by="Ola", reason="zły model")
    assert inbox.agents_paused() == "agenci wstrzymani w organizacji (Ola: zły model)"


# --- odbiornik: podpisany GET /agents/status, tylko dla tf ---


@pytest.fixture
def served(registry: Registry) -> Iterator[str]:
    server = make_server(Inbox(registry), {"tf": SECRET}, host="127.0.0.1", port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def _get(url: str, *, secret: str = SECRET, event: str = "agents.status", ts: int | None = None) -> tuple[int, dict]:
    stamp = str(ts if ts is not None else int(datetime.now(UTC).timestamp()))
    target = url[url.index("/agents") :]
    sig = "v1=" + hmac.new(secret.encode(), f"{stamp}.{target}".encode(), hashlib.sha256).hexdigest()
    req = urllib.request.Request(url, headers={"x-pdi-timestamp": stamp, "x-pdi-signature": sig, "x-pdi-event": event})  # noqa: S310 - lokalny serwer testu
    try:
        with urllib.request.urlopen(req, timeout=5) as r:  # noqa: S310
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def test_ap07_receiver_answers_the_signed_status(served: str, registry: Registry) -> None:
    assert _get(f"{served}/agents/status") == (200, {"paused": False, "change_paused": None})
    agents_pause.pause(registry, by="Ola", reason="zły model")
    code, body = _get(f"{served}/agents/status?change=CHG-12")
    assert code == 200 and body["paused"] is True and body["reason"] == "zły model"


def test_ap08_receiver_refuses_unsigned_replayed_or_foreign_requests(served: str) -> None:
    assert _get(f"{served}/agents/status", secret="wrong")[0] == 401  # noqa: S106
    assert _get(f"{served}/agents/status", ts=1)[0] == 401
    assert _get(f"{served}/agents/status", event="ping")[0] == 400
    # Podpis obejmuje ścieżkę z zapytaniem: podpis dla jednej zmiany nie pasuje do innej.
    stamp = str(int(datetime.now(UTC).timestamp()))
    sig = "v1=" + hmac.new(SECRET.encode(), f"{stamp}./agents/status?change=CHG-1".encode(), hashlib.sha256).hexdigest()
    req = urllib.request.Request(  # noqa: S310
        f"{served}/agents/status?change=CHG-2",
        headers={"x-pdi-timestamp": stamp, "x-pdi-signature": sig, "x-pdi-event": "agents.status"},
    )
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=5)  # noqa: S310
    assert e.value.code == 401
    assert _get(f"{served}/agents/status?change=not-a-key")[0] == 400
