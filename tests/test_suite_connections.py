"""Stan połączenia z GitHubem dla konsoli suity (Connections, krok 1b; kontrakt 0.29.0)."""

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

from pdi.changes import ChangeStore
from pdi.dispatch import DispatchConfig
from pdi.inbox import Inbox
from pdi.receiver import make_server
from pdi.registry import Registry
from pdi.suite_connections import ERROR_TEXT, EXPIRED_TEXT, ConsoleLink, github_connection, organization_of, summary

SECRET = "konsola-sekret-polaczen-0123456789abcdef"  # noqa: S105 — sekret testowy
NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
TS = str(int(NOW.timestamp()))
OTHER = "inny-sekret-inny-sekret-inny-sekret"  # noqa: S105 — sekret testowy
CONFIGURED = DispatchConfig(repo="acme/product", token="ghp-test")  # noqa: S106 — token testowy


def run(status: str, at: str, error: str | None = None, **extra: Any) -> dict[str, Any]:
    d: dict[str, Any] = {"status": status, "at": at, "repo": "acme/product", "phase": "plan", **extra}
    if error:
        d["error"] = error
    return {"change": "CHG-1", "dispatch": d}


def test_state_from_configuration_and_the_last_runs() -> None:
    assert github_connection(DispatchConfig(repo=None), []) == {"tool": "github", "state": "not_connected"}
    assert github_connection(DispatchConfig(repo="acme/product"), [])["state"] == "not_connected"
    assert github_connection(DispatchConfig(repo="a/b", token="t", mode="local"), [])["state"] == "not_connected"  # noqa: S106
    assert github_connection(CONFIGURED, []) == {
        "tool": "github",
        "state": "connected",
        "scope": {"count": 1, "unit": "repositories"},
    }
    ok = github_connection(CONFIGURED, [run("sent", "2026-11-30T08:00:00Z"), run("sent", "2026-11-30T09:00:00Z")])
    assert (ok["state"], ok["last_fetch_at"]) == ("connected", "2026-11-30T09:00:00Z")
    refused = github_connection(
        CONFIGURED,
        [
            run("sent", "2026-11-30T08:00:00Z"),
            run("failed", "2026-11-30T09:00:00Z", "GitHub odpowiedział 401 na workflow_dispatch."),
        ],
    )
    assert refused == {
        "tool": "github", "state": "expired", "scope": {"count": 1, "unit": "repositories"},
        "last_fetch_at": "2026-11-30T08:00:00Z", "error": EXPIRED_TEXT,
    }  # fmt: skip
    down = github_connection(
        CONFIGURED, [run("failed", "2026-11-30T09:00:00Z", "Nie udało się nawiązać połączenia z GitHubem.")]
    )
    assert (down["state"], down["error"]) == ("error", ERROR_TEXT)
    later_ok = github_connection(
        CONFIGURED,
        [
            run("failed", "2026-11-30T09:00:00Z", "GitHub odpowiedział 500 na workflow_dispatch."),
            run("sent", "2026-11-30T10:00:00Z"),
        ],
    )
    assert later_ok["state"] == "connected"
    # Błąd konfiguracji pdi, przebieg lokalny i pominięty nie mówią nic o GitHubie.
    others = [
        run("failed", "2026-11-30T11:00:00Z", "Brak PDI_GITHUB_TOKEN — faza nie została uruchomiona."),
        run("failed", "2026-11-30T12:00:00Z", "GitHub odpowiedział 401 x", mode="local"),
        {"change": "CHG-2", "dispatch": {"status": "skipped", "at": "2026-11-30T13:00:00Z"}},
    ]
    assert github_connection(CONFIGURED, others)["state"] == "connected"


def test_summary_and_settings() -> None:
    connection = {"tool": "github", "state": "connected"}
    assert summary("acme", "acme", connection, NOW) == {
        "app": "di-decision",
        "organization": "acme",
        "generated_at": "2026-12-01T10:00:00Z",
        "connections": [connection],
    }
    assert summary("globex", "acme", connection, NOW)["connections"] == []
    assert organization_of("organization=acme") == "acme"
    assert organization_of("organization=ACME") is None
    assert organization_of("organization=a&organization=b") is None
    assert ConsoleLink.from_env({}) is None
    assert ConsoleLink.from_env(
        {"PDI_SUITE_CONNECTIONS_SECRET": SECRET, "PDI_SUITE_ORGANIZATION": "acme"}
    ) == ConsoleLink("acme", SECRET)
    with pytest.raises(ValueError, match="co najmniej 32"):
        ConsoleLink.from_env({"PDI_SUITE_CONNECTIONS_SECRET": "krótki", "PDI_SUITE_ORGANIZATION": "acme"})
    with pytest.raises(ValueError, match="PDI_SUITE_ORGANIZATION"):
        ConsoleLink.from_env({"PDI_SUITE_CONNECTIONS_SECRET": SECRET})
    assert SECRET not in repr(ConsoleLink("acme", SECRET))


def serve(registry: Registry, console: ConsoleLink | None) -> HTTPServer:
    srv = make_server(Inbox(registry), {}, port=0, clock=lambda: NOW, console=console, dispatch=CONFIGURED)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture
def server(registry: Registry) -> Iterator[HTTPServer]:
    store = ChangeStore(registry)
    state = store.load("CHG-1")
    state["dispatch"] = run("sent", "2026-11-30T09:00:00Z")["dispatch"]
    store.save(state)
    srv = serve(registry, ConsoleLink("acme", SECRET))
    yield srv
    srv.shutdown()
    srv.server_close()


def ask(
    srv: HTTPServer, path: str, *, secret: str = SECRET, signed: str | None = None, ts: str = TS
) -> tuple[int, dict[str, Any]]:
    signature = "v1=" + hmac.new(secret.encode(), f"{ts}.{signed or path}".encode(), hashlib.sha256).hexdigest()
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
    conn.request("GET", path, headers={"x-di-timestamp": ts, "x-di-signature": signature})
    res = conn.getresponse()
    data = res.read()
    conn.close()
    return res.status, json.loads(data) if data else {}


def test_the_receiver_answers_the_console_signed_over_path_and_query(server: HTTPServer) -> None:
    status, body = ask(server, "/api/suite/connections?organization=acme")
    assert status == 200
    assert body["connections"] == [
        {
            "tool": "github",
            "state": "connected",
            "scope": {"count": 1, "unit": "repositories"},
            "last_fetch_at": "2026-11-30T09:00:00Z",
        }
    ]
    assert "acme/product" not in json.dumps(body)
    assert ask(server, "/api/suite/connections?organization=globex")[1]["connections"] == []
    assert ask(server, "/api/suite/connections?organization=acme", secret=OTHER)[0] == 401
    assert (
        ask(server, "/api/suite/connections?organization=globex", signed="/api/suite/connections?organization=acme")[0]
        == 401
    )
    assert ask(server, "/api/suite/connections?organization=acme", ts=str(int(NOW.timestamp()) - 600))[0] == 401
    assert ask(server, "/api/suite/connections?organization=ACME")[0] == 400


def test_without_the_setting_there_is_no_route(registry: Registry) -> None:
    srv = serve(registry, None)
    try:
        assert ask(srv, "/api/suite/connections?organization=acme")[0] == 404
    finally:
        srv.shutdown()
        srv.server_close()
