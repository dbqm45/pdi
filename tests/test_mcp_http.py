"""Zdalny serwer MCP z OAuth suity (docs/plan-mcp-zdalny.md): pdi jako serwer zasobów DI Decision."""

from __future__ import annotations

import base64
import dataclasses
import json
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from typing import Any

import httpx2
import pytest
import uvicorn
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from pdi import mcp_auth
from pdi.drafts import DecisionDrafts
from pdi.incidents import IncidentStore
from pdi.mcp_server import build_server
from pdi.registry import Registry

pytestmark = pytest.mark.anyio

ISSUER = "http://localhost:8180/realms/suite"
ORG = "acme"


def in_org(roles: list[str], org: str = ORG) -> dict[str, Any]:
    """Claim `organization` jako obiekt z rolami `di-decision` w jednej organizacji (realm suity)."""
    return {org: {"resource_access": {"di-decision": {"roles": roles}}}}


KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
KID = "k1"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _jwk(key: rsa.RSAPrivateKey, kid: str) -> dict[str, str]:
    numbers = key.public_key().public_numbers()
    return {
        "kty": "RSA",
        "kid": kid,
        "use": "sig",
        "n": _b64(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")),
        "e": _b64(numbers.e.to_bytes(3, "big")),
    }


def token(claims: dict[str, Any] | None = None, *, header: dict[str, Any] | None = None,
          key: rsa.RSAPrivateKey = KEY) -> str:  # fmt: skip
    now = int(time.time())
    body = {
        "iss": ISSUER,
        "aud": ["di-decision"],
        "azp": "di-decision-mcp",
        "sub": "person-ola",
        "name": "Ola Test",
        "exp": now + 300,
        "iat": now,
        "organization": in_org(["editor"]),
        "scope": "openid profile",
        **(claims or {}),
    }
    head = _b64(json.dumps({"alg": "RS256", "typ": "JWT", "kid": KID, **(header or {})}).encode())
    payload = _b64(json.dumps({k: v for k, v in body.items() if v is not None}).encode())
    signature = key.sign(f"{head}.{payload}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{head}.{payload}.{_b64(signature)}"


class FakeIssuer:
    """Metadane i JWKS wystawcy bez sieci; liczy pobrania JWKS."""

    def __init__(self) -> None:
        self.jwks_calls = 0
        self.keys: list[tuple[rsa.RSAPrivateKey, str]] = [(KEY, KID)]
        self.down = False

    def get_json(self, url: str) -> Any:
        if url == f"{ISSUER}/.well-known/openid-configuration":
            return {"issuer": ISSUER, "jwks_uri": f"{ISSUER}/protocol/openid-connect/certs"}
        if url == f"{ISSUER}/protocol/openid-connect/certs":
            self.jwks_calls += 1
            if self.down:
                raise mcp_auth.SuiteSignInError("wystawca nieosiągalny: OSError")
            return {"keys": [_jwk(k, kid) for k, kid in self.keys]}
        raise AssertionError(url)

    def post_form(self, url: str, data: dict[str, str]) -> Any:
        raise AssertionError(url)


def config(url: str = "http://127.0.0.1:8790/mcp", organization: str = ORG) -> mcp_auth.McpAuthConfig:
    return mcp_auth.McpAuthConfig(issuer=ISSUER, organization=organization, resource_url=url)


def verifier(**kw: Any) -> mcp_auth.SuiteTokenVerifier:
    return mcp_auth.SuiteTokenVerifier(config(), http=FakeIssuer(), **kw)


# --- weryfikator tokenu ---


async def test_mh01_valid_person_token_is_accepted() -> None:
    got = await verifier().verify_token(token())
    assert got is not None
    assert got.subject == "person-ola"
    assert got.client_id == "di-decision-mcp"
    assert got.claims is not None and got.claims["name"] == "Ola Test"
    assert got.scopes == ["openid", "profile"]


async def test_mh01b_tf_login_tokens_are_accepted_like_mcp_ones() -> None:
    # `tf login` (DI Agent Factory, S4) loguje osobę klientem `di-agent-factory-cli` kodem urządzenia.
    got = await verifier().verify_token(token({"azp": "di-agent-factory-cli"}))
    assert got is not None and got.client_id == "di-agent-factory-cli"
    assert got.claims is not None
    assert mcp_auth.caller(got.claims, config()).access == "write"
    viewer = token({"azp": "di-agent-factory-cli", "organization": in_org(["viewer"])})
    checked = verifier().check(viewer)
    assert checked is not None and checked.claims is not None
    assert mcp_auth.caller(checked.claims, config()).access == "read"


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param(lambda: token(key=OTHER_KEY), id="podpis innym kluczem"),
        pytest.param(lambda: token(header={"alg": "HS256"}), id="alg HS256"),
        pytest.param(lambda: token(header={"alg": "none"}), id="alg none"),
        pytest.param(lambda: token(header={"kid": "nieznany"}), id="nieznany klucz"),
        pytest.param(lambda: token({"iss": "http://localhost:8180/realms/inny"}), id="inny wystawca"),
        pytest.param(lambda: token({"aud": ["di-release"]}), id="inny odbiorca"),
        pytest.param(lambda: token({"azp": "di-release"}), id="wydany innej aplikacji"),
        pytest.param(lambda: token({"exp": int(time.time()) - 3600}), id="wygasły"),
        pytest.param(lambda: token({"sub": None}), id="bez osoby"),
        pytest.param(lambda: "to.nie.jwt", id="śmieci"),
        pytest.param(lambda: "", id="pusty"),
    ],
)
async def test_mh02_bad_tokens_are_refused(bad: Any) -> None:
    assert await verifier().verify_token(bad()) is None


async def test_mh03_unknown_key_refetches_jwks_at_most_once_per_interval() -> None:
    issuer = FakeIssuer()
    clock = [time.time()]
    v = mcp_auth.SuiteTokenVerifier(config(), http=issuer, now=lambda: clock[0])
    assert await v.verify_token(token()) is not None
    assert await v.verify_token(token(header={"kid": "nieznany"})) is None
    assert issuer.jwks_calls == 1, "keys fetched a moment ago are not fetched again"
    clock[0] += mcp_auth.JWKS_REFRESH_SECONDS + 1
    assert await v.verify_token(token(header={"kid": "nieznany"})) is None
    assert await v.verify_token(token(header={"kid": "nieznany"})) is None
    assert issuer.jwks_calls == 2, "an unknown key refetches once after the interval"


def later(hours: int = 3) -> dict[str, Any]:
    return {"exp": int(time.time()) + hours * 3600}


async def test_mh03b_a_key_the_issuer_no_longer_publishes_stops_within_an_hour() -> None:
    issuer = FakeIssuer()
    clock = [time.time()]
    v = mcp_auth.SuiteTokenVerifier(config(), http=issuer, now=lambda: clock[0])
    assert await v.verify_token(token(later())) is not None
    issuer.keys = [(OTHER_KEY, "k2")]  # `keys retire`: k1 leaves the JWKS
    clock[0] += mcp_auth.JWKS_TTL_SECONDS - 60
    assert await v.verify_token(token(later())) is not None, "keys are kept for up to an hour"
    clock[0] += 120
    assert await v.verify_token(token(later())) is None, "after an hour the JWKS is read again and k1 is gone"
    assert await v.verify_token(token(later(), header={"kid": "k2"}, key=OTHER_KEY)) is not None


async def test_mh03c_an_unreachable_issuer_keeps_the_last_keys() -> None:
    issuer = FakeIssuer()
    clock = [time.time()]
    v = mcp_auth.SuiteTokenVerifier(config(), http=issuer, now=lambda: clock[0])
    assert await v.verify_token(token(later())) is not None
    issuer.down = True
    clock[0] += mcp_auth.JWKS_TTL_SECONDS + 1
    assert await v.verify_token(token(later())) is not None, "the last keys stay while the issuer is down"
    assert await v.verify_token(token(later())) is not None
    assert issuer.jwks_calls == 2, "a failed read is not repeated on every request"
    clock[0] += mcp_auth.JWKS_REFRESH_SECONDS + 1
    issuer.down = False
    assert await v.verify_token(token(later())) is not None
    assert issuer.jwks_calls == 3, "the issuer is asked again after the refresh interval"


# --- kto co może ---


def claims(**over: Any) -> dict[str, Any]:
    base = {
        "sub": "person-ola",
        "name": "Ola Test",
        "azp": "di-decision-mcp",
        "organization": in_org(["editor"]),
    }
    return {**base, **over}


def test_mh04_access_comes_from_organization_and_roles() -> None:
    c = config()
    assert mcp_auth.caller(claims(), c).access == "write"
    assert mcp_auth.caller(claims(organization=in_org(["admin"])), c).access == "write"
    assert mcp_auth.caller(claims(organization=in_org(["viewer"])), c).access == "read"
    other_app = {ORG: {"resource_access": {"di-release": {"roles": ["admin"]}}}}
    no_role = mcp_auth.caller(claims(organization=other_app), c)
    assert no_role.access is None and "role" in no_role.reason
    outsider = mcp_auth.caller(claims(organization=["inna"]), c)
    assert outsider.access is None and "organization" in outsider.reason


def test_mh04b_object_claim_roles_per_organization() -> None:
    c = config()
    nested = {ORG: {"resource_access": {"di-decision": {"roles": ["editor"]}}, "groups": ["/di-decision/editor"]}}
    assert mcp_auth.caller(claims(organization=nested), c).access == "write"
    # Tylko inna organizacja ma role: członek bez roli, nie-członek odrzucony.
    other = in_org(["admin"], "globex")
    member = mcp_auth.caller(claims(organization={ORG: {"groups": []}, **other}), c)
    assert member.access is None and "role" in member.reason
    outsider = mcp_auth.caller(claims(organization=other), c)
    assert outsider.access is None and "organization" in outsider.reason
    # Osoba w dwóch organizacjach: role tej, nie wyższe z drugiej.
    two = {**other, **in_org(["viewer"])}
    assert mcp_auth.caller(claims(organization=two), c).access == "read"
    # Admin w acme, viewer w globex, pdi skonfigurowane na globex → viewer.
    globex = config(organization="globex")
    acme_admin = {**in_org(["admin"]), **in_org(["viewer"], "globex")}
    assert mcp_auth.caller(claims(organization=acme_admin), globex).access == "read"


@pytest.mark.parametrize("organization", [{ORG: {"groups": []}}, [ORG]])
def test_mh04c_a_top_level_admin_alone_gives_no_role(organization: Any) -> None:
    """Krok 6: zwykłego `resource_access` serwer nie czyta; lista organizacji daje członkostwo bez ról."""
    top = {"di-decision": {"roles": ["admin"]}}
    person = mcp_auth.caller(claims(organization=organization, resource_access=top), config())
    assert person.access is None and "role" in person.reason
    agent = claims(sub="agent-sub", azp="agent-architect-acme", kind="agent", owner="person-ola",
                   organization=organization, resource_access=top)  # fmt: skip
    who = mcp_auth.caller(agent, config())
    assert (who.kind, who.access) == ("agent", None) and "role" in who.reason


def test_mh05_agents_only_read_whatever_their_roles() -> None:
    agent = claims(sub="agent-sub", azp="agent-architect-acme", kind="agent", owner="person-ola")
    who = mcp_auth.caller(agent, config())
    assert who.kind == "agent"
    assert who.access == "read"


def test_mh05b_agent_with_the_object_claim_reads() -> None:
    nested = in_org(["editor"])
    agent = claims(sub="agent-sub", azp="agent-architect-acme", kind="agent", owner="person-ola",
                   organization=nested)  # fmt: skip
    who = mcp_auth.caller(agent, config())
    assert (who.kind, who.access) == ("agent", "read")
    lost = mcp_auth.caller({**agent, "organization": {"globex": nested[ORG]}}, config())
    assert lost.access is None
    # Agent z rolami w dwóch organizacjach: w globex tylko te z globex.
    two = {**in_org(["admin"]), **in_org(["viewer"], "globex")}
    in_globex = mcp_auth.caller({**agent, "organization": two}, config(organization="globex"))
    assert (in_globex.kind, in_globex.access) == ("agent", "read")


async def test_mh06_agent_token_is_accepted_only_with_an_owner() -> None:
    agent = {"azp": "agent-architect-acme", "kind": "agent", "owner": "person-ola", "sub": "agent-sub"}
    assert await verifier().verify_token(token(agent)) is not None
    assert await verifier().verify_token(token({**agent, "owner": None})) is None


def test_mh07_config_from_env() -> None:
    assert mcp_auth.config_from_env({}) is None
    env = {"PDI_SUITE_ISSUER": ISSUER, "PDI_SUITE_ORGANIZATION": ORG}
    got = mcp_auth.config_from_env(env)
    assert got == mcp_auth.McpAuthConfig(issuer=ISSUER, organization=ORG, resource_url="http://127.0.0.1:8790/mcp")
    assert mcp_auth.config_from_env({**env, "PDI_MCP_PORT": "9001"}).resource_url == "http://127.0.0.1:9001/mcp"  # type: ignore[union-attr]
    with pytest.raises(ValueError, match="https"):
        mcp_auth.config_from_env({**env, "PDI_SUITE_ISSUER": "http://id.example.com/realms/suite"})
    with pytest.raises(ValueError, match="PDI_SUITE_ORGANIZATION"):
        mcp_auth.config_from_env({"PDI_SUITE_ISSUER": ISSUER})
    # Lokalnie: nasłuch i ochrona przed DNS rebinding jak dotąd (SDK dla 127.0.0.1).
    assert got is not None and (got.listen, got.port) == ("127.0.0.1", 8790)
    assert got.transport_security() is None


def test_mh07b_public_url_behind_a_proxy() -> None:
    env = {
        "PDI_SUITE_ISSUER": "https://id.example.com/realms/suite",
        "PDI_SUITE_ORGANIZATION": ORG,
        "PDI_MCP_PUBLIC_URL": "https://mcp.example.com/",
        "PDI_MCP_LISTEN": "0.0.0.0",  # noqa: S104 - w kontenerze, za proxy TLS
    }
    got = mcp_auth.config_from_env(env)
    assert got is not None
    assert got.resource_url == "https://mcp.example.com/mcp"  # metadane zasobu: adres, który widzi klient
    assert (got.listen, got.port) == ("0.0.0.0", 8790)  # noqa: S104
    security = got.transport_security()
    assert security is not None and security.enable_dns_rebinding_protection
    assert security.allowed_hosts == ["mcp.example.com"]
    assert security.allowed_origins == ["https://mcp.example.com"]
    assert mcp_auth.config_from_env({**env, "PDI_MCP_PORT": "9001"}).port == 9001  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"PDI_MCP_PUBLIC_URL": "http://mcp.example.com"}, "https"),
        ({"PDI_MCP_PUBLIC_URL": "https://mcp.example.com/pdi"}, "bez ścieżki"),
        ({"PDI_MCP_PUBLIC_URL": "https://user@mcp.example.com"}, "bez ścieżki"),
        ({"PDI_MCP_LISTEN": "0.0.0.0"}, "PDI_MCP_PUBLIC_URL"),  # noqa: S104
    ],
)
def test_mh07c_public_settings_are_checked(extra: dict[str, str], message: str) -> None:
    env = {"PDI_SUITE_ISSUER": ISSUER, "PDI_SUITE_ORGANIZATION": ORG, **extra}
    with pytest.raises(ValueError, match=message):
        mcp_auth.config_from_env(env)


# --- przez HTTP, jak klient MCP ---


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def served(registry: Registry) -> Iterator[str]:
    port = _free_port()
    url = f"http://127.0.0.1:{port}/mcp"
    server = build_server(lambda: registry, auth=config(url), http=FakeIssuer())
    app = server.streamable_http_app(stateless_http=True, json_response=True)
    uv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=uv.run, daemon=True)
    thread.start()
    for _ in range(100):
        if uv.started:
            break
        time.sleep(0.05)
    yield url
    uv.should_exit = True
    thread.join(timeout=5)


async def session_call(url: str, bearer: str, fn: Any) -> Any:
    async with (
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {bearer}"}) as http,
        streamable_http_client(url, http_client=http) as (read, write, *_),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        return await fn(session)


def test_mh07d_behind_a_proxy_only_the_public_host_gets_through(registry: Registry) -> None:
    port = _free_port()
    public = mcp_auth.McpAuthConfig(issuer=ISSUER, organization=ORG, resource_url="https://mcp.example.com/mcp")
    server = build_server(lambda: registry, auth=public, http=FakeIssuer())
    app = server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        host="0.0.0.0",  # noqa: S104
        transport_security=public.transport_security(),
    )
    uv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=uv.run, daemon=True)
    thread.start()
    for _ in range(100):
        if uv.started:
            break
        time.sleep(0.05)

    def status(headers: dict[str, str]) -> int:
        request = urllib.request.Request(  # noqa: S310
            f"http://127.0.0.1:{port}/mcp",
            data=b"{}",
            method="POST",
            headers={"content-type": "application/json", "authorization": f"Bearer {token()}", **headers},
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as r:  # noqa: S310
                return int(r.status)
        except urllib.error.HTTPError as e:
            return int(e.code)

    try:
        assert status({"host": "127.0.0.1"}) == 421  # DNS rebinding: tylko publiczny host
        assert status({"host": "mcp.example.com", "origin": "https://evil.example"}) == 403
        assert status({"host": "mcp.example.com"}) not in (403, 421)  # dalej już jak każde żądanie MCP
        with urllib.request.urlopen(  # noqa: S310
            urllib.request.Request(  # noqa: S310
                f"http://127.0.0.1:{port}/.well-known/oauth-protected-resource/mcp", headers={"host": "mcp.example.com"}
            ),
            timeout=5,
        ) as r:
            assert json.load(r)["resource"] == "https://mcp.example.com/mcp"
    finally:
        uv.should_exit = True
        thread.join(timeout=5)


def test_mh08_without_a_token_401_points_to_the_resource_metadata(served: str) -> None:
    with pytest.raises(urllib.error.HTTPError) as e:
        request = urllib.request.Request(  # noqa: S310
            served, data=b"{}", method="POST", headers={"content-type": "application/json"}
        )
        urllib.request.urlopen(request)  # noqa: S310 — lokalny serwer testu
    assert e.value.code == 401
    header = e.value.headers.get("WWW-Authenticate", "")
    base = served.removesuffix("/mcp")
    assert f'resource_metadata="{base}/.well-known/oauth-protected-resource/mcp"' in header
    with urllib.request.urlopen(f"{base}/.well-known/oauth-protected-resource/mcp") as resp:  # noqa: S310
        meta = json.loads(resp.read())
    assert meta["resource"] == served
    assert meta["authorization_servers"] == [ISSUER]
    # Klient MCP prosi o zakresy z metadanych zasobu; bez nich wziąłby całą listę wystawcy (z `email`, DI3).
    # `organization:*`: claim `organization` także dla osoby w kilku organizacjach (lista dziś, obiekt z rolami potem).
    assert meta["scopes_supported"] == ["openid", "organization:*"]


def test_mh08b_a_token_without_the_openid_scope_is_refused(served: str) -> None:
    request = urllib.request.Request(  # noqa: S310
        served,
        data=b"{}",
        method="POST",
        headers={"content-type": "application/json", "authorization": f"Bearer {token({'scope': 'profile'})}"},
    )
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(request)  # noqa: S310 — lokalny serwer testu
    assert e.value.code == 403


async def test_mh09_viewer_sees_and_calls_only_read_tools(served: str) -> None:
    viewer = token({"organization": in_org(["viewer"])})

    async def run(session: ClientSession) -> tuple[set[str], Any, Any]:
        tools = (await session.list_tools()).tools
        found = await session.call_tool("find_decisions", {})
        write = await session.call_tool("present_decision_draft", {
            "statement": "X", "why": "Y", "kind": "product", "drafted_by": "human",
            "source": {"kind": "claude-cli", "excerpt": "ustalamy"},
        })  # fmt: skip
        return {t.name for t in tools if not (t.annotations and t.annotations.read_only_hint)}, found, write

    writable, found, write = await session_call(served, viewer, run)
    assert writable == {"open_incident"}  # zgłosić awarię wolno każdej roli (decyzja 5 planu AN2)
    assert found.is_error is False
    assert write.is_error is True
    assert "editor" in write.content[0].text


async def test_mh10_editor_records_a_decision_as_the_person_from_the_token(served: str, registry: Registry) -> None:
    async def run(session: ClientSession) -> Any:
        shown = await session.call_tool("present_decision_draft", {
            "statement": "Próg zostaje na 199 zł.", "why": "Koszt paczki rośnie.", "kind": "product",
            "drafted_by": "human", "decided_at": "2026-11-25",
            "source": {"kind": "claude-cli", "excerpt": "ustalamy, że próg zostaje"},
        })  # fmt: skip
        d = shown.structured_content
        DecisionDrafts(registry).approve(d["draft_id"], d["sha256"], by={"name": "Adm Test", "sub": "person-adm"})
        return await session.call_tool("record_decision", {"draft_id": d["draft_id"], "sha256": d["sha256"]})

    result = await session_call(served, token(), run)
    assert result.is_error is False, result.content
    stored = registry.get(result.structured_content["id"])
    assert stored["decided_by_id"] == "person-ola"
    assert stored["decided_by"] == "Ola Test"


async def test_mh11_outsider_sees_no_tools_and_is_refused_with_the_reason(served: str) -> None:
    outsider = token({"organization": ["inna"]})

    async def run(session: ClientSession) -> tuple[list[Any], Any]:
        return (await session.list_tools()).tools, await session.call_tool("find_decisions", {})

    tools, found = await session_call(served, outsider, run)
    assert tools == []
    assert found.is_error is True
    assert "organization" in found.content[0].text


async def test_mh12_stdio_server_without_auth_is_unchanged(registry: Registry) -> None:
    server = build_server(lambda: registry)
    tools = await server.list_tools()
    assert len(tools) == 53  # 51 + two card-only tools a client without MCP Apps never gets (test_mcp_app.py)


async def test_mh13_agent_opens_an_incident_but_writes_nothing_else(served: str, registry: Registry) -> None:
    agent = token({"azp": "agent-architect-acme", "kind": "agent", "owner": "person-ola", "sub": "agent-sub",
                   "name": "Architekt"})  # fmt: skip

    async def run(session: ClientSession) -> tuple[set[str], Any, Any]:
        tools = (await session.list_tools()).tools
        opened = await session.call_tool("open_incident", {
            "title": "Płatności nie przechodzą", "severity": "sev2", "tool": "claude-code",
        })  # fmt: skip
        problem = await session.call_tool("record_problem", {
            "kind": "problem", "title": "X", "who": "Y", "cannot": "Z", "impact": "W", "reporter": "r",
            "channel": "form",
        })  # fmt: skip
        return {t.name for t in tools if not (t.annotations and t.annotations.read_only_hint)}, opened, problem

    writable, opened, problem = await session_call(served, agent, run)
    assert writable == {"open_incident"}
    assert opened.is_error is False, opened.content
    assert opened.structured_content["incident"] == "INC-1"
    record = IncidentStore(registry).get("INC-1")
    assert record["detected_by"] == {"kind": "agent", "id": "agent-sub", "name": "Architekt", "tool": "claude-code"}
    assert opened.structured_content["item"]["id"] == "incident-INC-1"  # decyzję o reakcji podejmuje człowiek
    assert problem.is_error is True and "Agents only read" in problem.content[0].text


# --- konta usługowe aplikacji suity (DI Definition: kopia indeksu decyzji, DA4) ---


def _service_claims(client: str = "di-definition") -> dict[str, Any]:
    return {
        "azp": client,
        "client_id": client,
        "preferred_username": f"service-account-{client}",
        "sub": f"sa-{client}",
        "resource_access": {"di-decision": {"roles": ["decisions-reader"]}},
    }


def test_mh_service_accounts_only_from_listed_clients_and_never_for_mcp_tools() -> None:
    with_list = dataclasses.replace(config(), service_clients=("di-definition",))
    raw = token({**_service_claims(), "organization": None})
    assert verifier().check(raw) is None  # bez PDI_SERVICE_CLIENTS
    checked = mcp_auth.SuiteTokenVerifier(with_list, http=FakeIssuer()).check(raw)
    assert checked is not None and checked.claims is not None
    who = mcp_auth.caller(checked.claims, with_list)
    assert who.kind == "service" and who.access is None and "read API" in who.reason
    assert mcp_auth.service_caller(checked.claims, with_list).access == "read"
    # Udawane konto usługowe: nazwa użytkownika nie pasuje — zwykły token osoby z obcego klienta, odrzucony.
    fake = token({**_service_claims(), "preferred_username": "ola"})
    assert mcp_auth.SuiteTokenVerifier(with_list, http=FakeIssuer()).check(fake) is None


def test_mh_service_clients_from_env() -> None:
    env = {"PDI_SUITE_ISSUER": ISSUER, "PDI_SUITE_ORGANIZATION": ORG, "PDI_SERVICE_CLIENTS": " di-definition , "}
    c = mcp_auth.config_from_env(env)
    assert c is not None and c.service_clients == ("di-definition",)
    for bad in ("di-decision-mcp", "di-agent-factory-cli", "agent-architect-acme"):
        with pytest.raises(ValueError, match="PDI_SERVICE_CLIENTS"):
            mcp_auth.config_from_env({**env, "PDI_SERVICE_CLIENTS": bad})
