"""Izolacja organizacji (docs/plan-wielodostepnosc.md, „Test izolacji w CI”).

`acme` (domyślna) i `globex` mają te same numery decyzji, pozycji, problemów, zmian i incydentów, a każdy tekst w
rejestrze jednej z nich niesie jej znacznik. Znacznik drugiej organizacji nie może pojawić się w odpowiedzi, na wyjściu
procesu ani w wiadomości wychodzącej, a jej pliki nie mogą się zmienić.

Krok 2 sprawdza warstwę wspólną: `pdi.tenancy`, rejestr i skrzynkę. Krok 3: każdą stronę konsoli z eksportem i
strumieniem zdarzeń oraz zapis z konsoli. Krok 4: każde narzędzie MCP i każdą trasę `/api/v1`. Krok 5: połączenia.
Krok 6: odbiornik.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from starlette.applications import Starlette

from pdi import agent_audit, console, export, stats, tenancy
from pdi.console import inbox_from_env
from pdi.incidents import IncidentStore
from pdi.problems import ProblemStore
from pdi.registry import Registry
from tests.conftest import draft
from tests.test_console_organizations import Multi, roles
from tests.test_console_suite import FakeIssuer
from tests.test_inbox import gate_event
from tests.test_incidents import opened
from tests.test_problems import problem

MARK = {"acme": "znacznikacme", "globex": "znacznikglobex"}
CONNECTIONS = {
    "PDI_DISPATCH_REPO": "acme/znacznikacme",
    "PDI_GITHUB_TOKEN": "znacznikacme-token",
    "PDI_CI_FOR_SDLC_URL": "https://definition.znacznikacme.example",
    "PDI_CI_FOR_SDLC_SIGNING_SECRET": "znacznikacme-definition",
    "PDI_NOTIFY_URL": "https://notify.znacznikacme.example",
    "PDI_NOTIFY_SIGNING_SECRET": "znacznikacme-notify",
    "PDI_SHIPSCOPE_URL": "https://shipscope.znacznikacme.example",
    "PDI_SHIPSCOPE_TOKEN": "znacznikacme-shipscope",
    "PDI_CHANNELS_URL": "https://channels.znacznikacme.example",
    "PDI_CHANNELS_SIGNING_SECRET": "znacznikacme-channels",
    "PDI_DECIDED_BY": "Ada znacznikacme",
}


def fill(registry: Registry, mark: str) -> None:
    """Po jednym wpisie każdego rodzaju, z tymi samymi numerami w obu organizacjach."""
    inbox = inbox_from_env(registry)
    registry.record(draft(statement=f"Próg dostawy {mark}", why=f"Powód {mark}"))
    ProblemStore(registry).record(problem(title=f"Zgłoszenie {mark}"))
    inbox.receive(gate_event(summary=f"Bramka {mark}"))
    inbox.receive(opened(title=f"Incydent {mark}"))


def read_everything(registry: Registry) -> str:
    """Wszystko, co warstwa wspólna umie oddać: listy, odczyt po numerze, wyszukiwanie, eksport i miary."""
    inbox = inbox_from_env(registry)
    problems = ProblemStore(registry)
    found: list[Any] = [
        registry.decisions(),
        registry.get("DEC-1"),
        registry.find("dostawy"),
        registry.changes_since(None),
        inbox.items(None),
        inbox.get("evt-gate-1"),
        inbox.changes.all(None),
        inbox.changes.get("CHG-12"),
        problems.all(),
        problems.get("PRB-1"),
        IncidentStore(registry).all(),
        IncidentStore(registry).get("INC-1"),
        export.state(registry),
        export.markdown(registry),
        stats.summarize(registry),
    ]
    return json.dumps(found, ensure_ascii=False, default=str)


def sums(root: Path) -> dict[str, str]:
    files = sorted(p for p in root.rglob("*") if p.is_file())
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Żądania wychodzące (adres, nagłówki, treść); żadne nie wychodzi naprawdę."""
    calls: list[str] = []

    def refuse(request: Any, *args: Any, **kwargs: Any) -> Any:
        calls.append(f"{request.full_url} {dict(request.header_items())} {(request.data or b'').decode()}")
        raise urllib.error.URLError("test")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    return calls


@pytest.fixture
def tenants(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sent: list[str]) -> tenancy.Tenants:
    for name, value in CONNECTIONS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PDI_SUITE_ORGANIZATION", "acme")
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path / "registry"))
    monkeypatch.setenv("PDI_REGISTRIES_PATH", str(tmp_path / "registries"))
    (tmp_path / "registries" / "globex").mkdir(parents=True)
    found = tenancy.Tenants.from_env()
    for alias, mark in MARK.items():
        fill(found.of(alias), mark)
    return found


def test_is01_the_same_numbers_live_in_both_registries(tenants: tenancy.Tenants) -> None:
    for alias, mark in MARK.items():
        registry = tenants.of(alias)
        assert mark in registry.get("DEC-1")["statement"]
        assert mark in ProblemStore(registry).get("PRB-1")["title"]
        assert mark in IncidentStore(registry).get("INC-1")["title"]
        assert mark in inbox_from_env(registry).get("evt-gate-1")["summary"]


@pytest.mark.parametrize(("mine", "other"), [("acme", "globex"), ("globex", "acme")])
def test_is02_reading_one_registry_never_shows_the_other(tenants: tenancy.Tenants, mine: str, other: str) -> None:
    text = read_everything(tenants.of(mine))

    assert MARK[mine] in text
    assert MARK[other] not in text
    # Wyszukiwanie dopasowuje rdzeń słowa (AN11), więc znacznik drugiej organizacji może trafić we własną decyzję
    # („znacznik…”); żadna znaleziona decyzja nie może jednak pochodzić z drugiego rejestru.
    assert not [d for d in tenants.of(mine).find(MARK[other]) if MARK[other] in json.dumps(d, ensure_ascii=False)]


@pytest.mark.parametrize(("mine", "other"), [("acme", "globex"), ("globex", "acme")])
def test_is03_a_change_in_one_registry_leaves_the_other_untouched(
    tenants: tenancy.Tenants, capfd: pytest.CaptureFixture[str], mine: str, other: str
) -> None:
    before = sums(tenants.of(other).root)
    registry = tenants.of(mine)
    inbox = inbox_from_env(registry)

    registry.supersede("DEC-1", draft(statement=f"Nowy próg {MARK[mine]}"))
    inbox.decide("evt-gate-1", draft(statement=f"Zgoda {MARK[mine]}"), outcome="approved")
    IncidentStore(registry).resolve("INC-1", resolved_at="2026-12-19T10:03:00Z")
    inbox.check_deadlines()

    assert sums(tenants.of(other).root) == before
    out = capfd.readouterr()
    assert MARK[other] not in out.out + out.err


def test_is04_nothing_of_globex_goes_out_through_the_connections_of_acme(
    tenants: tenancy.Tenants, sent: list[str]
) -> None:
    assert sent, "acme ma połączenia, więc jej zdarzenia próbowały wyjść"
    assert not [s for s in sent if MARK["globex"] in s]
    sent.clear()

    inbox = inbox_from_env(tenants.of("globex"))
    inbox.receive(gate_event("evt-gate-2", change="CHG-13"))
    inbox.decide("evt-gate-1", draft(), outcome="approved")
    inbox.check_deadlines()

    assert sent == []


def test_is05_the_same_event_id_is_a_separate_event_in_each_organization(tenants: tenancy.Tenants) -> None:
    for alias in MARK:
        assert inbox_from_env(tenants.of(alias)).receive(gate_event())["status"] == "duplicate"
        assert inbox_from_env(tenants.of(alias)).receive(gate_event("evt-new"))["status"] != "duplicate"


def test_is06_the_agent_log_takes_only_records_of_its_own_organization(tenants: tenancy.Tenants) -> None:
    example = Path(__file__).parents[1] / "contract" / "examples" / "agent-audit-event.json"
    record = {**json.loads(example.read_text(encoding="utf-8")), "organization": "globex"}
    acme, globex = tenants.default, tenants.of("globex")

    assert agent_audit.record_batch(acme, [record], organization=acme.organization)["accepted"] == 0
    assert agent_audit.record_batch(globex, [record], organization=globex.organization)["accepted"] == 1
    assert list(agent_audit.records(acme)) == []


def test_is07_one_organization_works_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sent: list[str]
) -> None:
    """Bez `PDI_REGISTRIES_PATH` rejestr z `tenancy` zachowuje się bajt w bajt jak `Registry` spod tej samej ścieżki."""
    monkeypatch.delenv("PDI_REGISTRIES_PATH", raising=False)
    monkeypatch.setenv("PDI_SUITE_ORGANIZATION", "acme")
    fixed = Registry(tmp_path).now()
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path / "new"))
    new = tenancy.Tenants.from_env().default
    new._clock = lambda: fixed
    old = Registry(tmp_path / "old", clock=lambda: fixed)

    for registry in (new, old):
        fill(registry, "x")

    assert sums(new.root) == sums(old.root) != {}


# Każda strona konsoli (GET), z numerami, które istnieją w obu organizacjach. Nowa trasa bez wpisu tutaj nie przechodzi
# `test_is10` (krok 3 planu).
CONSOLE_PAGES = [
    "/", "/board", "/now", "/discuss", "/discuss/results?d=x&s=y", "/inbox", "/inbox/evt-gate-1", "/gate/evt-gate-1",
    "/problems", "/decisions", "/decisions?q=dostawy", "/decisions/DEC-1", "/decisions/export",
    "/decisions/export?format=md", "/decisions/hints/stats", "/decisions/topics", "/review", "/connect", "/autonomy",
    "/operating-model", "/ai", "/ai/changes", "/ai/log", "/flow", "/incidents", "/incidents/INC-1", "/value",
    "/run-review", "/drafts", "/trace/CHG-12", "/trace/CHG-12/diff", "/sse/progress?change=CHG-12",
]  # fmt: skip


# Strony, które przy tych danych nie odpowiadają 200: stary adres pozycji przekierowuje, wyniki pokoju bez podpisu
# i pliki zmiany bez klonu są odmową.
OK = {"/inbox/evt-gate-1": (302,), "/discuss/results?d=x&s=y": (400,), "/trace/CHG-12/diff": (404,)}


@pytest.fixture
def both(tenants: tenancy.Tenants, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Konsola nad obiema organizacjami i osoba z rolą editor w każdej."""
    app = Multi(tenants, FakeIssuer(), monkeypatch)
    session = app.as_person(roles(acme=["editor"], globex=["editor"]))
    yield app, session
    app.close()


@pytest.mark.parametrize(("mine", "other"), [("acme", "globex"), ("globex", "acme")])
def test_is08_no_console_page_shows_the_other_organization(
    tenants: tenancy.Tenants, both: tuple[Multi, str], capfd: pytest.CaptureFixture[str], mine: str, other: str
) -> None:
    app, session = both
    assert app.switch(session, mine)[0] == 303
    before = sums(tenants.of(other).root)

    for page in CONSOLE_PAGES:
        status, _, body, _ = app.request("GET", page, cookie=session)
        assert status in OK.get(page, (200,)), (page, status)
        assert MARK[other] not in body, page
    assert MARK[mine] in app.request("GET", "/decisions/DEC-1", cookie=session)[2]
    assert MARK[mine] in app.request("GET", "/decisions/export?format=md", cookie=session)[2]

    assert sums(tenants.of(other).root) == before
    out = capfd.readouterr()
    assert MARK[other] not in out.out + out.err


@pytest.mark.parametrize(("mine", "other"), [("acme", "globex"), ("globex", "acme")])
def test_is09_a_decision_in_the_console_stays_in_its_organization(
    tenants: tenancy.Tenants, both: tuple[Multi, str], sent: list[str], mine: str, other: str
) -> None:
    app, session = both
    app.switch(session, mine)
    before = sums(tenants.of(other).root)
    sent.clear()
    item = inbox_from_env(tenants.of(mine)).get("evt-gate-1")
    form = {"t": "", "loaded_at": item["received_at"], "statement": f"Zgoda {MARK[mine]}", "why": "Bo tak.",
            "outcome": "approved", "org": mine}  # fmt: skip

    status, _, body, _ = app.request("POST", "/inbox/evt-gate-1/decide", cookie=session, form=form)

    assert status == 200 and MARK[other] not in body
    assert inbox_from_env(tenants.of(mine)).get("evt-gate-1")["status"] == "decided"
    assert inbox_from_env(tenants.of(other)).get("evt-gate-1")["status"] == "open"
    assert sums(tenants.of(other).root) == before
    assert not [s for s in sent if MARK[other] in s]
    if mine == "globex":
        assert sent == []  # globex nie ma połączeń, więc nic nie wychodzi


def test_is10_the_table_lists_every_console_page() -> None:
    source = Path(console.__file__).read_text(encoding="utf-8")
    literal = set(re.findall(r'(?<![.\w])path == "(/[^"]*)"', source)) - {"/login", "/callback"}
    listed = {page.split("?")[0] for page in CONSOLE_PAGES}
    assert literal - listed == set()


# Każde narzędzie MCP z argumentami, które w obu organizacjach trafiają w te same numery. Nowe narzędzie bez wpisu tu
# nie przechodzi `test_is13` (krok 4 planu). Zapis może się nie udać (ToolError): liczy się, że nie dotknie drugiej.
SOURCE = {"kind": "claude-cli", "excerpt": "ustalamy próg"}
MCP_TOOLS: dict[str, dict[str, Any]] = {
    "approve_decision_draft": {"draft_id": "DRF-1", "sha256": "0" * 64},
    "reject_decision_draft": {"draft_id": "DRF-1", "sha256": "0" * 64, "reason": "nie"},
    "present_decision_draft": {"statement": "Próg 199 zł.", "why": "Koszt.", "kind": "product", "source": SOURCE,
                               "drafted_by": "human"},
    "decisions_without_topics": {},
    "propose_topics": {"decision_id": "DEC-1", "topics": ["dostawa"], "reasoning": "Dotyczy dostawy."},
    "flag_contradiction": {"draft_id": "DRF-1", "decision_id": "DEC-1", "draft_quote": "Próg 199 zł.",
                           "decision_quote": "Próg dostawy", "reasoning": "Inny próg."},
    "record_decision": {"draft_id": "DRF-1", "sha256": "0" * 64},
    "find_decisions": {},
    "decision_hints": {"text": "próg dostawy zmieniamy"},
    "list_decision_changes": {},
    "get_decision": {"decision_id": "DEC-1"},
    "list_inbox": {},
    "daily_digest": {},
    "discussion_agenda": {},
    "add_option_effects": {"item_id": "evt-gate-1", "option": "approved", "effects": "Nic."},
    "check_deadlines": {},
    "open_due_impact_reviews": {},
    "list_changes": {},
    "get_change": {"change": "CHG-12"},
    "get_trace": {"change": "CHG-12"},
    "change_context": {"change": "CHG-12"},
    "get_shipscope_connection": {},
    "record_problem": {"kind": "problem", "title": "Nie działa", "who": "klient", "cannot": "zapłacić",
                       "impact": "duży", "reporter": "Ola", "channel": "slack"},
    "clarify_problem": {"problem_id": "PRB-1", "questions": ["Od kiedy?"]},
    "update_problem": {"problem_id": "PRB-1"},
    "find_similar_problems": {"problem_id": "PRB-1"},
    "list_problems": {},
    "get_problem": {"problem_id": "PRB-1"},
    "stale_problems": {},
    "retry_problem_notifications": {"problem_id": "PRB-1"},
    "retry_dispatch": {"change": "CHG-12"},
    "forecast_change": {"change": "CHG-12"},
    "flow_delays": {},
    "flow_quality": {},
    "process_report": {},
    "risk_outcomes_report": {},
    "gate_policy_report": {},
    "propose_gate_policy_activations": {},
    "propose_gate_policy_resume": {"rule": "low-risk-intent"},
    "propose_process_changes": {},
    "value_report": {},
    "propose_value_baseline": {},
    "incidents": {},
    "run_review": {},
    "open_incident": {"title": "Awaria", "severity": "sev3"},
    "forecast_report": {},
    "autonomy_report": {},
    "propose_decisions_from_conversation": {"source": SOURCE, "text": "ustalamy próg", "candidates": []},
    "guardian_pending": {},
    "propose_basis_invalidated": {"decision": "DEC-1", "assumption": "A1", "signal_source": "metric",
                                  "signal": "spadek", "quote": "spadek", "attention_level": 1, "reasoning": "bo"},
    "guardian_dismiss": {"signal_source": "metric", "decision": "DEC-1", "reason": "nie dotyczy"},
    "record_problem_from_conversation": {"source": SOURCE, "text": "nie działa płatność", "candidate": {},
                                         "reporter": "Ola"},
    "propose_autonomy_changes": {},
}  # fmt: skip


def _mcp(tenants: tenancy.Tenants) -> Any:
    from pdi.mcp_server import _AuthorizedServer, build_server
    from tests.test_mcp_http import FakeIssuer as Issuer
    from tests.test_mcp_http import config

    server = build_server(lambda: tenants.default, auth=config(), http=Issuer(), tenants=lambda: tenants)
    return server, super(_AuthorizedServer, server)


@pytest.mark.parametrize(("mine", "other"), [("acme", "globex"), ("globex", "acme")])
def test_is11_no_mcp_tool_reaches_the_other_organization(
    tenants: tenancy.Tenants, sent: list[str], capfd: pytest.CaptureFixture[str], mine: str, other: str
) -> None:
    """Narzędzie dostaje rejestr organizacji osoby z tokenu (`Caller.organization`); sprawdzanie tokenu: test_mcp_*."""
    import anyio

    from pdi import mcp_auth

    _, inner = _mcp(tenants)
    before = sums(tenants.of(other).root)
    sent.clear()  # wiadomości z wypełnienia rejestrów w fixture
    who = mcp_auth.Caller(sub="person-ola", name="Ola Test", kind="person", access="write", organization=mine)

    async def run() -> list[str]:
        out = []
        reset = mcp_auth.current_caller.set(who)
        try:
            for name, args in MCP_TOOLS.items():
                try:
                    result = await inner.call_tool(name, args, None)
                except Exception as e:  # noqa: BLE001 — odmowa narzędzia też nie może zdradzić drugiej
                    result = str(e)
                out.append(f"{name} {json.dumps(result, ensure_ascii=False, default=str)}")
        finally:
            mcp_auth.current_caller.reset(reset)
        return out

    answers = anyio.run(run)
    assert [a for a in answers if MARK[other] in a] == []
    assert any(MARK[mine] in a for a in answers if a.startswith("get_decision "))
    assert sums(tenants.of(other).root) == before
    assert not [s for s in sent if MARK[other] in s]
    out = capfd.readouterr()
    assert MARK[other] not in out.out + out.err


def test_is12_the_read_api_answers_from_the_organization_of_the_token(tenants: tenancy.Tenants) -> None:
    from starlette.testclient import TestClient

    from pdi import mcp_auth, read_api
    from tests.test_mcp_http import FakeIssuer as Issuer
    from tests.test_mcp_http import config, token

    c = config()
    app = Starlette(routes=read_api.routes(c, mcp_auth.SuiteTokenVerifier(c, http=Issuer()), lambda: tenants.default,
                                           tenants=lambda: tenants))  # fmt: skip
    client = TestClient(app)
    paths = ["/api/v1/inbox", "/api/v1/decisions/changes", "/api/v1/context?change=CHG-12", "/api/v1/decisions",
             "/api/v1/decisions/DEC-1", "/api/v1/guardian/pending", "/api/v1/related?issue=PAY-1"]  # fmt: skip
    for mine, other in (("acme", "globex"), ("globex", "acme")):
        bearer = token({"organization": {mine: {"resource_access": {"di-decision": {"roles": ["viewer"]}}}}})
        for path in paths:
            answer = client.get(path, headers={"authorization": f"Bearer {bearer}"})
            assert answer.status_code == 200, (mine, path, answer.text)
            assert MARK[other] not in answer.text, (mine, path)
        assert MARK[mine] in client.get("/api/v1/decisions/DEC-1", headers={"authorization": f"Bearer {bearer}"}).text


def test_is13_the_table_lists_every_mcp_tool(tenants: tenancy.Tenants) -> None:
    import anyio

    server, _ = _mcp(tenants)
    from pdi.mcp_server import _PdiServer

    names = {t.name for t in anyio.run(lambda: super(_PdiServer, server).list_tools())}
    assert names - set(MCP_TOOLS) == set()


def test_is14_each_organization_sends_only_through_its_own_connections(
    tenants: tenancy.Tenants, sent: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Krok 5: globex ma własne połączenia z pliku; jej wiadomości nie idą połączeniami acme, i odwrotnie."""
    import base64

    from pdi import connections

    monkeypatch.setenv(connections.KEY_ENV, base64.b64encode(b"k" * 32).decode())
    store = tenants.store("globex")
    store.set("channels", {"url": "https://channels.znacznikglobex.example"}, {"secret": "znacznikglobex-channels"})
    store.set("notify", {"url": "https://definition.znacznikglobex.example"}, {"secret": "znacznikglobex-def"})
    tenants.check()
    sent.clear()

    globex = inbox_from_env(tenants.of("globex"))
    globex.receive(gate_event("evt-gate-3", change="CHG-14"))
    globex.decide("evt-gate-1", draft(statement=f"Zgoda {MARK['globex']}"), outcome="approved")
    globex.check_deadlines()
    assert sent, "globex ma teraz własne połączenia, więc jej zdarzenia próbowały wyjść"
    assert not [s for s in sent if MARK["acme"] in s]
    assert all("znacznikglobex.example" in s.split(" ", 1)[0] for s in sent)

    sent.clear()
    acme = inbox_from_env(tenants.default)
    acme.receive(gate_event("evt-gate-3", change="CHG-14"))
    acme.check_deadlines()
    assert sent and not [s for s in sent if MARK["globex"] in s]


@pytest.mark.parametrize(("mine", "other"), [("acme", "globex"), ("globex", "acme")])
def test_is15_the_receiver_writes_only_where_the_signature_points(
    tenants: tenancy.Tenants, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str], mine: str, other: str
) -> None:
    """Krok 6: zdarzenie, dziennik agentów, wyłącznik i ping idą do organizacji, której sekret tf podpisał żądanie."""
    import base64

    from pdi import connections, receiver
    from tests.test_receiver_organizations import TS, call, send

    monkeypatch.setenv(connections.KEY_ENV, base64.b64encode(b"k" * 32).decode())
    secrets = {"acme": "tf-znacznikacme-0123", "globex": "tf-znacznikglobex-0123"}
    tenants.store("globex").set("senders", {}, {"tf": secrets["globex"]})
    inbox = inbox_from_env(tenants.default)
    orgs = receiver.Organizations(inbox, {"tf": secrets["acme"]}, tenants=tenants, organization="acme")
    srv = receiver.make_server(inbox, {"tf": secrets["acme"]}, port=0, organization="acme", organizations=orgs,
                               clock=lambda: datetime.fromtimestamp(int(TS), UTC))  # fmt: skip
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    before = sums(tenants.of(other).root)
    try:
        status, answer, raw = send(srv, gate_event("evt-gate-7", summary=f"Bramka {MARK[mine]}"), secret=secrets[mine])
        assert status == 202 and MARK[other] not in raw
        path = "/agents/status?change=CHG-12"
        status, _, raw = call(srv, "GET", path, secret=secrets[mine], event="agents.status", signed=path.encode())
        assert status == 200 and MARK[other] not in raw
    finally:
        srv.shutdown()
        srv.server_close()
    assert inbox_from_env(tenants.of(mine)).get("evt-gate-7")["summary"] == f"Bramka {MARK[mine]}"
    with pytest.raises(LookupError):
        inbox_from_env(tenants.of(other)).get("evt-gate-7")
    assert sums(tenants.of(other).root) == before
    out = capfd.readouterr()
    assert MARK[other] not in out.out + out.err
