"""MCP, `/api/v1` i tokeny osobiste dla kilku organizacji (docs/plan-wielodostepnosc.md, krok 4; decyzja 4).

Organizacja z tokenu, bez zgadywania: rola w jednej organizacji działa w niej, role w kilku dają odmowę z instrukcją.
Token osobisty należy do organizacji, w której rejestrze leży. Konto usługowe czyta organizację z claimu, a bez claimu
organizację domyślną. Bez `PDI_REGISTRIES_PATH` wszystko jak dotąd.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import anyio
import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from pdi import connect, mcp_auth, personal_tokens, read_api, tenancy
from pdi.mcp_server import build_server
from pdi.registry import Registry
from tests.conftest import draft
from tests.test_mcp_http import FakeIssuer, config, session_call, token


def roles(**by_org: list[str]) -> dict[str, Any]:
    return {o: {"resource_access": {"di-decision": {"roles": r}}} for o, r in by_org.items()}


@pytest.fixture
def tenants(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tenancy.Tenants:
    monkeypatch.setenv("PDI_SUITE_ORGANIZATION", "acme")
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path / "registry"))
    monkeypatch.setenv("PDI_REGISTRIES_PATH", str(tmp_path / "registries"))
    (tmp_path / "registries").mkdir()
    found = tenancy.Tenants.from_env()
    found.default.root.mkdir(parents=True)
    for alias in ("acme", "globex"):
        found.create(alias).record(draft(statement=f"Próg dostawy {alias}"))
    return found


def has(tenants: tenancy.Tenants) -> Any:
    def check(alias: str) -> bool:
        try:
            return not tenants.of(alias).is_default
        except tenancy.UnknownOrganization:
            return False

    return check


def test_mo01_a_role_in_one_organization_works_there(tenants: tenancy.Tenants) -> None:
    c = config()
    who = mcp_auth.caller(token_claims(roles(globex=["editor"])), c, has(tenants))
    assert (who.access, who.organization) == ("write", "globex")
    who = mcp_auth.caller(token_claims(roles(acme=["viewer"], initech=["admin"])), c, has(tenants))
    assert (who.access, who.organization) == ("read", "acme")  # initech nie ma tu rejestru


def test_mo02_roles_in_several_organizations_are_refused_with_the_way_out(tenants: tenancy.Tenants) -> None:
    who = mcp_auth.caller(token_claims(roles(acme=["admin"], globex=["viewer"])), config(), has(tenants))
    assert who.access is None and who.organization == ""
    assert "organization:<alias>" in who.reason
    assert "acme" not in who.reason and "globex" not in who.reason  # odmowa niczego nie zdradza


def test_mo03_without_registries_path_only_the_default_organization_counts() -> None:
    c = config()
    who = mcp_auth.caller(token_claims(roles(acme=["editor"], globex=["admin"])), c)
    assert (who.access, who.organization) == ("write", "acme")
    who = mcp_auth.caller(token_claims(roles(globex=["admin"])), c)
    assert who.access is None and "not a member" in who.reason


def test_mo04_a_service_account_reads_the_organization_of_its_claim(tenants: tenancy.Tenants) -> None:
    c = dataclasses.replace(config(), service_clients=("di-definition",))
    service = {
        "azp": "di-definition",
        "client_id": "di-definition",
        "preferred_username": "service-account-di-definition",
        "sub": "sa",
        "resource_access": {"di-decision": {"roles": ["decisions-reader"]}},
    }
    assert mcp_auth.service_caller(service, c, has(tenants)).organization == "acme"  # bez claimu: domyślna
    assert mcp_auth.service_caller({**service, "organization": ["globex"]}, c, has(tenants)).organization == "globex"
    assert mcp_auth.service_caller({**service, "organization": ["initech"]}, c, has(tenants)).access is None
    several = mcp_auth.service_caller({**service, "organization": ["acme", "globex"]}, c, has(tenants))
    assert several.access is None and "organization:<alias>" in several.reason
    # Bez rejestrów innych organizacji konto usługowe z claimem obcej organizacji nie czyta domyślnej.
    assert mcp_auth.service_caller({**service, "organization": ["globex"]}, c).access is None


def test_mo05_a_personal_token_belongs_to_the_registry_it_lives_in(
    tenants: tenancy.Tenants, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Wspólny plik ze zmiennej należy do organizacji domyślnej: rejestr innej trzyma tokeny u siebie.
    monkeypatch.setenv("PDI_PERSONAL_TOKENS_FILE", str(tmp_path / "shared.json"))
    globex = personal_tokens.PersonalTokens.for_registry(tenants.of("globex"))
    assert globex.path == tenants.of("globex").root / personal_tokens.FILE
    acme = personal_tokens.PersonalTokens.for_registry(tenants.default)
    assert acme.path == tmp_path / "shared.json"
    secret, _ = globex.issue(sub="s-ola", name="Ola", label="cursor", scope="draft", days=30)

    both = mcp_auth.SuiteTokenVerifier(
        config(), http=FakeIssuer(), personal=lambda: [("acme", acme), ("globex", globex)]
    )
    checked = both.check(secret)
    assert checked is not None and checked.claims is not None
    assert mcp_auth.caller(checked.claims, config(), has(tenants)).organization == "globex"
    only_acme = mcp_auth.SuiteTokenVerifier(config(), http=FakeIssuer(), personal=lambda: [("acme", acme)])
    assert only_acme.check(secret) is None  # token z globex nie działa w acme
    # Claim organizacji tokenu osobistego nadaje tylko pdi: token suity z nim jest odrzucany.
    assert both.check(token({mcp_auth.PERSONAL_ORGANIZATION: "globex"})) is None


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_mo06_tools_over_http_answer_from_the_organization_of_the_token(
    tenants: tenancy.Tenants, anyio_backend: str
) -> None:
    import threading
    import time

    import uvicorn

    from tests.test_mcp_http import _free_port

    port = _free_port()
    url = f"http://127.0.0.1:{port}/mcp"
    server = build_server(lambda: tenants.default, auth=config(url), http=FakeIssuer(), tenants=lambda: tenants)
    app = server.streamable_http_app(stateless_http=True, json_response=True)
    uv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=uv.run, daemon=True).start()
    for _ in range(100):
        if uv.started:
            break
        time.sleep(0.05)
    try:

        async def get(session: Any) -> Any:
            return await session.call_tool("get_decision", {"decision_id": "DEC-1"})

        found = await session_call(url, token({"organization": roles(globex=["viewer"])}), get)
        assert found.is_error is False and "globex" in found.structured_content["statement"]
        found = await session_call(url, token({"organization": roles(acme=["viewer"])}), get)
        assert "acme" in found.structured_content["statement"]
        refused = await session_call(url, token({"organization": roles(acme=["viewer"], globex=["viewer"])}), get)
        assert refused.is_error is True and "organization:<alias>" in refused.content[0].text
    finally:
        uv.should_exit = True


def test_mo07_the_read_api_refuses_a_token_of_several_organizations(tenants: tenancy.Tenants) -> None:
    c = config()
    routes = read_api.routes(c, mcp_auth.SuiteTokenVerifier(c, http=FakeIssuer()), lambda: tenants.default,
                             tenants=lambda: tenants)  # fmt: skip
    client = TestClient(Starlette(routes=routes))
    bearer = token({"organization": roles(acme=["viewer"], globex=["viewer"])})
    answer = client.get("/api/v1/decisions/DEC-1", headers={"authorization": f"Bearer {bearer}"})
    assert answer.status_code == 403 and "Próg" not in answer.text


def test_mo08_connect_shows_a_setup_pinned_to_the_current_organization() -> None:
    page = connect.connect_html("https://mcp.example.test", tool="", token="", organization="globex")
    assert "openid organization:globex" in page
    assert "claude mcp add-json pdi" in page and "&quot;scopes&quot;: &quot;openid organization:globex&quot;" in page
    plain = connect.connect_html("https://mcp.example.test", tool="", token="")
    assert "organization:" not in plain and "claude mcp add --transport http pdi" in plain


def test_mo09_one_organization_works_as_before(tmp_path: Path) -> None:
    registry = Registry(tmp_path)
    server = build_server(lambda: registry, auth=config(), http=FakeIssuer())
    who = mcp_auth.Caller(sub="s", name="n", kind="person", access="read", organization="acme")

    async def run() -> Any:
        reset = mcp_auth.current_caller.set(who)
        try:
            from pdi.mcp_server import _AuthorizedServer

            return await super(_AuthorizedServer, server).call_tool("find_decisions", {}, None)  # type: ignore[misc]
        finally:
            mcp_auth.current_caller.reset(reset)

    assert anyio.run(run) is not None


def token_claims(organization: Any) -> dict[str, Any]:
    checked = mcp_auth.SuiteTokenVerifier(config(), http=FakeIssuer()).check(token({"organization": organization}))
    assert checked is not None and checked.claims is not None
    return checked.claims
