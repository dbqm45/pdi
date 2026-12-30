"""Konsola pdi na tożsamości suity (docs/plan-konsola-tozsamosc.md, ADR 17 §3 krok 4).

Fałszywy wystawca OIDC w procesie (discovery, JWKS, token endpoint sprawdzający PKCE), wstrzyknięty jako `http` klienta,
z roszczeniami takimi, jakie realm `suite` daje klientowi `di-decision` (Keycloak 26.4.7, di-identity 0.1.3):
bez e-maila.
"""

from __future__ import annotations

import base64
import dataclasses
import hashlib
import http.client
import json
import re
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from pdi import agent_permissions, console, console_assets, personal_tokens, suite_apps, suite_connections, suite_login
from pdi.dispatch import DispatchConfig
from pdi.inbox import Inbox
from pdi.registry import Registry
from tests.conftest import draft

ISSUER = "http://localhost:8180/realms/suite"
CONFIG = suite_login.SuiteConfig(
    issuer=ISSUER,
    client_id="di-decision",
    client_secret="dummy-suite-secret",  # noqa: S106 — fałszywy wystawca w teście
    organization="acme",  # noqa: S106
)
GLOBEX = dataclasses.replace(CONFIG, organization="globex")
OLD_TOKEN = "stary-token-konsoli-w-url"  # noqa: S105 — nazwa zmiennej, nie hasło


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _int_b64(n: int) -> str:
    return _b64(n.to_bytes((n.bit_length() + 7) // 8, "big"))


def _person(
    roles: list[str], organization: list[str] | None = None, sub: str = "sub-1", name: str = "Ola Test"
) -> dict[str, Any]:
    """Osoba z rolami w każdej podanej organizacji (claim `organization` jako obiekt, jak w realmie suity)."""
    orgs = ["acme"] if organization is None else organization
    roles_here = {"di-decision": {"roles": roles}, "di-release": {"roles": ["admin"]}}
    return {
        "sub": sub,
        "name": name,
        "preferred_username": "ola.test",
        "organization": {o: {"resource_access": roles_here} for o in orgs},
        "resource_access": {"account": {"roles": ["view-profile"]}},
    }


class FakeIssuer:
    """Discovery, JWKS i token endpoint; `claims`, `tamper` i `key` ustawia test."""

    def __init__(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.stranger = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.signing = self.key
        self.claims: dict[str, Any] = _person(["editor"])
        self.tamper: Any = lambda c: c
        self.grants: dict[str, tuple[str, str]] = {}
        self.token_forms: list[dict[str, str]] = []

    def get_json(self, url: str) -> Any:
        if url == f"{ISSUER}/.well-known/openid-configuration":
            return {
                "issuer": ISSUER,
                "authorization_endpoint": f"{ISSUER}/protocol/openid-connect/auth",
                "token_endpoint": f"{ISSUER}/protocol/openid-connect/token",
                "jwks_uri": f"{ISSUER}/protocol/openid-connect/certs",
            }
        if url == f"{ISSUER}/protocol/openid-connect/certs":
            pub = self.key.public_key().public_numbers()
            return {
                "keys": [
                    {
                        "kid": "k1",
                        "kty": "RSA",
                        "alg": "RS256",
                        "use": "sig",
                        "n": _int_b64(pub.n),
                        "e": _int_b64(pub.e),
                    }
                ]
            }
        raise suite_login.SuiteSignInError(f"nieznany adres {url}")

    def post_form(self, url: str, data: dict[str, str]) -> Any:
        assert url == f"{ISSUER}/protocol/openid-connect/token"
        self.token_forms.append(data)
        grant = self.grants.get(data.get("code", ""))
        challenge = _b64(hashlib.sha256(data.get("code_verifier", "").encode()).digest())
        if grant is None or challenge != grant[1]:
            raise suite_login.SuiteSignInError("invalid_grant")
        now = int(time.time())
        claims = self.tamper({"iss": ISSUER, "aud": "di-decision", "azp": "di-decision", "typ": "ID", "iat": now,
                              "exp": now + 300, "nonce": grant[0], **self.claims})  # fmt: skip
        head = _b64(json.dumps({"alg": "RS256", "typ": "JWT", "kid": "k1"}).encode())
        body = _b64(json.dumps(claims).encode())
        sig = self.signing.sign(f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
        return {"access_token": "dummy", "token_type": "Bearer", "id_token": f"{head}.{body}.{_b64(sig)}"}

    def approve(self, location: str) -> str:
        """Gra osobę logującą się u wystawcy: zapytanie powrotu dla żądania autoryzacji z `location`."""
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(location).query))
        code = f"code-{len(self.grants)}"
        self.grants[code] = (q["nonce"], q["code_challenge"])
        return f"code={code}&state={q['state']}"


# --- klient OIDC i konfiguracja ---


def test_config_from_env_needs_all_three_and_https_except_localhost() -> None:
    assert suite_login.config_from_env({}) is None
    env = {"PDI_SUITE_ISSUER": ISSUER, "PDI_SUITE_CLIENT_SECRET": "s", "PDI_SUITE_ORGANIZATION": "acme"}
    assert suite_login.config_from_env(env) == suite_login.SuiteConfig(ISSUER, "di-decision", "s", "acme")
    with pytest.raises(ValueError, match="PDI_SUITE_ORGANIZATION"):
        suite_login.config_from_env({"PDI_SUITE_ISSUER": ISSUER, "PDI_SUITE_CLIENT_SECRET": "s"})
    with pytest.raises(ValueError, match="https"):
        suite_login.config_from_env({**env, "PDI_SUITE_ISSUER": "http://id.example.com/realms/suite"})


def test_access_from_the_token_editor_and_admin_decide_viewer_reads() -> None:
    def person(roles: list[str], orgs: tuple[str, ...] = ("acme",)) -> suite_login.Person:
        return suite_login.Person(sub="s", name="n", organizations=orgs, roles=tuple(roles))

    assert suite_login.access(person(["admin"]), CONFIG) == "decide"
    assert suite_login.access(person(["editor"]), CONFIG) == "decide"
    assert suite_login.access(person(["viewer"]), CONFIG) == "read"
    with pytest.raises(suite_login.Refused, match="no role"):
        suite_login.access(person([]), CONFIG)
    with pytest.raises(suite_login.Refused, match="not a member"):
        suite_login.access(person(["admin"], ("globex",)), CONFIG)


@pytest.mark.parametrize(
    "spoil",
    ["key", "aud", "azp", "nonce", "exp", "iss"],
)
def test_finish_refuses_a_bad_id_token(spoil: str) -> None:
    fake = FakeIssuer()
    client = suite_login.SuiteClient(CONFIG, redirect_uri="http://127.0.0.1:8788/callback", http=fake)
    url, checks = client.start()
    if spoil == "key":
        fake.signing = fake.stranger
    else:
        changes = {"aud": {"aud": "di-release"}, "azp": {"azp": "di-release"}, "nonce": {"nonce": "x" * 30},
                   "exp": {"exp": int(time.time()) - 600},
                   "iss": {"iss": "http://localhost:8180/realms/other"}}  # fmt: skip
        fake.tamper = lambda c: {**c, **changes[spoil]}
    code = dict(urllib.parse.parse_qsl(fake.approve(url)))["code"]
    with pytest.raises(suite_login.SuiteSignInError):
        client.finish(code, checks)


def test_start_asks_with_pkce_state_and_nonce_without_email() -> None:
    fake = FakeIssuer()
    client = suite_login.SuiteClient(CONFIG, redirect_uri="http://127.0.0.1:8788/callback", http=fake)
    url, checks = client.start()
    parts = urllib.parse.urlsplit(url)
    q = dict(urllib.parse.parse_qsl(parts.query))
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == f"{ISSUER}/protocol/openid-connect/auth"
    assert q["client_id"] == "di-decision"
    # `organization:*`: claim `organization` także dla osoby w kilku organizacjach, przed i po rolach per organizacja.
    assert q["scope"] == "openid profile organization:*"
    assert q["redirect_uri"] == "http://127.0.0.1:8788/callback"
    assert q["code_challenge_method"] == "S256"
    assert q["code_challenge"] == _b64(hashlib.sha256(checks.verifier.encode()).digest())
    assert q["state"] == checks.state and q["nonce"] == checks.nonce
    person = client.finish(dict(urllib.parse.parse_qsl(fake.approve(url)))["code"], checks)
    assert person == suite_login.Person(sub="sub-1", name="Ola Test", organizations=("acme",), roles=("editor",))
    assert fake.token_forms[-1]["client_secret"] == "dummy-suite-secret"  # noqa: S105 — fałszywy wystawca


# --- konsola w trybie suity ---


@pytest.fixture
def registry(tmp_path: Path) -> Registry:
    r = Registry(tmp_path / "registry")
    r.root.mkdir(parents=True, exist_ok=True)
    return r


def _write_inbox_gate(registry: Registry) -> dict[str, Any]:
    (registry.root / "changes").mkdir(parents=True, exist_ok=True)
    change = {"change": "CHG-1", "status": "open", "approved": {}, "waiting": ["B2"], "history": []}
    (registry.root / "changes" / "CHG-1.yaml").write_text(json.dumps(change), encoding="utf-8")
    (registry.root / "inbox").mkdir(parents=True, exist_ok=True)
    item = {
        "id": "evt-1", "kind": "gate", "status": "open", "change": "CHG-1", "source": "tf", "release": None,
        "summary": "Prośba o bramkę B2", "received_at": "2026-11-06T10:00:00Z", "gate": "B2", "missing_before": [],
        "event": {"id": "evt-1", "type": "gate.requested", "occurred_at": "2026-11-06T10:00:00Z", "source": "tf",
                  "contract_version": "0.11.0", "payload": {"change": "CHG-1", "gate": "B2"}},
    }  # fmt: skip
    (registry.root / "inbox" / "evt-1.yaml").write_text(json.dumps(item), encoding="utf-8")
    return item


class Console:
    """Konsola w trybie suity na wolnym porcie, z klientem bez podążania za przekierowaniami."""

    def __init__(
        self,
        registry: Registry,
        fake: FakeIssuer,
        monkeypatch: pytest.MonkeyPatch,
        *,
        public_url: str | None = None,
        store: Path | None = None,
        suite_home: str | None = None,
        dispatch: DispatchConfig | None = None,
        apps: suite_apps.SuiteApps | None = None,
        permissions: agent_permissions.SuiteAgentPermissions | None = None,
    ) -> None:
        deps = console.Deps(registry, checkout=None, dispatch=dispatch)
        monkeypatch.setattr(deps.inbox, "_check_pr", lambda item: None)
        self.fake = fake
        self.public_url = public_url
        self.server = console.make_server(
            deps, token=OLD_TOKEN, port=0, suite=suite_login.SuiteLogin(CONFIG, http=fake, store=store),
            public_url=public_url, suite_home=suite_home, apps=apps, permissions=permissions,
        )  # fmt: skip
        self.port = self.server.server_port
        self.site = public_url or f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def request(self, method: str, path: str, *, cookie: str = "", form: dict[str, str] | None = None,
                origin: bool = True, host: str | None = None,
                origin_value: str | None = None) -> tuple[int, dict[str, str], str, list[str]]:  # fmt: skip
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"cookie": cookie} if cookie else {}
        if host is not None or self.public_url:
            headers["host"] = host if host is not None else urllib.parse.urlsplit(self.site).netloc
        body = None
        if form is not None:
            body = urllib.parse.urlencode(form)
            headers["content-type"] = "application/x-www-form-urlencoded"
            if origin:
                headers["origin"] = origin_value or self.site
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        data = resp.read().decode("utf-8", "replace")
        cookies = resp.headers.get_all("set-cookie") or []
        out = (resp.status, {k.lower(): v for k, v in resp.getheaders()}, data, cookies)
        conn.close()
        return out

    def sign_in(self) -> tuple[int, str, str]:
        """Całe logowanie: status powrotu, treść i para `pdi_session=…` (pusta, gdy sesji nie ma)."""
        status, headers, _, cookies = self.request("GET", "/login")
        assert status == 302
        login = next(c for c in cookies if c.startswith("pdi_login=")).split(";")[0]
        back, _, body, cookies = self.request(
            "GET", f"/callback?{self.fake.approve(headers['location'])}", cookie=login
        )
        session = next(
            (c.split(";")[0] for c in cookies if c.startswith("pdi_session=") and not c.startswith("pdi_session=;")), ""
        )
        return back, body, session

    def close(self) -> None:
        self.server.shutdown()


@pytest.fixture
def suite_console(registry: Registry, monkeypatch: pytest.MonkeyPatch) -> Any:
    app = Console(registry, FakeIssuer(), monkeypatch)
    yield app
    app.close()


def test_pages_need_a_session_and_the_old_token_alone_opens_nothing(suite_console: Console) -> None:
    status, headers, _, _ = suite_console.request("GET", "/board")
    assert status == 302 and headers["location"] == "/login"
    status, headers, _, _ = suite_console.request("GET", f"/board?t={OLD_TOKEN}")
    assert status == 302 and headers["location"] == "/login"
    status, headers, _, cookies = suite_console.request("GET", "/login")
    assert status == 302 and headers["location"].startswith(f"{ISSUER}/protocol/openid-connect/auth?")
    login = next(c for c in cookies if c.startswith("pdi_login="))
    assert "HttpOnly" in login and "SameSite=Lax" in login and "Path=/callback" in login


def test_the_shell_shows_the_organization_the_person_and_the_role(suite_console: Console) -> None:
    """D3: organizacja z konfiguracji u góry, osoba z sesji i rola na dole, wylogowanie formularzem bez skryptu."""
    suite_console.fake.claims = _person(["editor"])
    _, _, session = suite_console.sign_in()
    status, headers, page, _ = suite_console.request("GET", "/inbox", cookie=session)

    assert status == 200
    assert '<span class="dis-ws__name">acme</span><span class="dis-ws__org">Organization</span>' in page
    assert (
        '<span class="dis-sidebar__user-name">Ola Test</span><span class="dis-sidebar__user-role">Editor</span>' in page
    )
    assert '<span class="dis-avatar dis-avatar--me" aria-hidden="true">OT</span>' in page
    assert '<form class="dd-shell-form" method="post" action="/logout">' in page and ">Sign out</button>" in page
    assert '<a class="dis-snav is-active" aria-current="page" href="/inbox">' in page  # menu bez tokenu w adresie
    assert "dd-read-only" not in page and console.READ_ONLY_NOTE not in page
    assert "<style" not in page and "style=" not in page and "<script" not in page
    assert "unsafe-inline" not in headers["content-security-policy"]


def test_an_admin_is_named_admin(suite_console: Console) -> None:
    suite_console.fake.claims = _person(["admin"])
    _, _, session = suite_console.sign_in()

    page = suite_console.request("GET", "/board", cookie=session)[2]

    assert '<span class="dis-sidebar__user-role">Admin</span>' in page


def test_the_stylesheet_the_font_and_the_mark_need_no_session(suite_console: Console) -> None:
    """D2: strona błędu logowania też musi dostać arkusz, więc `/assets/` nie odsyła do `/login`."""
    for address in (console_assets.STYLESHEET, console_assets.MARK, *(f"/assets/{n}" for n in console_assets.ASSETS)):
        status, headers, _, _ = suite_console.request("GET", address)
        assert status == 200 and headers["cache-control"] == "public, max-age=31536000, immutable", address
    status, headers, page, _ = suite_console.request("GET", "/assets/nothing.css")
    assert status == 404 and "location" not in headers
    assert '<main class="dis-solo">' in page and "dis-sidebar" not in page


def test_a_refused_sign_in_is_a_card_without_the_menu(suite_console: Console) -> None:
    suite_console.fake.claims = _person(["viewer"], organization=["globex"])
    back, body, session = suite_console.sign_in()

    assert back == 403 and not session
    assert '<main class="dis-solo">' in body and "dis-sidebar" not in body
    assert f'<link rel="stylesheet" href="{console_assets.STYLESHEET}">' in body


def test_a_viewer_reads_without_any_token_in_the_page_but_cannot_decide(
    suite_console: Console, registry: Registry
) -> None:
    item = _write_inbox_gate(registry)
    suite_console.fake.claims = _person(["viewer"])
    back, _, session = suite_console.sign_in()
    assert back == 302 and session
    cookie_line = session
    status, _, page, _ = suite_console.request("GET", "/inbox", cookie=cookie_line)
    assert status == 200
    assert OLD_TOKEN not in page
    assert "Ola Test" in page  # kto jest zalogowany
    # przyciski decyzji schowane klasą na <body> (arkusz spod /assets/, bez stylu w stronie), z wyjaśnieniem
    assert '<body class="dis-app dd-read-only">' in page and console.READ_ONLY_NOTE in page
    assert '<span class="dis-sidebar__user-role">Viewer</span>' in page
    assert "<style" not in page and "style=" not in page
    form = {"t": "", "loaded_at": item["received_at"], "statement": "Tak.", "why": "Bo tak.", "outcome": "approved"}
    status, _, _, _ = suite_console.request("POST", "/inbox/evt-1/decide", cookie=cookie_line, form=form)
    assert status == 403
    assert Inbox(registry).items(status="decided") == []


def test_an_editor_decides_and_the_decision_names_them(suite_console: Console, registry: Registry) -> None:
    item = _write_inbox_gate(registry)
    suite_console.fake.claims = _person(["editor"], name="Ewa Decydentka")
    _, _, session = suite_console.sign_in()
    form = {"t": "", "loaded_at": item["received_at"], "statement": "Zatwierdzam.", "why": "Wymagania są pełne.",
            "outcome": "approved"}  # fmt: skip
    status, _, _, _ = suite_console.request("POST", "/inbox/evt-1/decide", cookie=session, form=form)
    assert status == 200
    decided = Inbox(registry).items(status="decided")
    assert len(decided) == 1
    decision = registry.get(decided[0]["decision"])
    assert decision["decided_by"] == "Ewa Decydentka"
    assert decision["decided_by_id"] == "sub-1"  # `sub` osoby z tokenu (kontrakt 0.25.0)
    assert decision["source"]["kind"] == "console"
    # Bez nagłówka Origin/Referer zmiana jest odrzucona (sesja w ciasteczku, nie w treści).
    status, _, _, _ = suite_console.request("POST", "/inbox/evt-1/decide", cookie=session, form=form, origin=False)
    assert status == 403


@pytest.mark.parametrize(
    ("claims", "reason"),
    [(_person(["admin"], ["globex"]), "not a member"), (_person([]), "no role")],
)
def test_people_without_access_are_refused_with_a_reason(
    suite_console: Console, claims: dict[str, Any], reason: str
) -> None:
    suite_console.fake.claims = claims
    back, body, session = suite_console.sign_in()
    assert back == 403 and not session
    assert reason in body


def test_a_forged_callback_and_a_bad_token_get_no_session(suite_console: Console) -> None:
    status, _, _, cookies = suite_console.request("GET", "/callback?code=x&state=y")
    assert status == 400 and not any(c.startswith("pdi_session=") and "Max-Age=0" not in c for c in cookies)
    suite_console.fake.signing = suite_console.fake.stranger
    back, _, session = suite_console.sign_in()
    assert back == 502 and not session
    assert len(suite_console.fake.token_forms) == 1


def test_logout_ends_the_session(suite_console: Console) -> None:
    _, _, session = suite_console.sign_in()
    assert suite_console.request("GET", "/board", cookie=session)[0] == 200
    status, _, _, cookies = suite_console.request("POST", "/logout", cookie=session, form={})
    assert status == 302
    assert any(c.startswith("pdi_session=") and "Max-Age=0" in c for c in cookies)
    assert suite_console.request("GET", "/board", cookie=session)[0] == 302


def test_main_needs_no_console_token_with_the_suite(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path))
    monkeypatch.delenv("PDI_CONSOLE_TOKEN", raising=False)
    monkeypatch.setenv("PDI_SUITE_ISSUER", ISSUER)
    monkeypatch.setenv("PDI_SUITE_CLIENT_SECRET", "s")
    monkeypatch.setenv("PDI_SUITE_ORGANIZATION", "acme")
    built: dict[str, Any] = {}

    def fake_make_server(deps: Any, **kwargs: Any) -> Any:
        built.update(kwargs)
        raise SystemExit(0)

    monkeypatch.setattr(console, "make_server", fake_make_server)
    with pytest.raises(SystemExit):
        console.main()
    assert built["suite"] is not None
    assert built["suite"].config.organization == "acme"


# --- P5 redesignu: przełącznik aplikacji (W5) i sekcja Connected (W7) ---

HOME = "https://identity.example.test/admin"
GITHUB = DispatchConfig(repo="acme/product", token="ghp-test")  # noqa: S106 — token testowy
SWITCHER = f'<a class="dis-iconbtn" href="{HOME}" aria-label="DI Suite applications" title="DI Suite applications">'


@pytest.mark.parametrize(
    ("value", "home"),
    [
        ("", None),
        ("  ", None),
        ("https://identity.example.test/admin", "https://identity.example.test/admin"),
        ("https://identity.example.test/admin/", "https://identity.example.test/admin"),
        ("https://example.test", "https://example.test"),
        ("http://localhost:8080/admin", "http://localhost:8080/admin"),
    ],
)
def test_the_suite_address_is_a_plain_https_address(value: str, home: str | None) -> None:
    assert console.suite_home_url({"PDI_SUITE_HOME_URL": value}) == home
    assert console.suite_home_url({}) is None


@pytest.mark.parametrize(
    "value",
    [
        "http://identity.example.test/admin",
        "javascript:alert(1)",
        "//identity.example.test/admin",
        "https://user:pw@identity.example.test/admin",
        "https://identity.example.test/admin?next=x",
        "https://identity.example.test/admin#apps",
        'https://identity.example.test/"><b>',
        "https://identity.example.test/a b",
        "identity.example.test/admin",
    ],
)
def test_a_suite_address_that_could_lead_elsewhere_stops_the_start(value: str) -> None:
    with pytest.raises(ValueError, match="PDI_SUITE_HOME_URL"):
        console.suite_home_url({"PDI_SUITE_HOME_URL": value})


def _page_of(app: Console, roles: list[str], path: str = "/inbox") -> str:
    app.fake.claims = _person(roles)
    _, _, session = app.sign_in()
    status, _, page, _ = app.request("GET", path, cookie=session)
    assert status == 200
    return page


def test_with_the_suite_address_the_top_bar_leads_to_the_applications_and_an_admin_manages_connections(
    registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = Console(registry, FakeIssuer(), monkeypatch, suite_home=HOME, dispatch=GITHUB)
    try:
        admin = _page_of(app, ["admin"])
        editor = _page_of(app, ["editor"])
        viewer = _page_of(app, ["viewer"])
    finally:
        app.close()
    # przełącznik aplikacji: link z ikoną siatki, dla każdej roli
    for page in (admin, editor, viewer):
        assert page.count(SWITCHER) == 1 and '<div class="dis-topbar__right">' in page
    # Connected: tylko admin; wiersz GitHuba i „Manage ›” prowadzą do Connections organizacji w Admin Console
    assert '<nav class="dis-sidebar__group" aria-label="Connected">' in admin
    assert f'<a class="dis-sidebar__more" href="{HOME}/o/acme/connections">Manage ›</a>' in admin
    assert f'<a class="dis-snav dis-snav--tool" href="{HOME}/o/acme/connections#tool-github">' in admin
    assert f'<img class="dis-snav__logo" src="{console_assets.LOGOS["github"]}" alt="" width="18" height="18">' in admin
    row = admin.split('aria-label="Connected">')[1].split("</nav>")[0]
    assert '<span class="dis-snav__label">GitHub</span><span class="dis-pill dis-pill--ok">' in row
    assert row.endswith("Connected</span></a>")
    for page in (editor, viewer):
        assert 'aria-label="Connected"' not in page and "Manage ›" not in page and "logo-github" not in page
    # token GitHuba ani nazwa repozytorium nie trafiają do strony
    assert "ghp-test" not in admin and "acme/product" not in admin
    assert "<style" not in admin and "style=" not in admin and "<script" not in admin


def test_without_the_suite_address_there_is_no_switcher_and_connected_is_plain_text(suite_console: Console) -> None:
    admin = _page_of(suite_console, ["admin"])
    assert "dis-topbar__right" not in admin and "DI Suite applications" not in admin and "Manage ›" not in admin
    row = admin.split('aria-label="Connected">')[1].split("</nav>")[0]
    # konsola nie ma repozytorium ani tokenu: przygaszony wiersz, zwykły tekst zamiast linku
    assert '<div class="dis-snav dis-snav--tool dd-snav-text is-off">' in row and "<a " not in row
    assert '<span class="dis-snav__state">Not connected</span>' in row
    assert 'aria-label="Connected"' not in _page_of(suite_console, ["editor"])


@pytest.mark.parametrize(
    ("last_run", "word", "note"),
    [
        (("failed", "GitHub odpowiedział 401 na workflow_dispatch."), "Attention", suite_connections.EXPIRED_TEXT),
        (("failed", "Nie udało się nawiązać połączenia z GitHubem."), "Attention", suite_connections.ERROR_TEXT),
        (("sent", None), "Connected", ""),
    ],
)
def test_connected_shows_what_the_last_phase_run_said_about_github(
    registry: Registry, monkeypatch: pytest.MonkeyPatch, last_run: tuple[str, str | None], word: str, note: str
) -> None:
    status, error = last_run
    run: dict[str, Any] = {"status": status, "at": "2026-11-30T09:00:00Z", "repo": "acme/product", "phase": "plan"}
    if error:
        run["error"] = error
    (registry.root / "changes").mkdir(parents=True, exist_ok=True)
    state = {"change": "CHG-1", "status": "open", "approved": {}, "waiting": [], "history": [], "dispatch": run}
    (registry.root / "changes" / "CHG-1.yaml").write_text(json.dumps(state), encoding="utf-8")
    app = Console(registry, FakeIssuer(), monkeypatch, suite_home=HOME, dispatch=GITHUB)
    try:
        admin = _page_of(app, ["admin"])
    finally:
        app.close()
    row = admin.split('aria-label="Connected">')[1].split("</nav>")[0]
    kind = "ok" if word == "Connected" else "problem"
    assert f'<span class="dis-pill dis-pill--{kind}">' in row and f"{word}</span></a>" in row
    # powód to stałe zdanie modułu, nigdy treść błędu z GitHuba
    assert (f'title="{note}"' in row) is bool(note) and "401" not in row and "odpowiedział" not in admin


def test_a_configured_console_that_is_not_connected_says_connect(
    registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = Console(registry, FakeIssuer(), monkeypatch, suite_home=HOME)
    try:
        admin = _page_of(app, ["admin"])
    finally:
        app.close()
    row = admin.split('aria-label="Connected">')[1].split("</nav>")[0]
    assert f'<a class="dis-snav dis-snav--tool is-off" href="{HOME}/o/acme/connections#tool-github">' in row
    assert '<span class="dis-snav__state">Connect</span>' in row


def test_the_suite_pages_use_only_classes_the_stylesheet_has(
    registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    sheet = console_assets.ASSETS[console_assets.STYLESHEET[len(console_assets.PREFIX) :]].body.decode("utf-8")
    known = set(re.findall(r"\.(-?[A-Za-z_][\w-]*)", sheet))
    used: set[str] = set()
    for dispatch, apps in ((GITHUB, None), (None, None), (None, StubApps(APPS))):
        for home in (HOME, None):
            app = Console(registry, FakeIssuer(), monkeypatch, suite_home=home, dispatch=dispatch, apps=apps)
            try:
                for value in re.findall(r'class="([^"]*)"', _page_of(app, ["admin"])):
                    used.update(value.split())
            finally:
                app.close()
    assert used - known == set()
    assert {"dis-topbar__right", "dis-iconbtn", "dis-sidebar__head", "dis-sidebar__more", "dis-snav--tool"} <= used
    assert {"dis-menu-pop", "dis-switcher", "dis-swtile", "is-current", "is-locked", "dis-mark-tile--lg"} <= used


# --- przełącznik jako menu aplikacji osoby (kontrakt 0.38.0, krok 3 menu W5) ---

SUB = "6f1c2b9e-3a4d-4e5f-8a7b-9c0d1e2f3a4b"
APPS = (
    suite_apps.App(app="di-admin", name="Admin Console", url="https://identity.example.test/admin", access=True),
    suite_apps.App(app="di-release", name="DI Release", url="https://release.example.test/", access=True),
    suite_apps.App(app="di-decision", name="DI Decision", url="https://decide.example.test/", access=True),
    suite_apps.App(app="di-definition", name="DI Definition", url="https://definition.example.test/", access=False),
    suite_apps.App(app="di-channels", name="DI Channels", url=None, access=True),
    suite_apps.App(app="di-new", name='New <b>"App"</b>', url="https://new.example.test/?a=1&b=2", access=True),
)


class StubApps(suite_apps.SuiteApps):
    """Lista bez usługi tożsamości (moduł ma własne testy w tests/test_suite_apps.py); zapisuje, o kogo pytano."""

    def __init__(self, answer: tuple[suite_apps.App, ...] | None) -> None:
        self.answer = answer
        self.asked: list[str] = []

    def for_person(self, sub: str) -> tuple[suite_apps.App, ...] | None:
        self.asked.append(sub)
        return self.answer


def _menu_page(registry: Registry, monkeypatch: pytest.MonkeyPatch, apps: StubApps, roles: list[str]) -> str:
    app = Console(registry, FakeIssuer(), monkeypatch, suite_home=HOME, apps=apps)
    try:
        app.fake.claims = _person(roles, sub=SUB)
        _, _, session = app.sign_in()
        status, _, page, _ = app.request("GET", "/inbox", cookie=session)
        assert status == 200
        return page
    finally:
        app.close()


@pytest.mark.parametrize("roles", [["admin"], ["editor"], ["viewer"]])
def test_the_grid_opens_the_persons_applications_from_the_identity_service(
    registry: Registry, monkeypatch: pytest.MonkeyPatch, roles: list[str]
) -> None:
    apps = StubApps(APPS)
    page = _menu_page(registry, monkeypatch, apps, roles)

    assert apps.asked == [SUB]
    menu = page.split('<div class="dis-topbar__right">')[1].split("</details>")[0]
    assert menu.startswith(
        '<details class="dis-menu-pop"><summary class="dis-iconbtn" aria-label="DI Suite applications" '
        'title="DI Suite applications"><svg'
    )
    assert SWITCHER not in page  # menu zamiast linku do strony startowej
    assert '<span class="dis-switcher__title">DI Suite</span><span class="dis-muted">acme</span>' in menu
    mine, more = menu.split('<div class="dis-switcher__label">Your apps</div>')[1].split(
        '<div class="dis-switcher__label">More in the suite</div>'
    )
    # bieżąca aplikacja bez linku, pozostałe z rolą i adresem jako linki, w kolejności z usługi tożsamości
    assert mine.index("Admin Console") < mine.index("DI Release") < mine.index("DI Decision") < mine.index("New ")
    assert '<span class="dis-swtile is-current" aria-current="page">' in mine
    current = mine.split('aria-current="page">')[1].split("</span></span>")[0]
    assert f'<img src="{console_assets.MARKS["di-decision"]}" alt="">' in current and "DI Decision" in current
    assert (
        '<a class="dis-swtile" href="https://release.example.test/" rel="noopener noreferrer">'
        '<span class="dis-mark-tile dis-mark-tile--lg" aria-hidden="true">'
        f'<img src="{console_assets.MARKS["di-release"]}"'
    ) in mine
    assert 'href="https://decide.example.test/"' not in menu
    # aplikacja bez znaku w konsoli: inicjały; nazwa i adres z odpowiedzi są escapowane
    assert '<span class="dis-mark-tile dis-mark-tile--lg" aria-hidden="true">N&lt;</span>' in mine
    assert 'href="https://new.example.test/?a=1&amp;b=2"' in mine and "New &lt;b&gt;&quot;App&quot;&lt;/b&gt;" in mine
    assert "<b>" not in menu
    # bez roli albo bez strony: przygaszone, bez linku
    assert "definition.example.test" not in menu
    assert '<span class="dis-swtile__label">DI Definition</span><span class="dis-swtile__note">No access</span>' in more
    assert (
        '<span class="dis-swtile__label">DI Channels</span><span class="dis-swtile__note">No page here</span>' in more
    )
    assert more.count('<span class="dis-swtile is-locked">') == 2 and "<a " not in more
    assert "<script" not in page and "style=" not in page


def test_without_the_list_the_grid_stays_a_link_to_the_suite(
    registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = _menu_page(registry, monkeypatch, StubApps(None), ["editor"])

    assert page.count(SWITCHER) == 1 and "dis-menu-pop" not in page and "dis-switcher" not in page


def test_a_list_without_this_console_still_marks_di_decision_as_current(
    registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    only_admin = (APPS[0],)
    page = _menu_page(registry, monkeypatch, StubApps(only_admin), ["viewer"])

    mine = page.split('<div class="dis-switcher__label">Your apps</div>')[1]
    assert mine.index('aria-current="page"') < mine.index("Admin Console")
    assert "More in the suite" not in page


def test_without_the_suite_address_the_list_is_never_asked(registry: Registry, monkeypatch: pytest.MonkeyPatch) -> None:
    apps = StubApps(APPS)
    app = Console(registry, FakeIssuer(), monkeypatch, apps=apps)
    try:
        app.fake.claims = _person(["admin"], sub=SUB)
        _, _, session = app.sign_in()
        _, _, page, _ = app.request("GET", "/inbox", cookie=session)
    finally:
        app.close()
    assert apps.asked == [] and "dis-switcher" not in page and "DI Suite applications" not in page


def test_the_local_console_has_no_switcher_and_no_connected_section(registry: Registry) -> None:
    """W trybie lokalnym nie ma suity ani tokenu GitHuba: adres suity jest pomijany, nawet gdy ktoś go poda."""
    server = console.make_server(
        console.Deps(registry, checkout=None, dispatch=GITHUB), token=OLD_TOKEN, port=0, suite_home=HOME
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        conn.request("GET", f"/inbox?t={OLD_TOKEN}")
        page = conn.getresponse().read().decode("utf-8")
        conn.close()
    finally:
        server.shutdown()
    assert '<span class="dis-ws__name">Local</span>' in page
    assert "dis-topbar__right" not in page and 'aria-label="Connected"' not in page and HOME not in page


def _main_with(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, **env: str) -> dict[str, Any]:
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path))
    for name in ("PDI_CONSOLE_TOKEN", "PDI_SUITE_ISSUER", "PDI_SUITE_CLIENT_SECRET", "PDI_SUITE_ORGANIZATION",
                 "PDI_SUITE_HOME_URL", "PDI_DISPATCH_REPO", "PDI_GITHUB_TOKEN", "PDI_DISPATCH"):  # fmt: skip
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    built: dict[str, Any] = {}

    def fake_make_server(deps: Any, **kwargs: Any) -> Any:
        built.update(kwargs, deps=deps)
        raise SystemExit(0)

    monkeypatch.setattr(console, "make_server", fake_make_server)
    with pytest.raises(SystemExit) as stopped:
        console.main()
    built["exit"] = stopped.value.code
    return built


SUITE_ENV = {"PDI_SUITE_ISSUER": ISSUER, "PDI_SUITE_CLIENT_SECRET": "s", "PDI_SUITE_ORGANIZATION": "acme"}


def test_main_reads_the_suite_address_and_the_github_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    env = {"PDI_SUITE_HOME_URL": f"{HOME}/", "PDI_DISPATCH_REPO": "acme/product", "PDI_GITHUB_TOKEN": "ghp-test"}
    built = _main_with(monkeypatch, tmp_path, **SUITE_ENV, **env)
    assert built["exit"] == 0 and built["suite_home"] == HOME
    assert isinstance(built["apps"], suite_apps.SuiteApps)
    assert built["apps"].url == "https://identity.example.test/api/suite/applications"
    assert built["apps"].config.client_id == "di-decision" and built["apps"].config.organization == "acme"
    assert (built["deps"].dispatch.repo, built["deps"].dispatch.token) == ("acme/product", "ghp-test")
    without = _main_with(monkeypatch, tmp_path, **SUITE_ENV)
    assert without["suite_home"] is None and without["apps"] is None


def test_main_refuses_a_bad_suite_address_and_ignores_it_locally(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    bad = "http://identity.example.test/admin"
    refused = _main_with(monkeypatch, tmp_path, **SUITE_ENV, PDI_SUITE_HOME_URL=bad)
    assert "PDI_SUITE_HOME_URL" in str(refused["exit"]) and "suite_home" not in refused
    local = _main_with(monkeypatch, tmp_path, PDI_CONSOLE_TOKEN=OLD_TOKEN, PDI_SUITE_HOME_URL=bad)
    assert local["exit"] == 0 and local["suite_home"] is None


# --- role per organizacja (di-identity docs/plan-role-per-organizacja.md, krok 2) ---


def _signed_in(claims: dict[str, Any], config: suite_login.SuiteConfig = CONFIG) -> suite_login.Person:
    fake = FakeIssuer()
    fake.claims = claims
    client = suite_login.SuiteClient(config, redirect_uri="http://127.0.0.1:8788/callback", http=fake)
    url, checks = client.start()
    return client.finish(dict(urllib.parse.parse_qsl(fake.approve(url)))["code"], checks)


def _per_org(organization: Any, resource_access: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"sub": "sub-1", "name": "Ola Test", "organization": organization, "resource_access": resource_access or {}}


def test_a_list_claim_counts_for_membership_but_gives_no_role() -> None:
    claims = _per_org(["globex", "acme"], {"di-decision": {"roles": ["admin"]}})
    person = _signed_in(claims)
    assert person.organizations == ("globex", "acme") and person.roles == ()
    with pytest.raises(suite_login.Refused, match="no role"):
        suite_login.access(person, CONFIG)


def test_an_object_claim_gives_the_roles_of_the_configured_organization() -> None:
    claim = {"acme": {"resource_access": {"di-decision": {"roles": ["editor"]}}, "groups": ["/di-decision/editor"]}}
    # Zwykłego `resource_access` konsola nie czyta (krok 6), nawet gdy ma inne role.
    person = _signed_in(_per_org(claim, {"di-decision": {"roles": ["viewer"]}}))
    assert person.organizations == ("acme",) and person.roles == ("editor",)
    assert suite_login.access(person, CONFIG) == "decide"


def test_roles_of_another_organization_are_not_granted() -> None:
    claim = {"acme": {"groups": []}, "globex": {"resource_access": {"di-decision": {"roles": ["admin"]}}}}
    person = _signed_in(_per_org(claim))
    assert person.organizations == ("acme", "globex") and person.roles == ()
    with pytest.raises(suite_login.Refused, match="no role"):
        suite_login.access(person, CONFIG)
    only_globex = _signed_in(_per_org({"globex": {"resource_access": {"di-decision": {"roles": ["admin"]}}}}))
    with pytest.raises(suite_login.Refused, match="not a member"):
        suite_login.access(only_globex, CONFIG)


def test_a_person_in_two_organizations_gets_the_roles_of_this_one() -> None:
    claim = {
        "globex": {"resource_access": {"di-decision": {"roles": ["admin"]}}, "groups": []},
        "acme": {"resource_access": {"di-decision": {"roles": ["viewer"]}, "di-release": {"roles": ["admin"]}}},
    }
    person = _signed_in(_per_org(claim))
    assert person.roles == ("viewer",)
    assert suite_login.access(person, CONFIG) == "read"


def test_admin_in_acme_and_viewer_in_globex_is_a_viewer_in_globex() -> None:
    claim = {
        "acme": {"resource_access": {"di-decision": {"roles": ["admin"]}}},
        "globex": {"resource_access": {"di-decision": {"roles": ["viewer"]}}},
    }
    person = _signed_in(_per_org(claim), config=GLOBEX)
    assert person.roles == ("viewer",)
    assert suite_login.access(person, GLOBEX) == "read"


@pytest.mark.parametrize("organization", [{"acme": {"groups": []}}, ["acme"]])
def test_a_top_level_admin_alone_gives_no_role(organization: Any) -> None:
    person = _signed_in(_per_org(organization, {"di-decision": {"roles": ["admin"]}}))
    assert person.roles == ()
    with pytest.raises(suite_login.Refused, match="no role"):
        suite_login.access(person, CONFIG)


@pytest.mark.parametrize(
    "claim",
    [None, "acme", 7, {"acme": "editor"}, {"acme": {"resource_access": ["di-decision"]}},
     {"acme": {"resource_access": {"di-decision": {"roles": [1, None]}}}}],
)  # fmt: skip
def test_odd_claim_shapes_give_no_nested_roles(claim: Any) -> None:
    assert suite_login.client_roles({"organization": claim}, "acme", "di-decision") == ()


# --- konsola jako usługa (DA4, docs/plan-da4-konsola-uslugi.md) ---

PUBLIC = "https://decide.example.test"
ALL = "0.0.0.0"  # noqa: S104 — nasłuch kontenera za proxy


def test_service_config_keeps_the_console_local_unless_a_public_address_and_suite_login_are_set() -> None:
    assert console.service_config({}, suite=False) == console.ServiceConfig()
    env = {"PDI_CONSOLE_PUBLIC_URL": f"{PUBLIC}/", "PDI_CONSOLE_LISTEN": ALL, "PDI_CONSOLE_PORT": "8789"}
    assert console.service_config(env, suite=True) == console.ServiceConfig(ALL, 8789, PUBLIC)
    with pytest.raises(ValueError, match="PDI_CONSOLE_PUBLIC_URL"):
        console.service_config({"PDI_CONSOLE_LISTEN": ALL}, suite=True)
    with pytest.raises(ValueError, match="logowania przez suitę"):
        console.service_config({"PDI_CONSOLE_PUBLIC_URL": PUBLIC}, suite=False)
    for bad in ("http://decide.example.test", f"{PUBLIC}/console", f"{PUBLIC}?x=1", "https://u:p@decide.example.test"):
        with pytest.raises(ValueError, match="https"):
            console.service_config({"PDI_CONSOLE_PUBLIC_URL": bad}, suite=True)


def test_a_public_address_needs_suite_login(registry: Registry) -> None:
    with pytest.raises(ValueError, match="suitę"):
        console.make_server(console.Deps(registry, checkout=None), token=OLD_TOKEN, port=0, public_url=PUBLIC)


@pytest.fixture
def public_console(registry: Registry, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    app = Console(registry, FakeIssuer(), monkeypatch, public_url=PUBLIC, store=tmp_path / "s" / "sessions.json")
    yield app
    app.close()


def test_behind_the_proxy_the_public_address_is_the_only_one(public_console: Console, registry: Registry) -> None:
    status, headers, _, cookies = public_console.request("GET", "/login")
    assert status == 302
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(headers["location"]).query))
    assert query["redirect_uri"] == f"{PUBLIC}/callback"
    assert all("Secure" in c for c in cookies)

    back, _, session = public_console.sign_in()
    assert back == 302 and session
    # Inny Host (np. DNS rebinding na adres kontenera) — 421, zanim cokolwiek się wydarzy.
    status, _, _, _ = public_console.request("GET", "/board", cookie=session, host=f"127.0.0.1:{public_console.port}")
    assert status == 421

    item = _write_inbox_gate(registry)
    form = {"t": "", "loaded_at": item["received_at"], "statement": "Zatwierdzam.", "why": "Wymagania są pełne.",
            "outcome": "approved"}  # fmt: skip
    local = f"http://127.0.0.1:{public_console.port}"
    status, _, _, _ = public_console.request(
        "POST", "/inbox/evt-1/decide", cookie=session, form=form, origin_value=local
    )
    assert status == 403
    status, _, _, _ = public_console.request("POST", "/inbox/evt-1/decide", cookie=session, form=form)
    assert status == 200
    assert len(Inbox(registry).items(status="decided")) == 1


def test_sessions_survive_a_restart_and_the_file_keeps_only_hashes(tmp_path: Path) -> None:
    store = tmp_path / "state" / "sessions.json"
    fake = FakeIssuer()
    first = suite_login.SuiteLogin(CONFIG, http=fake, store=store)
    redirect = f"{PUBLIC}/callback"
    location, state = first.begin(redirect)
    query = dict(urllib.parse.parse_qsl(fake.approve(location)))
    session_id, session = first.complete(redirect, code=query["code"], state=query["state"], cookie_state=state)

    assert stat_mode(store) == 0o600
    assert session_id not in store.read_text(encoding="utf-8")
    again = suite_login.SuiteLogin(CONFIG, http=fake, store=store)
    assert again.session(session_id) == session

    again.end(session_id)
    assert suite_login.SuiteLogin(CONFIG, http=fake, store=store).session(session_id) is None


def test_expired_and_broken_session_entries_are_skipped(tmp_path: Path) -> None:
    store = tmp_path / "sessions-v2.json"
    good = hashlib.sha256(b"good").hexdigest()
    old = hashlib.sha256(b"old").hexdigest()
    member = [{"organization": "acme", "access": "decide", "admin": False}]
    entry = {"sub": "s", "name": "Ola", "access": "decide", "admin": False, "organization": "acme",
             "memberships": member}  # fmt: skip
    # Dostęp sesji niezgodny z jej organizacją bieżącą (np. ręcznie poprawiony plik) też jest pomijany.
    raised = {**entry, "memberships": [{**member[0], "access": "read"}]}
    store.write_text(json.dumps({"version": 2, "sessions": {
        good: {**entry, "expires_at": 2_000.0}, old: {**entry, "expires_at": 500.0},
        "short": {**entry, "expires_at": 2_000.0}, hashlib.sha256(b"bad").hexdigest(): {"sub": "s"},
        hashlib.sha256(b"raised").hexdigest(): {**raised, "expires_at": 2_000.0},
    }}), encoding="utf-8")  # fmt: skip
    login = suite_login.SuiteLogin(CONFIG, store=store, now=lambda: 1_000.0)
    acme = (suite_login.Membership("acme", "decide"),)
    assert login.session("good") == suite_login.Session("s", "Ola", "decide", 2_000.0, False, "acme", acme)
    assert login.session("old") is None
    assert login.session("raised") is None
    store.write_text("{nie json", encoding="utf-8")
    assert suite_login.SuiteLogin(CONFIG, store=store).session("good") is None


def stat_mode(path: Path) -> int:
    return path.stat().st_mode & 0o777


def test_before_you_decide_answers_any_reader_and_links_the_decision_page(
    suite_console: Console, registry: Registry
) -> None:
    """P2: pole „Zanim zdecydujesz” w Decision log (POST, tekst nie w adresie), także dla viewer; strona decyzji."""
    saved = registry.record(draft(statement="Kolejka zadań w Postgresie zamiast Redisa.", why="Jedna baza mniej."))
    suite_console.fake.claims = _person(["viewer"])
    _, _, session = suite_console.sign_in()

    status, _, page, _ = suite_console.request("GET", "/decisions", cookie=session)
    assert status == 200 and 'action="/decisions/hints"' in page and 'method="post"' in page
    form = {"t": "", "text": "Dodajmy Redis jako kolejkę zadań", "project": ""}
    status, _, page, _ = suite_console.request("POST", "/decisions/hints", cookie=session, form=form)
    shown = re.search(r'href="/hints/(hs-[0-9a-f]{12})/' + saved["id"] + '"', page)
    assert status == 200 and shown is not None and "Decided" in page and "Not relevant" in page
    assert "Dodajmy Redis jako kolejkę zadań" in page  # pole zostaje wypełnione
    log = (registry.root / "hints" / "shown.jsonl").read_text(encoding="utf-8")
    assert '"source": "console"' in log and "Dodajmy" not in log

    # DP7: kliknięcie prowadzi przez /hints/… (miara) na stronę decyzji z „Not relevant”, które też jest miarą.
    hint = shown.group(1)
    status, headers, _, _ = suite_console.request("GET", f"/hints/{hint}/{saved['id']}", cookie=session)
    assert status in (302, 303) and headers["location"].endswith(f"/decisions/{saved['id']}?hint={hint}")
    status, _, page, _ = suite_console.request("GET", f"/decisions/{saved['id']}?hint={hint}", cookie=session)
    assert status == 200 and f'action="/hints/{hint}/{saved["id"]}/irrelevant"' in page
    assert "irrelevant" not in suite_console.request("GET", f"/decisions/{saved['id']}", cookie=session)[2]
    form = {"t": ""}
    status, _, page, _ = suite_console.request(
        "POST", f"/hints/{hint}/{saved['id']}/irrelevant", cookie=session, form=form
    )
    assert status == 200 and "Noted as not relevant" in page
    assert suite_console.request("GET", f"/hints/{hint}/DEC-9999", cookie=session)[0] == 404
    assert suite_console.request("POST", f"/hints/{hint}/DEC-9999/irrelevant", cookie=session, form=form)[0] == 404
    status, _, page, _ = suite_console.request("GET", "/decisions/hints/stats", cookie=session)
    assert status == 200 and "<td>All</td><td>1</td><td>1 (100%)</td><td>1 (100%)</td>" in page
    status, _, page, _ = suite_console.request(
        "POST", "/decisions/hints", cookie=session, form={"t": "", "text": "literówka w stopce"}
    )
    assert status == 200 and "Nothing decided or in progress" in page

    status, _, page, _ = suite_console.request("GET", f"/decisions/{saved['id']}", cookie=session)
    assert status == 200 and "Kolejka zadań w Postgresie" in page and "Jedna baza mniej." in page
    assert suite_console.request("GET", "/decisions/DEC-9999", cookie=session)[0] == 404
    assert suite_console.request("GET", "/decisions/hints", cookie=session)[0] == 404


def test_decision_log_filters_groups_by_area_and_time_and_shows_the_chain(
    suite_console: Console, registry: Registry
) -> None:
    """P1: rejestr w konsoli — filtry, obszary, oś czasu, strona decyzji z łańcuchem zastąpień; także dla viewer."""
    queue = registry.record(
        draft(
            statement="Kolejka zadań w Postgresie.",
            kind="technical",
            project="sklep",
            decided_at="2026-09-03",
            applies_to={"components": ["jobs"]},
            options=[{"option": "Postgres", "chosen": True}, {"option": "Redis", "chosen": False, "note": "drugi"}],
            assumptions=[{"statement": "Mało zadań.", "load_bearing": True, "invalidated_if": "ponad 100/s"}],
        )
    )
    price = registry.record(draft(statement="Próg 199 zł.", project="sklep"))
    newer = registry.supersede(price["id"], draft(statement="Próg 249 zł.", project="sklep"))
    suite_console.fake.claims = _person(["viewer"])
    session = suite_console.sign_in()[2]

    status, _, page, _ = suite_console.request("GET", "/decisions?project=sklep&view=area", cookie=session)
    assert status == 200 and '<form method="get" action="/decisions">' in page
    assert "<h2>sklep</h2>" in page and "<h3>jobs" in page and f'href="/decisions/{queue["id"]}"' in page
    status, _, page, _ = suite_console.request("GET", "/decisions?view=time&q=postgres", cookie=session)
    assert status == 200 and "<h2>2026-09" in page and price["id"] not in page
    status, _, page, _ = suite_console.request("GET", "/decisions?status=superseded", cookie=session)
    assert price["id"] in page and queue["id"] not in page
    status, _, page, _ = suite_console.request("GET", "/decisions?from=wczoraj", cookie=session)
    assert status == 400 and "YYYY-MM" in page

    status, _, page, _ = suite_console.request("GET", f"/decisions/{price['id']}", cookie=session)
    assert status == 200 and "Change of course" in page and f'href="/decisions/{newer["id"]}"' in page
    status, _, page, _ = suite_console.request("GET", f"/decisions/{queue['id']}", cookie=session)
    assert "chosen:" in page and "Redis" in page and "ponad 100/s" in page and "load-bearing" in page


def test_connect_page_shows_any_reader_how_to_plug_pdi_in(
    suite_console: Console, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P3: „Connect” w menu konsoli, dla każdej roli; adres zdalnego MCP z PDI_MCP_PUBLIC_URL."""
    monkeypatch.setenv("PDI_MCP_PUBLIC_URL", "https://mcp.example.com")
    suite_console.fake.claims = _person(["viewer"])
    session = suite_console.sign_in()[2]

    status, _, page, _ = suite_console.request("GET", "/connect?tool=cursor", cookie=session)
    assert status == 200 and "https://mcp.example.com/mcp" in page and 'href="/connect"' in page
    assert "tool: &quot;cursor&quot;" in page


def test_personal_tokens_are_issued_once_listed_and_revoked_on_connect(
    suite_console: Console, registry: Registry
) -> None:
    """P3b (DP6): token osobisty dla klienta bez OAuth — pokazany raz, zakres z roli, odwołanie od razu."""
    store = personal_tokens.PersonalTokens.for_root(registry.root, env={})
    suite_console.fake.claims = _person(["editor"])
    session = suite_console.sign_in()[2]

    status, _, page, _ = suite_console.request("GET", "/connect", cookie=session)
    assert status == 200 and 'action="/connect/tokens"' in page
    status, headers, page, _ = suite_console.request(
        "POST", "/connect/tokens", cookie=session, form={"label": "cursor", "days": "30"}
    )
    secret = re.search(r"pdi_pat_[A-Za-z0-9_-]+", page)
    assert status == 200 and secret is not None and "only once" in page
    assert headers.get("cache-control") == "no-store"
    entry = store.check(secret.group(0))
    assert entry is not None and entry.scope == "draft" and entry.label == "cursor"
    status, _, page, _ = suite_console.request("GET", "/connect", cookie=session)
    assert "cursor" in page and secret.group(0) not in page and entry.id in page

    status, headers, _, _ = suite_console.request("POST", f"/connect/tokens/{entry.id}/revoke", cookie=session, form={})
    assert status == 303 and store.check(secret.group(0)) is None
    assert suite_console.request("POST", "/connect/tokens", cookie=session, form={"label": "", "days": "30"})[0] == 400

    suite_console.fake.claims = _person(["viewer"], sub="sub-2", name="Ala Test")
    viewer = suite_console.sign_in()[2]
    status, _, page, _ = suite_console.request(
        "POST", "/connect/tokens", cookie=viewer, form={"label": "notes", "days": "7"}
    )
    found = re.search(r"pdi_pat_[A-Za-z0-9_-]+", page)
    assert status == 200 and found is not None
    read_only = store.check(found.group(0))
    assert read_only is not None and read_only.scope == "read"
    assert suite_console.request("POST", f"/connect/tokens/{read_only.id}/revoke", cookie=session, form={})[0] == 404
