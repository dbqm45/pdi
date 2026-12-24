"""Konsola dla kilku organizacji (docs/plan-wielodostepnosc.md, krok 3; decyzje 2 i 3).

Jedna organizacja naraz: sesja zna organizacje osoby z rolą w każdej i organizację bieżącą, przełącznik przyjmuje tylko
organizację z sesji, formularz niesie organizację strony, a `?org=` w adresie niczego nie wybiera. Bez
`PDI_REGISTRIES_PATH` konsola zachowuje się jak dotąd.
"""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Any

import pytest

from pdi import console, consult, hints, personal_tokens, suite_login, tenancy, waiting
from pdi.inbox import Inbox
from tests.test_console_suite import CONFIG, OLD_TOKEN, Console, FakeIssuer, _write_inbox_gate


def roles(sub: str = "sub-1", name: str = "Ola Test", **by_org: list[str]) -> dict[str, Any]:
    """Claimy osoby z rolami DI Decision w każdej podanej organizacji (claim `organization` jak w realmie suity)."""
    return {
        "sub": sub,
        "name": name,
        "organization": {o: {"resource_access": {"di-decision": {"roles": r}}} for o, r in by_org.items()},
    }


def sums(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


class Multi(Console):
    """Konsola w trybie suity nad rejestrami z `tenants` (jak `pdi-console` z `PDI_REGISTRIES_PATH`)."""

    def __init__(
        self, tenants: tenancy.Tenants, fake: FakeIssuer, monkeypatch: pytest.MonkeyPatch, *, store: Path | None = None
    ) -> None:
        monkeypatch.setattr(Inbox, "_check_pr", lambda self, item: None)
        default = console.Deps(tenants.default, checkout=None)
        self.organizations = console.Organizations(default, tenants, default_alias="acme")
        login = suite_login.SuiteLogin(CONFIG, http=fake, store=store, usable=self.organizations.usable)
        self.fake = fake
        self.public_url = None
        self.server = console.make_server(
            default, token=OLD_TOKEN, port=0, suite=login, organizations=self.organizations
        )
        self.port = self.server.server_port
        self.site = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def as_person(self, claims: dict[str, Any]) -> str:
        self.fake.claims = claims
        back, body, session = self.sign_in()
        assert back == 302 and session, body
        return session

    def switch(self, session: str, alias: str, back: str = "") -> tuple[int, dict[str, str]]:
        status, headers, _, _ = self.request(
            "POST", "/organization", cookie=session, form={"organization": alias, "next": back}
        )
        return status, headers


@pytest.fixture
def tenants(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tenancy.Tenants:
    monkeypatch.setenv("PDI_SUITE_ORGANIZATION", "acme")
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path / "registry"))
    monkeypatch.setenv("PDI_REGISTRIES_PATH", str(tmp_path / "registries"))
    (tmp_path / "registries").mkdir()
    found = tenancy.Tenants.from_env()
    found.default.root.mkdir(parents=True)
    return found


@pytest.fixture
def app(tenants: tenancy.Tenants, monkeypatch: pytest.MonkeyPatch) -> Any:
    found = Multi(tenants, FakeIssuer(), monkeypatch)
    yield found
    found.close()


def _gate_form(item: dict[str, Any], org: str | None) -> dict[str, str]:
    form = {"t": "", "loaded_at": item["received_at"], "statement": "Zatwierdzam.", "why": "Wymagania są pełne.",
            "outcome": "approved"}  # fmt: skip
    return {**form, "org": org} if org is not None else form


def test_or01_roles_differ_between_organizations_and_the_switch_changes_them(
    app: Multi, tenants: tenancy.Tenants
) -> None:
    session = app.as_person(roles(acme=["admin"], globex=["viewer"]))
    page = app.request("GET", "/inbox", cookie=session)[2]
    assert '<span class="dis-ws__name">acme</span>' in page
    assert '<span class="dis-sidebar__user-role">Admin</span>' in page
    assert 'action="/organization"' in page and 'name="organization" value="globex"' in page

    status, headers = app.switch(session, "globex")
    assert status == 303 and headers["location"] == "/"
    page = app.request("GET", "/inbox", cookie=session)[2]
    assert '<span class="dis-ws__name">globex</span>' in page
    assert '<span class="dis-sidebar__user-role">Viewer</span>' in page

    item = _write_inbox_gate(tenants.of("globex"))
    status = app.request("POST", "/inbox/evt-1/decide", cookie=session, form=_gate_form(item, "globex"))[0]
    assert status == 403
    assert Inbox(tenants.of("globex")).items(status="decided") == []


def test_or02_the_first_sign_in_makes_the_registry_and_starts_in_the_default_organization(
    app: Multi, tenants: tenancy.Tenants
) -> None:
    assert not (tenants.root / "globex").exists()  # type: ignore[operator]
    session = app.as_person(roles(globex=["editor"]))
    assert (tenants.root / "globex").is_dir()  # type: ignore[operator]
    page = app.request("GET", "/inbox", cookie=session)[2]
    assert '<span class="dis-ws__name">globex</span>' in page
    assert "dd-orgs" not in page  # przełącznik tylko przy kilku organizacjach

    both = app.as_person(roles(sub="sub-2", globex=["editor"], acme=["viewer"]))
    assert '<span class="dis-ws__name">acme</span>' in app.request("GET", "/inbox", cookie=both)[2]


def test_or03_without_a_role_nothing_is_made_and_the_reason_is_the_same_as_before(
    app: Multi, tenants: tenancy.Tenants
) -> None:
    app.fake.claims = roles(globex=[])
    back, body, session = app.sign_in()
    assert back == 403 and not session and "not a member" in body
    assert not (tenants.root / "globex").exists()  # type: ignore[operator]


@pytest.mark.parametrize("alias", ["initech", "../registry", ""])
def test_or04_switching_to_an_organization_outside_the_session_is_refused(app: Multi, alias: str) -> None:
    session = app.as_person(roles(acme=["admin"], globex=["viewer"]))
    assert app.switch(session, alias)[0] == 403
    assert '<span class="dis-ws__name">acme</span>' in app.request("GET", "/inbox", cookie=session)[2]
    status = app.request("POST", "/organization", cookie=session, form={"organization": "globex"}, origin=False)[0]
    assert status == 403


def test_or05_a_form_from_a_tab_of_the_other_organization_saves_nothing(app: Multi, tenants: tenancy.Tenants) -> None:
    acme, globex = tenants.default, tenants.create("globex")
    item = _write_inbox_gate(acme)
    _write_inbox_gate(globex)
    session = app.as_person(roles(acme=["editor"], globex=["editor"]))
    page = app.request("GET", "/gate/evt-1", cookie=session)[2]
    assert 'name="org" value="acme"' in page
    app.switch(session, "globex")
    before = {alias: sums(tenants.of(alias).root) for alias in ("acme", "globex")}

    for org in ("acme", None):  # karta sprzed przełączenia albo formularz bez pola
        status, _, body, _ = app.request("POST", "/inbox/evt-1/decide", cookie=session, form=_gate_form(item, org))
        assert status == 409 and "Nothing was saved" in body
    assert {alias: sums(tenants.of(alias).root) for alias in ("acme", "globex")} == before

    status = app.request("POST", "/inbox/evt-1/decide", cookie=session, form=_gate_form(item, "globex"))[0]
    assert status == 200
    assert len(Inbox(globex).items(status="decided")) == 1 and Inbox(acme).items(status="decided") == []


def test_or06_a_link_with_org_only_checks_the_organization(app: Multi, tenants: tenancy.Tenants) -> None:
    _write_inbox_gate(tenants.default)
    _write_inbox_gate(tenants.create("globex"))
    session = app.as_person(roles(acme=["editor"], globex=["viewer"]))

    assert app.request("GET", "/gate/evt-1?org=acme", cookie=session)[0] == 200
    status, _, page, _ = app.request("GET", "/gate/evt-1?org=globex", cookie=session)
    assert status == 200 and "Switch to globex" in page and "Prośba o bramkę" not in page
    assert 'name="next" value="/gate/evt-1?org=globex"' in page
    assert app.request("GET", "/gate/evt-1?org=initech", cookie=session)[0] == 404

    status, headers = app.switch(session, "globex", "/gate/evt-1?org=globex")
    assert status == 303 and headers["location"] == "/gate/evt-1?org=globex"
    assert app.switch(session, "acme", "https://evil.example/")[1]["location"] == "/"
    assert app.switch(session, "acme", "//evil.example/")[1]["location"] == "/"


def test_or07_each_organization_knows_the_person_with_the_role_it_has_there(
    app: Multi, tenants: tenancy.Tenants
) -> None:
    app.as_person(roles(sub="s-ola", acme=["admin"], globex=["viewer"]))
    for alias, decides in (("acme", True), ("globex", False)):
        people = consult.People(tenants.of(alias).root)
        assert [p.sub for p in people.all()] == ["s-ola"]
        assert (people.get("s-ola") or {}).get("decides") is decides


def test_or08_the_session_file_is_new_keeps_the_organization_and_ignores_the_old_one(
    tenants: tenancy.Tenants, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert Path(".console") / "sessions-v2.json" == console.SESSIONS_FILE
    assert console.sessions_file(Path("/state/sessions.json")) == Path("/state/sessions-v2.json")
    store = tmp_path / "sessions-v2.json"
    first = Multi(tenants, FakeIssuer(), monkeypatch, store=store)
    try:
        session = first.as_person(roles(acme=["editor"], globex=["viewer"]))
        first.switch(session, "globex")
    finally:
        first.close()
    saved = json.loads(store.read_text(encoding="utf-8"))
    assert saved["version"] == 2
    assert [s["organization"] for s in saved["sessions"].values()] == ["globex"]

    again = Multi(tenants, FakeIssuer(), monkeypatch, store=store)
    try:
        assert '<span class="dis-ws__name">globex</span>' in again.request("GET", "/inbox", cookie=session)[2]
    finally:
        again.close()

    # Plik starszego obrazu (bez wersji) nie otwiera niczego: jedno ponowne logowanie po wdrożeniu.
    key = hashlib.sha256(b"old-session").hexdigest()
    old = {"sub": "s", "name": "Ola", "access": "decide", "admin": False, "expires_at": 4_000_000_000.0}
    store.write_text(json.dumps({"sessions": {key: old}}), encoding="utf-8")
    assert suite_login.SuiteLogin(CONFIG, store=store).session("old-session") is None


def test_or09_with_one_organization_nothing_changes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Bez `PDI_REGISTRIES_PATH`: tylko organizacja domyślna, bez przełącznika, pola `org` i `?org=` w linkach."""
    monkeypatch.setenv("PDI_SUITE_ORGANIZATION", "acme")
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path / "registry"))
    monkeypatch.delenv("PDI_REGISTRIES_PATH", raising=False)
    monkeypatch.setenv("PDI_CONSOLE_URL", "https://decide.example.test")
    only = tenancy.Tenants.from_env()
    only.default.root.mkdir(parents=True)
    item = _write_inbox_gate(only.default)
    one = Multi(only, FakeIssuer(), monkeypatch)
    try:
        session = one.as_person(roles(acme=["editor"], globex=["admin"]))
        page = one.request("GET", "/gate/evt-1", cookie=session)[2]
        assert "dd-orgs" not in page and 'name="org"' not in page
        assert one.switch(session, "globex")[0] == 404
        assert one.request("POST", "/inbox/evt-1/decide", cookie=session, form=_gate_form(item, None))[0] == 200
        one.fake.claims = roles(sub="sub-2", globex=["admin"])
        back, body, _ = one.sign_in()
        assert back == 403 and "not a member" in body
    finally:
        one.close()
    assert not (tmp_path / "globex").exists()
    channels = tenancy.connections(only.default).channels
    assert waiting.message(item, channels)["url"] == "https://decide.example.test/inbox/evt-1"
    assert hints._console("/decisions/DEC-1", only.default) == "https://decide.example.test/decisions/DEC-1"


def test_or10_links_in_messages_name_the_organization(
    tenants: tenancy.Tenants, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PDI_CONSOLE_URL", "https://decide.example.test")
    item = _write_inbox_gate(tenants.default)
    channels = tenancy.connections(tenants.default).channels
    assert waiting.message(item, channels)["url"] == "https://decide.example.test/inbox/evt-1?org=acme"
    globex = tenants.create("globex")
    assert hints._console("/decisions/DEC-1", globex) == "https://decide.example.test/decisions/DEC-1?org=globex"


def test_or11_connect_and_personal_tokens_follow_the_current_organization(
    app: Multi, tenants: tenancy.Tenants, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Krok 4: konfiguracja klienta przypięta do organizacji bieżącej; token osobisty w jej rejestrze."""
    monkeypatch.setenv("PDI_MCP_PUBLIC_URL", "https://mcp.example.test")
    session = app.as_person(roles(acme=["editor"], globex=["editor"]))
    app.switch(session, "globex")
    page = app.request("GET", "/connect", cookie=session)[2]
    assert "openid organization:globex" in page
    status = app.request("POST", "/connect/tokens", cookie=session, form={"label": "cursor", "days": "30",
                                                                        "org": "globex"})[0]  # fmt: skip
    assert status == 200
    assert personal_tokens.PersonalTokens.for_registry(tenants.of("globex")).mine("sub-1")
    assert personal_tokens.PersonalTokens.for_registry(tenants.default).mine("sub-1") == []
