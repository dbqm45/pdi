"""Model operacyjny dla konsoli suity (Admin Console AC3; kontrakt 0.36.0, `operating-model.schema.json`)."""

import hashlib
import hmac
import http.client
import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from http.server import HTTPServer
from typing import Any

import pytest
import yaml

from pdi import operating_model
from pdi.inbox import Inbox
from pdi.receiver import make_server
from pdi.registry import Registry
from pdi.suite_connections import ConsoleLink
from pdi.suite_operating_model import (
    MODEL_PATH,
    AdminLink,
    BadUpdate,
    console_state,
    console_update,
)

SECRET = "konsola-sekret-modelu-0123456789abcdef"  # noqa: S105 — sekret testowy
CONNECTIONS = "konsola-sekret-polaczen-0123456789abcdef"  # noqa: S105 — sekret testowy
NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
TS = str(int(NOW.timestamp()))
OLA = {"name": "Ola Nowak", "id": "sub-ola"}
MAREK = {"name": "Marek Wiśniewski", "id": "sub-marek"}
ADMIN = {"name": "Ewa Admin", "id": "sub-ewa"}


def write_model(registry: Registry, model: dict[str, Any]) -> None:
    registry.root.mkdir(parents=True, exist_ok=True)
    (registry.root / operating_model.MODEL_FILE).write_text(yaml.safe_dump(model), encoding="utf-8")


def test_settings() -> None:
    assert AdminLink.from_env({}) is None
    assert AdminLink.from_env({"PDI_SUITE_ADMIN_SECRET": SECRET, "PDI_SUITE_ORGANIZATION": "acme"}) == AdminLink(
        "acme", SECRET
    )
    with pytest.raises(ValueError, match="co najmniej 32"):
        AdminLink.from_env({"PDI_SUITE_ADMIN_SECRET": "krótki", "PDI_SUITE_ORGANIZATION": "acme"})
    with pytest.raises(ValueError, match="PDI_SUITE_ORGANIZATION"):
        AdminLink.from_env({"PDI_SUITE_ADMIN_SECRET": SECRET})
    with pytest.raises(ValueError, match="inny niż PDI_SUITE_CONNECTIONS_SECRET"):
        AdminLink.from_env(
            {"PDI_SUITE_ADMIN_SECRET": SECRET, "PDI_SUITE_CONNECTIONS_SECRET": SECRET, "PDI_SUITE_ORGANIZATION": "a"}
        )
    assert SECRET not in repr(AdminLink("acme", SECRET))


def test_state_without_a_model_with_one_and_with_a_broken_one(registry: Registry) -> None:
    empty = console_state(registry, "acme")
    assert (empty["organization"], empty["model"], empty["editable"], empty["history"]) == ("acme", None, True, [])
    assert "gate.b3" in empty["types"] and "reason" not in empty
    write_model(registry, {"updated_at": "2026-12-07T09:00:00Z", "decider": OLA, "deputy": MAREK})
    state = console_state(registry, "acme")
    assert state["model"] == {"updated_at": "2026-12-07T09:00:00Z", "decider": OLA, "deputy": MAREK}
    write_model(registry, {"decider": OLA, "deputy": OLA})
    broken = console_state(registry, "acme")
    assert (broken["model"], broken["editable"]) == (None, False)
    assert "invalid" in broken["reason"] and "sub-ola" not in broken["reason"]


def test_state_of_a_model_managed_elsewhere(registry: Registry, monkeypatch: pytest.MonkeyPatch) -> None:
    registry.root.mkdir(parents=True, exist_ok=True)
    path = registry.root / "elsewhere.yaml"
    path.write_text(yaml.safe_dump({"decider": OLA}), encoding="utf-8")
    monkeypatch.setenv("PDI_OPERATING_MODEL", str(path))
    state = console_state(registry, "acme")
    assert state["model"] == {"decider": OLA}
    assert state["editable"] is False and "PDI_OPERATING_MODEL" in state["reason"]
    with pytest.raises(BadUpdate) as refused:
        console_update(registry, "acme", {"model": {"decider": MAREK}, "base": None, "by": ADMIN, "what": "x"})
    assert refused.value.status == 403


def test_update_saves_with_the_author_and_keeps_the_history_short(registry: Registry) -> None:
    body = {"model": {"decider": OLA}, "base": None, "by": ADMIN, "what": "set the default rule"}
    state = console_update(registry, "acme", body)
    stamp = state["model"]["updated_at"]
    assert state["model"]["decider"] == OLA
    assert state["history"] == [{"at": stamp, "by": "Ewa Admin", "what": "set the default rule (via Admin Console)"}]
    saved = [json.loads(line) for line in (registry.root / operating_model.HISTORY_FILE).read_text().splitlines()]
    assert saved[-1]["by"] == {"sub": "sub-ewa", "name": "Ewa Admin"}
    second = console_update(
        registry,
        "acme",
        {"model": {"decider": OLA, "types": {"gate.b3": {"deputy": MAREK}}}, "base": stamp, "by": ADMIN, "what": "b3"},
    )
    assert second["model"]["types"] == {"gate.b3": {"deputy": MAREK}}
    assert [h["what"] for h in second["history"]] == [
        "b3 (via Admin Console)",
        "set the default rule (via Admin Console)",
    ]
    assert all(set(h) == {"at", "by", "what"} for h in second["history"])  # bez plików przed i po


def test_update_refusals(registry: Registry) -> None:
    first = console_update(registry, "acme", {"model": {"decider": OLA}, "base": None, "by": ADMIN, "what": "x"})
    stale = {"model": {"decider": MAREK}, "base": None, "by": ADMIN, "what": "y"}
    with pytest.raises(BadUpdate) as conflict:
        console_update(registry, "acme", stale)
    assert conflict.value.status == 409
    same = {"model": {"decider": OLA, "deputy": OLA}, "base": first["model"]["updated_at"], "by": ADMIN, "what": "z"}
    with pytest.raises(BadUpdate) as invalid:
        console_update(registry, "acme", same)
    assert invalid.value.status == 422 and invalid.value.problems
    assert operating_model.load(registry)["decider"] == OLA  # nic się nie zmieniło
    for bad in (
        [],
        {"model": {"decider": OLA}, "base": None, "by": ADMIN},  # bez `what`
        {"model": {"decider": OLA}, "base": None, "by": {"name": "x"}, "what": "x"},  # autor bez id
        {"model": {"decider": OLA}, "base": None, "by": ADMIN, "what": "x", "extra": 1},
        {"model": "decider", "base": None, "by": ADMIN, "what": "x"},
    ):
        with pytest.raises(BadUpdate) as wrong:
            console_update(registry, "acme", bad)
        assert wrong.value.status == 400


def serve(registry: Registry, admin: AdminLink | None) -> HTTPServer:
    srv = make_server(
        Inbox(registry),
        {},
        port=0,
        clock=lambda: NOW,
        console=ConsoleLink("acme", CONNECTIONS),
        admin=admin,
    )
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture
def server(registry: Registry) -> Iterator[HTTPServer]:
    srv = serve(registry, AdminLink("acme", SECRET))
    yield srv
    srv.shutdown()
    srv.server_close()


def call(
    srv: HTTPServer,
    method: str,
    path: str,
    body: Any = None,
    *,
    secret: str = SECRET,
    signed: str | None = None,
    ts: str = TS,
) -> tuple[int, dict[str, Any]]:
    data = b"" if body is None else json.dumps(body).encode()
    message = signed if signed is not None else f"{ts}.{method}.{path}.".encode().decode() + data.decode()
    signature = "v1=" + hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
    headers = {"x-di-timestamp": ts, "x-di-signature": signature, "content-length": str(len(data))}
    conn.request(method, path, body=data or None, headers=headers)
    res = conn.getresponse()
    raw = res.read()
    conn.close()
    return res.status, json.loads(raw) if raw else {}


def test_the_receiver_reads_and_changes_the_model_for_the_console(server: HTTPServer, registry: Registry) -> None:
    path = f"{MODEL_PATH}?organization=acme"
    status, state = call(server, "GET", path)
    assert (status, state["model"], state["editable"]) == (200, None, True)
    status, saved = call(server, "PUT", path, {"model": {"decider": OLA}, "base": None, "by": ADMIN, "what": "x"})
    assert status == 200 and saved["model"]["decider"] == OLA
    status, refused = call(server, "PUT", path, {"model": {"decider": MAREK}, "base": None, "by": ADMIN, "what": "x"})
    assert status == 409 and "error" in refused
    base = saved["model"]["updated_at"]
    status, invalid = call(
        server, "PUT", path, {"model": {"decider": OLA, "deputy": OLA}, "base": base, "by": ADMIN, "what": "x"}
    )
    assert status == 422 and invalid["problems"]


def test_the_receiver_refuses_what_is_not_signed_for_the_model(server: HTTPServer) -> None:
    path = f"{MODEL_PATH}?organization=acme"
    body = {"model": {"decider": OLA}, "base": None, "by": ADMIN, "what": "x"}
    assert call(server, "GET", path, secret=CONNECTIONS)[0] == 401  # sekret połączeń nie wystarcza
    assert call(server, "GET", path, ts=str(int(NOW.timestamp()) - 3600))[0] == 401
    assert call(server, "PUT", path, body, signed=f"{TS}.GET.{path}.")[0] == 401  # podpis innej metody
    other = json.dumps({**body, "what": "y"})
    assert call(server, "PUT", path, body, signed=f"{TS}.PUT.{path}.{other}")[0] == 401  # podpis innej treści
    assert call(server, "GET", f"{MODEL_PATH}?organization=globex")[0] == 404
    assert call(server, "GET", f"{MODEL_PATH}?organization=ACME")[0] == 400


def test_without_the_secret_there_is_no_route(registry: Registry) -> None:
    srv = serve(registry, None)
    try:
        assert call(srv, "GET", f"{MODEL_PATH}?organization=acme")[0] == 404
        put = call(srv, "PUT", f"{MODEL_PATH}?organization=acme", {"model": {}, "base": None, "by": ADMIN, "what": "x"})
        assert put[0] == 404
    finally:
        srv.shutdown()
        srv.server_close()


def test_model_schema_agrees_with_the_pinned_contract() -> None:
    """Schemat w pdi i `$defs.model` kontraktu 0.36.0 przyjmują i odrzucają te same modele."""
    import json
    from pathlib import Path

    from jsonschema import Draft202012Validator

    from pdi import operating_model

    root = Path(__file__).resolve().parents[1] / "contract"
    contract = Draft202012Validator(json.loads((root / "operating-model.schema.json").read_text(encoding="utf-8")))
    ours = Draft202012Validator(operating_model.SCHEMA)
    example = json.loads((root / "examples" / "operating-model.json").read_text(encoding="utf-8"))
    person = {"name": "Ola", "id": "p-ola"}
    cases = [
        example,
        {"decider": person},
        {"decider": person, "deputy": None},
        {"deputy": person},
        {"decider": {**person, "email": "o@x"}},
        {"decider": person, "business_days": 21},
        {"decider": person, "service_owner": "never"},
        {"decider": person, "types": {"Gate B3": {}}},
        {"decider": person, "types": {"gate.b3": {"owner": person}}},
        {"decider": person, "updated_at": "yesterday"},
        {"decider": person, "extra": 1},
    ]
    for case in cases:
        assert contract.is_valid(case) == ours.is_valid(case), case
