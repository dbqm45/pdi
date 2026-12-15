"""API do odczytu dla tf i DI Definition (pdi.read_api, DA4 krok 3, docs/plan-da4-konsola-uslugi.md)."""

from __future__ import annotations

import dataclasses
import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from typing import Any

import pytest
import uvicorn
from starlette.applications import Starlette

from pdi import mcp_auth, read_api, session_inbox
from pdi.registry import Registry
from tests.conftest import draft
from tests.test_console_suite import _write_inbox_gate
from tests.test_mcp_http import FakeIssuer, _free_port, config, in_org, token


@pytest.fixture
def api(registry: Registry) -> Iterator[str]:
    port = _free_port()
    c = dataclasses.replace(config("https://mcp.example.test/mcp"), service_clients=("di-definition",))
    app = Starlette(routes=read_api.routes(c, mcp_auth.SuiteTokenVerifier(c, http=FakeIssuer()), lambda: registry))
    uv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=uv.run, daemon=True)
    thread.start()
    for _ in range(100):
        if uv.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/api/v1"
    uv.should_exit = True
    thread.join(timeout=5)


def get(url: str, bearer: str | None = None) -> tuple[int, dict[str, str], Any]:
    headers = {"authorization": f"Bearer {bearer}"} if bearer is not None else {}
    request = urllib.request.Request(url, headers=headers)  # noqa: S310 — lokalny serwer testu
    try:
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
            return response.status, dict(response.headers), json.loads(response.read())
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), json.loads(e.read())


def test_without_a_valid_token_401_points_to_the_resource_metadata(api: str) -> None:
    for bearer in (None, "", "not-a-jwt", token({"aud": ["other"]})):
        status, headers, body = get(f"{api}/inbox", bearer)
        assert status == 401, bearer
        assert 'resource_metadata="https://mcp.example.test/.well-known/oauth-protected-resource/mcp"' in (
            headers.get("www-authenticate") or headers.get("WWW-Authenticate") or ""
        )
        assert "error" in body


def test_people_outside_the_organization_or_without_a_role_get_the_reason(api: str) -> None:
    status, _, body = get(f"{api}/inbox", token({"organization": in_org(["admin"], "globex")}))
    assert status == 403 and "not a member" in body["error"]
    status, _, body = get(f"{api}/inbox", token({"organization": in_org([])}))
    assert status == 403 and "no role" in body["error"]


def test_the_inbox_answers_like_pdi_records_inbox(api: str, registry: Registry) -> None:
    _write_inbox_gate(registry)
    viewer = token({"organization": in_org(["viewer"])})
    status, headers, body = get(f"{api}/inbox?change=CHG-1", viewer)
    assert status == 200
    assert headers.get("cache-control") == "no-store"
    expected = session_inbox.read(registry, None, changes=["CHG-1"])
    assert set(body) == set(expected) and body["waiting"] == json.loads(json.dumps(expected["waiting"]))
    assert [i["item"] for i in body["waiting"]] == ["evt-1"]
    # Agent z właścicielem też czyta.
    agent = token({"kind": "agent", "owner": "person-ola", "azp": "agent-architect-acme"})
    assert get(f"{api}/inbox", agent)[0] == 200
    # Osoba zalogowana przez `tf login` (klient di-agent-factory-cli, S4) czyta jak przez MCP.
    assert get(f"{api}/inbox?change=CHG-1", token({"azp": "di-agent-factory-cli"}))[0] == 200


@pytest.mark.parametrize(
    "query", ["since=wczoraj", "limit=0", "limit=x", "change=../x", "since=a&since=b", "change=" + "C" * 400]
)
def test_bad_parameters_are_a_400(api: str, query: str) -> None:
    status, _, body = get(f"{api}/inbox?{query}", token())
    assert status == 400 and body["error"]


def test_decision_changes_answer_like_pdi_records_changes(api: str, registry: Registry) -> None:
    saved = registry.record(draft(statement="Kolejka zostaje w Postgresie."))
    status, _, body = get(f"{api}/decisions/changes?limit=10", token())
    assert status == 200
    assert [d["id"] for d in body["decisions"]] == [saved["id"]]
    assert body["next"] and body["complete"] is True
    status, _, again = get(f"{api}/decisions/changes?since={body['next']}", token())
    assert status == 200 and again["decisions"] == []


def test_context_for_files_and_an_unknown_change(api: str) -> None:
    status, _, body = get(f"{api}/context?path=src/app.py&component=checkout", token())
    assert status == 200 and "code_decisions" in body
    status, _, body = get(f"{api}/context?change=CHG-404", token())
    assert status == 404 and "CHG-404" in body["error"]
    assert get(f"{api}/context?change=nope", token())[0] == 400


def service(roles: list[str], client: str = "di-definition") -> str:
    """Token konta usługowego aplikacji suity (client_credentials): bez organizacji, role w `resource_access`."""
    return token({
        "azp": client, "client_id": client, "preferred_username": f"service-account-{client}", "sub": f"sa-{client}",
        "organization": None, "name": None, "resource_access": {"di-decision": {"roles": roles}},
    })  # fmt: skip


def test_a_suite_application_reads_only_the_decision_changes(api: str, registry: Registry) -> None:
    saved = registry.record(draft(statement="Kolejka zostaje w Postgresie."))
    reader = service(["decisions-reader"])
    status, _, body = get(f"{api}/decisions/changes", reader)
    assert status == 200 and [d["id"] for d in body["decisions"]] == [saved["id"]]
    for path in ("inbox", "context?change=CHG-1"):
        status, _, body = get(f"{api}/{path}", reader)
        assert status == 403 and "decisions/changes" in body["error"]
    status, _, body = get(f"{api}/decisions/changes", service(["viewer"]))
    assert status == 403 and "decisions-reader" in body["error"]
    # Aplikacja spoza PDI_SERVICE_CLIENTS: token nieprzyjęty.
    assert get(f"{api}/decisions/changes", service(["decisions-reader"], "di-release"))[0] == 401


def test_only_get_is_served(api: str) -> None:
    request = urllib.request.Request(f"{api}/inbox", data=b"{}", method="POST")  # noqa: S310
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(request, timeout=5)  # noqa: S310
    assert e.value.code == 405


def test_the_guardian_queue_answers_like_pdi_records_guardian_pending(api: str, registry: Registry) -> None:
    """Hook startu sesji w tf (DM8) czyta kolejkę strażnika założeń tak samo jak narzędzie MCP `guardian_pending`."""
    from pdi import guardian
    from pdi.inbox import Inbox

    cost = {"statement": "Koszt paczki 11,80 zł", "load_bearing": True, "invalidated_if": "koszt powyżej 13 zł"}
    registry.record(draft(statement="Próg zostaje.", links={"chg": "CHG-12"}, assumptions=[cost]))
    Inbox(registry).receive(
        {"id": "evt-m1", "type": "metric.breached", "occurred_at": "2026-12-12T08:00:00Z", "source": "tf",
         "contract_version": "0.38.0", "payload": {"metric": "m", "value": 2.0, "threshold": 1.0, "change": "CHG-12"}}
    )  # fmt: skip

    status, headers, body = get(f"{api}/guardian/pending", token({"organization": in_org(["viewer"])}))

    assert status == 200 and headers.get("cache-control") == "no-store"
    assert body == json.loads(json.dumps(guardian.pending_report(registry)))
    assert body["count"] == 1 and body["signals"][0]["signal"]["id"] == "evt-m1"
    status, _, body = get(f"{api}/guardian/pending", service(["decisions-reader"]))
    assert status == 403


def post(url: str, payload: dict[str, Any], bearer: str) -> tuple[int, dict[str, str], Any]:
    data = json.dumps(payload).encode()
    headers = {"authorization": f"Bearer {bearer}", "content-type": "application/json"}
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")  # noqa: S310 — lokalny serwer
    try:
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
            return response.status, dict(response.headers), json.loads(response.read())
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), json.loads(e.read())


def test_hints_take_the_prompt_in_the_body_never_in_the_url(api: str, registry: Registry) -> None:
    """P2, DP8: tekst prośby idzie w treści POST (adresy trafiają do logów pośredników), odpowiedź jak pdi.hints."""
    saved = registry.record(draft(statement="Kolejka zadań w Postgresie zamiast Redisa.", why="Jedna baza mniej."))
    viewer = token({"organization": in_org(["viewer"])})

    status, headers, body = post(f"{api}/hints", {"text": "Redis jako kolejka zadań?", "source": "hook"}, viewer)

    assert status == 200 and headers.get("cache-control") == "no-store"
    assert [h["ref"] for h in body["hints"]] == [saved["id"]] and body["count"] == 1
    assert '"source": "hook"' in (registry.root / "hints" / "shown.jsonl").read_text(encoding="utf-8")
    assert post(f"{api}/hints", {"text": 5}, viewer)[0] == 400
    request = urllib.request.Request(  # noqa: S310 — lokalny serwer testu
        f"{api}/hints?text=Redis", headers={"authorization": f"Bearer {viewer}"}
    )
    with pytest.raises(urllib.error.HTTPError) as refused:
        urllib.request.urlopen(request, timeout=5)  # noqa: S310 — lokalny serwer testu
    assert refused.value.code == 405
    assert post(f"{api}/hints", {"text": "Redis kolejka"}, service(["decisions-reader"]))[0] == 403


def test_decisions_list_and_one_for_other_suite_apps(api: str, registry: Registry) -> None:
    """P1: rejestr dla innych aplikacji suity — filtry jak w konsoli, decyzja z łańcuchem zastąpień."""
    queue = registry.record(draft(statement="Kolejka zadań w Postgresie.", kind="technical", project="sklep"))
    price = registry.record(draft(statement="Próg 199 zł.", project="sklep"))
    newer = registry.supersede(price["id"], draft(statement="Próg 249 zł.", project="sklep"))
    viewer = token({"organization": in_org(["viewer"])})

    status, headers, body = get(f"{api}/decisions?project=sklep&status=recorded&limit=1", viewer)
    assert status == 200 and headers.get("cache-control") == "no-store"
    assert body["count"] == 2 and body["truncated"] is True and body["facets"]["projects"] == ["sklep"]
    assert [d["id"] for d in get(f"{api}/decisions?q=kolejka", viewer)[2]["decisions"]] == [queue["id"]]
    status, _, one = get(f"{api}/decisions/{price['id']}", viewer)
    assert status == 200 and one["chain"] == {"replaces": [], "replaced_by": [newer["id"]]}
    assert get(f"{api}/decisions/DEC-9999", viewer)[0] == 404
    assert get(f"{api}/decisions?from=wczoraj", viewer)[0] == 400
    assert get(f"{api}/decisions", service(["decisions-reader"]))[0] == 403
    assert get(f"{api}/decisions/changes", service(["decisions-reader"]))[0] == 200  # trasa kopii nadal działa
