"""Konsola pdi w przeglądarce na Macu — proces `pdi-console` obok `pdi-receiver` (Z3-lokalnie, A7, DZ14, DZ18).

Serwis startowany przez `sdlc up` (zatrzymywany `sdlc down`, pokazywany w `sdlc status`, otwierany `sdlc open`),
nasłuchuje **tylko na 127.0.0.1**, z tokenem sesji w URL (jak formularz zgłoszeń: `src/pdi/receiver.py` +
`src/pdi/form.py`). Pokazuje tablicę w trzech pasach (Z7a), ślad zmiany z panelem „Pliki” i bocznym postępem
na żywo (DZ18), skrzynkę z przyciskami decyzji, read-only rejestr/autonomię i tablicę „Now” (DI Team T3:
przebiegi agentów z `agent-runs/` w kolumnach In progress / Awaiting decision / In review / Done,
filtr „Started by”). Przy bramce i na śladzie zmiany — wyniki testów z DI Quality (`pdi.di_quality`), tylko do
wglądu. Nic nie pisze do klonu produktu;
pliki pokazuje tylko z białej listy, bez symlinków i bez treści, która wygląda na sekret.

Bezpieczeństwo:

- Nasłuch na `127.0.0.1` z hardcode; port z `PDI_CONSOLE_PORT` (domyślnie 8788).
- Token w URL (`?t=<token>`) i w treści POST; brak albo niezgodność → 404 (jak w formularzu, nie zdradzamy istnienia).
- Z `PDI_SUITE_ISSUER`/`PDI_SUITE_CLIENT_SECRET`/`PDI_SUITE_ORGANIZATION` (docs/plan-konsola-tozsamosc.md) zamiast
  tokenu logowanie przez tożsamość suity (`suite_login.py`): `/login` → wystawca (PKCE) → `/callback`, sesja w
  ciasteczku HttpOnly, SameSite=Lax; bez sesji każda strona przekierowuje na `/login`, a token w adresie nic nie
  otwiera. POST wymaga sesji z rolą `editor`/`admin` (DI Decision) i nagłówka Origin albo Referer z tej konsoli;
  `decided_by` = nazwa osoby z tokenu. `/logout` kończy sesję.
- Bez skryptu i bez stylu w treści strony: CSP `default-src 'none'; style-src 'self'; font-src 'self';
  img-src 'self'` (bez `'unsafe-inline'`, bez `nonce`). Wygląd suity (docs/plan-redesign-suity.md, 6.2): jeden arkusz
  z przypiętej kopii `design/` (tokeny i wspólne klasy `dis-*`, `tools/design-pin.json`) i własnego `console.css`,
  czcionka Inter i znak aplikacji — wszystko spod `/assets/` z białej listy (`pdi.console_assets`), ze skrótem treści
  w nazwie, dostępne bez tokenu i sesji, bo strony błędów i logowania też ich potrzebują. Nic z obcego serwera.
- Z `PDI_SUITE_HOME_URL` (tylko w trybie suity; W5 i W7 planu redesignu): ikona siatki w pasku górnym otwiera menu
  aplikacji suity z listą osoby z usługi tożsamości (`pdi.suite_apps`, kontrakt 0.38.0); bez listy prowadzi do
  strony startowej suity. Admin widzi w menu sekcję Connected (GitHub, stan z `pdi.suite_connections`) z linkiem
  „Manage ›” do Connections w Admin Console. Bez zmiennej nie ma przycisku ani linku; sekcja zostaje dla admina.
- POST tylko `application/x-www-form-urlencoded`; `Origin` i `Referer` ograniczone do adresu konsoli
  (`http://127.0.0.1:<port>`).
- Konsola jako usługa (DA4, docs/plan-da4-konsola-uslugi.md): z `PDI_CONSOLE_PUBLIC_URL` (sam adres https za proxy)
  adres powrotu logowania, `Origin`/`Referer` i nagłówek `Host` muszą być tym adresem, a ciasteczka mają `Secure`.
  Nasłuch poza 127.0.0.1 (`PDI_CONSOLE_LISTEN`, np. 0.0.0.0) tylko z publicznym adresem i logowaniem przez suitę:
  token w adresie zostaje wyłącznie lokalny. Sesje w pliku `<rejestr>/.console/sessions-v2.json` (albo obok
  `PDI_CONSOLE_SESSIONS_FILE`, `sessions_file`), więc restart kontenera nie wylogowuje. Za proxy nie ma klonu
  produktu: pliki zmiany i diff cięcia czyta z GitHuba (`pdi.change_files`, `PDI_DISPATCH_REPO`
  z `PDI_GITHUB_READ_TOKEN` albo `PDI_GITHUB_TOKEN`), a `PDI_DISPATCH=local` i `PDI_DISPATCH_CHECKOUT` zatrzymują start.
- Kilka organizacji (docs/plan-wielodostepnosc.md, krok 3; tylko z `PDI_REGISTRIES_PATH`): jedna naraz, z sesji
  (`Organizations`); przełącznik `POST /organization` przyjmuje tylko organizację z sesji (inaczej 403), każdy
  formularz niesie ukryte `org` swojej strony (inna organizacja → 409 bez zapisu), a `?org=` w adresie strony niczego
  nie wybiera: organizacja z sesji dostaje przycisk przełączenia, obca 404.
- Każde pole treści (tekst decyzji, pytania, logi, ścieżki, nazwy gałęzi) idzie przez `html.escape`; linie postępu
  wyświetlane w `<pre>` po escapie.
- Pliki artefaktów: tylko biała lista nazw pod `docs/project/changes/<CHG>/`; bez symlinków; rozmiar ≤ 256 KiB;
  binarne i „sekretowe” (`.env`, nazwa z KEY/TOKEN/SECRET) odrzucone z 403.
- Decyzje o pozycjach skrzynki i triaż tylko przyciskami (agent nie ma ich w MCP); kod `Inbox.decide`:
  sprawdzenie PR-a dla `approved` (PRB-2), odmowa dla zmienionej pod ręką pozycji (409), `source.kind: console`.

Źródła 2026-11-06: code.claude.com/docs/en/cli-reference, code.claude.com/docs/en/headless,
code.claude.com/docs/en/agent-sdk/typescript. Plan: `docs/plan-z3-lokalnie.md`.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import secrets
import socketserver
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, quote, urlsplit

import yaml

from pdi import (
    agenda,
    agent_permissions,
    agents_pause,
    ai_inventory,
    ai_views,
    autonomy,
    change_files,
    connect,
    console_assets,
    consult,
    decision_views,
    delays,
    di_quality,
    dispatch_local,
    drafts,
    escalate,
    export,
    gate_policy,
    guardian,
    hints,
    incident_views,
    incidents,
    operating_model,
    overlap,
    personal_tokens,
    plan_choice,
    pr_state,
    process,
    reading,
    review,
    risk_outcomes,
    run_review,
    run_review_views,
    service_catalog,
    sprintdeck,
    stale,
    suite_apps,
    suite_connections,
    suite_login,
    team_notify,
    tenancy,
    topics,
    value_store,
    value_views,
    waiting,
)
from pdi import trace as trace_mod
from pdi.changes import ChangeStore
from pdi.dispatch import DispatchConfig
from pdi.inbox import Inbox, ItemClosed, ItemNotFound
from pdi.problems import InvalidProblem
from pdi.registry import CannotSupersede, Decision, DecisionNotFound, InvalidDecision, Registry

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8788
# Wielodostępność (krok 3): sesje z organizacją w nowym pliku; `sessions.json` starszego obrazu zostaje nietknięty.
SESSIONS_FILE = Path(".console") / "sessions-v2.json"


@dataclass(frozen=True)
class ServiceConfig:
    """Gdzie konsola słucha i pod jakim adresem widzi ją przeglądarka (None — lokalnie, `http://<listen>:<port>`)."""

    listen: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    public_url: str | None = None


def service_config(env: Mapping[str, str], *, suite: bool) -> ServiceConfig:
    """`PDI_CONSOLE_LISTEN`, `PDI_CONSOLE_PORT` i `PDI_CONSOLE_PUBLIC_URL`; ValueError dla ustawień, które
    wystawiłyby konsolę bez logowania albo pod niesprawdzonym adresem.

    Publiczny adres to sam adres https (bez ścieżki, zapytania i danych logowania) i wymaga logowania przez suitę;
    nasłuch poza 127.0.0.1 wymaga publicznego adresu. Bez obu — konsola lokalna jak dotąd."""
    listen = (env.get("PDI_CONSOLE_LISTEN") or "").strip() or DEFAULT_HOST
    port = int((env.get("PDI_CONSOLE_PORT") or "").strip() or DEFAULT_PORT)
    public = (env.get("PDI_CONSOLE_PUBLIC_URL") or "").strip()
    if not public:
        if listen != DEFAULT_HOST:
            raise ValueError("Nasłuch poza 127.0.0.1 (PDI_CONSOLE_LISTEN) wymaga PDI_CONSOLE_PUBLIC_URL: adresu https.")
        return ServiceConfig(listen=listen, port=port)
    site = urlsplit(public)
    if site.scheme != "https":
        raise ValueError("PDI_CONSOLE_PUBLIC_URL musi być https.")
    if not site.hostname or site.username or site.password or site.path not in ("", "/") or site.query or site.fragment:
        raise ValueError("PDI_CONSOLE_PUBLIC_URL to sam adres https bez ścieżki, np. https://decide.example.com.")
    if not suite:
        raise ValueError(
            "PDI_CONSOLE_PUBLIC_URL wymaga logowania przez suitę (PDI_SUITE_*): token w adresie jest tylko lokalny."
        )
    return ServiceConfig(listen=listen, port=port, public_url=f"https://{site.netloc}")


def suite_home_url(env: Mapping[str, str]) -> str | None:
    """`PDI_SUITE_HOME_URL`: adres strony startowej suity w Admin Console (np. `https://identity.example.com/admin`),
    pod który prowadzi przełącznik aplikacji; `<adres>/o/<organizacja>/connections` to jej strona Connections
    („Manage ›”). `None` bez zmiennej: konsola działa też sama (docs/plan-redesign-suity.md, W5 i W7).

    ValueError dla adresu, który nie jest https (http tylko na localhost) albo niesie dane logowania, zapytanie czy
    fragment: link w każdej stronie ma prowadzić tylko tam, gdzie wskazała konfiguracja."""
    raw = (env.get("PDI_SUITE_HOME_URL") or "").strip()
    if not raw:
        return None
    site = urlsplit(raw)
    local = site.hostname in ("localhost", "127.0.0.1")
    if site.scheme != "https" and not (site.scheme == "http" and local):
        raise ValueError("PDI_SUITE_HOME_URL musi być https (http tylko na localhost).")
    if not site.hostname or site.username or site.password or site.query or site.fragment:
        raise ValueError(
            "PDI_SUITE_HOME_URL to sam adres strony startowej suity, np. https://identity.example.com/admin."
        )
    if not re.fullmatch(r"[A-Za-z0-9._~/-]*", site.path):
        raise ValueError("PDI_SUITE_HOME_URL: ścieżka tylko z liter, cyfr i znaków . _ ~ - /.")
    return f"{site.scheme}://{site.netloc}{site.path.rstrip('/')}"


MAX_BODY = 128 * 1024
POLL_SECONDS = 0.5
FILE_SIZE_LIMIT = 256 * 1024
BINARY_PEEK = 8 * 1024
SSE_RETRY_MS = 2000
# Tryb suity (docs/plan-konsola-tozsamosc.md): ciasteczka logowania i sesji; widoki dostają w linkach `?t=` tę stałą,
# niesekretną wartość, bo o dostępie decyduje sesja, nie adres.
LOGIN_COOKIE = "pdi_login"
SESSION_COOKIE = "pdi_session"
SUITE_LINK_TOKEN = "s"  # noqa: S105 — wartość w linkach, nie sekret
# Mapowanie faza/bramka → pas (Z7a; makieta design/konsola/v2-klikalna/*).
LANES: dict[str, int] = {
    "intake": 1,
    "intent": 1,
    "B1": 1,
    "requirements": 1,
    "B2": 1,
    "architecture": 1,
    "B3": 1,
    "design": 1,
    "design-review": 1,
    "approve-for-implementation": 1,
    "delivery": 1,
    "B4": 2,
    "B5": 2,
    "B6": 3,
    "R1": 3,
    "impact_review": 3,
}
LANE_LABELS = {1: "Design and build", 2: "Review and release", 3: "Deploy, observe, improve"}
# Artefakty zmiany pokazywane w panelu „Pliki” (DZ18).
ALLOWED_ARTIFACTS = ("intent.md", "requirements.md", "plan.md", "design.md", "release.yaml")
# Nazwy, które wyglądają na sekret — nigdy nie pokazujemy ich treści.
import re  # noqa: E402

_SECRETISH = re.compile(r"(^|/)(\.env$|.*(KEY|TOKEN|SECRET|PASSWORD|RSA|ED25519).*)", re.IGNORECASE)
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class Refused(ValueError):
    """Krótka odmowa — status HTTP wybiera caller."""


def _escape(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _sanitize_text(value: Any, limit: int = 2000) -> str:
    """Jedno- lub wielowierszowy tekst do wyświetlenia: usunięte znaki sterujące, obcięte do `limit`."""
    text = "" if value is None else str(value)
    cleaned = _CTRL.sub(" ", text)
    if len(cleaned) > limit:
        cleaned = cleaned[: limit - 1] + "…"
    return cleaned


def _status_title(status: int) -> str:
    """Tytuł strony, która jest samą odpowiedzią (błąd, odmowa): kod HTTP."""
    return str(status)


def _token_ok(token: str, given: str) -> bool:
    return bool(token) and hmac.compare_digest(token.encode(), (given or "").encode())


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _lane_of(phase: str | None, waiting: list[str] | None, kind: str | None = None) -> int:
    """Pas 1/2/3 na podstawie bieżącej fazy, oczekujących bramek i rodzaju pozycji."""
    if kind == "impact_review":
        return 3
    if waiting:
        for gate in waiting:
            if gate in LANES:
                return LANES[gate]
    if phase and phase in LANES:
        return LANES[phase]
    return 1


class Deps:
    """Źródła danych konsoli (łatwe do podstawienia w testach)."""

    def __init__(
        self,
        registry: Registry,
        *,
        checkout: Path | None,
        git: Callable[[list[str], Path], tuple[int, str]] | None = None,
        inbox: Inbox | None = None,
        files: change_files.ChangeFiles | None = None,
        dispatch: DispatchConfig | None = None,
    ) -> None:
        self.registry = registry
        # Konfiguracja uruchamiania faz: z niej i z ostatnich uruchomień liczy się stan połączenia z GitHubem (W7).
        self.dispatch = dispatch or DispatchConfig(repo=None)
        self.inbox = inbox or Inbox(registry)
        # DI Team T4 „Ask team”: konsultacje przy pozycjach skrzynki i osoby, które logowały się przez suitę.
        self.consults = consult.Consultations(registry.root, now=registry.now)
        self.people = consult.People(registry.root, now=registry.now)
        self.agenda = agenda.Order(registry.root)
        self.escalations = escalate.Escalations(registry.root, now=registry.now)  # T7
        self.sprint_results = sprintdeck.ResultsStore(registry.root)  # wyniki pokoju sprintdecka
        self.changes = ChangeStore(registry)
        self.test_results = di_quality.ResultStore(registry)  # wyniki testów z DI Quality (kontrakt 0.28.0)
        self.checkout = checkout
        self.git = git or _git_run
        # Pliki zmiany i diff: z klonu (lokalnie) albo z GitHuba (konsola jako usługa, DA4 krok 2); None — bez plików.
        self.files = files
        if files is None and checkout is not None:
            self.files = change_files.LocalGit(checkout, lambda argv, cwd: self.git(argv, cwd))
        # AN8: pierwsze pokazanie formularza decyzji pozycji (pamięć procesu) i klucz podpisu ukrytego pola `shown`;
        # `make_server` wyprowadza klucz z sekretu konsoli, żeby pole przetrwało restart.
        self.first_shown = reading.FirstShown()
        self.shown_key = secrets.token_bytes(32)

    def trace(self, change: str) -> dict[str, Any]:
        """Graf śladu zmiany (bez `live`, żeby konsola nie biła do ShipScope)."""
        return trace_mod.trace(self.registry, change, live=False)


def inbox_from_env(registry: Registry) -> Inbox:
    """Skrzynka z tymi samymi ustawieniami co w serwerze MCP: uruchamianie faz, sprawdzenie PR (PRB-2), powiadomienia.

    Bez tego decyzja przyciskiem zapisywała się, ale nie ruszała następnej fazy tf ani nie sprawdzała merge'a PR.
    """
    links = tenancy.connections(registry)
    config = links.dispatch
    return Inbox(
        registry,
        dispatch=config,
        notify=links.notify,
        shipscope=links.shipscope,
        reporters=links.reporters,
        channels=links.channels,
        pr_state=pr_state.checker(config),
    )


class Organizations:
    """Źródła danych każdej organizacji tej instalacji (docs/plan-wielodostepnosc.md, decyzje 2 i 3).

    Organizacja domyślna to `default`. Inne, tylko z katalogiem na rejestry (`PDI_REGISTRIES_PATH`, `shared`), dostają
    własne `Deps` z własnym rejestrem i połączeniami (`tenancy.connections`), tworzone przy pierwszym użyciu. Klon
    produktu i pliki zmiany z GitHuba należą do organizacji domyślnej, więc inne ich nie mają."""

    def __init__(self, default: Deps, tenants: tenancy.Tenants | None = None, *, default_alias: str = "") -> None:
        self.default = default
        self.tenants = tenants
        self.default_alias = default_alias or (default.registry.organization or "")
        self._found: dict[str, Deps] = {}
        self._lock = threading.Lock()

    @property
    def shared(self) -> bool:
        """Instalacja ma miejsce na rejestry innych organizacji (`PDI_REGISTRIES_PATH`)."""
        return self.tenants is not None and self.tenants.root is not None

    def usable(self, alias: str) -> bool:
        """Czy osoba z rolą w `alias` może tu pracować; rejestr powstaje przy pierwszym logowaniu (decyzja 2)."""
        if alias == self.default_alias:
            return True
        if self.tenants is None or not self.shared:
            return False
        try:
            self.tenants.create(alias)
        except tenancy.UnknownOrganization:
            return False
        return True

    def of(self, alias: str) -> Deps:
        """Źródła danych organizacji; niczego nie zakłada.

        Raises:
            tenancy.UnknownOrganization: organizacja nie ma tu rejestru.
        """
        if alias == self.default_alias or not alias:
            return self.default
        if self.tenants is None or not self.shared:
            raise tenancy.UnknownOrganization
        with self._lock:
            found = self._found.get(alias)
            if found is None:
                registry = self.tenants.of(alias)
                links = tenancy.connections(registry)
                found = Deps(
                    registry, checkout=None, inbox=inbox_from_env(registry), files=links.files, dispatch=links.dispatch
                )
                found.shown_key = self.default.shown_key
                self._found[alias] = found
        return found


def _git_run(argv: list[str], cwd: Path) -> tuple[int, str]:
    """Uruchamia git w klonie produktu bez powłoki, z twardym timeoutem i obcięciem wyjścia do 1 MiB."""
    try:
        done = subprocess.run(  # noqa: S603
            ["git", "-C", str(cwd), *argv],  # noqa: S607 — lista argumentów; git z PATH
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
    except FileNotFoundError:
        return 127, "git command not found"
    except subprocess.TimeoutExpired:
        return 124, "git: timed out"
    out = (done.stdout or "") + (done.stderr or "")
    return done.returncode, out[: 1024 * 1024]


# --- odczyt (strony) ---


# Menu konsoli (docs/plan-redesign-suity.md, 6.2, decyzja D1): praca decydenta, potem zespół. Adresy bez zmian.
MENU = (
    ("inbox", "/inbox", "Gate inbox"),
    ("problems", "/problems", "Problem reports"),
    ("decisions", "/decisions", "Decision log"),
    ("review", "/review", "Review"),
    ("board", "/board", "Change trace"),
    ("autonomy", "/autonomy", "Autonomy"),
    ("connect", "/connect", "Connect"),
)
TEAM_MENU = (
    ("now", "/now", "Now"),
    ("discuss", "/discuss", "Discuss"),
    ("drafts", "/drafts", "Drafts"),
    ("flow", "/flow", "Flow"),
    ("incidents", "/incidents", "Incidents"),
    ("value", "/value", "Value"),
    ("run-review", "/run-review", "Run review"),
    ("operating-model", "/operating-model", "Operating model"),
    ("ai", "/ai", "AI inventory"),
)
_MENU_OF_PATH = {"": "board", "trace": "board", "agents": "inbox", "gate": "inbox"}
_MENU_KEYS = {key for key, _, _ in (*MENU, *TEAM_MENU)}


def _menu_key(path: str) -> str:
    """Pozycja menu, do której należy adres: pierwszy człon ścieżki; ślad zmiany to „Change trace”."""
    first = path.strip("/").split("/", 1)[0]
    key = _MENU_OF_PATH.get(first, first)
    return key if key in _MENU_KEYS else ""


@dataclass(frozen=True)
class Chrome:
    """Powłoka strony (D1, D3): pozycja menu, organizacja u góry, osoba z rolą na dole.

    `token` trafia do linków menu w trybie lokalnym (bez niego strony zwracają 404); z sesją suity menu go nie
    potrzebuje. `organization` to organizacja suity
    (`PDI_SUITE_ORGANIZATION`) albo „Local”; `person` i `role` tylko z sesji suity. `read_only` (rola viewer) chowa
    formularze decyzji klasą na `<body>`. `counts`: liczba przy pozycji menu (otwarte pozycje, zgłoszenia do triażu)."""

    token: str = ""
    active: str = ""
    organization: str = "Local"
    person: str = ""
    role: str = ""
    read_only: bool = False
    counts: Mapping[str, int] = field(default_factory=dict)
    # Tryb suity: adres strony startowej suity (przełącznik aplikacji, W5) i, tylko dla admina, połączenie z GitHubem
    # dla sekcji Connected (W7); w trybie lokalnym oba puste.
    suite_home: str = ""
    connection: Mapping[str, Any] | None = None
    # Aplikacje suity dla osoby (kontrakt 0.38.0); None — lista niedostępna, siatka jest wtedy zwykłym linkiem.
    apps: tuple[suite_apps.App, ...] | None = None
    # Wielodostępność (krok 3): organizacje osoby w tej instalacji; przełącznik w pasku górnym tylko przy kilku.
    organizations: tuple[str, ...] = ()


CURRENT_APP = "di-decision"
_SWITCHER_LABEL = 'aria-label="DI Suite applications" title="DI Suite applications"'


def _app_tile(app: suite_apps.App) -> str:
    """Kafel aplikacji w menu: znak z `/assets/` (inicjały, gdy konsola go nie ma), nazwa; bieżąca aplikacja bez
    linku, bez roli albo bez adresu przygaszona z notką, pozostałe jako link pod adres z usługi tożsamości."""
    mark = console_assets.MARKS.get(app.app)
    tile = (
        f'<span class="dis-mark-tile dis-mark-tile--lg" aria-hidden="true"><img src="{mark}" alt=""></span>'
        if mark
        else f'<span class="dis-mark-tile dis-mark-tile--lg" aria-hidden="true">{_escape(_initials(app.name))}</span>'
    )
    glyph = f'{tile}<span class="dis-swtile__label">{_escape(app.name)}</span>'
    if app.app == CURRENT_APP:
        return f'<span class="dis-swtile is-current" aria-current="page">{glyph}</span>'
    if not app.access or not app.url:
        note = "No access" if not app.access else "No page here"
        return f'<span class="dis-swtile is-locked">{glyph}<span class="dis-swtile__note">{note}</span></span>'
    return f'<a class="dis-swtile" href="{_escape(app.url)}" rel="noopener noreferrer">{glyph}</a>'


def _switcher_html(chrome: Chrome) -> str:
    """Przełącznik aplikacji (W5): menu `<details>` z aplikacjami osoby (bez skryptu, CSP konsoli go nie dopuszcza):
    „Your apps” — z rolą i adresem, „More in the suite” — reszta, przygaszona. Bez listy z usługi tożsamości ikona
    siatki jest linkiem do strony startowej suity, jak przed listą."""
    if chrome.apps is None:
        return (
            f'<a class="dis-iconbtn" href="{_escape(chrome.suite_home)}" {_SWITCHER_LABEL}>'
            f"{console_assets.icon('grid')}</a>"
        )
    apps = list(chrome.apps)
    if not any(a.app == CURRENT_APP for a in apps):  # osoba jest w tej aplikacji, nawet gdy lista jej nie podaje
        apps.insert(0, suite_apps.App(app=CURRENT_APP, name="DI Decision", url=None, access=True))
    mine = [a for a in apps if a.app == CURRENT_APP or (a.access and a.url)]
    more = [a for a in apps if a not in mine]
    groups = "".join(
        f'<div class="dis-switcher__label">{label}</div>'
        f'<div class="dis-switcher__grid">{"".join(_app_tile(a) for a in group)}</div>'
        for label, group in (("Your apps", mine), ("More in the suite", more))
        if group
    )
    return (
        f'<details class="dis-menu-pop"><summary class="dis-iconbtn" {_SWITCHER_LABEL}>{console_assets.icon("grid")}'
        '</summary><div class="dis-switcher"><div class="dis-switcher__head">'
        '<span class="dis-switcher__title">DI Suite</span>'
        f'<span class="dis-muted">{_escape(chrome.organization)}</span>'
        f'</div><div class="dis-switcher__card">{groups}</div></div></details>'
    )


def _organizations_html(chrome: Chrome) -> str:
    """Przełącznik organizacji (decyzja 3 planu wielodostępności) obok menu suity: `<details>` bez skryptu, w nim
    po jednym formularzu `POST /organization` na organizację; bieżąca bez przycisku."""
    rows = []
    for alias in chrome.organizations:
        if alias == chrome.organization:
            rows.append(
                f'<span class="dis-snav is-active" aria-current="true"><span class="dis-snav__label">'
                f"{_escape(alias)}</span></span>"
            )
            continue
        rows.append(
            '<form class="dd-org-form" method="post" action="/organization">'
            f'<input type="hidden" name="organization" value="{_escape(alias)}">'
            f'<button class="dis-snav" type="submit"><span class="dis-snav__label">{_escape(alias)}</span></button>'
            "</form>"
        )
    return (
        '<details class="dis-menu-pop dd-orgs"><summary class="dis-btn dis-btn--ghost dis-btn--sm">'
        f'<span class="dis-muted">Organization</span> {_escape(chrome.organization)}{console_assets.icon("chevron")}'
        f'</summary><div class="dis-pop"><div class="dis-pop__card">{"".join(rows)}</div></div></details>'
    )


_POST_FORM = re.compile(r'<form\b[^>]*\bmethod="post"[^>]*>')


def _with_organization(page: str, alias: str) -> str:
    """Każdy formularz strony niesie organizację, z której powstał (decyzja 3): inna przy zapisie daje 409."""
    field = f'<input type="hidden" name="org" value="{_escape(alias)}">'
    return _POST_FORM.sub(lambda m: m.group(0) + field, page)


def _other_organization_body(alias: str, path: str) -> str:
    """Link do strony innej organizacji osoby: nic się nie otwiera, dopóki osoba sama jej nie wybierze."""
    return (
        "<h1>This page belongs to another organization</h1>"
        f"<p>The link is for <strong>{_escape(alias)}</strong>. Switch to it to open the page.</p>"
        '<form method="post" action="/organization">'
        f'<input type="hidden" name="organization" value="{_escape(alias)}">'
        f'<input type="hidden" name="next" value="{_escape(path)}">'
        f'<button class="dis-btn dis-btn--primary" type="submit">Switch to {_escape(alias)}</button></form>'
    )


def _initials(name: str) -> str:
    words = [w for w in re.split(r"[\s._-]+", name) if w]
    return "".join(w[0] for w in words[:2]).upper() or "?"


def _pill(state: str, text: str) -> str:
    """Stan jako StatusPill suity: ikona i słowo. `text` to surowy tekst (escape tutaj)."""
    return console_assets.pill(state, text)


_CONNECTED_STATE = {
    "connected": ("ok", "Connected"),
    "expired": ("problem", "Attention"),
    "error": ("problem", "Attention"),
}


def _connected_html(chrome: Chrome) -> str:
    """Sekcja Connected menu (W7): narzędzia, których używa sama konsola (dziś GitHub), ze stanem z własnych danych,
    tylko dla admina. Z adresem suity wiersz i „Manage ›” prowadzą do Connections w Admin Console; bez niego wiersz
    jest zwykłym tekstem."""
    connection = chrome.connection
    if connection is None:
        return ""
    state = str(connection.get("state") or "")
    manage = ""
    if chrome.suite_home:
        manage = f"{chrome.suite_home}/o/{quote(chrome.organization, safe='')}/connections"
    logo = f'<img class="dis-snav__logo" src="{console_assets.LOGOS["github"]}" alt="" width="18" height="18">'
    if state in _CONNECTED_STATE:
        kind, word = _CONNECTED_STATE[state]
        mark = _pill(kind, word)
    else:  # nic nie jest ustawione: to nie stan, tylko rzecz do zrobienia, więc zwykły tekst na przygaszonym wierszu
        mark = f'<span class="dis-snav__state">{"Connect" if manage else "Not connected"}</span>'
    off = "" if state in _CONNECTED_STATE else " is-off"
    note = connection.get("error")
    title = f' title="{_escape(note)}"' if note else ""
    inside = f'{logo}<span class="dis-snav__label">GitHub</span>{mark}'
    if manage:
        row = f'<a class="dis-snav dis-snav--tool{off}" href="{_escape(manage)}#tool-github"{title}>{inside}</a>'
        more = f'<a class="dis-sidebar__more" href="{_escape(manage)}">Manage ›</a>'
    else:
        row = f'<div class="dis-snav dis-snav--tool dd-snav-text{off}"{title}>{inside}</div>'
        more = ""
    return (
        '<div class="dis-sidebar__rule"></div><nav class="dis-sidebar__group" aria-label="Connected">'
        f'<div class="dis-sidebar__head"><div class="dis-sidebar__label">Connected</div>{more}</div>{row}</nav>'
    )


def _menu_html(chrome: Chrome) -> str:
    q = f"?t={_escape(chrome.token)}" if chrome.token else ""

    def group(label: str, items: tuple[tuple[str, str, str], ...]) -> str:
        links = []
        for key, path, name in items:
            on = key == chrome.active
            count = chrome.counts.get(key)
            badge = f'<span class="dis-count">{int(count)}</span>' if count else ""
            current = ' class="dis-snav is-active" aria-current="page"' if on else ' class="dis-snav"'
            links.append(
                f'<a{current} href="{path}{q}">{console_assets.icon(key)}'
                f'<span class="dis-snav__label">{name}</span>{badge}</a>'
            )
        return (
            f'<nav class="dis-sidebar__group" aria-label="{label}"><div class="dis-sidebar__label">{label}</div>'
            f"{''.join(links)}</nav>"
        )

    user = ""
    if chrome.person:
        user = (
            '<div class="dis-sidebar__user">'
            f'<span class="dis-avatar dis-avatar--me" aria-hidden="true">{_escape(_initials(chrome.person))}</span>'
            f'<span class="dis-sidebar__user-text"><span class="dis-sidebar__user-name">{_escape(chrome.person)}</span>'
            f'<span class="dis-sidebar__user-role">{_escape(chrome.role)}</span></span>'
            '<form class="dd-shell-form" method="post" action="/logout">'
            '<button class="dis-btn dis-btn--ghost dis-btn--sm" type="submit">Sign out</button></form></div>'
        )
    return (
        '<aside class="dis-sidebar"><input type="checkbox" id="dd-menu" class="dis-menu-toggle">'
        '<div class="dis-sidebar__app"><span class="dis-mark-tile" aria-hidden="true">'
        f'<img src="{console_assets.MARK}" alt=""></span>'
        '<span class="dis-sidebar__app-text"><span class="dis-sidebar__app-name">DI Decision</span>'
        '<span class="dis-sidebar__app-code">Decisions and gates</span></span>'
        f'<label for="dd-menu" class="dis-iconbtn dis-menu-button" title="Menu">{console_assets.icon("menu")}'
        '<span class="dis-sr">Menu</span></label></div>'
        '<div class="dis-menu">'
        '<div class="dis-ws"><span class="dis-ws__text">'
        f'<span class="dis-ws__name">{_escape(chrome.organization)}</span>'
        f'<span class="dis-ws__org">{"Organization" if chrome.person else "This computer"}</span></span></div>'
        f"{group('Decisions', MENU)}"
        '<div class="dis-sidebar__rule"></div>'
        f"{group('Team', TEAM_MENU)}{_connected_html(chrome)}"
        f'<div class="dis-sidebar__spacer"></div>{user}</div></aside>'
    )


READ_ONLY_NOTE = "You have the viewer role in DI Decision: an editor or admin makes the decisions."
# Każda tabela strony to Table suity w pudełku, które na wąskim ekranie przewija się samo (także z klawiatury).
_TABLE_OPEN = '<div class="dis-scroll" tabindex="0"><table class="dis-table">'
_TABLE_CLOSE = "</table></div>"
# Blok <pre> przewija się w bok, gdy linia jest dłuższa niż ekran, więc klawiatura musi móc na nim stanąć.
_PRE_OPEN = '<pre tabindex="0">'


def _render_page(title: str, body: str, chrome: Chrome | None = None) -> str:
    """Wrapuje `body` w stronę w wyglądzie suity: jeden arkusz stylów spod `/assets/`, bez skryptu i bez stylu w treści.

    Z `chrome` strona stoi w powłoce (menu, organizacja, osoba); bez niego — sama karta, dla odpowiedzi, które idą
    do kogoś bez poprawnego tokenu albo sesji (menu nie ma wtedy dokąd prowadzić)."""
    body = body.replace("<table>", _TABLE_OPEN).replace("</table>", _TABLE_CLOSE).replace("<pre>", _PRE_OPEN)
    head = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{_escape(title)} — DI Decision</title>"
        f'<link rel="stylesheet" href="{console_assets.STYLESHEET}">'
        f'<link rel="icon" type="image/svg+xml" href="{console_assets.MARK}">'
        "</head>"
    )
    if chrome is None:
        return (
            f'{head}<body class="dis-app"><main class="dis-solo"><div class="dis-pop">'
            f'<div class="dis-card dis-card--pad-lg dd-content dd-solo">{body}</div></div></main></body></html>'
        )
    note = (
        f'<div class="dis-banner"><div class="dis-banner__text">{READ_ONLY_NOTE}</div></div>'
        if chrome.read_only
        else ""
    )
    right = (_organizations_html(chrome) if len(chrome.organizations) > 1 else "") + (
        _switcher_html(chrome) if chrome.suite_home else ""
    )
    apps = f'<div class="dis-topbar__right">{right}</div>' if right else ""
    return (
        f'{head}<body class="dis-app{" dd-read-only" if chrome.read_only else ""}"><div class="dis-shell">'
        f"{_menu_html(chrome)}"
        '<main class="dis-main"><div class="dis-page"><header class="dis-topbar">'
        '<nav class="dis-crumbs" aria-label="Breadcrumb">DI Decision<span class="dis-crumbs__sep">/</span>'
        f'<span class="dis-crumbs__here" aria-current="page">{_escape(title)}</span></nav>{apps}</header>'
        f'<div class="dis-content dd-content">{note}{body}</div></div></main></div></body></html>'
    )


def _board_body(deps: Deps, token: str) -> str:
    changes = (
        [deps.changes.get(p.stem) for p in sorted((deps.registry.root / "changes").glob("*.yaml"))]
        if (deps.registry.root / "changes").is_dir()
        else []
    )
    inbox_open = [i for i in deps.inbox.items(status="open")]
    open_by_change: dict[str, list[dict[str, Any]]] = {}
    for item in inbox_open:
        if item.get("change"):
            open_by_change.setdefault(item["change"], []).append(item)

    def _cards(lane: int) -> str:
        cards = []
        for state in changes:
            waiting = state.get("waiting") or []
            dispatch = state.get("dispatch") or {}
            phase = dispatch.get("phase")
            ch_lane = _lane_of(phase, waiting)
            if ch_lane != lane:
                continue
            chg = _escape(state["change"])
            phase_label = _escape(phase or (waiting[0] if waiting else state.get("status") or "open"))
            waits = open_by_change.get(state["change"]) or []
            wait_line = ""
            if waits:
                labels = ", ".join(
                    f'<a href="/gate/{_escape(w["id"])}?t={_escape(token)}">'
                    f"{_escape(_sanitize_text(w.get('summary') or w['id'], 60))}</a>"
                    for w in waits
                )
                wait_line = f'<div class="dd-wait">waiting for you: {labels}</div>'
            progress = dispatch.get("last_progress") or {}
            progress_line = ""
            if isinstance(progress, dict) and progress.get("message"):
                cost = progress.get("cost_usd")
                cost_label = f" · {cost:.2f} USD" if isinstance(cost, (int, float)) else ""
                text = _escape(_progress_text(progress, waiting))
                progress_line = f'<div class="dd-progress"><small>{text}{cost_label}</small></div>'
            link = f"/trace/{chg}?t={_escape(token)}"
            progress_line += _pr_loop_line(state.get("pr_loop"))
            cards.append(
                f'<li><div class="dis-card dd-card">'
                f'<a href="{link}"><span class="dis-tag">{chg}</span></a>'
                f'<span class="dd-phase">{phase_label}</span>'
                f"{wait_line}{progress_line}"
                "</div></li>"
            )
        return '<ul class="dd-cards">' + ("".join(cards) if cards else "<li><small>no changes</small></li>") + "</ul>"

    lanes_html = "".join(
        f'<div class="dis-frame dd-lane" data-lane="{lane}"><div class="dis-frame__head">'
        f'<h3 class="dis-frame__title">{lane}. {LANE_LABELS[lane]}</h3></div>{_cards(lane)}</div>'
        for lane in (1, 2, 3)
    )
    summary = f"<p><strong>Changes:</strong> {len(changes)} · <strong>Waiting for you:</strong> {len(inbox_open)}</p>"
    return f'<h1>Change trace</h1>{summary}<section class="dd-lanes">{lanes_html}</section>'


NOW_COLUMNS = {1: "In progress", 2: "Awaiting decision", 3: "In review", 4: "Done"}
NOW_DONE_DAYS = 7
NOW_DONE_MAX = 20
_REVIEW_OPEN = ("open", "green", "needs_human")


def _ago(stamp: Any, now: datetime) -> str:
    """„5 min temu”, „3 h temu”, „2 dni temu” z czasu ISO (`…Z`); pusty tekst, gdy czasu nie ma albo jest zły."""
    try:
        moment = datetime.strptime(str(stamp), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return ""
    minutes = max(0, int((now - moment).total_seconds() // 60))
    if minutes < 60:
        return f"{minutes} min ago"
    if minutes < 48 * 60:
        return f"{minutes // 60} h ago"
    return f"{minutes // (24 * 60)} days ago"


def _now_column(run: dict[str, Any], now: datetime) -> int | None:
    """Kolumna tablicy „Now” dla przebiegu agenta (DI Team T3); None — poza tablicą (stary albo bez stanu)."""
    status = run.get("status")
    review = run.get("review") if isinstance(run.get("review"), dict) else None
    if status == "running":
        return 1
    if status == "waiting_gate":
        return 2
    if status == "done" and review and review.get("status") in _REVIEW_OPEN:
        return 3
    if status in ("done", "failed", "cancelled"):
        finished = str(run.get("finished_at") or run.get("updated_at") or "")
        try:
            moment = datetime.strptime(finished, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        except ValueError:
            return None
        return 4 if (now - moment).days < NOW_DONE_DAYS else None
    return None


def _avatar(name: str) -> str:
    """Inicjały osoby w kółku; kolor (jeden z czterech z tokenów) zależy tylko od imienia, więc jest stały."""
    shade = sum(ord(c) for c in name) % 4 + 1
    return (
        f'<span class="dis-avatar dis-avatar--{shade} dd-avatar" aria-hidden="true">{_escape(_initials(name))}</span>'
    )


def _run_card(run: dict[str, Any], column: int, now: datetime, token: str) -> str:
    started = run.get("started_by")
    who: dict[str, Any] = started if isinstance(started, dict) else {}
    name = str(who.get("name") or "?")
    robot = " (automation)" if who.get("kind") == "automation" else ""
    change = run.get("change")
    keys = [_escape(run["task"])] if run.get("task") else []
    if change:
        keys.append(f'<a href="/trace/{_escape(change)}?t={_escape(token)}">{_escape(change)}</a>')
    key = " · ".join(keys) or "session"
    title = " · ".join(_escape(x) for x in (run.get("phase"), run.get("agent")) if x) or "agent run"
    since = _ago(run.get("started_at"), now)
    lines = [
        f'<div class="dd-who">{_avatar(name)}<span>Started by: <b>{_escape(name)}</b>{robot}'
        f"{' · ' + since if since else ''}</span></div>"
    ]
    if column == 1 and run.get("activity"):
        lines.append(
            '<div class="dd-activity"><span class="dd-activity__dot" aria-hidden="true"></span>'
            f"<span>{_escape(_sanitize_text(run['activity'], 200))}</span></div>"
        )
    if column == 2:
        lines.append('<div class="dd-wait">waiting for a decision at the gate</div>')
    review = run.get("review") if isinstance(run.get("review"), dict) else None
    if review and column in (3, 4):
        rows = [
            ("Pull request", f"{_pr_label_of(review.get('url'))} {review.get('status') or ''}".strip()),
            ("AI review", review.get("ai_verdict")),
            ("Change risk", review.get("risk")),
            ("Human review", review.get("reviewer")),
        ]
        cells = "".join(f"<dt>{label}</dt><dd>{_escape(value)}</dd>" for label, value in rows if value)
        lines.append(f'<dl class="dd-rows">{cells}</dl>')
    if column == 4 and run.get("status") != "done":
        lines.append(f'<div class="dd-err">{_escape(run.get("status"))}</div>')
    meta = []
    cost = run.get("cost_usd")
    budget = run.get("budget_usd")
    if isinstance(cost, (int, float)):
        money = f"{cost:.2f} USD" + (f" of {budget:.2f}" if isinstance(budget, (int, float)) else "")
        meta.append(f"<span>cost: {money}</span>")
    fresh = _ago(run.get("updated_at"), now)
    if fresh:
        meta.append(f"<span>card changed: {fresh}</span>")
    if meta:
        lines.append(f'<div class="dd-meta">{"".join(meta)}</div>')
    return (
        f'<li><article class="dis-card dd-card"><div class="dd-key">{key}</div>'
        f'<h4 class="dd-card__title">{title}</h4>{"".join(lines)}</article></li>'
    )


def _item_card(
    item: dict[str, Any], now: datetime, token: str, team: dict[str, Any] | None = None, decider: str = ""
) -> str:
    """Pozycja skrzynki w kolumnie „Awaiting decision”: na co czeka; decyzja na stronie bramki (przycisk).

    `team`: konsultacja „Ask team” (T4) widziana bez odpowiedzi innych — „With team · N/M” albo wynik po zamknięciu.
    `decider`: kto decyduje według operating modelu; pusto bez pliku."""
    change = item.get("change")
    what = _gate_title(item).replace("Gate ", "gate ") if item.get("kind") == "gate" else str(item.get("kind") or "")
    key = " · ".join(_escape(x) for x in (change, what) if x)
    summary = _escape(_sanitize_text(item.get("summary") or item["id"], 200))
    fresh = _ago(item.get("received_at"), now)
    tail = f'<div class="dd-fresh">waiting since: {fresh}</div>' if fresh else ""
    notices = item.get("deadline_notices") or {}
    if item.get("needs_review"):
        tail += '<div class="dd-fresh"><b>needs review</b> (4 × the deadline)</div>'
    elif item.get("paused_at"):
        tail += '<div class="dd-fresh"><b>paused</b> (2 × the deadline)</div>'
    elif "overdue" in notices:
        tail += '<div class="dd-fresh"><b>overdue</b></div>'
    if team is not None:
        if team["status"] == "open":
            label = f"With team · {team['answered']}/{team['asked']} · closes {team['closes_at']}"
            answered, asked = int(team["answered"]), int(team["asked"])
            segments = "".join(
                f'<span class="dd-seg{" dd-seg--on" if n < answered else ""}"></span>' for n in range(min(asked, 12))
            )
            tail += (
                f'<div class="dd-team"><b>{_escape(label)}</b><div class="dd-segs" role="img" '
                f'aria-label="{answered} of {asked} answered">{segments}</div></div>'
            )
        else:
            if team["result"]["kind"] == "agree":
                label = f"Team agrees: {team['result']['option']}"
            else:
                label = "To discuss" if team["result"]["kind"] == "discuss" else "Nobody answered"
            tail += f'<div class="dd-team"><b>{_escape(label)}</b></div>'
    decides = f'<span class="dd-fresh">Decides: <b>{_escape(decider)}</b></span>' if decider else "<span></span>"
    q = f"?t={_escape(token)}" if token else ""
    link = f'<a class="dis-btn dis-btn--sm" href="/gate/{_escape(item["id"])}{q}">Decide</a>'
    return (
        f'<li><article class="dis-card dd-card dd-card--waiting"><div class="dd-key">{key}</div>'
        f'<h4 class="dd-card__title">{summary}</h4>{tail}'
        f'<div class="dd-card__foot">{decides}{link}</div></article></li>'
    )


_NOW_DOT = {1: "ai", 2: "waiting", 3: "neutral", 4: "ok"}


def _now_body(deps: Deps, token: str, who: str, now: datetime) -> str:
    """Tablica „Now” (DI Team T3): co dzieje się teraz, tylko odczyt. Przebiegi z `agent-runs/`, decyzje ze skrzynki.

    Filtr `who` zawęża przebiegi do jednej osoby („Started by”); pozycje skrzynki nie mają tej osoby, więc przy
    filtrze ich nie widać. Zapis zawsze w aplikacji-właścicielu (decyzja → strona bramki), nie tutaj."""
    runs = deps.inbox.runs.list()
    people = sorted(
        {
            str(r["started_by"]["name"])
            for r in runs
            if isinstance(r.get("started_by"), dict) and r["started_by"].get("name")
        }
    )
    if who:
        runs = [r for r in runs if isinstance(r.get("started_by"), dict) and r["started_by"].get("name") == who]
    columns: dict[int, list[str]] = {n: [] for n in NOW_COLUMNS}
    for run in runs:
        col = _now_column(run, now)
        if col is not None and not (col == 4 and len(columns[4]) >= NOW_DONE_MAX):
            columns[col].append(_run_card(run, col, now, token))
    running = len(columns[1])
    if not who:
        try:
            model = operating_model.load(deps.registry)
        except operating_model.InvalidModel:
            model = None
        cards = []
        for i in deps.inbox.items(status="open"):
            decider = str(operating_model.rule_for(model, i).decider.get("name") or "") if model is not None else ""
            cards.append(_item_card(i, now, token, deps.consults.view(i["id"], ""), decider))
        columns[2] = cards + columns[2]
    t = _escape(token)
    links = [f'<a class="dis-tab{"" if who else " is-active"}" href="/now?t={t}">Everyone</a>']
    links += [
        f'<a class="dis-tab{" is-active" if p == who else ""}" href="/now?t={t}&amp;who={_escape(quote(p))}">'
        f"{_escape(p)}</a>"
        for p in people
    ]
    lead = (
        f"{running} agent{'' if running == 1 else 's'} running · {len(columns[2])} waiting for a decision · "
        f"{len(columns[3])} in review"
    )
    lanes = "".join(
        f'<div class="dis-frame dd-lane" data-column="{n}"><div class="dis-frame__head">'
        f'<h3 class="dis-frame__title"><span class="dd-dot dd-dot--{_NOW_DOT[n]}" aria-hidden="true"></span>'
        f'{label}</h3><span class="dd-n">{len(columns[n])}</span></div><ul class="dd-cards">'
        + ("".join(columns[n]) if columns[n] else "<li><small>nothing</small></li>")
        + "</ul></div>"
        for n, label in NOW_COLUMNS.items()
    )
    return (
        f'<div class="dd-head"><div><h1>Now</h1><p class="dis-lead">{lead}</p></div>'
        f'<nav class="dis-tabs dd-head__actions" aria-label="Started by">{"".join(links)}</nav></div>'
        f'<section class="dd-lanes dd-lanes--now">{lanes}</section>'
        "<p><small>Agent runs are reported by the factory (tf); "
        f"“Done” shows the last {NOW_DONE_DAYS} days.</small></p>"
    )


_STEP_OK = {"approved", "released", "decided", "met", "green", "merged", "done", "deployed", "deployed_code_only"}
_STEP_WAITING = {"requested", "scheduled", "due", "open", "needs_human", "partial", "running"}
_STEP_PROBLEM = {"rejected", "changes_requested", "failed", "not_met"}
_STEP_KIND = {"problem": "Problem report", "gate": "Gate", "release": "Release", "environment": "Environment"}


def _step_state(status: Any) -> str:
    word = str(status or "")
    if word in _STEP_OK:
        return "ok"
    if word in _STEP_PROBLEM:
        return "problem"
    return "waiting" if word in _STEP_WAITING else "neutral"


def _trace_steps(nodes: list[dict[str, Any]]) -> list[tuple[str, str, str, str]]:
    """Droga zmiany jako kroki `(rodzaj, nazwa, opis, stan)`: zgłoszenie, bramki po kolei, budowa (PR-y cięć jako
    jeden krok), wydania, środowiska, ocena skutku. Decyzje i cięcia mają własne listy niżej."""
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for node in nodes:
        by_kind.setdefault(str(node.get("kind")), []).append(node)
    steps: list[tuple[str, str, str, str]] = []
    for node in by_kind.get("problem", []):
        steps.append(("Problem report", str(node.get("label")), "reported", "ok"))
    gates = sorted(by_kind.get("gate", []), key=lambda n: (len(str(n.get("label"))), str(n.get("label"))))
    for node in gates:
        status = str(node.get("status") or "")
        steps.append(("Gate", str(node.get("label")), status.replace("_", " "), _step_state(status)))
    prs = by_kind.get("pr", [])
    if prs:
        states = {_step_state(n.get("status")) for n in prs}
        state = next((x for x in ("problem", "waiting", "neutral", "ok") if x in states), "neutral")
        label = ", ".join(str(n.get("label")) for n in prs) if len(prs) <= 3 else f"{len(prs)} pull requests"
        tasks = len(by_kind.get("task", []))
        steps.append(("Build", label, f"{tasks} task{'' if tasks == 1 else 's'}" if tasks else "", state))
    for kind in ("release", "environment"):
        for node in by_kind.get(kind, []):
            status = str(node.get("status") or "")
            steps.append((_STEP_KIND[kind], str(node.get("label")), status.replace("_", " "), _step_state(status)))
    for node in by_kind.get("incident", []):  # AN2: incydent po wydaniu, z raportem albo bez
        raw = node.get("data")
        data: dict[str, Any] = raw if isinstance(raw, dict) else {}
        status = str(node.get("status") or "")
        if status == "open":
            note, state = "open", "problem"
        elif data.get("report"):
            note, state = "resolved · report", "ok"
        else:
            note, state = (
                "resolved · no report",
                "waiting" if data.get("severity") in incidents.REPORT_REQUIRED else "ok",
            )
        steps.append(("Incident", str(node.get("label")), note, state))
    for node in by_kind.get("impact", []):
        status = str(node.get("status") or "")
        due = (node.get("data") or {}).get("due") if isinstance(node.get("data"), dict) else None
        note = status.replace("_", " ") + (f" · due {due}" if due and status != "decided" else "")
        steps.append(("Outcome", "Impact review R1", note, _step_state(status)))
    return steps


def _trace_steps_html(steps: list[tuple[str, str, str, str]]) -> str:
    cards = []
    for n, (kind, label, note, state) in enumerate(steps, start=1):
        mark = console_assets.icon(state, 16) if state in ("ok", "waiting", "problem") else str(n)
        cards.append(
            f'<li class="dd-step dd-step--{state}"><span class="dd-step__n" aria-hidden="true">{mark}</span>'
            f'<span class="dd-step__kind">{_escape(kind)}</span>'
            f'<span class="dd-step__label">{_escape(_sanitize_text(label, 80))}</span>'
            f'<span class="dd-step__note">{_escape(note)}</span></li>'
        )
    done = sum(1 for s in steps if s[3] == "ok")
    count = f"{done} of {len(steps)} step{'' if len(steps) == 1 else 's'} done"
    listing = f'<ol class="dd-steps">{"".join(cards)}</ol>' if cards else "<p><small>no steps yet</small></p>"
    return (
        '<section class="dis-frame" aria-label="Trace"><div class="dis-frame__head">'
        f'<h2 class="dis-frame__title">Trace</h2><small>{count}</small></div>{listing}</section>'
    )


def _trace_decisions_html(nodes: list[dict[str, Any]]) -> str:
    rows = []
    for node in nodes:
        if node.get("kind") != "decision":
            continue
        raw = node.get("data")
        data: dict[str, Any] = raw if isinstance(raw, dict) else {}
        status = str(node.get("status") or "")
        pill = _pill("ok", "holds") if status == "recorded" else _pill("neutral", status or "unknown")
        about = " · ".join(_escape(x) for x in (data.get("kind"), data.get("decided_at")) if x)
        rows.append(
            f'<li class="dd-dec"><span class="dis-mono">{_escape(node.get("id"))}</span>'
            f'<div class="dd-dec__text"><div class="dd-dec__title">{_escape(_sanitize_text(node.get("label"), 200))}'
            f"</div><small>{about}</small></div>{pill}</li>"
        )
    count = f"{len(rows)} recorded"
    listing = (
        f'<ul class="dis-card dd-decs">{"".join(rows)}</ul>'
        if rows
        else '<div class="dis-card"><small>no decision names this change yet</small></div>'
    )
    return (
        '<section class="dis-frame" aria-label="Decisions on this change"><div class="dis-frame__head">'
        f'<h2 class="dis-frame__title">Decisions on this change</h2><small>{count}</small></div>{listing}</section>'
    )


def _trace_incidents_html(nodes: list[dict[str, Any]], token: str) -> str:
    """Incydenty powiązane ze zmianą (AN2) z odnośnikiem do strony incydentu i jego raportu; pusto, gdy ich nie ma."""
    rows = []
    q = f"?t={quote(token)}" if token else ""
    for node in nodes:
        if node.get("kind") != "incident":
            continue
        raw = node.get("data")
        data: dict[str, Any] = raw if isinstance(raw, dict) else {}
        ident = _escape(node.get("id"))
        report = f'<a href="/incidents/{ident}{q}">report</a>' if data.get("report") else "—"
        response = incident_views.RESPONSE_LABEL.get(str(data.get("response") or ""), "—")
        rows.append(
            f'<tr><td><a href="/incidents/{ident}{q}">{ident}</a></td>'
            f"<td>{_escape(_sanitize_text(data.get('title'), 120))}</td><td>{_escape(data.get('severity'))}</td>"
            f"<td>{_escape(node.get('status'))}</td><td>{_escape(response)}</td><td>{report}</td></tr>"
        )
    if not rows:
        return ""
    return (
        "<h2>Incidents</h2><table><thead><tr><th>Incident</th><th>Title</th><th>Severity</th><th>Status</th>"
        f"<th>Response</th><th>Report</th></tr></thead><tbody>{''.join(rows)}</tbody></table>"
    )


def _trace_work_html(nodes: list[dict[str, Any]]) -> str:
    """Cięcia (TSK) i PR-y zmiany jako tabela; pusto, gdy graf ich nie ma."""
    rows = []
    for node in nodes:
        if node.get("kind") not in ("task", "pr"):
            continue
        label = _escape(_sanitize_text(node.get("label"), limit=120))
        url = node.get("url")
        if isinstance(url, str) and pr_state.is_pr_url(url):
            label = f'<a href="{_escape(url)}" rel="noreferrer">{label}</a>'
        rows.append(
            f'<tr><td><span class="dis-tag">{_escape(node.get("kind"))}</span></td><td>{label}</td>'
            f"<td><small>{_escape(str(node.get('status') or '').replace('_', ' '))}</small></td></tr>"
        )
    if not rows:
        return ""
    return (
        "<h2>Tasks and pull requests</h2><table><thead><tr><th>Kind</th><th>Label</th><th>Status</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def _trace_body(deps: Deps, change: str, token: str) -> str:
    try:
        graph = deps.trace(change)
    except LookupError as e:
        raise Refused(str(e)) from e
    state: dict[str, Any] = {}
    try:
        state = deps.changes.get(change)
    except LookupError:
        state = {}
    waiting_gates = state.get("waiting") or []
    dispatch = state.get("dispatch") or {}
    progress = dispatch.get("last_progress") or {}
    lane = _lane_of(dispatch.get("phase"), waiting_gates)
    nodes = [n for n in graph.get("nodes") or [] if isinstance(n, dict)]
    problems = [str(n.get("label")) for n in nodes if n.get("kind") == "problem"]
    meta = _escape(change) + (f" · from {_escape(', '.join(problems))}" if problems else "")
    status = _escape(state.get("status") or "")
    now_at = _escape(dispatch.get("phase") or ", ".join(str(g) for g in waiting_gates) or state.get("status") or "—")
    action = ""
    q = f"?t={_escape(token)}" if token else ""
    open_items = [i for i in deps.inbox.items(status="open") if i.get("change") == change]
    if open_items:
        first = open_items[0]
        what = _gate_title(first)
        what = what.replace("Gate ", "gate ") if first.get("kind") == "gate" else what.lower()
        action = (
            '<div class="dd-head__actions"><a class="dis-btn dis-btn--primary dd-decide-only" '
            f'href="/gate/{_escape(first["id"])}{q}">Decide {_escape(what)}</a></div>'
        )
    return (
        f'<div class="dd-head"><div><p class="dd-head__meta dis-mono">{meta}{" · " + status if status else ""}</p>'
        f"<h1>Change trace {_escape(change)}</h1>"
        f'<p class="dis-lead">Lane {lane} of 3 · {LANE_LABELS[lane]} · now: {now_at}</p></div>{action}</div>'
        f"{_trace_steps_html(_trace_steps(nodes))}"
        '<div class="dd-split"><div>'
        f"{_trace_decisions_html(nodes)}"
        f"{_trace_work_html(nodes)}"
        f"{_trace_incidents_html(nodes, token)}"
        f"<h2>Change files</h2>{_files_section(deps, change, token)}"
        f"{_owners_html(deps, change)}"
        f"{_change_tests_html(deps, change, state)}"
        f"{_choice_html(deps, change)}"
        f"{_pr_loop_table(state.get('pr_loop'))}"
        "</div>"
        f'<aside class="dis-card dd-side">{_progress_panel(change, progress, token)}</aside>'
        "</div>"
    )


def _pr_loop_line(loop: Any) -> str:
    """Linia na karcie tablicy: każdy PR cięcia z pętli PR (N2) — numer, status, runda."""
    if not isinstance(loop, dict) or not loop:
        return ""
    parts = []
    for url, entry in loop.items():
        if not isinstance(entry, dict):
            continue
        number = re.search(r"/pull/([0-9]+)", str(url))
        label = f"PR #{number.group(1)}" if number else "PR"
        parts.append(f"{label}: {entry.get('status')} (round {entry.get('round')}/{entry.get('max_rounds')})")
    return f'<div class="dd-progress"><small>{_escape(" · ".join(parts))}</small></div>' if parts else ""


def _pr_loop_table(loop: Any) -> str:
    """Rundy pętli PR na stronie śladu zmiany: przegląd, poprawki, pytania, checki, koszt."""
    if not isinstance(loop, dict) or not loop:
        return ""
    rows = []
    for url, entry in loop.items():
        if not isinstance(entry, dict):
            continue
        for r in entry.get("rounds") or []:
            if not isinstance(r, dict):
                continue
            raw_checks = r.get("checks")
            checks: dict[str, Any] = raw_checks if isinstance(raw_checks, dict) else {}
            cost = r.get("cost_usd")
            rows.append(
                f"<tr><td>{_escape(_pr_label_of(url))}</td><td>{_escape(r.get('round'))}</td>"
                f"<td>{_escape(r.get('findings'))}</td><td>{_escape(', '.join(r.get('fixed') or []) or '—')}</td>"
                f"<td>{_escape(', '.join(r.get('questions') or []) or '—')}</td>"
                f"<td>{_escape(checks.get('state') or '—')}</td>"
                f"<td>{_escape(f'{cost:.2f}' if isinstance(cost, (int, float)) else '—')}</td></tr>"
            )
        rows.append(
            f"<tr><td colspan=7><small>{_escape(_pr_label_of(url))}: <strong>{_escape(entry.get('status'))}</strong>"
            f" — {_escape(_sanitize_text(entry.get('reason'), limit=200))}</small></td></tr>"
        )
    head = (
        "<thead><tr><th>PR</th><th>Round</th><th>Findings</th><th>Fixed</th><th>For you</th>"
        "<th>Checks</th><th>USD</th></tr></thead>"
    )
    return f"<h2>PR loop</h2><table>{head}<tbody>{''.join(rows)}</tbody></table>"


def _pr_label_of(url: Any) -> str:
    number = re.search(r"/pull/([0-9]+)", str(url))
    return f"PR #{number.group(1)}" if number else str(url)


def _pr_ready_html(item: dict[str, Any]) -> str:
    url = str(item.get("url") or "")
    link = f'<p><a href="{_escape(url)}">{_escape(_pr_label_of(url))}</a></p>' if url.startswith("https://") else ""
    questions = [q for q in item.get("open_questions") or [] if isinstance(q, str)]
    listing = "".join(f"<li>{_escape(_sanitize_text(q, limit=400))}</li>" for q in questions)
    return link + (f"<p>For you (answer in the PR):</p><ul>{listing}</ul>" if listing else "")


def _files_section(deps: Deps, change: str, token: str) -> str:
    """Artefakty zmiany z gita (gałąź fazy i commit), a nie z katalogu roboczego klonu — tylko te, które istnieją."""
    found = _find_artifacts(deps, change) if deps.files is not None else {}
    rows = []
    for name in ALLOWED_ARTIFACTS:
        if name not in found:
            continue
        ref, _, blob = found[name]
        link = f"/trace/{_escape(change)}/file?path={_escape(name)}&t={_escape(token)}"
        rows.append(
            f'<li><a href="{link}">{_escape(name)}</a> <small>{_escape(ref)} · {_escape(blob[:7])}</small></li>'
        )
    listing = (
        "<ul>" + "".join(rows) + "</ul>" if rows else "<p><small>no artifacts on the change's branches</small></p>"
    )
    diff_link = f"/trace/{_escape(change)}/diff?t={_escape(token)}"
    return listing + f'<p><a href="{diff_link}">diff of the current cut</a></p>'


def _find_artifacts(deps: Deps, change: str) -> dict[str, tuple[str, str, str]]:
    """`{nazwa: (gałąź, tryb, sha blobu)}` — pierwsza gałąź (od najnowszej fazy do main), na której plik jest."""
    if deps.files is None or not re.match(r"^CHG-[0-9]+$", change):
        return {}
    found: dict[str, tuple[str, str, str]] = {}
    folder = f"docs/project/changes/{change}/"
    for ref in deps.files.refs(change):
        entries = deps.files.list(ref, folder)
        if entries is None:
            continue
        for mode, sha, name in entries:
            if name in ALLOWED_ARTIFACTS and name not in found:
                found[name] = (ref, mode, sha)
        if len(found) == len(ALLOWED_ARTIFACTS):
            break
    return found


def _progress_text(progress: dict[str, Any], waiting: list[str]) -> str:
    """Ostatnia linia postępu po ludzku: przy `waiting_gate` wiadomość to nazwa bramki, która mogła już zostać
    rozstrzygnięta, więc sama nazwa obok fazy myli („designdesign-review”)."""
    message = _sanitize_text(progress.get("message"), limit=60)
    if progress.get("status") == "waiting_gate":
        return f"waiting for gate {message}" if message in waiting else f"gate {message} decided"
    return message


def _progress_panel(change: str, progress: dict[str, Any], token: str) -> str:
    sse = f"/sse/progress?change={_escape(change)}&t={_escape(token)}"
    cost = progress.get("cost_usd")
    cost_line = f"<p><strong>Cost so far:</strong> {cost:.2f} USD</p>" if isinstance(cost, (int, float)) else ""
    status = _escape(progress.get("status") or "")
    message = _escape(_sanitize_text(progress.get("message"), limit=200))
    phase = _escape(progress.get("phase") or "")
    return (
        "<h2>Progress</h2>"
        f"<p><small>phase</small> {phase or '—'}</p>"
        f"<p><strong>{status or 'no data'}</strong> {message}</p>"
        f"{cost_line}"
        f'<p><small>stream: <a href="{sse}">SSE</a></small></p>'
        "<p><small>Room for more numbers (OpenTelemetry, Z10c): cost, tokens, refusals, errors.</small></p>"
    )


ITEM_OPTIONS = {
    "gate": ("approved", "changes_requested", "rejected"),
    "impact_review": ("met", "not_met", "unknown"),
    "problem": ("accepted", "rejected"),
    "autonomy": ("approved", "rejected"),
    "capture": ("approved", "rejected"),
    "process": ("approved", "rejected"),
    "value": ("approved", "rejected"),
    "incident": incidents.RESPONSES,
    guardian.KIND: guardian.OUTCOMES,
    gate_policy.KIND: gate_policy.OUTCOMES,
}
ASK_HOURS = (("4", "4 h"), ("24", "24 h"), ("72", "3 days"))


def _options_for(kind: str) -> tuple[str, ...]:
    return ITEM_OPTIONS.get(kind, ("approved",))


def _ask_candidates(deps: Deps, item: dict[str, Any], me: str) -> tuple[list[consult.Person], dict[str, list[str]]]:
    """Kogo można zapytać: osoby, które logowały się do konsoli, i właściciele (z zastępcami) usług zmiany z katalogu
    usług z identyfikatorem suity (N5: „pytani wynikający z własności”), bez pytającego. Drugi wynik: `sub`
    właściciela → jego usługi; ci są w formularzu zaznaczeni, ale pytanie wysyła dopiero decydent."""
    people = {p.sub: p for p in deps.people.all() if p.sub != me}
    owners: dict[str, list[str]] = {}
    if item.get("change"):
        for row in service_catalog.owners_of_change(deps.registry, str(item["change"]))["services"]:
            for role in ("owner", "deputy"):
                person = row.get(role)
                if not person or not person.get("id") or person["id"] == me:
                    continue
                sub = str(person["id"])
                people.setdefault(sub, consult.Person(sub=sub, name=service_catalog.person_text(person)))
                owners.setdefault(sub, [])
                if row["service"] not in owners[sub]:
                    owners[sub].append(row["service"])
    return list(people.values()), owners


def _ask_html(deps: Deps, item: dict[str, Any], viewer: Any) -> str:
    """„Ask team” (DI Team T4) na karcie pozycji: pytanie, stan, odpowiedź zapytanego, wynik po zamknięciu.

    Tylko z logowaniem przez suitę (`viewer` to sesja). Odpowiedzi innych są ukryte do zamknięcia dla wszystkich."""
    if viewer is None or item.get("kind") == "pr_ready":
        return ""
    iid = _escape(item["id"])
    view = deps.consults.view(item["id"], viewer.sub)
    if view is None:
        if viewer.access != "decide":
            return ""
        others, owners = _ask_candidates(deps, item, viewer.sub)
        if not others:
            return "<p><small>Ask team: nobody else has signed in to this console yet.</small></p>"
        boxes = " ".join(
            f'<label><input type="checkbox" name="ask_{_escape(p.sub)}" value="1"'
            f"{' checked' if p.sub in owners else ''}> {_escape(p.name)}"
            + (f" <small>(owner: {_escape(', '.join(owners[p.sub]))})</small>" if p.sub in owners else "")
            + "</label>"
            for p in others
        )
        hours = "".join(
            f'<option value="{v}"{" selected" if v == "24" else ""}>{label}</option>' for v, label in ASK_HOURS
        )
        select = f'<select name="hours">{hours}</select>'
        return (
            f'<form class="dd-ask" method="post" action="/inbox/{iid}/ask"><details><summary>Ask team</summary>'
            f"<p>{boxes}</p><p><label>Closes in {select}</label> "
            '<button type="submit">Ask</button> <small>Answers stay hidden from everyone, you too, until it closes. '
            "The team advises; you decide.</small></p></details></form>"
        )
    effects = "".join(f"<li><strong>{_escape(o)}</strong>: {_escape(t)}</li>" for o, t in view["effects"].items())
    effects_html = f"<p><small>Agent on the options:</small></p><ul>{effects}</ul>" if effects else ""
    if view["status"] == "open":
        counts = f"{view['answered']}/{view['asked']}"
        head = (
            f"<p>{_pill('progress', 'With team · ' + counts + ' · closes ' + str(view['closes_at']))}</p>"
            f"<p><small>Asked by {_escape(view['decider'])}: {_escape(', '.join(view['asked_names']))}</small></p>"
            + (
                f"<p><small>Not reachable in Slack: {_escape(', '.join(view['unreachable']))}</small></p>"
                if view["unreachable"]
                else ""
            )
        )
        mine = ""
        if view["is_asked"]:
            current = view["mine"] or {}
            radios = " ".join(
                f'<label><input type="radio" name="option" value="{_escape(o)}"'
                f"{' checked' if current.get('option') == o else ''} required> {_escape(o)}</label>"
                for o in (*view["options"], consult.TALK_LIVE)
            )
            mine = (
                f'<form class="dd-ask" method="post" action="/inbox/{iid}/answer"><p><strong>Asked of you</strong> '
                f'{radios}</p><p><input type="text" name="reason" maxlength="{consult.MAX_REASON}" required '
                f'placeholder="One sentence: why" value="{_escape(current.get("reason") or "")}"> '
                '<button type="submit">Answer</button></p></form>'
            )
        close = ""
        if viewer.sub == view["decider_sub"]:
            close = (
                f'<form class="dd-ask" method="post" action="/inbox/{iid}/close-ask">'
                '<button type="submit">Close the question now</button></form>'
            )
        return head + effects_html + mine + close
    result = view["result"]
    if result["kind"] == "agree":
        verdict = f"<p>{_pill('ok', 'Team agrees: ' + str(result['option']))}</p>"
    elif result["kind"] == "discuss":
        verdict = f"<p>{_pill('waiting', 'To discuss')}</p>"
    else:
        verdict = f"<p>{_pill('neutral', 'Nobody answered')}</p>"
    rows = "".join(
        f"<li>{_escape(a['name'])}: <strong>{_escape(a['option'] or '—')}</strong>"
        f"{' — ' + _escape(a['reason']) if a['reason'] else ''}</li>"
        for a in view["answers"]
    )
    return verdict + f"<ul>{rows}</ul>" + effects_html


def _decides_here_html(deps: Deps, item: dict[str, Any]) -> str:
    """Kto decyduje o pozycji według operating modelu (N1); pusto bez pliku."""
    try:
        model = operating_model.load(deps.registry)
    except operating_model.InvalidModel:
        return '<p class="dd-warn">The operating model file is invalid: nobody decides until fixed.</p>'
    if model is None:
        return ""
    rule = operating_model.rule_for(model, item)
    absences = operating_model.Absences(deps.registry.root, now=deps.registry.now)
    text = operating_model.refusal(rule, item, absences, deps.registry.now())
    return f"<p><small>{_escape(text)}</small></p>"


def _escalate_html(deps: Deps, item: dict[str, Any], viewer: Any) -> str:
    """„Escalate” (DI Team T7, OM2) na karcie: stan eskalacji, formularz przekazania decyzji i oddanie sprawy."""
    if viewer is None or item.get("kind") == "pr_ready":
        return ""
    iid = _escape(item["id"])
    limit = escalate.MAX_TEXT
    e = deps.escalations.view(item["id"])
    if e is not None and not e.get("returned_at"):
        by, to = _escape(e["by"]["name"]), _escape(e["to"]["name"])
        raw_by, raw_to = str(e["by"]["name"]), str(e["to"]["name"])
        if e["to"]["sub"] == viewer.sub:
            question = f"<p><small>Question: {_escape(e['question'])}</small></p>" if e.get("question") else ""
            return (
                f"<p>{_pill('waiting', raw_by + ' escalated this to you')}</p>"
                f"<p><small>Why: {_escape(e['reason'])}</small></p>{question}"
                f'<form class="dd-ask" method="post" action="/inbox/{iid}/give-back">'
                "<details><summary>Give it back</summary>"
                f'<p><input type="text" name="note" maxlength="{limit}" required placeholder="Why you give it back">'
                ' <button type="submit">Give back</button></p></details></form>'
            )
        return (
            f"<p>{_pill('waiting', 'Escalated to ' + raw_to + ' · since ' + str(e['at']))}</p>"
            f"<p><small>By {by}: {_escape(e['reason'])}. Only {to} decides now.</small></p>"
        )
    note = _decides_here_html(deps, item)
    if e is not None and e.get("returned_at"):
        note += f"<p><small>{_escape(e['to']['name'])} gave it back: {_escape(e.get('return_note') or '')}</small></p>"
    if viewer.access != "decide":
        return note
    admin_only = escalate.protected(item)
    choices = [
        p
        for p in deps.people.deciders()
        if p.sub != viewer.sub and (not admin_only or (deps.people.get(p.sub) or {}).get("admin"))
    ]
    if not choices:
        return note + "<p><small>Escalate: nobody else who can decide has signed in to this console yet.</small></p>"
    options = "".join(f'<option value="{_escape(p.sub)}">{_escape(p.name)}</option>' for p in choices)
    hint = " Protected decision: only admins." if admin_only else ""
    picker = "<p><label>To " + '<select name="to">' + options + "</select></label></p>"
    return note + (
        f'<form class="dd-ask" method="post" action="/inbox/{iid}/escalate"><details><summary>Escalate</summary>'
        f"{picker}"
        f'<p><input type="text" name="reason" maxlength="{limit}" required '
        'placeholder="Why the team should not decide this alone"></p>'
        f'<p><input type="text" name="question" maxlength="{limit}" placeholder="Question for them (optional)"></p>'
        '<p><button type="submit">Escalate</button> '
        f"<small>They decide this item now; the deadline stays.{hint}</small></p></details></form>"
    )


def _room_results_html(r: dict[str, Any] | None) -> str:
    """Wyniki pokoju sprintdecka przy sprawie (plan-wyniki-sprintdecka.md): materiał do decyzji, nie decyzja."""
    if not r:
        return ""
    votes = ", ".join(f"{_escape(k)} × {int(v)}" for k, v in r.get("votes", {}).items()) or "no revealed round"
    final = f"Final: {_escape(r['final'])}" if r.get("final") else f"Not finished ({_escape(r.get('status', ''))})"
    consensus = f" · {_escape(r['consensus'])}" if r.get("consensus") else ""
    notes = "".join(f"<li>{_escape(n)}</li>" for n in r.get("notes", []))
    room = r.get("room") or {}
    rounds = int(r.get("rounds", 0))
    link = (
        f' · <a href="{_escape(room["url"])}" target="_blank" rel="noopener noreferrer">open the room</a>'
        if str(room.get("url", "")).startswith(("http://", "https://"))
        else ""
    )
    return (
        f"<p><small><strong>From the sprintdeck room</strong> ({_escape(room.get('deck') or '')}, "
        f"{rounds} round{'' if rounds == 1 else 's'}{link}): {final} · votes {votes}{consensus}</small></p>"
        + (f"<ul>{notes}</ul>" if notes else "")
    )


def _results_refused(e: sprintdeck.ResultsRefused) -> str:
    """Strona odmowy dla wyników sprintdecka: powód słowami (`sprintdeck.refusal_text`)."""
    return f"<h1>400</h1><p>These results cannot be attached: {_escape(sprintdeck.refusal_text(str(e)))}.</p>"


def _room_results_preview(deps: Deps, results: dict[str, Any], *, decides: bool, d: str, s: str) -> str:
    """Podgląd wyników z linku sprintdecka przed zapisem: co trafi do których spraw, co zostanie pominięte."""
    open_items = {i["id"] for i in deps.inbox.items(status="open")}
    rows, skipped = [], []
    for it in results["items"]:
        if it["ref"] in open_items:
            rows.append(
                f"<li><strong>{_escape(it['title'])}</strong>{_room_results_html({**it, 'room': results['room']})}</li>"
            )
        else:
            skipped.append(it["title"])
    room = results["room"]
    form = (
        '<form method="post" action="/discuss/results">'
        f'<input type="hidden" name="d" value="{_escape(d)}"><input type="hidden" name="s" value="{_escape(s)}">'
        '<button type="submit">Attach to the agenda</button> <small>The results become material on each item; '
        "you still decide on the card.</small></form>"
        if decides and rows
        else ""
    )
    gone = f"<p><small>Not on the agenda: {_escape(', '.join(skipped))}</small></p>" if skipped else ""
    return f"<h1>Results from sprintdeck</h1><p>{_escape(room['title'])}</p><ul>{''.join(rows)}</ul>{gone}{form}"


def _discuss_body(deps: Deps, viewer: Any, now: datetime, token: str = "") -> str:
    """„Discuss with team” (T5): sprawy z rozbieżnością zespołu według tego, co blokują, z decyzją ze spotkania."""
    deps.inbox.check_deadlines()
    entries = agenda.build(deps.inbox.items(status="open"), deps.consults, order=deps.agenda.get(), now=now)
    decides = viewer is None or viewer.access == "decide"
    cards = []
    for n, e in enumerate(entries, 1):
        iid = _escape(e["item_id"])
        where = " · ".join(_escape(x) for x in (e["change"], e["gate"]) if x)
        answers = "".join(
            f"<li>{_escape(a['name'])}: <strong>{_escape(a['option'] or '—')}</strong>"
            f"{' — ' + _escape(a['reason']) if a['reason'] else ''}</li>"
            for a in e["answers"]
        )
        effects = "".join(f"<li><strong>{_escape(o)}</strong>: {_escape(t)}</li>" for o, t in e["effects"].items())
        move = ""
        decide = ""
        if decides:
            q = f"?t={_escape(token)}" if token else ""
            hidden = f'<input type="hidden" name="t" value="{_escape(token)}">' if token else ""
            move = " ".join(
                f'<form class="dd-inline" method="post" action="/discuss/{iid}/{d}{q}">{hidden}'
                f'<button type="submit">{arrow}</button></form>'
                for d, arrow in (("up", "↑"), ("down", "↓"))
            )
            buttons = " ".join(
                f'<button name="outcome" value="{_escape(o)}">{_escape(o)}</button>' for o in e["options"]
            )
            decide = (
                f'<form method="post" action="/inbox/{iid}/decide{q}">{hidden}'
                '<input type="hidden" name="via" value="agenda">'
                f'<input type="hidden" name="loaded_at" value="{_escape(e["received_at"])}">'
                '<label class="dis-field"><span class="dis-label">Decision statement</span>'
                '<textarea name="statement" required maxlength="800"></textarea></label>'
                '<label class="dis-field"><span class="dis-label">Rationale</span>'
                '<textarea name="why" required maxlength="2000"></textarea></label>'
                f'<div class="dd-actions">{buttons}</div></form>'
            )
        cards.append(
            f'<section class="dis-card dd-item"><h2>{n}. {_escape(_sanitize_text(e["summary"], 200))} '
            f'<span class="dis-tag">{where or _escape(e["kind"])}</span> {move}</h2>'
            f"<p><small>Why now: {_escape('; '.join(e['reasons']))} · asked by {_escape(e['decider'])}</small></p>"
            f"<ul>{answers}</ul>"
            + (f"<p><small>Agent on the options:</small></p><ul>{effects}</ul>" if effects else "")
            + _room_results_html(deps.sprint_results.get(e["item_id"]))
            + f"{decide}</section>"
        )
    md = agenda.markdown(entries, day=now.date().isoformat())
    body = (
        "".join(cards) if cards else "<p>Nothing to discuss: no team question ended in a split or a call to talk.</p>"
    )
    export = (
        "<details><summary>Markdown for the invitation or notes</summary>"
        '<textarea class="dd-wide" readonly rows="12" aria-label="Agenda as Markdown">'
        f"{_escape(md)}</textarea></details>"
    )
    hint = "<p><small>Ordered by what each item blocks; the decider may move them.</small></p>"
    room = ""
    link = sprintdeck.room_link(entries, tenancy.connections(deps.registry).sprintdeck, now=now) if decides else None
    if link:
        # Pokój na żywo z głosowaniem: sprintdeck (plan-pokoj-sprintdeck.md); decyzja dalej tutaj.
        room = (
            f'<p><a class="dis-btn" href="{_escape(link)}" target="_blank" rel="noopener noreferrer">'
            "Open a room in sprintdeck</a> <small>One item per topic, the Risk deck, you as the host; "
            "the link is valid for 50 minutes. Decide here after the session.</small></p>"
        )
    return f"<h1>Discuss with team</h1>{hint}{room}{body}{export}"


def _inbox_body(deps: Deps, token: str, viewer: Any = None, now: datetime | None = None) -> str:
    deps.inbox.open_ready_prs()  # PR-y cięć po pętli PR (N2): pozycja dopiero przy green albo needs_human
    deps.inbox.check_deadlines()  # terminy z OM1 (N3): przypomnienia, „wstrzymana”, „do przeglądu”
    items = deps.inbox.items(status="open")
    shown_at = now or deps.registry.now()
    rows = []
    for item in items:
        lane = _lane_of(item.get("gate") or item.get("kind"), None, kind=item.get("kind"))
        questions = item.get("questions") or []
        # pytania z pętli PR (N2) odpowiada się w PR, nie w formularzu bramki
        q_html = _pr_ready_html(item) if item["kind"] == "pr_ready" else _render_questions(item["id"], questions)
        action_buttons = _action_buttons_for(item["kind"])
        link = f"/gate/{_escape(item['id'])}?t={_escape(token)}"
        # „Ask team” (T4): przy zgodności zespołu szkic decyzji jest już wypełniony — wystarczy przycisk.
        statement_default = why_default = ""
        team = deps.consults.view(item["id"], viewer.sub) if viewer is not None else None
        if team and team["status"] == "closed" and team["result"]["kind"] == "agree":
            option = team["result"]["option"]
            statement_default = f"{_sanitize_text(item.get('summary'), limit=600)}: {option} (the team agrees)"
            why_default = "; ".join(f"{a['name']}: {a['reason']}" for a in team["answers"] if a["reason"])
        rows.append(
            f'<section class="dis-card dd-item">'
            f'<h2><a href="{link}">{_escape(item["id"])}</a> '
            f'<span class="dis-tag">lane {lane}</span> '
            f'<span class="dis-tag">{_escape(item["kind"])}</span> '
            f"{_pill('waiting', 'waiting')}</h2>"
            f"<p><strong>{_escape(item.get('summary'))}</strong></p>"
            f"{_risk_html(item)}{_policy_shadow_html(item)}{_gate_policy_item_html(item)}"
            f"{_pin_html(item)}{_owners_html(deps, item.get('change'))}{_item_tests_html(deps, item)}"
            f"{_guardian_html(item)}"
            f"{_choice_html(deps, item.get('change')) if item['kind'] == 'gate' else ''}"
            f"{_ask_html(deps, item, viewer)}{_escalate_html(deps, item, viewer)}"
            f'<form method="post" action="/inbox/{_escape(item["id"])}/decide?t={_escape(token)}">'
            f'<input type="hidden" name="t" value="{_escape(token)}">'
            f'<input type="hidden" name="loaded_at" value="{_escape(item["received_at"])}">'
            f"{_shown_field(deps, item['id'], viewer, shown_at)}"
            f"{q_html}"
            '<label class="dis-field"><span class="dis-label">Decision statement</span>'
            f'<textarea name="statement" required maxlength="800">{_escape(statement_default)}</textarea></label>'
            '<label class="dis-field"><span class="dis-label">Rationale</span>'
            f'<textarea name="why" required maxlength="2000">{_escape(why_default[:2000])}</textarea></label>'
            f"{action_buttons}"
            "</form></section>"
        )
    body = "".join(rows) if rows else "<p><small>no gates or reviews are waiting</small></p>"
    return f"<h1>Gate inbox</h1>{_agents_html(deps, token)}{body}"


def _problems_body(deps: Deps, token: str) -> str:
    """Zgłoszenia (D1): triaż i zgłoszenia porzucone na własnej stronie, poza skrzynką bramek."""
    cards = _triage_cards(deps, token) + _stale_cards(deps, token)
    return "<h1>Problem reports</h1>" + (cards or "<p><small>No report waits for triage or a review.</small></p>")


def _triage_waiting(deps: Deps) -> int:
    return sum(1 for p in deps.inbox.problems.all() if p.get("status") in TRIAGE_OPEN)


def _agents_html(deps: Deps, token: str) -> str:
    """Wyłącznik agentów organizacji (AN6): stan i jeden przycisk; zmienia editor albo admin (sprawdza POST)."""
    state = agents_pause.status(deps.inbox.registry)
    hidden = f'<input type="hidden" name="t" value="{_escape(token)}">'
    if state["paused"]:
        return (
            f'<section class="dis-card dd-item"><h2>Agents {_pill("waiting", "paused")}</h2>'
            f"<p>Since {_escape(state['since'])}, {_escape(state['by'])}: {_escape(state['reason'])}. "
            "The factory starts no phase, and running ones stop at their next tool call.</p>"
            f'<form method="post" action="/agents/resume?t={_escape(token)}">{hidden}'
            '<button type="submit">Resume the agents</button></form></section>'
        )
    return (
        '<details class="dis-card dd-item">'
        "<summary>Agents are running: pause them all (bad model, leak, cost)</summary>"
        f'<form method="post" action="/agents/pause?t={_escape(token)}">{hidden}'
        '<label class="dis-field"><span class="dis-label">Reason</span>'
        '<input name="reason" required maxlength="500"></label>'
        '<button type="submit">Pause all agents of the organization</button></form></details>'
    )


TRIAGE_OPEN = ("new", "clarifying", "ready_for_triage")
REJECTION_REASONS = (
    ("out_of_strategy", "out of strategy"),
    ("works_as_designed", "works as designed"),
    ("cost_disproportionate", "cost out of proportion"),
    ("already_exists", "already exists"),
    ("out_of_scope_recorded", "out of scope (recorded)"),
    ("no_code", "no code (configuration, process, existing feature)"),
    ("other", "other reason"),
)
NO_CODE_KINDS = (
    ("configuration", "configuration"),
    ("process_change", "process change"),
    ("existing_feature", "existing feature"),
)


def _stale_cards(deps: Deps, token: str) -> str:
    """DV6: zgłoszenia porzucone — odłożone i bez odpowiedzi — z decyzją „zamknąć” albo „zwalidować ponownie”."""
    rows = stale.report(deps.inbox.problems, deps.inbox.registry, now=deps.inbox.registry.now())
    if not rows:
        return ""
    t = _escape(token)
    labels = {"close": "close", "revalidate": "validate again"}
    cards = []
    for r in rows:
        pid = _escape(r["problem"])
        cards.append(
            f'<section class="dis-card dd-item"><h2>{pid} {_pill("neutral", "stale")} '
            f'<span class="dis-tag">{_escape(r["days"])} days</span></h2>'
            f"<p><strong>{_escape(r['title'])}</strong></p><p>{_escape(r['reason'])}. Recommendation: "
            f"{_escape(labels[r['recommendation']])}.</p>"
            f'<form method="post" action="/problems/{pid}/stale?t={t}">'
            f'<input type="hidden" name="t" value="{t}">'
            '<label class="dis-field"><span class="dis-label">Decision statement</span>'
            '<textarea name="statement" required maxlength="800"></textarea></label>'
            '<label class="dis-field"><span class="dis-label">Rationale</span>'
            '<textarea name="why" required maxlength="2000"></textarea></label>'
            '<div class="dd-actions">'
            '<button class="dis-btn--danger" name="outcome" value="close">close</button> '
            '<button name="outcome" value="revalidate">validate again</button>'
            "</div></form></section>"
        )
    return "<h2>Stale reports</h2>" + "".join(cards)


def _triage_cards(deps: Deps, token: str) -> str:
    """Zgłoszenia z formularza czekające na triaż; triaż robi tylko człowiek, przyciskiem (agent nie ma go w MCP)."""
    waiting = [p for p in deps.inbox.problems.all() if p.get("status") in TRIAGE_OPEN]
    if not waiting:
        return ""
    t = _escape(token)
    reasons = "".join(f'<option value="{v}">{_escape(label)}</option>' for v, label in REJECTION_REASONS)
    kinds = "".join(f'<option value="{v}">{_escape(label)}</option>' for v, label in NO_CODE_KINDS)
    cards = []
    for p in waiting:
        pid = _escape(p["id"])
        facts = "".join(
            f"<li><strong>{label}:</strong> {_escape(p.get(key))}</li>"
            for key, label in (("who", "who"), ("cannot", "cannot"), ("impact", "impact"))
            if p.get(key)
        )
        cards.append(
            f'<section class="dis-card dd-item"><h2>{pid} <span class="dis-tag">triage</span> '
            f"{_pill('waiting', 'waiting')}</h2>"
            f"<p><strong>{_escape(p.get('title'))}</strong></p><ul>{facts}</ul>"
            f'<form method="post" action="/problems/{pid}/triage?t={t}">'
            f'<input type="hidden" name="t" value="{t}">'
            '<label class="dis-field"><span class="dis-label">Decision statement</span>'
            '<textarea name="statement" required maxlength="800"></textarea></label>'
            '<label class="dis-field"><span class="dis-label">Rationale</span>'
            '<textarea name="why" required maxlength="2000"></textarea></label>'
            f'<label class="dis-field"><span class="dis-label">Rejection reason (only with reject)</span>'
            f'<select name="rejection_reason"><option value="">—</option>{reasons}</select></label>'
            '<div class="dis-field"><label class="dis-field"><span class="dis-label">No code: kind and what to do '
            "(only with the reason “no code”)</span>"
            f'<select name="no_code_kind"><option value="">—</option>{kinds}</select></label>'
            '<textarea name="no_code_how" maxlength="2000" aria-label="No code: what to do"></textarea></div>'
            '<label class="dis-field"><span class="dis-label">Return condition (only with park), '
            "e.g. “3 new reports”</span>"
            '<input type="text" name="return_when" maxlength="200"></label>'
            '<label class="dis-field"><span class="dis-label">Original (only with duplicate), e.g. PRB-1</span>'
            '<input type="text" name="duplicate_of" maxlength="20" pattern="PRB-[0-9]{1,9}"></label>'
            '<div class="dd-actions">'
            '<button name="outcome" value="accepted">accept (open a CHG)</button> '
            '<button name="outcome" value="parked">park</button> '
            '<button name="outcome" value="duplicate">duplicate</button> '
            '<button class="dis-btn--danger" name="outcome" value="rejected">reject</button>'
            "</div></form></section>"
        )
    return "<h2>Reports to triage</h2>" + "".join(cards)


def _action_buttons_for(kind: str) -> str:
    """Zestaw przycisków decyzji per rodzaj pozycji (`Inbox.decide`; agent nie decyduje o pozycjach przez MCP)."""
    if kind == "gate":
        return (
            '<div class="dd-actions">'
            '<button name="outcome" value="approved">approve</button> '
            '<button name="outcome" value="changes_requested">changes requested</button> '
            '<button class="dis-btn--danger" name="outcome" value="rejected">reject</button>'
            "</div>"
        )
    if kind == "impact_review":
        return (
            '<div class="dd-actions">'
            '<button name="outcome" value="met">met</button> '
            '<button name="outcome" value="not_met">not met</button> '
            '<button class="dis-btn--danger" name="outcome" value="unknown">unknown</button>'
            "</div>"
        )
    if kind == "problem":
        return (
            '<div class="dd-actions">'
            '<button name="outcome" value="accepted">accept (open a CHG)</button> '
            '<button class="dis-btn--danger" name="outcome" value="rejected">reject</button>'
            "</div>"
        )
    if kind == "pr_ready":
        return '<div class="dd-actions"><button name="outcome" value="reviewed">reviewed</button></div>'
    if kind == guardian.KIND:
        return (
            f"{_accuracy_html()}"
            '<div class="dd-actions">'
            '<button name="outcome" value="holds">assumption holds</button> '
            '<button class="dis-btn--danger" name="outcome" value="reconsider">'
            "reconsider (open a problem report)</button>"
            "</div>"
        )
    if kind == "incident":
        buttons = " ".join(
            f'<button name="outcome" value="{value}">{incident_views.RESPONSE_LABEL[value].lower()}</button>'
            for value in incidents.RESPONSES
        )
        return f'<div class="dd-actions">{buttons}</div>'
    if kind in ("autonomy", "capture", "process", "value", gate_policy.KIND):
        return (
            '<div class="dd-actions">'
            '<button name="outcome" value="approved">approve</button> '
            '<button class="dis-btn--danger" name="outcome" value="rejected">reject</button>'
            "</div>"
        )
    return '<div class="dd-actions"><button name="outcome" value="approved">approve</button></div>'


def _render_questions(item_id: str, questions: list[Any]) -> str:
    """Pytania pozycji jako pola odpowiedzi; N19 (pytanie z `options`) daje radio z `recommended`."""
    if not questions:
        return ""
    rows = []
    for i, q in enumerate(questions):
        if isinstance(q, dict) and isinstance(q.get("options"), list):
            text = _escape(q.get("question") or "")
            recommended = q.get("recommended")
            options_html = ""
            for opt in q["options"]:
                if not isinstance(opt, dict):
                    continue
                value = _escape(opt.get("value") or opt.get("label") or "")
                label = _escape(opt.get("label") or opt.get("value") or "")
                checked = " checked" if opt.get("value") == recommended else ""
                options_html += (
                    f'<label><input type="radio" name="answer_{i}" value="{value}" required{checked}> '
                    f"{label}</label><br>"
                )
            if q.get("other"):
                options_html += (
                    f'<label><input type="radio" name="answer_{i}" value="__other__" required> other:</label> '
                    f'<input type="text" name="answer_{i}_other" maxlength="800" aria-label="other">'
                )
            rows.append(f'<fieldset class="dis-fieldset"><legend>{text}</legend>{options_html}</fieldset>')
        else:
            rows.append(
                f'<label class="dis-field"><span class="dis-label">{_escape(q)}</span>'
                f'<input type="text" name="answer_{i}" maxlength="800" required></label>'
            )
    return "".join(rows)


# --- strona bramki (D4): jedna pozycja skrzynki, wybór decyzji jako karty i jeden główny przycisk ---

OUTCOME_CHOICES = {
    "approved": ("Approve", "the request passes"),
    "changes_requested": ("Ask for changes", "back to the author of the artifact"),
    "rejected": ("Reject", "the request is refused"),
    "met": ("Met", "the intended effect is there"),
    "not_met": ("Not met", "the intended effect is not there"),
    "unknown": ("Unknown", "the data does not say yet"),
    "accepted": ("Accept", "opens a change (CHG)"),
    "reviewed": ("Reviewed", "closes the item"),
    "holds": ("Assumption holds", "the decision stays as it is"),
    "reconsider": ("Reconsider", "opens a problem report to revisit the decision"),
    "rollback": ("Roll back", "a person rolls the deployment back in DI Release"),
    "fix_forward": ("Fix forward", "a fix goes out as a new change"),
    "flag_off": ("Turn the flag off", "a person turns the flag off in DI Release Control"),
    "none": ("No action", "the incident needs no change to the product"),
}
# Ocena trafności strażnika założeń (dokument 12 §4.3): obowiązkowa przy zamknięciu, bez niej nie ma kalibracji.
ACCURACY_CHOICES = {
    "accurate": ("Accurate", "the signal really undermines the assumption"),
    "inaccurate": ("Inaccurate", "the signal does not touch the assumption"),
    "already_known": ("Already known", "you knew it before this alert"),
    "irrelevant": ("Irrelevant", "true, but it does not matter for this decision"),
}
_KIND_TITLE = {
    guardian.KIND: "Decision basis",
    "impact_review": "Impact review",
    "problem": "Problem",
    "pr_ready": "Pull request",
    "autonomy": "Autonomy",
    "capture": "Captured decision",
    "process": "Process",
    "value": "Value baseline",
    "incident": "Incident response",
    gate_policy.KIND: "Gate policy",
}
_OUTCOME_PILL = {
    "approved": "ok", "met": "ok", "accepted": "ok", "reviewed": "ok", "holds": "ok", "unknown": "neutral",
    "rollback": "ok", "fix_forward": "ok", "flag_off": "ok", "none": "neutral",
}  # fmt: skip


def _accuracy_html() -> str:
    """Ocena trafności strażnika: cztery odpowiedzi, jedna wymagana (`Inbox.decide(accuracy=...)`)."""
    rows = "".join(
        f'<label class="dd-choice"><input type="radio" name="accuracy" value="{value}" required>'
        f'<span class="dd-choice__text"><span class="dd-choice__title">{label}</span>'
        f'<span class="dd-choice__note">{note}</span></span></label>'
        for value, (label, note) in ACCURACY_CHOICES.items()
    )
    return f'<fieldset class="dd-choices"><legend class="dis-label">Was this alert accurate?</legend>{rows}</fieldset>'


def _guardian_html(item: dict[str, Any]) -> str:
    """Dowody pozycji strażnika założeń: decyzja, założenie z warunkiem, sygnały z cytatem i ocena agenta.

    Ocena agenta jest podpisana jako ocena agenta (ai_inference), nie jako fakt; tekst sygnału to obserwacja."""
    if item.get("kind") != guardian.KIND:
        return ""
    raw = item.get("assumption")
    assumption: dict[str, Any] = raw if isinstance(raw, dict) else {}
    decision = item.get("reviewed_decision") or item.get("decision")
    head = (
        f'<h3>Decision <span class="dis-mono">{_escape(decision)}</span></h3>'
        f"<p>{_escape(_sanitize_text(item.get('decision_statement'), 800))}</p>"
        f"<p><strong>Assumption:</strong> {_escape(_sanitize_text(assumption.get('statement'), 800))}<br>"
        f"<small>invalid if: {_escape(_sanitize_text(assumption.get('invalidated_if'), 800))}</small></p>"
    )
    signals = ""
    for s in item.get("signals") or []:
        if not isinstance(s, dict):
            continue
        ref = str(s.get("ref") or "")
        link = (
            f' <a href="{_escape(ref)}" rel="noopener noreferrer">source</a>'
            if ref.startswith(("http://", "https://"))
            else ""
        )
        deviation = s.get("deviation") if isinstance(s.get("deviation"), dict) else None
        dev = (
            f"<br><small>assumed {_escape(deviation.get('assumed'))}, observed {_escape(deviation.get('observed'))}"
            "</small>"
            if deviation
            else ""
        )
        notes = "".join(f"<br><small>{_escape(_sanitize_text(n, 300))}</small>" for n in s.get("notes") or [])
        signals += (
            f'<li><span class="dis-tag">level {_escape(s.get("attention_level"))}</span> '
            f'<span class="dis-mono">{_escape(s.get("source"))}</span>{link}<br>'
            f"{_escape(_sanitize_text(s.get('signal'), 300))}"
            f"<blockquote>{_escape(_sanitize_text(s.get('quote'), 600))}</blockquote>{dev}"
            f"<small><strong>Agent assessment</strong> (not a fact): "
            f"{_escape(_sanitize_text(s.get('reasoning'), 1000))}</small>{notes}</li>"
        )
    return f'<section class="dd-guardian">{head}<h3>Signals</h3><ul>{signals}</ul></section>'


def _outcomes_for(kind: str) -> tuple[str, ...]:
    """Wyniki, które `Inbox.decide` przyjmuje dla rodzaju pozycji: te same co przyciski karty w skrzynce."""
    return ("reviewed",) if kind == "pr_ready" else ITEM_OPTIONS.get(kind, ("approved",))


def _gate_title(item: dict[str, Any]) -> str:
    if item.get("kind") == "gate" and item.get("gate"):
        return f"Gate {item['gate']}"
    kind = str(item.get("kind") or "item")
    return _KIND_TITLE.get(kind, kind)


def _stamp(value: Any) -> str:
    """Czas ISO (`…Z`) jako „2026-11-06 10:00 UTC”; inny tekst bez zmian."""
    try:
        moment = datetime.strptime(str(value), "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return str(value or "")
    return moment.strftime("%Y-%m-%d %H:%M UTC")


def _span(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} min"
    if minutes < 48 * 60:
        return f"{minutes // 60} h"
    return f"{minutes // (24 * 60)} days"


def _due_html(item: dict[str, Any], now: datetime) -> str:
    """Termin pozycji (etap „overdue” z OM1 albo termin z bramki) i stan wobec niego jako StatusPill."""
    try:
        due = dict(waiting.stages(item)).get("overdue")
    except (KeyError, ValueError, TypeError):
        due = None
    if due is None:
        return "<small>no deadline</small>"
    left = int((due - now).total_seconds() // 60)
    if item.get("needs_review"):
        state = _pill("problem", "needs review")
    elif item.get("paused_at"):
        state = _pill("problem", "paused")
    elif left < 0:
        state = _pill("problem", f"overdue by {_span(-left)}")
    else:
        state = _pill("waiting", f"in {_span(left)}")
    return f"{_escape(due.strftime('%Y-%m-%d %H:%M UTC'))} {state}"


def _decider_html(deps: Deps, item: dict[str, Any], viewer: Any) -> str:
    """Kto decyduje: z operating modelu, a bez pliku każdy z rolą editor albo admin (lokalnie: ten komputer)."""
    try:
        model = operating_model.load(deps.registry)
    except operating_model.InvalidModel:
        return '<span class="dd-warn">nobody until the operating model file is fixed</span>'
    if model is None:
        if item.get("kind") == guardian.KIND and item.get("decider"):
            # bez operating modelu powiadomienie idzie do autora przeglądanej decyzji (N1, plan strażnika §3)
            return f"{_escape(item['decider'])} <small>(author of the decision)</small>"
        owner = operating_model.recipients(deps.registry, item) if item.get("kind") == "incident" else []
        if owner:  # AN2: bez operating modelu powiadomienie idzie do właściciela usługi incydentu
            anyone = "anyone with the editor or admin role" if viewer is not None else "you, on this computer"
            return f"{_escape(owner[0]['name'])} <small>(service owner, notified; {anyone} may decide)</small>"
        return "anyone with the editor or admin role" if viewer is not None else "you, on this computer"
    rule = operating_model.rule_for(model, item)
    name = str(rule.decider.get("name") or "?")
    return (
        f'<span class="dis-avatar dd-avatar" aria-hidden="true">{_escape(_initials(name))}</span> {_escape(name)} '
        f'<span class="dis-tag">{_escape(rule.decision_type or "default")}</span>'
    )


def _may_decide(viewer: Any) -> bool:
    """Czy osoba może zapisać decyzję: lokalnie właściciel konsoli (token), w suicie rola editor albo admin."""
    return viewer is None or getattr(viewer, "access", "") == "decide"


def _shown_field(deps: Deps, item_id: str, viewer: Any, now: datetime) -> str:
    """AN8: zapamiętuje pierwsze pokazanie formularza decyzji osobie, która może decydować, i zwraca ukryte pole
    `shown` z tą chwilą, podpisane kluczem konsoli; dla roli viewer pusto (jej odsłona nie startuje zegara)."""
    if not _may_decide(viewer):
        return ""
    first = deps.first_shown.shown(item_id, now)
    return f'<input type="hidden" name="shown" value="{_escape(reading.sign(deps.shown_key, item_id, first))}">'


def _gate_budget_html(deps: Deps, item: dict[str, Any], state: dict[str, Any]) -> str:
    """Koszt agentów zmiany do tej pory: ostatni postęp fazy i przebiegi tej zmiany; pusto, gdy pdi nic nie wie."""
    change = item.get("change")
    runs = [r for r in deps.inbox.runs.list() if change and r.get("change") == change]
    progress = (state.get("dispatch") or {}).get("last_progress") or {}
    costs = [r["cost_usd"] for r in runs if isinstance(r.get("cost_usd"), (int, float))]
    if isinstance(progress, dict) and isinstance(progress.get("cost_usd"), (int, float)):
        costs.append(progress["cost_usd"])
    if not costs:
        return ""
    budgets = [r["budget_usd"] for r in runs if isinstance(r.get("budget_usd"), (int, float))]
    waiting_runs = sum(1 for r in runs if r.get("status") == "waiting_gate")
    note = f'<span class="dis-stat__note">of {max(budgets):.2f} USD budget</span>' if budgets else ""
    stops = "<p><small>Nothing starts until this gate is decided.</small></p>" if item.get("kind") == "gate" else ""
    return (
        '<section class="dis-card dd-side-card" aria-label="Agent budget"><div class="dis-stat">'
        '<span class="dis-stat__label">Agent cost so far</span>'
        f'<span class="dis-stat__value">{max(costs):.2f} USD</span>{note}</div>'
        f'<dl class="dd-rows"><dt>Runs waiting</dt><dd>{waiting_runs}</dd></dl>{stops}</section>'
    )


def _gate_body(deps: Deps, item_id: str, token: str, viewer: Any, now: datetime) -> str:
    """Strona jednej pozycji skrzynki (D4): ta sama decyzja i ten sam zapis co z karty w `/inbox`
    (`POST /inbox/<id>/decide`), tylko na własnej stronie: wybór decyzji jako karty, uzasadnienie, dowody i jeden
    główny przycisk. Pozycja już zamknięta pokazuje wynik, bez formularza."""
    item = deps.inbox.get(item_id)
    t = _escape(token)
    q = f"?t={t}" if token else ""
    kind = str(item.get("kind") or "")
    change = item.get("change")
    state: dict[str, Any] = {}
    if change:
        try:
            state = deps.changes.get(change)
        except LookupError:
            state = {}
    title = _gate_title(item)
    summary = _escape(_sanitize_text(item.get("summary") or item["id"], 200))
    trace_link = f'<a href="/trace/{_escape(change)}{q}">{_escape(change)}</a>' if change else ""
    crumbs = f'<a href="/inbox{q}">Gate inbox</a>' + (f" / {trace_link}" if trace_link else "")
    is_open = item.get("status") == "open"

    raw_risk = item.get("risk")
    risk: dict[str, Any] = raw_risk if isinstance(raw_risk, dict) else {}
    rows = [("Item", f'<span class="dis-mono">{_escape(item["id"])}</span>')]
    if trace_link:
        rows.append(("Change", trace_link))
    received = item.get("received_at")
    if received:
        ago = _ago(received, now)
        rows.append(("Requested", _escape(_stamp(received)) + (f" · {ago}" if ago else "")))
    if item.get("source"):
        rows.append(("From", _escape(item["source"])))
    level = str(risk.get("level") or "")
    if level in _RISK_LABEL:
        rows.append(("Change risk", _RISK_LABEL[level]))
    facts = "".join(f"<dt>{label}</dt><dd>{value}</dd>" for label, value in rows)
    open_trace = f'<p><a class="dis-btn dis-btn--sm" href="/trace/{_escape(change)}{q}">Open change trace</a></p>'
    request_card = (
        '<section class="dis-card dd-side-card" aria-label="Request"><div class="dis-stat">'
        f'<span class="dis-stat__label">Request</span><span class="dis-stat__value">{_escape(title)}</span></div>'
        f'<dl class="dd-rows">{facts}</dl>{open_trace if change else ""}</section>'
    )
    aside = f'<aside class="dd-gate-side">{request_card}{_gate_budget_html(deps, item, state)}</aside>'

    evidence = (
        f"{_guardian_html(item)}"
        f"{_risk_html(item)}{_policy_shadow_html(item)}{_gate_policy_item_html(item)}"
        f"{_pin_html(item)}{_owners_html(deps, change)}{_item_tests_html(deps, item)}"
        f"{_choice_html(deps, change) if kind == 'gate' else ''}"
    )
    if kind == "value" and isinstance(item.get("measurement"), dict):
        evidence += value_views.evidence_html(item["measurement"])  # AN3: liczby do zamrożenia, nie w nagłówku
    if kind == "incident":  # AN2: incydent, właściciele usług i flagi z chwili otwarcia
        try:
            record = deps.inbox.incidents.get(str(item.get("incident") or ""))
        except (incidents.IncidentNotFound, incidents.InvalidIncident):
            record = None
        evidence = incident_views.evidence_html(item, record, token) + evidence
    if change and deps.files is not None:
        evidence += f"<h3>Change files</h3>{_files_section(deps, change, token)}"
    evidence_html = f'<section aria-label="Evidence"><h2>Evidence</h2>{evidence}</section>' if evidence else ""

    if not is_open:
        outcome = str(item.get("outcome") or item.get("status") or "")
        decision = item.get("decision")
        recorded = f" · decision {_escape(decision)}" if decision else ""
        accuracy = item.get("accuracy")
        if accuracy:
            recorded += f" · alert rated {_escape(ACCURACY_CHOICES.get(str(accuracy), (accuracy,))[0])}"
        closed = (
            f"<p>{_pill(_OUTCOME_PILL.get(outcome, 'neutral'), outcome.replace('_', ' ') or 'closed')} "
            f"<small>{_escape(_stamp(item.get('decided_at')))}{recorded}</small></p>"
            f'<p><a href="/decisions{q}">Decision log</a></p>'
        )
        return (
            f'<div class="dd-head"><div><p class="dd-head__meta">{crumbs}</p><h1>{_escape(title)} · {summary}</h1>'
            f'</div></div><div class="dd-split dd-split--gate"><div>{closed}{evidence_html}</div>{aside}</div>'
        )

    choices = ""
    outcomes = _outcomes_for(kind)
    for value in outcomes:
        label, note = OUTCOME_CHOICES.get(value, (value.replace("_", " "), ""))
        only = " checked" if len(outcomes) == 1 else ""
        choices += (
            f'<label class="dd-choice"><input type="radio" name="outcome" value="{_escape(value)}" required{only}>'
            f'<span class="dd-choice__text"><span class="dd-choice__title">{_escape(label)}</span>'
            f'<span class="dd-choice__note">{_escape(note)}</span></span></label>'
        )
    statement_default = why_default = ""
    team = deps.consults.view(item["id"], viewer.sub) if viewer is not None else None
    if team and team["status"] == "closed" and team["result"]["kind"] == "agree":
        option = team["result"]["option"]
        statement_default = f"{_sanitize_text(item.get('summary'), limit=600)}: {option} (the team agrees)"
        why_default = "; ".join(f"{a['name']}: {a['reason']}" for a in team["answers"] if a["reason"])
    q_html = _pr_ready_html(item) if kind == "pr_ready" else _render_questions(item["id"], item.get("questions") or [])
    form = (
        f'<form id="dd-gate" method="post" action="/inbox/{_escape(item["id"])}/decide?t={t}">'
        f'<input type="hidden" name="t" value="{t}">'
        f'<input type="hidden" name="loaded_at" value="{_escape(item.get("received_at") or "")}">'
        f"{_shown_field(deps, item['id'], viewer, now)}"
        f'<fieldset class="dd-choices"><legend class="dis-label">Decision</legend>{choices}</fieldset>'
        f"{_accuracy_html() if kind == guardian.KIND else ''}"
        f"{q_html}"
        '<label class="dis-field"><span class="dis-label">Decision statement</span>'
        f'<textarea name="statement" required maxlength="800">{_escape(statement_default)}</textarea></label>'
        '<label class="dis-field"><span class="dis-label">Rationale</span>'
        f'<textarea name="why" required maxlength="2000">{_escape(why_default[:2000])}</textarea></label>'
        "</form>"
    )
    who = (
        f'<dl class="dd-facts"><div><dt>Decides</dt><dd>{_decider_html(deps, item, viewer)}</dd></div>'
        f"<div><dt>Due</dt><dd>{_due_html(item, now)}</dd></div></dl>{_decides_here_html(deps, item)}"
    )
    actions = (
        f'<div class="dd-head__actions"><a class="dis-btn" href="/inbox{q}">Cancel</a>'
        '<button class="dis-btn--primary dd-decide-only" type="submit" form="dd-gate">Record decision</button></div>'
    )
    return (
        f'<div class="dd-head"><div><p class="dd-head__meta">{crumbs}</p><h1>{_escape(title)} · {summary}</h1></div>'
        f'{actions}</div><div class="dd-split dd-split--gate"><div>{form}{who}{evidence_html}'
        f"{_ask_html(deps, item, viewer)}{_escalate_html(deps, item, viewer)}</div>{aside}</div>"
    )


def _drafts_body(deps: Deps, token: str) -> str:
    """Szkice decyzji od agenta czekające na człowieka (docs/plan-zapis-decyzji-po-zatwierdzeniu.md)."""
    t = f"?t={_escape(token)}" if token else ""
    rows = "".join(
        f'<tr><td><a href="/drafts/{_escape(e["id"])}{t}">{_escape(e["id"])}</a></td>'
        f"<td>{_escape(e.get('status'))}</td>"
        f"<td>{_escape(_sanitize_text((e.get('decision') or {}).get('statement'), limit=160))}</td>"
        f"<td>{_escape((e.get('presented_by') or {}).get('name'))}</td><td>{_escape(e.get('presented_at'))}</td></tr>"
        for e in drafts.DecisionDrafts(deps.registry).all()[:100]
    )
    return (
        "<h1>Decision drafts</h1>"
        "<p><small>An agent records a decision only after a person approves its draft here; the approval covers "
        "exactly the content shown and lasts an hour.</small></p>"
        "<table><thead><tr><th>Draft</th><th>Status</th><th>Statement</th><th>From</th><th>When</th></tr></thead>"
        f"<tbody>{rows or '<tr><td colspan=5><small>no drafts</small></td></tr>'}</tbody></table>"
    )


def _draft_body(deps: Deps, draft_id: str, token: str, *, decides: bool) -> str:
    entry = drafts.DecisionDrafts(deps.registry).get(draft_id)
    raw = yaml.safe_dump(entry.get("decision") or {}, allow_unicode=True, sort_keys=False)
    status = str(entry.get("status") or "")
    hidden = f'<input type="hidden" name="sha256" value="{_escape(entry.get("sha256"))}">' + (
        f'<input type="hidden" name="t" value="{_escape(token)}">' if token else ""
    )
    base = f"/drafts/{_escape(draft_id)}"
    actions = ""
    if status == "pending" and decides:
        actions = (
            f'<form method="post" action="{base}/approve">{hidden}<button type="submit">Approve</button> '
            "<small>The agent may then record exactly this content, within an hour, once.</small></form>"
            f'<form method="post" action="{base}/reject">{hidden}'
            '<p><label>Why not<br><textarea name="reason" rows="3" cols="80" maxlength="1000" required>'
            '</textarea></label></p><button type="submit">Reject</button> '
            "<small>The reason goes back to the agent for a better draft.</small></form>"
        )
    elif status == "pending":
        actions = "<p><small>Only an editor or admin in DI Decision approves decisions.</small></p>"
    supersedes = entry.get("supersedes")
    extra = ""
    if status == "pending":
        extra += _overlap_html(deps, entry, hidden, base, f"?t={_escape(token)}" if token else "", decides=decides)
    if supersedes:
        extra += f"<p>Supersedes <strong>{_escape(supersedes)}</strong>.</p>"
    if entry.get("rejected_reason"):
        extra += f"<p>Rejected: {_escape(entry.get('rejected_reason'))}</p>"
    if entry.get("decision_id"):
        extra += f"<p>Recorded as <strong>{_escape(entry.get('decision_id'))}</strong>.</p>"
    return (
        f"<h1>Draft {_escape(draft_id)}</h1>"
        f"<p>Status: <strong>{_escape(status)}</strong> · from {_escape((entry.get('presented_by') or {}).get('name'))}"
        f" · {_escape(entry.get('presented_at'))}</p>{extra}"
        "<p><small>Exactly what will be recorded (written by the agent; read it, not a summary):</small></p>"
        f"<pre>{_escape(raw)}</pre><p><small>SHA-256: <code>{_escape(entry.get('sha256'))}</code></small></p>"
        f"{actions}"
    )


def _overlap_html(deps: Deps, entry: dict[str, Any], hidden: str, base: str, q: str, *, decides: bool) -> str:
    """P4 (DP3): podobne obowiązujące decyzje i sprzeczności zgłoszone przez model; wybiera człowiek."""
    decision = entry.get("decision") or {}
    near = overlap.similar(deps.registry, decision, entry.get("supersedes"))
    flagged = overlap.contradictions(entry)
    if not near and not flagged:
        return ""
    rows = []
    for hit in near:
        choice = ""
        if decides and not entry.get("supersedes"):
            choice = (
                f'<form method="post" action="{base}/replace">{hidden}'
                f'<input type="hidden" name="supersedes" value="{_escape(hit["id"])}">'
                f'<button class="dis-btn dis-btn--sm" type="submit">Approve as replacing {_escape(hit["id"])}'
                "</button></form>"
            )
        rows.append(
            f'<tr><td><a href="/decisions/{_escape(hit["id"])}{q}">{_escape(hit["id"])}</a></td>'
            f"<td>{_escape(hit['statement'])}</td><td>{_escape(hit['decided_at'])}</td>"
            f"<td><small>{_escape(', '.join(hit['matched']))}</small></td><td>{choice}</td></tr>"
        )
    table = (
        "<h2>Similar decisions in force</h2><p><small>Is this the same thing decided again? Replace the earlier "
        "decision with this draft, approve it to record alongside, or reject it.</small></p>"
        "<table><thead><tr><th>Decision</th><th>Statement</th><th>Decided</th><th>Matched</th><th></th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
        if rows
        else ""
    )
    items = "".join(
        f'<li><strong><a href="/decisions/{_escape(c.get("decision_id"))}{q}">{_escape(c.get("decision_id"))}</a>'
        f"</strong>: {_escape(c.get('reasoning'))}<br><small>Draft says:</small> "
        f"<q>{_escape(c.get('draft_quote'))}</q><br><small>{_escape(c.get('decision_id'))} says:</small> "
        f"<q>{_escape(c.get('decision_quote'))}</q><br><small>flagged by "
        f"{_escape((c.get('flagged_by') or {}).get('name'))} · {_escape(c.get('flagged_at'))}</small></li>"
        for c in flagged
    )
    contradictions = (
        "<h2>Possible contradictions</h2><p><small>Proposed by the agent; pdi checked that both quotes are really "
        f"there. Whether they contradict is your call.</small></p><ul>{items}</ul>"
        if items
        else ""
    )
    return table + contradictions


def _export_body(deps: Deps, token: str, project: str | None) -> str:
    """P7: obowiązujące decyzje według obszaru z historią; Markdown do pobrania tym samym adresem z `format=md`."""
    found = export.state(deps.registry, project=project)
    q = [f"project={_escape(found['project'])}"] if found["project"] else []
    t = [f"t={_escape(token)}"] if token else []
    md = "/decisions/export?" + "&amp;".join([*q, "format=md", *t])
    back = "/decisions" + ("?" + "&amp;".join(t) if t else "")
    hidden = f'<input type="hidden" name="t" value="{_escape(token)}">' if token else ""
    form = (
        f'<form method="get" action="/decisions/export">{hidden}<label class="dis-field"><span class="dis-label">'
        f'Project</span><input name="project" value="{_escape(found["project"] or "")}"></label>'
        '<button class="dis-btn dis-btn--sm">Show</button></form>'
    )
    parts = []
    for area in found["areas"]:
        parts.append(f"<h2>{_escape(area['project'])} / {_escape(area['area'])}</h2>")
        for d in area["decisions"]:
            history = "".join(
                f"<li>Replaces {_escape(o['id'])} ({_escape(o.get('decided_at'))}) — {_escape(o.get('statement'))}</li>"
                for o in d["history"]
            )
            meta = " · ".join(_escape(x) for x in (d.get("kind"), d.get("decided_at"), d.get("decided_by")) if x)
            topics_line = f" · topics: {_escape(', '.join(d['topics']))}" if d["topics"] else ""
            parts.append(
                f'<h3><a href="/decisions/{_escape(d["id"])}{"?" + t[0] if t else ""}">{_escape(d["id"])}</a> — '
                f"{_escape(d.get('statement'))}</h3><p>{_escape(d.get('why'))}</p>"
                f"<p><small>{meta}{topics_line}</small></p>" + (f"<ul>{history}</ul>" if history else "")
            )
    title = "Decisions in force" + (f" — {_escape(found['project'])}" if found["project"] else "")
    return (
        f"<h1>{title}</h1>{form}<p><small>{found['count']} decisions in force, grouped by area, each with what it "
        f'replaced. <a href="{md}">Markdown</a> to paste into a wiki, README or pull request. '
        f'<a href="{back}">Decision log</a></small></p>' + ("".join(parts) or "<p>No decisions in force.</p>")
    )


def _topics_body(deps: Deps, token: str, *, decides: bool) -> str:
    """P6 (DP2): tematy proponowane przez model dla decyzji bez tagów; decyzja się nie zmienia."""
    q = f"?t={_escape(token)}" if token else ""
    hidden = f'<input type="hidden" name="t" value="{_escape(token)}">' if token else ""
    cards = []
    for p in topics.proposals(deps.registry):
        ref = _escape(p.get("decision_id"))
        try:
            statement = deps.registry.get(str(p.get("decision_id"))).get("statement")
        except LookupError:
            statement = ""
        actions = ""
        if decides:
            actions = (
                f'<form method="post" action="/decisions/topics/{ref}/approve">{hidden}'
                '<label class="dis-field"><span class="dis-label">Topics, comma separated</span>'
                f'<input name="topics" value="{_escape(", ".join(p.get("topics") or ()))}" required></label>'
                '<button class="dis-btn dis-btn--sm" type="submit">Approve</button></form>'
                f'<form method="post" action="/decisions/topics/{ref}/reject">{hidden}'
                '<button class="dis-btn dis-btn--sm dis-btn--danger" type="submit">Reject</button></form>'
            )
        proposed = " ".join(f'<span class="dis-tag">{_escape(t)}</span>' for t in p.get("topics") or ())
        cards.append(
            f'<div class="dis-card dd-card"><p><a href="/decisions/{ref}{q}"><strong>{ref}</strong></a> '
            f"{_escape(_sanitize_text(statement, limit=200))}</p>"
            f"<p>Proposed: {proposed}"
            f"</p><p><small>{_escape(p.get('reasoning'))} — {_escape((p.get('by') or {}).get('name'))}, "
            f"{_escape(str(p.get('at') or '')[:10])}</small></p>{actions}</div>"
        )
    return (
        "<h1>Topic proposals</h1><p><small>An agent proposed topics for decisions without tags. Approving files the "
        "decision under these topics (you can edit them); the decision itself does not change.</small></p>"
        + ("".join(cards) or "<p>No proposals waiting.</p>")
        + f'<p><a href="/decisions{q}">Decision log</a></p>'
    )


_REVIEW_REASONS = {
    "age": "past its review date",
    "silent_assumptions": "load-bearing assumptions with no signal",
    "area_changed": "a later decision on the same code",
}


def _review_body(deps: Deps, token: str, *, decides: bool) -> str:
    """P5 (DP4): obowiązujące decyzje do przeglądu z powodami; decydujący wybiera wynik."""
    try:
        found = review.due(deps.registry)
        months = review.thresholds(deps.registry)
    except review.InvalidReviewConfig as e:
        return f'<h1>Review</h1><p class="dd-err">{_escape(str(e))}</p>'
    q = f"?t={_escape(token)}" if token else ""
    hidden = f'<input type="hidden" name="t" value="{_escape(token)}">' if token else ""
    cards = []
    for f in found:
        why = []
        for r in f["reasons"]:
            detail = r["detail"]
            if r["code"] == "area_changed":
                detail = ", ".join(f'<a href="/decisions/{_escape(x)}{q}">{_escape(x)}</a>' for x in detail)
            else:
                detail = _escape(detail)
            why.append(f"<li>{_escape(_REVIEW_REASONS.get(r['code'], r['code']))} <small>({detail})</small></li>")
        base = f"/review/{_escape(f['id'])}"
        actions = ""
        if decides:
            actions = (
                f'<form method="post" action="{base}/confirm">{hidden}'
                '<label class="dis-field"><span class="dis-label">Note (optional)</span>'
                f'<input name="note" maxlength="{review.MAX_NOTE}"></label>'
                '<button class="dis-btn dis-btn--sm" type="submit">Still in force</button></form>'
                f'<form method="post" action="{base}/replace">{hidden}'
                '<label class="dis-field"><span class="dis-label">What holds now</span>'
                f'<input name="statement" maxlength="{review.MAX_STATEMENT}" required></label>'
                '<label class="dis-field"><span class="dis-label">Why</span>'
                f'<textarea name="why" rows="2" maxlength="{review.MAX_WHY}" required></textarea></label>'
                '<button class="dis-btn dis-btn--sm" type="submit">Replace</button></form>'
                f'<form method="post" action="{base}/withdraw">{hidden}'
                '<label class="dis-field"><span class="dis-label">Why withdraw</span>'
                f'<textarea name="why" rows="2" maxlength="{review.MAX_WHY}" required></textarea></label>'
                '<button class="dis-btn dis-btn--sm dis-btn--danger" type="submit">Withdraw</button></form>'
            )
        reviewed = f" · last reviewed {_escape(f['last_reviewed'])}" if f["last_reviewed"] else ""
        cards.append(
            f'<div class="dis-card dd-card"><p><a href="/decisions/{_escape(f["id"])}{q}"><strong>'
            f"{_escape(f['id'])}</strong></a> {_escape(f['statement'])}</p>"
            f"<p><small>{_escape(f['kind'])} · {_escape(f.get('project') or 'general')} · decided "
            f"{_escape(f['decided_at'])}{reviewed} · due {_escape(f['due_on'])}</small></p>"
            f"<ul>{''.join(why)}</ul>{actions}</div>"
        )
    terms = ", ".join(f"{_escape(k)} {v} mo." for k, v in months.items())
    return (
        "<h1>Review</h1><p><small>Decisions in force that need a look: past their review date, with load-bearing "
        "assumptions nobody has checked against a signal, or with a later decision on the same code. "
        f"Review terms: {terms} (<code>review.yaml</code>). “Still in force” is noted in the decision's history; "
        "replacing or withdrawing records a new decision that supersedes it.</small></p>"
        + ("".join(cards) or "<p>Nothing to review.</p>")
    )


def _hints_form(token: str, text: str = "", project: str = "") -> str:
    """P2: „Zanim zdecydujesz” — POST, żeby tekst nie trafił do adresu (DP8); dla każdej roli, także viewer."""
    return (
        '<form method="post" action="/decisions/hints"><h2>Before you decide</h2>'
        f'<input type="hidden" name="t" value="{_escape(token)}">'
        "<label>What are you about to decide or change? "
        f'<textarea name="text" rows="3" maxlength="{hints.MAX_TEXT}">{_escape(text)}</textarea></label>'
        f'<label>Project <input name="project" value="{_escape(project)}"></label>'
        "<button>Check decisions</button></form>"
    )


def _irrelevant_form(token: str, shown: str, ref: str) -> str:
    """DP7: „nietrafne” — pozycja pokazana do prośby, która z nią nie ma związku (miara do kalibracji progu)."""
    return (
        f'<form method="post" action="/hints/{_escape(shown)}/{_escape(ref)}/irrelevant" class="inline">'
        f'<input type="hidden" name="t" value="{_escape(token)}"><button>Not relevant</button></form>'
    )


def _hints_stats_body(deps: Deps, token: str) -> str:
    """Miary podpowiedzi (DP7, P2b): pokazane / kliknięte / nietrafne, razem i według sygnału."""
    m = hints.metrics(deps.registry)

    def row(name: str, b: Mapping[str, int]) -> str:
        def rate(n: int) -> str:
            return f"{100 * n // b['shown']}%" if b["shown"] else "—"

        return (
            f"<tr><td>{_escape(name)}</td><td>{b['shown']}</td><td>{b['clicked']} ({rate(b['clicked'])})</td>"
            f"<td>{b['irrelevant']} ({rate(b['irrelevant'])})</td></tr>"
        )

    rows = row("All", m) + "".join(row(name, b) for name, b in m["by_signal"].items())
    q = f"?t={token}" if token else ""
    return (
        "<h1>Decision hints</h1><p><small>How often hints before a decision help: items shown for a question, "
        "opened, and marked “Not relevant”. Signals: <em>words</em> — shared words; <em>files</em> — the files "
        "being changed. The question itself is never stored.</small></p>"
        f"<p>Questions: {m['requests']}, of which without any hint: {m['silent']}.</p>"
        "<table><thead><tr><th>Signal</th><th>Shown</th><th>Opened</th><th>Not relevant</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
        f'<p><a href="/decisions{q}">Decision log</a></p>'
    )


def _hints_body(deps: Deps, token: str, text: str, project: str) -> str:
    found = hints.decision_hints(deps.registry, text, project=project or None, source="console")
    q = f"?t={token}" if token else ""
    rows = []
    shown = found.get("shown")
    for h in found["hints"]:
        state = "Decided" if h["state"] == "decided" else "In progress"
        # Przez /hints/…: kliknięcie liczy się do miar trafności (DP7); bez logu (brak rejestru) — wprost.
        href = f"/hints/{shown}/{h['ref']}{q}" if shown else f"{hints.target(h['ref'])}{q}"
        was = f" <small>(replaces {_escape(h['replaces'])})</small>" if h.get("replaces") else ""
        rows.append(
            f'<tr><td>{state}</td><td><a href="{_escape(href)}">{_escape(h["ref"])}</a>{was}</td>'
            f"<td>{_escape(h['kind'])}</td><td>{_escape(h['statement'])}</td><td>{_escape(h['at'])}</td>"
            f"<td><small>{_escape(', '.join(h['matched']))}</small></td>"
            f"<td>{_irrelevant_form(token, shown, h['ref']) if shown else ''}</td></tr>"
        )
    result = (
        "<table><thead><tr><th>State</th><th>ID</th><th>Kind</th><th>Statement</th><th>Day</th><th>Matched</th>"
        f"<th></th></tr></thead><tbody>{''.join(rows)}</tbody></table>"
        if rows
        else "<p>Nothing decided or in progress matches this.</p>"
    )
    back = f'<p><a href="/decisions{q}">All decisions</a></p>'
    return f"<h1>Decision log</h1>{_hints_form(token, text, project)}{result}{back}"


def _decision_page(deps: Deps, decision_id: str, token: str) -> str | None:
    """Strona jednej decyzji (P1): pdi.decision_views."""
    return decision_views.decision_html(deps.registry, decision_id, token)


def _decisions_body(deps: Deps, token: str, filters: decision_views.Filters | None = None) -> str:
    """Decision log (P1): pole „Before you decide” i rejestr z filtrami, obszarami i osią czasu."""
    chosen = filters or decision_views.Filters()
    body = decision_views.register_html(deps.registry, chosen, token)
    params = [f"project={_escape(chosen.project)}"] if chosen.project else []
    params += [f"t={_escape(token)}"] if token else []
    link = "/decisions/export" + ("?" + "&amp;".join(params) if params else "")
    stats = "/decisions/hints/stats" + (f"?t={_escape(token)}" if token else "")
    state = (
        f'<p><small><a href="{link}">State of decisions</a> — what holds now, by area, to share. '
        f'<a href="{stats}">Hint measures</a> — how often hints help.</small></p>'
    )
    return f"<h1>Decision log</h1>{_hints_form(token)}{state}{body}"


def _autonomy_body(deps: Deps, token: str) -> str:
    """Poziomy autonomii z pomiarem (A3) i cofniętymi decyzjami automatu (AN10): typy, bramki, nigdy osoby."""
    try:
        report = autonomy.report(deps.registry)
    except autonomy.InvalidPolicy as e:
        return f'<h1>Autonomy</h1><p class="dd-warn">{_escape(str(e))}</p>'
    actions = {"lower": ("waiting", "lower"), "raise": ("problem", "raise"), "keep": ("neutral", "keep")}

    def measured(r: dict[str, Any]) -> str:
        return f"{r['unedited']}/{r['measured']}" if r["measured"] else "<small>—</small>"

    def withdrawn(r: dict[str, Any]) -> str:
        if not r["automated"]:
            return "<small>—</small>"
        ids = (
            f" <small>{_escape(', '.join(r['withdrawn_ids'][-autonomy.LISTED_IDS :]))}</small>"
            if r["withdrawn"]
            else ""
        )
        return f"{r['withdrawn']}/{r['automated']}{ids}"

    rows = []
    for r in report:
        rec = r["recommendation"]
        state, label = actions.get(rec["action"], ("neutral", rec["action"]))
        to = f" → {rec['to_level']}" if rec["to_level"] is not None else ""
        rows.append(
            f"<tr><td><code>{_escape(r['decision_type'])}</code>{' <small>protected</small>' if r['protected'] else ''}"
            f"</td><td>{_escape(r['level'])}</td><td>{measured(r)}</td><td>{withdrawn(r)}</td>"
            f"<td>{_pill(state, label + to)} <small>{_escape(_autonomy_reason(r))}</small></td></tr>"
        )
    return (
        "<h1>Autonomy</h1>"
        "<p><small>Level 3: a person decides; 2: the automation acts after a veto window; 1: it acts at once and logs "
        "it. Drafts without edits can propose a lower level; automated decisions that a person vetoed or replaced "
        "raise it again (AN10). A person decides every change in the inbox.</small></p>"
        "<table><thead><tr><th>Decision type</th><th>Level</th><th>AI drafts without edits</th>"
        "<th>Automated decisions withdrawn</th><th>Recommendation</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def _autonomy_reason(r: dict[str, Any]) -> str:
    """Powód rekomendacji po angielsku z liczb raportu (powód w rejestrze jest po polsku)."""
    code, edited = r["recommendation"].get("code"), r["measured"] - r["unedited"]
    texts = {
        "edited": f"{edited}/{r['measured']} drafts edited by a person",
        "withdrawn": f"{r['withdrawn']}/{r['automated']} automated decisions withdrawn by a person",
        "protected": "protected type (DA2): stays with a person",
        "floor": "lower levels only by hand in the policy",
        "too_few": f"not enough data: {r['measured']}/{r['window']}",
        "blocked": f"{r['unedited']}/{r['measured']} drafts without edits, but automated decisions were withdrawn",
        "unedited": f"{r['unedited']}/{r['measured']} drafts without edits in the last {r['window']}",
        "below": f"{r['unedited']}/{r['measured']} drafts without edits, below the threshold",
    }
    return texts.get(str(code), "")


def _person_cell(value: Any) -> str:
    return _escape(value) if value else "<small>—</small>"


def _operating_model_body(deps: Deps, token: str, viewer: Any, *, edit: str | None = None) -> str:
    """Operating model (N1, OM3): kto decyduje przy typie, zastępca, termin, właściciel usługi; nieobecności.

    Admin w trybie suity zmienia tu regułę domyślną i reguły typów (`edit` = typ do wypełnienia formularza), z
    historią zmian; plik spod `PDI_OPERATING_MODEL` tylko do odczytu (docelowo Admin Console, AC3). Nieobecność
    zapisuje sama osoba (albo admin za kogoś) — tylko w trybie suity, bo potrzebna jest osoba."""
    path = operating_model.model_path(deps.registry)
    try:
        model = operating_model.load(deps.registry)
    except operating_model.InvalidModel as e:
        return (
            "<h1>Operating model</h1>"
            f'<p class="dd-warn">{_escape(str(e))}</p><p><small>Until the file is fixed nobody can decide items '
            "(<code>pdi-records operating-model check</code>).</small></p>"
        )
    admin = viewer is not None and viewer.admin and operating_model.editable(deps.registry)
    if model is None:
        return (
            "<h1>Operating model</h1>"
            f"<p>No <code>{_escape(path.name)}</code> in the registry: anyone with the editor or admin role decides "
            "every item, deadlines follow OM1 (docs/16-operating-model.md).</p>"
            + (_om_default_form(deps, None) + _om_history(deps) if admin else "")
        )

    def actions(dtype: str) -> str:
        if not admin or dtype == "(default)":
            return ""
        return (
            f'<td><a href="/operating-model?type={_escape(dtype)}">Edit</a> '
            '<form class="dd-inline" method="post" action="/operating-model/rule/remove">'
            f'<input type="hidden" name="type" value="{_escape(dtype)}">{_om_base(model)}'
            '<button type="submit">Remove</button></form></td>'
        )

    rows = "".join(
        f"<tr><td><code>{_escape(r['type'])}</code></td><td>{_escape(r['decider'])}</td>"
        f"<td>{_person_cell(r['deputy'])}{' (also protected)' if r['deputy'] and r['deputy_protected'] else ''}</td>"
        f"<td>{_escape(r['business_days']) + ' working days' if r['business_days'] else '<small>OM1</small>'}</td>"
        f"<td>{_escape(r['service_owner'])}</td>{actions(r['type'])}</tr>"
        for r in operating_model.summary(model)
    )
    after = "yes" if model.get("deputy_after_deadline", True) else "no"
    table = (
        "<table><thead><tr><th>Decision type</th><th>Decider</th><th>Deputy</th><th>Deadline</th>"
        f"<th>Service owner</th>{'<th></th>' if admin else ''}</tr></thead><tbody>{rows}</tbody></table>"
        f"<p><small>The deputy decides during a recorded absence of the decider; after the deadline too: {after}. "
        "Protected decisions only where marked. Service owner <code>may</code>: the owner or deputy of a service the "
        "change touches (service catalog, AN4) may approve; never a protected decision.</small></p>"
    )
    absences = operating_model.Absences(deps.registry.root, now=deps.registry.now)
    listed = "".join(
        f"<li>{_escape(a['person']['name'])}: {_escape(a['from'])} – {_escape(a['to'])}"
        f"{' · ' + _escape(a['note']) if a.get('note') else ''} <small>(recorded by {_escape(a['by']['name'])})</small>"
        + (
            f'<form class="dd-inline" method="post" action="/operating-model/absences/{_escape(a["id"])}/cancel">'
            '<button type="submit">Cancel</button></form>'
            if viewer is not None and (viewer.sub == a["person"]["sub"] or viewer.admin)
            else ""
        )
        + "</li>"
        for a in absences.current()
    )
    section = f"<h2>Absences</h2><ul>{listed or '<li><small>none recorded</small></li>'}</ul>"
    if viewer is not None and viewer.access == "decide":
        options = ""
        if viewer.admin:
            people = {p.sub: p.name for p in deps.people.deciders()}
            people.setdefault(viewer.sub, viewer.name)
            options = (
                '<label>Who <select name="person">'
                + "".join(f'<option value="{_escape(s)}">{_escape(n)}</option>' for s, n in sorted(people.items()))
                + "</select></label> "
            )
        section += (
            '<form method="post" action="/operating-model/absences"><p>'
            f'{options}<label>From <input type="date" name="from" required></label> '
            '<label>To <input type="date" name="to" required></label> '
            f'<input type="text" name="note" maxlength="{operating_model.Absences.MAX_NOTE}" placeholder="Note">'
            ' <button type="submit">Record absence</button></p></form>'
        )
    return (
        "<h1>Operating model</h1>"
        f"<p><small>From <code>{_escape(path.name)}</code>"
        f"{', updated ' + _escape(model['updated_at']) if model.get('updated_at') else ''}. "
        + (
            "An admin changes it here; each change is kept in the history below.</small></p>"
            if admin
            else "Read only here: an admin changes it on this page, or the file where it is managed.</small></p>"
        )
        + table
        + (_om_default_form(deps, model) + _om_type_form(deps, model, edit) if admin else "")
        + section
        + (_om_history(deps) if admin else "")
    )


def _om_rule_from_form(deps: Deps, model: Any, dtype: str | None, one: Callable[[str], str]) -> dict[str, Any]:
    """Pola reguły z formularza; osoby tylko spośród znanych konsoli (decydujący i już wpisani w model)."""
    people = _om_people(deps, model)

    def person(field: str) -> dict[str, str] | None:
        sub = one(field).strip()
        if not sub or sub == "-":
            return None
        if sub not in people:
            raise ValueError(f"{field}: no such person (they sign in here with a deciding role first)")
        return {"name": people[sub], "id": sub}

    days_text = one("business_days").strip()
    if days_text and not days_text.isdigit():
        raise ValueError("the deadline is a number of working days (1–20)")
    days = int(days_text) if days_text else None
    owner = one("service_owner").strip()
    if dtype is None:
        decider = person("decider")
        if decider is None:
            raise ValueError("the default rule needs a decider")
        return {"decider": decider, "deputy": person("deputy"), "deputy_after_deadline": one("after") == "1",
                "deputy_protected": one("protected") == "1", "service_owner": owner or "inform",
                "business_days": days}  # fmt: skip
    rule: dict[str, Any] = {}
    if one("decider").strip():
        rule["decider"] = person("decider")
    if one("deputy").strip():
        rule["deputy"] = person("deputy")  # "-" = typ bez zastępcy
    if one("protected") in ("yes", "no"):
        rule["deputy_protected"] = one("protected") == "yes"
    if owner:
        rule["service_owner"] = owner
    if days is not None:
        rule["business_days"] = days
    return rule


def _om_describe(rule: dict[str, Any]) -> str:
    """Krótki opis reguły do historii zmian."""
    parts = []
    for key, value in rule.items():
        if isinstance(value, dict):
            value = value.get("name")
        parts.append(f"{key.replace('_', ' ')} {'none' if value is None else value}")
    return ", ".join(parts) or "as default"


def _om_base(model: Any) -> str:
    """Wersja pliku, którą widzi osoba (zapis odmawia, gdy plik zmienił się w międzyczasie)."""
    base = "" if model is None else (model.get("updated_at") or "unstamped")
    return f'<input type="hidden" name="base" value="{_escape(base)}">'


def _om_people(deps: Deps, model: Any) -> dict[str, str]:
    """Osoby do wyboru: decydujący, którzy logowali się do konsoli, i osoby już wpisane w model."""
    people = {p.sub: p.name for p in deps.people.deciders()}
    for person in _om_persons(model):
        people.setdefault(person["id"], person["name"])
    return people


def _om_persons(model: Any) -> list[dict[str, str]]:
    if not model:
        return []
    rules = [model, *(model.get("types") or {}).values()]
    return [p for r in rules for p in (r.get("decider"), r.get("deputy")) if isinstance(p, dict)]


def _om_select(name: str, people: dict[str, str], chosen: str, extra: list[tuple[str, str]]) -> str:
    options = [*extra, *sorted(people.items(), key=lambda kv: kv[1])]
    return (
        f'<select name="{name}">'
        + "".join(
            f'<option value="{_escape(v)}"{" selected" if v == chosen else ""}>{_escape(label)}</option>'
            for v, label in options
        )
        + "</select>"
    )


def _om_default_form(deps: Deps, model: Any) -> str:
    m = model or {}
    people = _om_people(deps, model)
    decider = (m.get("decider") or {}).get("id", "")
    deputy = (m.get("deputy") or {}).get("id", "")
    owner = m.get("service_owner", "inform")
    days = m.get("business_days")
    return (
        "<h2>Default rule</h2>"
        '<form method="post" action="/operating-model/rule"><p>'
        + _om_base(model)
        + "<label>Decider "
        + _om_select("decider", people, decider, [] if decider else [("", "— choose —")])
        + "</label> <label>Deputy "
        + _om_select("deputy", people, deputy, [("", "none")])
        + "</label></p><p>"
        + '<label><input type="checkbox" name="after" value="1"'
        + (" checked" if m.get("deputy_after_deadline", True) else "")
        + "> deputy decides after the deadline</label> "
        + '<label><input type="checkbox" name="protected" value="1"'
        + (" checked" if m.get("deputy_protected") else "")
        + "> also protected decisions</label></p><p>"
        + "<label>Service owner "
        + _om_select("service_owner", {}, owner, [("inform", "inform"), ("may", "may")])
        + '</label> <label>Deadline <input type="number" name="business_days" min="1" max="20"'
        + f' value="{_escape(days) if days else ""}" placeholder="OM1"> working days</label> '
        + '<button type="submit">Save default rule</button></p></form>'
    )


def _om_type_form(deps: Deps, model: Any, edit: str | None) -> str:
    """Reguła typu: puste pole = jak w regule domyślnej."""
    own = ((model or {}).get("types") or {}).get(edit or "") or {}
    people = _om_people(deps, model)
    deputy = "" if "deputy" not in own else ((own["deputy"] or {}).get("id") or "-")
    protected = "" if "deputy_protected" not in own else ("yes" if own["deputy_protected"] else "no")
    days = own.get("business_days")
    types = "".join(f'<option value="{_escape(t)}">' for t in operating_model.known_types())
    inherit = [("", "as default")]
    return (
        "<h2>Rule for a decision type</h2>"
        "<p><small>Empty fields follow the default rule. Saving replaces the type's whole rule.</small></p>"
        '<form method="post" action="/operating-model/rule"><p>'
        + _om_base(model)
        + '<label>Type <input type="text" name="type" required list="om-types" maxlength="80"'
        + ' pattern="[a-z][a-z0-9_]*(\\.[a-z0-9_]+)*"'
        + f' value="{_escape(edit or "")}"></label><datalist id="om-types">{types}</datalist> '
        + "<label>Decider "
        + _om_select("decider", people, (own.get("decider") or {}).get("id", ""), inherit)
        + "</label> <label>Deputy "
        + _om_select("deputy", people, deputy, [*inherit, ("-", "none")])
        + "</label></p><p>"
        + "<label>Deputy on protected "
        + _om_select("protected", {}, protected, [*inherit, ("yes", "yes"), ("no", "no")])
        + "</label> <label>Service owner "
        + _om_select(
            "service_owner", {}, own.get("service_owner", ""), [*inherit, ("inform", "inform"), ("may", "may")]
        )
        + '</label> <label>Deadline <input type="number" name="business_days" min="1" max="20"'
        + f' value="{_escape(days) if days else ""}" placeholder="as default"> working days</label> '
        + '<button type="submit">Save type rule</button></p></form>'
    )


def _om_history(deps: Deps) -> str:
    entries = operating_model.history(deps.registry)
    listed = "".join(
        f"<li>{_escape(e.get('at'))} · {_escape((e.get('by') or {}).get('name'))}: {_escape(e.get('what'))}</li>"
        for e in entries
    )
    return f"<h2>Changes</h2><ul>{listed or '<li><small>no changes made here yet</small></li>'}</ul>"


def _h(value: Any) -> str:
    return "—" if value is None else f"{value:.1f} h"


def _share(value: Any) -> str:
    return "—" if value is None else f"{round(100 * value)}%"


def _pin_html(item: dict[str, Any]) -> str:
    """Wersja artefaktu, której dotyczy zgoda (kontrakt 0.21.0): skrót i commit."""
    digest = item.get("artifact_sha256")
    if not digest:
        return ""
    commit = f" · commit {_escape(str(item.get('artifact_commit'))[:12])}" if item.get("artifact_commit") else ""
    return f"<p><small>artifact: {_escape(str(digest)[:12])}{commit}; the approval covers this version</small></p>"


_TESTS_OUTCOME = {"passed": "passed", "failed": "failed", "error": "run error"}
TESTS_SHOWN = 3  # najnowsze wyniki (po jednym na commit) na karcie bramki


def _tests_result_html(r: dict[str, Any], artifact_commit: Any, *, failures_shown: int) -> str:
    """Jeden wynik testów z DI Quality jako dowód: wynik, liczby, commit (wobec artefaktu bramki), środowisko,
    zakres, atrapy, czas, raport, odcisk i do `failures_shown` nieudanych testów. Wszystko z zewnątrz po escapie."""
    counts = r.get("counts") or {}
    subject = r.get("subject") or {}
    outcome = str(r.get("outcome"))
    label = _TESTS_OUTCOME.get(outcome, outcome)
    flaky = di_quality.known_flaky(r)
    numbers = f"{counts.get('passed', 0)}/{counts.get('total', 0)} passed · {counts.get('failed', 0)} failed"
    if flaky:
        numbers += f", {len(flaky)} of them known flaky"
    for key, word in (("skipped", "skipped"), ("errored", "errored")):
        if counts.get(key):
            numbers += f" · {counts[key]} {word}"
    commit = str(subject.get("commit") or "")
    parts = [_escape(numbers), f"commit <code>{_escape(commit[:12])}</code>"]
    for key, word in (("environment", "environment"), ("version", "version")):
        if subject.get(key):
            parts.append(f"{word} {_escape(_sanitize_text(subject[key], limit=100))}")
    if r.get("scope"):
        parts.append(f"scope {_escape(r['scope'])}")
    finished = r.get("finished_at") or r.get("occurred_at")
    if finished:
        parts.append(f"finished {_escape(finished)}")
    who = _tests_started_by(r.get("started_by"))
    if who:
        parts.append(who)
    out = [f"<p>{_pill('ok' if outcome == 'passed' else 'problem', 'tests: ' + label)} {' · '.join(parts)}</p>"]
    if artifact_commit:
        if di_quality.same_commit(commit, artifact_commit):
            out.append("<p><small>the same commit as the artifact of the gate</small></p>")
        else:
            out.append(
                '<p class="dd-err">A different commit than the artifact of the gate '
                f"({_escape(str(artifact_commit)[:12])}): this result is not about the version the gate asks for.</p>"
            )
    mocked = [_escape(_sanitize_text(m, limit=200)) for m in (r.get("mocked") or [])[:50]]
    if mocked:
        out.append(
            f'<p class="dd-err">Mocks instead of: {", ".join(mocked)}. '
            "This result says nothing about these dependencies.</p>"
        )
    failures = [f for f in (r.get("failures") or []) if isinstance(f, dict)]
    if failures:
        rows = "".join(
            f"<li><code>{_escape(_sanitize_text(f.get('test'), limit=300))}</code>"
            + (f" ({_escape(_sanitize_text(f['classification'], limit=50))})" if f.get("classification") else "")
            + _known_flaky_html(f, r.get("report_url"))
            + f" — {_escape(_sanitize_text(f.get('message'), limit=500))}</li>"
            for f in failures[:failures_shown]
        )
        more = len(failures) - failures_shown
        tail = f"<li><small>and {more} more in the report</small></li>" if more > 0 else ""
        out.append(f"<ul>{rows}{tail}</ul>")
    tail_parts = []
    if r.get("fingerprint"):
        tail_parts.append(f"fingerprint <code>{_escape(r['fingerprint'])}</code>")
    report = r.get("report_url")
    if isinstance(report, str) and report.startswith("https://"):
        tail_parts.append(f'<a href="{_escape(report)}" target="_blank" rel="noopener noreferrer">report</a>')
    tail_parts.append(f"run {_escape(r.get('execution_id'))}")
    out.append(f"<p><small>{' · '.join(tail_parts)}</small></p>")
    return f'<div class="dd-tests">{"".join(out)}</div>'


def _known_flaky_html(failure: dict[str, Any], report_url: Any) -> str:
    """DV8 (decyzja 6): „Known flaky” przy porażce z `flaky: true`, z odnośnikiem do strony przypadku w DI Quality,
    gdy `report_url` jest stroną przebiegu DI Quality; bez pola nic (nie wiadomo, nie „stabilny”)."""
    if failure.get("flaky") is not True:
        return ""
    url = di_quality.test_case_url(report_url, failure.get("test"))
    link = (
        f' <a href="{_escape(url)}" target="_blank" rel="noopener noreferrer">history in DI Quality</a>' if url else ""
    )
    return f" {_pill('waiting', 'Known flaky')}{link}"


_STARTED_BY_KIND = {"automation": " (automation)", "agent": " (agent)"}


def _tests_started_by(actor: Any) -> str:
    """„uruchomił: <osoba>” z `started_by` (kontrakt 0.35.0; DI Quality po `qa login`), po escapie; bez pola nic."""
    if not isinstance(actor, dict) or not actor.get("name"):
        return ""
    name = _escape(_sanitize_text(actor["name"], limit=100))
    return f"started by: {name}{_STARTED_BY_KIND.get(str(actor.get('kind')), '')}"


def _tests_section(results: list[dict[str, Any]], artifact_commit: Any, *, shown: int, failures_shown: int) -> str:
    if not results:
        return ""
    note = (
        "<p><small>Test results from DI Quality are evidence to read; they do not change the gate's state.</small></p>"
    )
    if any(di_quality.known_flaky(r) for r in results[:shown]):
        note += (
            "<p><small>Known flaky: DI Quality saw this test both fail and pass on one commit in one environment "
            "before. The failure may still be real; the gate asks the same.</small></p>"
        )
    body = "".join(_tests_result_html(r, artifact_commit, failures_shown=failures_shown) for r in results[:shown])
    if artifact_commit and not any(di_quality.same_commit((r.get("subject") or {}).get("commit"), artifact_commit)
                                   for r in results):  # fmt: skip
        note += (
            '<p class="dd-err">No test result for the commit of the artifact of the gate '
            f"({_escape(str(artifact_commit)[:12])}): the results below are about other commits.</p>"
        )
    return note + body


def _owners_html(deps: Deps, change: Any) -> str:
    """Właściciele usług zmiany z katalogu (AN4): informacja przy bramce i na śladzie zmiany. Bez katalogu nic;
    z katalogiem, który nie wskazuje właściciela, krótki powód. Nazwy osób z pliku organizacji, po escapie."""
    if not change:
        return ""
    found = service_catalog.owners_of_change(deps.registry, str(change))
    if found.get("missing") == "organizacja nie ma katalogu usług":
        return ""
    if not found["services"]:
        return f'<p class="dd-owners"><small>Service owner: unknown ({_escape(found["missing"])}).</small></p>'
    lines = [_sanitize_text(service_catalog.owner_line(r), limit=300) for r in found["services"][:10]]
    rows = "".join(f"<li>{_escape(line)}</li>" for line in lines)
    return (
        f'<div class="dd-owners"><p>Service owner (service catalog):</p><ul>{rows}</ul>'
        f"<p><small>{_escape(service_catalog.NOTE)}</small></p></div>"
    )


def _item_tests_html(deps: Deps, item: dict[str, Any]) -> str:
    """Wyniki testów zmiany przy bramce w skrzynce (najnowszy na commit), wobec `artifact_commit` bramki."""
    if item.get("kind") != "gate" or not item.get("change"):
        return ""
    try:
        state = deps.changes.load(str(item["change"]))
    except (LookupError, ValueError):
        state = {}
    results = deps.test_results.latest_per_commit(str(item["change"]), di_quality.change_items(state))
    return _tests_section(results, item.get("artifact_commit"), shown=TESTS_SHOWN, failures_shown=5)


def _choice_html(deps: Deps, change: Any) -> str:
    """Ostrzeżenie, gdy „Choice” w `plan.md` zmiany wybiera opcję, którą odrzuciła decyzja zmiany w mocy (tf#493:
    dziennik w repo nie trzyma odrzuconych opcji, rejestr pdi tak). Bez klonu, planu, wiersza „Choice” albo konfliktu
    nic. Tylko informacja: bramka i decyzje bez zmian. Nazwy opcji i treść decyzji po escapie."""
    if not change or deps.files is None:
        return ""
    try:
        text = _read_artifact(deps, str(change), "plan.md").decode("utf-8", "replace")
    except Refused:
        return ""
    choice = plan_choice.plan_choice(text)
    if choice is None:
        return ""
    found = plan_choice.conflicts(choice, deps.registry.decisions(), str(change))
    if not found:
        return ""
    rows = "".join(
        f"<li><code>{_escape(c.decision)}</code> “{_escape(_sanitize_text(c.statement, limit=200))}” rejected "
        f"“{_escape(_sanitize_text(c.rejected, limit=200))}”</li>"
        for c in found[:10]
    )
    return (
        f'<div class="dd-err"><p>The plan chooses option {_escape(choice.label)} '
        f"“{_escape(_sanitize_text(choice.name, limit=200))}”, which a decision of this change rejected:</p>"
        f"<ul>{rows}</ul>"
        "<p><small>The choice in plan.md (Options considered) contradicts a decision in force: change the choice or "
        "propose superseding the decision with a new reason. Options are compared by name, so check that it is the "
        "same option.</small></p>"
        "</div>"
    )


def _change_tests_html(deps: Deps, change: str, state: dict[str, Any]) -> str:
    """Sekcja „Testy” na stronie śladu zmiany: najnowszy wynik na commit i liczba wszystkich przebiegów."""
    items = di_quality.change_items(state)
    latest = deps.test_results.latest_per_commit(change, items)
    if not latest:
        return ""
    total = len(deps.test_results.for_change(change, items))
    gates = [i for i in deps.inbox.items(status="open") if i.get("change") == change and i.get("artifact_commit")]
    artifact_commit = gates[-1]["artifact_commit"] if gates else None
    section = _tests_section(latest, artifact_commit, shown=len(latest), failures_shown=20)
    return f"<h2>Tests (DI Quality)</h2>{section}<p><small>runs in the history: {total}</small></p>"


_RISK_LABEL = {"low": "low", "medium": "medium", "high": "high"}
_RISK_PILL = {"low": "neutral", "medium": "waiting", "high": "problem"}


def _risk_html(item: dict[str, Any]) -> str:
    """Doradcza ocena ryzyka zmiany (DV2) na karcie pozycji: poziom i do 10 pozycji z plikiem i powodem."""
    risk = item.get("risk")
    if not isinstance(risk, dict) or risk.get("level") not in _RISK_LABEL:
        return ""
    rows = "".join(
        f"<li><code>{_escape(i.get('file') or '—')}</code> — {_escape(i.get('reason'))}</li>"
        for i in (risk.get("items") or [])[:10]
        if isinstance(i, dict)
    )
    return (
        f"<p>{_pill(_RISK_PILL[risk['level']], 'risk: ' + _RISK_LABEL[risk['level']])} "
        "<small>advisory assessment (tf risk); the gates stay as they are</small></p>"
        + (f"<ul>{rows}</ul>" if rows else "")
    )


def _policy_pass_html(item: dict[str, Any]) -> str:
    """DV2 część 2, krok 4: przejście włączonej reguły po oknie weta — czeka, przeszło, zatrzymane albo odwołane."""
    passed, veto, plan = item.get("policy_passed"), item.get("policy_veto"), item.get("policy_pass")
    if isinstance(passed, dict):
        return (
            f"<p>{_pill('ok', 'passed by gate policy')} <small>Rule <code>{_escape(passed.get('rule'))}</code> "
            f"approved this gate when its veto window ended ({_escape(_stamp(passed.get('veto_until')))}); "
            "nobody stopped it. The decision has <code>authority: policy</code>.</small></p>"
        )
    if isinstance(veto, dict):
        return (
            f"<p>{_pill('waiting', 'veto')} <small>A person stopped rule <code>{_escape(veto.get('rule'))}</code> "
            "in its veto window. The rule no longer passes this gate in this repository until a person resumes it "
            "(<code>pdi-records gate-policy propose-resume RULE</code>).</small></p>"
        )
    if not isinstance(plan, dict):
        return ""
    if isinstance(plan.get("dropped"), dict):
        return (
            f"<p>{_pill('neutral', 'stays with a person')} <small>Rule <code>{_escape(plan.get('rule'))}</code> was "
            f"going to pass this gate, but at the end of the veto window: {_escape(plan['dropped'].get('reason'))}."
            "</small></p>"
        )
    if item.get("status") != "open":
        return ""
    return (
        f"<p>{_pill('progress', 'passes by gate policy')} <small>Rule <code>{_escape(plan.get('rule'))}</code> "
        f"approves this gate at {_escape(_stamp(plan.get('veto_until')))} (veto window "
        f"{_escape(plan.get('veto_window'))}) unless you decide first. Approving decides it now; requesting "
        "changes or rejecting is a veto and suspends the rule for this gate and repository.</small></p>"
    )


def _policy_shadow_html(item: dict[str, Any]) -> str:
    """DV2 część 2: przejście włączonej reguły (krok 4) i werdykt każdej reguły przy prośbie (krok 3)."""
    shadow = item.get("policy_shadow")
    if not isinstance(shadow, dict):
        return _policy_pass_html(item)
    if shadow.get("error"):
        return (
            "<p><small>Gate policy: the file was invalid when the request came, so no rule was checked "
            "(<code>pdi-records gate-policy check</code>).</small></p>"
        )
    plan = _policy_pass_html(item)
    rows = []
    for r in shadow.get("rules") or []:
        if not isinstance(r, dict):
            continue
        mode = "shadow" if r.get("mode") == "shadow" else "on"
        if r.get("verdict") == gate_policy.PASS:
            verdict = f"{_pill('ok', 'would pass')} after a veto window of {_escape(r.get('veto_window'))}"
        else:
            verdict = _pill("neutral", "keeps it with a person")
        rows.append(f"<li><code>{_escape(r.get('rule'))}</code> ({_escape(mode)}): {verdict}</li>")
    if not rows:
        return plan
    return plan + (
        "<p><small>Gate policy: what each rule says about this request. A rule in shadow only records it; a rule "
        "that is on lets the gate pass after its veto window.</small></p>"
        f"<ul>{''.join(rows)}</ul>"
    )


def _gate_policy_item_html(item: dict[str, Any]) -> str:
    """Propozycja zmiany polityki bramek: reguły po zmianie i plik, który zapisze decyzja (`policy.gates`)."""
    if item.get("kind") != gate_policy.KIND or not isinstance(item.get("policy"), dict):
        return ""
    rows = []
    for rule in item["policy"].get("rules") or []:
        mode = "on" if rule.get("mode") == "active" or rule.get("id") == item.get("rule") else "shadow"
        repos = ", ".join(rule.get("when", {}).get("repos") or []) or "any"
        rows.append(
            f"<tr><td><code>{_escape(rule.get('id'))}</code></td><td>{_escape(', '.join(rule.get('gates') or []))}"
            f"</td><td>{_escape(', '.join(rule.get('when', {}).get('levels') or []))}</td><td>{_escape(repos)}</td>"
            f"<td>{_escape(rule.get('veto_window'))}</td><td>{_escape(mode)}</td></tr>"
        )
    body = "".join(rows) or "<tr><td colspan=6><small>no rules: every gate goes to a person</small></td></tr>"
    text = yaml.safe_dump(item["policy"], sort_keys=False, allow_unicode=True)
    if item.get("action") == "resume":
        why = "".join(
            f"<li>{_escape(s.get('gate'))} in {_escape(s.get('repo') or 'any repository')}: "
            f"{'a veto' if s.get('reason') == 'veto' else 'an agent should have asked'} at "
            f"{_escape(s.get('change'))}, {_escape(_stamp(s.get('at')))}</li>"
            for s in item.get("suspensions") or []
        )
        return (
            f"<p><small>Approving resumes rule <code>{_escape(item.get('rule'))}</code> (decision type "
            "<code>policy.gates</code>, always a person): it may pass gates again, and its fuses count from this "
            "decision. The policy file does not change.</small></p>"
            f"<p><small>Suspended because of:</small></p><ul>{why}</ul>"
        )
    action = "turns one rule on" if item.get("action") == "activate" else "replaces the policy file"
    return (
        f"<p><small>Approving {action} (decision type <code>policy.gates</code>, always a person). A rule that is "
        "on lets B1, B2 or design-review pass after its veto window unless a person stops it; a rule in shadow "
        "only records what it would do.</small></p>"
        "<table><thead><tr><th>Rule</th><th>Gates</th><th>Risk</th><th>Repositories</th><th>Veto window</th>"
        f"<th>Mode</th></tr></thead><tbody>{body}</tbody></table>"
        f"<details><summary>The file after approval</summary><pre>{_escape(text)}</pre></details>"
    )


def _gate_policy_html(deps: Deps, items: Sequence[dict[str, Any]]) -> str:
    """DV2 część 2: reguły polityki bramek, pomiar w cieniu (decyzja 5) i działanie reguł włączonych (krok 4)."""
    r = gate_policy.report(deps.registry, list(items), run_review.RunReviewStore(deps.registry).all())
    intro = (
        "<h2>Gate policy</h2>"
        f"<p><small>Rules in <code>{_escape(r['file'])}</code> that may let B1, B2 or design-review pass after a "
        "veto window; B3, approve-for-implementation, B4 and B5 always wait for a person. A rule is changed and "
        "turned on only by a person's decision (<code>policy.gates</code>). A rule in shadow records what it would do "
        "at each request; a rule that is on approves the gate when its veto window ends, unless a person decides "
        "first. A veto, or a run review note that an agent should have asked, suspends the rule for that gate and "
        "repository until a person resumes it. pdi proposes turning a rule on when the latest "
        f"{r['window']} decided gates it would have passed were at least {_share(r['min_share'])} approved and none "
        "rejected.</small></p>"
    )
    if r.get("error"):
        return intro + f"<p>{_pill('problem', 'invalid')} <small>{_escape(r['error'])}</small></p>"
    if r["version"] is None:
        return intro + (
            "<p><small>No policy yet: every gate goes to a person. Propose one with "
            "<code>pdi-records gate-policy propose FILE</code>.</small></p>"
        )
    rows = []
    for row in r["rules"]:
        if row["mode"] == "active" and row["suspensions"]:
            state = _pill("waiting", f"on, suspended ×{len(row['suspensions'])}")
        elif row["mode"] == "active":
            state = _pill("ok", "on")
        elif row["ready_to_activate"]:
            state = _pill("waiting", "ready to turn on")
        else:
            state = _pill("neutral", "shadow")
        decided = (
            f"{row['measured']}: {row['approved']} approved, {row['changes_requested']} changes requested, "
            f"{row['rejected']} rejected"
            if row["measured"]
            else "—"
        )
        rows.append(
            f"<tr><td><code>{_escape(row['id'])}</code></td><td>{_escape(', '.join(row['gates']))}</td>"
            f"<td>{_escape(', '.join(row['levels']))}</td><td>{row['shadow_passes']}</td>"
            f"<td>{_escape(decided)}</td><td>{row['open']}</td><td>{row['passed']}</td><td>{row['vetoed']}</td>"
            f"<td>{len(row['pending'])}</td><td>{state}</td></tr>"
        )
    body = "".join(rows) or "<tr><td colspan=10><small>no rules: every gate goes to a person</small></td></tr>"
    return (
        intro + f"<p><small>Version <code>{_escape(r['version'][:12])}</code>, decision {_escape(r['decision'])}, "
        f"{_escape(_stamp(r['updated_at']))}.</small></p>"
        "<table><thead><tr><th>Rule</th><th>Gates</th><th>Risk</th><th>Would pass</th><th>Decided (latest)</th>"
        "<th>Open</th><th>Passed by policy</th><th>Vetoed</th><th>In veto window</th>"
        f"<th>State</th></tr></thead><tbody>{body}</tbody></table>"
    )


_STAGE_LABEL = {
    "new": "new",
    "reminder": "reminder",
    "due_today": "due today",
    "overdue": "overdue",
    "paused": "paused",
    "review": "needs review",
}


def _stamped_cell(row: dict[str, Any]) -> str:
    """AN8: zatwierdzenia szybsze niż czytanie wśród zmierzonych w oknie bramki; przy chronionej B5 ostrzeżenie."""
    if not row["measured_approvals"]:
        return "—"
    text = f"{row['stamped']} of {row['measured_approvals']}"
    if row["stamped_share"] is None:
        return _escape(text) + " <small>(too few to judge)</small>"
    cell = _escape(f"{text} ({_share(row['stamped_share'])})")
    if row["recommendation"].get("warning"):
        cell = f"{_pill('waiting', 'warning')} {cell} <small>protected gate: never simplified automatically</small>"
    return cell


_RISK_LEVEL_TEXT = {"low": "low", "medium": "medium", "high": "high", "none": "no assessment"}


def _risk_outcomes_html(items: Sequence[dict[str, Any]]) -> str:
    """DV2 część 2, krok 1: ryzyko zmiany a wynik bramki — wiersz na bramkę i poziom, potem miesiące. Dane do
    decyzji o polityce bramek; nic tu nie zmienia, przez które bramki przechodzi zmiana."""
    r = risk_outcomes.report(items)
    rows = []
    for g in r["gates"]:
        for row in g["rows"]:
            stopped = row["changes_requested"] + row["rejected"]
            stopped_cell = (
                f"{stopped} ({_share(row['stopped_share'])}): {row['changes_requested']} changes requested, "
                f"{row['rejected']} rejected"
                if row["decided"]
                else "—"
            )
            if not g["in_policy_scope"]:
                rule = "always a person"
            elif row["meets_lower_when"]:
                rule = _pill("ok", "thresholds met")
            else:
                rule = "not yet"
            top = sorted(row["categories"].items(), key=lambda kv: (-kv[1], kv[0]))[:3]
            cats = ", ".join(f"{_escape(c)} ({n})" for c, n in top) or "—"
            level = _RISK_LEVEL_TEXT[row["level"]]
            risk = _pill(_RISK_PILL[row["level"]], level) if row["level"] in _RISK_PILL else _escape(level)
            rows.append(
                f"<tr><td>{_escape(g['gate'])}</td><td>{risk}</td><td>{row['decided']}</td>"
                f"<td>{row['approved']}</td>"
                f"<td>{_escape(stopped_cell)}</td>"
                f"<td>{row['stamped']} of {row['measured_approvals']}</td><td>{row['open']}</td>"
                f"<td>{cats}</td><td>{rule}</td></tr>"
            )
    body = "".join(rows) or "<tr><td colspan=9><small>no gate items in the inbox yet</small></td></tr>"
    months = "".join(
        f"<tr><td>{_escape(m['month'])}</td>"
        + "".join(f"<td>{m[lv]['decided']} / {m[lv]['stopped']}</td>" for lv in risk_outcomes.LEVELS)
        + "</tr>"
        for m in r["months"]
    )
    since = f"Risk assessments since {_escape(r['since'][:10])}." if r["since"] else "No risk assessments yet."
    month_table = (
        "<table><thead><tr><th>Month</th>"
        + "".join(f"<th>{_escape(_RISK_LEVEL_TEXT[lv])}</th>" for lv in risk_outcomes.LEVELS)
        + f"</tr></thead><tbody>{months}</tbody></table>"
        if months
        else ""
    )
    return (
        "<h2>Risk and gate outcome</h2>"
        f"<p><small>{since} Per gate and the change's risk level from the factory (<code>tf risk</code>): decisions, "
        "how many stopped the change (changes requested or rejected) and approvals faster than reading. "
        "“Thresholds met” means the latest "
        f"{r['window']} decisions at that gate and level were at least {_share(r['min_share'])} approved and none "
        "rejected, the bar a rule must pass before a person may turn it on (DV2). Data for the decision, not a rule: "
        "every change still passes every gate. Per gate, never per person.</small></p>"
        "<table><thead><tr><th>Gate</th><th>Risk</th><th>Decisions</th><th>Approved</th><th>Stopped</th>"
        "<th>Too fast to read</th><th>Open</th><th>Top categories</th>"
        f"<th>Rule</th></tr></thead><tbody>{body}</tbody></table>"
        f"{month_table}"
    )


def _flow_body(deps: Deps, token: str, now: datetime) -> str:
    """DV4: gdzie zmiana czeka — otwarte bramki od najdłużej czekającej, bramki, rodzaje pozycji, czekanie i praca."""
    states = deps.changes.all(status=None)
    all_items = deps.inbox.items(status=None)
    r = delays.report(states, all_items, now=now)
    gate_report = process.report(states, now=now)
    stopped = {p["gate"]: f"{p['stopped']} of {p['measured']}" for p in gate_report}
    stamped = {p["gate"]: _stamped_cell(p) for p in gate_report}
    t = _escape(token)
    waiting_rows = (
        "".join(
            f'<tr><td><a href="/trace/{_escape(w["change"])}?t={t}">{_escape(w["change"])}</a></td>'
            f"<td>{_escape(w['gate'])}</td><td>{_escape(w['since'])}</td><td>{_h(w['hours'])}</td>"
            f"<td>{_escape(_STAGE_LABEL.get(w['stage'] or '', '—'))}</td>"
            f"<td>{_escape(_RISK_LABEL.get(w.get('risk') or '', '—'))}</td></tr>"
            for w in r["waiting"]
        )
        or "<tr><td colspan=6><small>nothing waits for a decision</small></td></tr>"
    )
    gate_rows = (
        "".join(
            f"<tr><td>{_escape(g['gate'])}</td><td>{g['decided']}</td><td>{_h(g['median_hours'])}</td>"
            f"<td>{_h(g['p90_hours'])}</td><td>{_h(g['max_hours'])}</td>"
            f"<td>{_escape(stopped.get(g['gate'], '—'))}</td><td>{stamped.get(g['gate'], '—')}</td>"
            f"<td>{g['open']}</td></tr>"
            for g in r["gates"]
        )
        or "<tr><td colspan=8><small>no gates in the history of the changes</small></td></tr>"
    )
    kind_rows = (
        "".join(
            f"<tr><td>{_escape(k['kind'])}</td><td>{k['decided']}</td><td>{_h(k['median_hours'])}</td>"
            f"<td>{_h(k['p90_hours'])}</td><td>{k['open']}</td></tr>"
            for k in r["items"]
        )
        or "<tr><td colspan=5><small>the inbox is empty</small></td></tr>"
    )
    change_rows = (
        "".join(
            f"<tr><td>{_escape(c['change'])}</td><td>{_h(c['waiting_hours'])}</td><td>{_h(c['working_hours'])}</td>"
            f"<td>{_share(c['waiting_share'])}</td></tr>"
            for c in r["changes"]
        )
        or "<tr><td colspan=4><small>no changes</small></td></tr>"
    )
    q = deps.inbox.flow_quality()
    dash = "—"
    quality_rows = "".join(
        f"<tr><td>{_escape(w['week'])}{' (current)' if w['current'] else ''}</td><td>{w['requested']}</td>"
        f"<td>{w['decided']}</td><td>{_h(w['median_wait_hours'])}</td><td>{w['queue_end']}</td>"
        f"<td>{dash if w['deployments'] is None else w['deployments']}</td>"
        f"<td>{dash if w['failed'] is None else w['failed'] + w['rollbacks']}</td>"
        f"<td>{_share(w['cfr']) if w['cfr'] is not None else dash}</td><td>{w['new_problems']}</td>"
        f"<td>{_incidents_cell(w['incidents'], w['incidents_after_prod_deployment'])}</td></tr>"
        for w in q["weeks"]
    )
    quality_note = (
        f"<p><small>No data from ShipScope: {_escape(q['shipscope']['error'])}</small></p>"
        if q["shipscope"]["error"]
        else ""
    )
    signal = (
        f"<p><strong>{_escape(q['signal']['week'])}:</strong> {_escape(q['signal']['text'])}</p>" if q["signal"] else ""
    )
    return (
        "<h1>Flow</h1>"
        "<p><small>Clock hours from a gate request to its decision (DV4); waiting is the time with a gate open, work "
        "is the rest of the change's time until release or until now.</small></p>"
        "<h2>Where changes wait</h2>"
        "<table><thead><tr><th>Change</th><th>Gate</th><th>Since</th><th>Waiting</th><th>Deadline</th><th>Risk</th></tr></thead>"
        f"<tbody>{waiting_rows}</tbody></table>"
        "<h2>Gates</h2>"
        "<p><small>“Too fast to read” counts approvals recorded sooner after the decision form was first shown than "
        f"reading the gate's artifact takes (at least {process.MIN_READ_SECONDS} s, or one second per "
        f"{process.WORDS_PER_SECOND} words), among the measured approvals in the gate's window; a share shows from "
        f"{process.MIN_MEASURED_APPROVALS} of them (AN8). Per gate, never per person.</small></p>"
        "<table><thead><tr><th>Gate</th><th>Decisions</th><th>Median</th><th>p90</th><th>Longest</th><th>Stopped</th>"
        "<th>Too fast to read</th><th>Open</th></tr>"
        f"</thead><tbody>{gate_rows}</tbody></table>"
        f"{_risk_outcomes_html(all_items)}"
        f"{_gate_policy_html(deps, all_items)}"
        "<h2>Inbox</h2>"
        "<table><thead><tr><th>Kind</th><th>Decisions</th><th>Median to decision</th><th>p90</th>"
        "<th>Open</th></tr></thead>"
        f"<tbody>{kind_rows}</tbody></table>"
        "<h2>Queue and quality</h2>"
        "<p><small>Week by week (ISO, UTC): gates in pdi next to PROD deployments from ShipScope and new reports. "
        "PROD deployments are the successful ones; CFR = (failed + rollbacks) / (successful + failed). Measures of "
        "the system, not of people; a growing queue with a growing CFR suggests that review may not keep up (G7). "
        "Incidents opened in the week stand next to CFR and do not change it; “after PROD” counts those linked to a "
        "deployment on prod.</small></p>"
        f"{signal}{quality_note}"
        "<table><thead><tr><th>Week</th><th>Requests</th><th>Decisions</th><th>Median wait</th>"
        "<th>Queue at the end</th><th>PROD deployments</th><th>Failed + rollbacks</th><th>CFR</th>"
        "<th>New PRB</th><th>Incidents</th>"
        f"</tr></thead><tbody>{quality_rows}</tbody></table>"
        f"{_regression_queue_html(deps, token, now)}"
        "<h2>Changes</h2>"
        "<table><thead><tr><th>Change</th><th>waiting</th><th>work</th><th>share waiting</th></tr></thead>"
        f"<tbody>{change_rows}</tbody></table>"
    )


def _regression_queue_html(deps: Deps, token: str, now: datetime) -> str:
    """DV8 (decyzja 7): pod „Queue and quality” rozwiązane sev1–sev2 bez testu regresji dłużej niż
    `REGRESSION_GRACE_DAYS` dni, z odnośnikami do stron incydentów; bez takich nic."""
    summary = di_quality.regression_summary(deps.inbox.incidents.all(), deps.test_results.all(), now=now)
    if not summary["overdue"]:
        return ""
    t = _escape(token)
    links = ", ".join(f'<a href="/incidents/{_escape(i)}?t={t}">{_escape(i)}</a>' for i in summary["overdue"])
    return (
        f"<p>{_pill('waiting', 'No regression test yet')} sev1–sev2 incidents resolved more than "
        f"{di_quality.REGRESSION_GRACE_DAYS} days ago without a passing test tagged <code>@INC-n</code>: {links}. "
        f"<small>{summary['covered']} of {summary['required']} resolved sev1–sev2 incidents have one.</small></p>"
    )


def _incidents_cell(opened: int, after_prod: int) -> str:
    """Komórka „Incidents” tabeli „Queue and quality”: liczba otwartych w tygodniu, a obok, ile po wdrożeniu na PROD."""
    return f"{opened}, {after_prod} after PROD" if after_prod else str(opened)


def _value_body(deps: Deps, token: str, params: Mapping[str, str], *, decides: bool) -> str:
    """AN3: strona „Value” — miary M1–M9 ośmiu tygodni obok ostatniego baseline'u (organizacji albo projektu)."""
    project = value_views.project_of(params.get("project", ""))
    measured = deps.inbox.value_report(project)
    baseline = value_store.latest(deps.registry.root, project)
    open_item = next(
        (i for i in deps.inbox.items() if i["kind"] == "value" and i.get("project") == project),
        None,
    )
    today = deps.registry.now().date().isoformat()
    return value_views.page_html(measured, baseline, open_item, decides=decides, token=token, today=today)


# --- pliki artefaktów i diff ---


def _artifact_bytes(deps: Deps, item: dict[str, Any]) -> bytes | None:
    """Bieżąca treść artefaktu bramki (`artifact` pozycji) albo None, gdy nie da się jej przeczytać."""
    artifact = str(item.get("artifact") or "")
    if not artifact or not item.get("change") or deps.files is None:
        return None
    try:
        return _read_artifact(deps, str(item["change"]), artifact.rsplit("/", 1)[-1])
    except Refused:
        return None


def _artifact_changed(deps: Deps, item: dict[str, Any], *, current: bytes | None = None) -> str | None:
    """Komunikat, gdy artefakt bramki zmienił się po wysłaniu prośby (kontrakt 0.21.0: `artifact_sha256`); None, gdy
    jest ten sam albo nie da się tego sprawdzić (brak skrótu, klonu albo pliku). Końce linii jako LF, jak liczy tf.
    `current`: treść już przeczytana przez wołającego (bez drugiego odczytu z GitHuba)."""
    expected = item.get("artifact_sha256")
    artifact = str(item.get("artifact") or "")
    if not expected or not item.get("change") or deps.files is None:
        return None
    name = artifact.rsplit("/", 1)[-1]
    if current is None:
        current = _artifact_bytes(deps, item)
    if current is None:
        return None
    digest = hashlib.sha256(current.replace(b"\r\n", b"\n")).hexdigest()
    if digest == expected:
        return None
    return (
        f"Artifact {name} changed after the request was sent (digest {str(expected)[:12]} → {digest[:12]}): an "
        "approval would cover a different version than the one asked about. Request the gate again for the current "
        "version."
    )


def _read_artifact(deps: Deps, change: str, name: str) -> bytes:
    """Treść artefaktu z gałęzi fazy zmiany (klon albo GitHub), po białej liście; bez symlinków, binariów i za dużych
    plików."""
    if name not in ALLOWED_ARTIFACTS:
        raise Refused(f"file {name!r} is not on the allowlist")
    if _SECRETISH.search(name):
        raise Refused(f"file {name!r} looks like a secret")
    if not re.match(r"^CHG-[0-9]+$", change):
        raise Refused(f"change key {change!r} is invalid")
    found = _find_artifacts(deps, change).get(name)
    if found is None:
        raise Refused("the file is on none of the change's branches")
    _, mode, blob = found
    if mode == "120000":
        raise Refused("symlink refused")
    if mode not in ("100644", "100755"):
        raise Refused("not a regular file")
    if deps.files is None:  # pragma: no cover — _find_artifacts zwraca {} bez źródła plików
        raise Refused("no access to the change's files")
    size = deps.files.size(blob)
    if size is None:
        raise Refused("the file cannot be read")
    if size > FILE_SIZE_LIMIT:
        raise Refused(f"file too large: {size} > {FILE_SIZE_LIMIT}")
    data = deps.files.blob(blob)
    if data is None:
        raise Refused("the file cannot be read")
    if len(data) > FILE_SIZE_LIMIT:
        raise Refused(f"file too large: {len(data)} > {FILE_SIZE_LIMIT}")
    if b"\x00" in data[:BINARY_PEEK]:
        raise Refused("the file looks binary")
    return data


def _diff_of_current_cut(state: dict[str, Any], files: change_files.ChangeFiles) -> str:
    """`git diff base..head` bieżącego cięcia; bez cięcia — pusty tekst."""
    dispatch = state.get("dispatch") or {}
    cuts = dispatch.get("cuts") or []
    ref = dispatch.get("ref") or "main"
    if not cuts:
        return "(no current cut to show)"
    branch = cuts[0].get("branch") if isinstance(cuts[0], dict) else None
    if not branch:
        return "(the current cut has no branch name)"
    return files.diff(str(ref), str(branch))[:FILE_SIZE_LIMIT]


# --- SSE ---


def _sse_line(data: Any, *, event: str | None = None) -> bytes:
    text = ""
    if event:
        text += f"event: {event}\n"
    text += f"data: {json.dumps(data, ensure_ascii=False)}\n\n"
    return text.encode("utf-8")


# --- serwer ---


class ThreadedHTTPServer(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_server(
    deps: Deps,
    *,
    token: str,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    clock: Callable[[], datetime] = _utc_now,
    suite: suite_login.SuiteLogin | None = None,
    public_url: str | None = None,
    suite_home: str | None = None,
    apps: suite_apps.SuiteApps | None = None,
    organizations: Organizations | None = None,
    permissions: agent_permissions.SuiteAgentPermissions | None = None,
) -> ThreadedHTTPServer:
    """Serwer HTTP konsoli; `port=0` wybiera wolny port (do testów).

    Z `suite` (logowanie przez tożsamość suity, docs/plan-konsola-tozsamosc.md) strony wymagają sesji z logowania,
    a `token` w adresie niczego nie otwiera; decyzja zapisuje osobę z sesji w `decided_by`, a decydować może tylko
    rola `editor` albo `admin` klienta `di-decision`.

    Z `public_url` (konsola jako usługa, tylko z `suite`) adres powrotu, `Origin`/`Referer` i `Host` są tym adresem,
    a ciasteczka mają `Secure`.

    Z `suite_home` (`PDI_SUITE_HOME_URL`, tylko z `suite`) pasek górny ma przełącznik aplikacji, a sekcja Connected
    admina link „Manage ›”; w trybie lokalnym adres jest pomijany, bo nie ma tam suity. Z `apps` (lista aplikacji
    z usługi tożsamości, tylko z `suite_home`) przełącznik otwiera menu aplikacji osoby zamiast prowadzić do suity.
    Z `permissions` (macierz uprawnień agentów z usługi tożsamości, AN16, tylko z `suite`) dziennik agentów oznacza
    działania powyżej poziomu agenta.

    Z `organizations` (wielodostępność, docs/plan-wielodostepnosc.md, decyzja 3; tylko z `suite`) każde żądanie
    pracuje na danych organizacji bieżącej sesji. Gdy instalacja ma rejestry innych organizacji, przełącznik
    `POST /organization` zmienia organizację bieżącą, każdy formularz niesie organizację swojej strony (inna daje 409),
    a `?org=` w adresie strony tylko sprawdza organizację: inna z sesji daje przycisk przełączenia, obca 404."""
    if public_url is not None and suite is None:
        raise ValueError("publiczny adres konsoli tylko z logowaniem przez suitę")
    if suite is not None:
        token = SUITE_LINK_TOKEN
    # AN8: klucz podpisu pola `shown` z sekretu, którego osoby nie znają w suicie (sekret klienta), lokalnie z tokenu.
    secret = getattr(getattr(suite, "config", None), "client_secret", "") if suite is not None else token
    orgs = (
        organizations
        if organizations is not None and suite is not None
        else Organizations(deps, default_alias=suite.config.organization if suite is not None else "")
    )
    if secret:
        orgs.default.shown_key = reading.key_from(secret)
    shared = suite is not None and orgs.shared
    default_deps = orgs.default
    cookie_attrs = "HttpOnly; SameSite=Lax" + ("; Secure" if public_url else "")
    suite_organization = suite.config.organization if suite is not None else ""
    public_host = urlsplit(public_url).netloc if public_url else None

    def _csp() -> str:
        # Bez skryptu i bez stylu w treści strony: arkusz, czcionka i znak tylko spod /assets/ (D2).
        return (
            "default-src 'none'; style-src 'self'; font-src 'self'; img-src 'self'; "
            "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
        )

    class Handler(BaseHTTPRequestHandler):
        session: suite_login.Session | None = None
        deps: Deps = default_deps  # źródła danych organizacji bieżącej sesji (domyślnej bez sesji)
        token_ok = False  # tryb lokalny: żądanie niosło poprawny token (w adresie albo w polu formularza)

        def _chrome(self) -> Chrome | None:
            """Powłoka dla osoby, która weszła (sesja suity albo token); dla pozostałych strona bez menu."""
            if suite is not None and self.session is None:
                return None
            if suite is None and not self.token_ok:
                return None
            counts: dict[str, int] = {}
            try:
                counts = {"inbox": len(self.deps.inbox.items(status="open")), "problems": _triage_waiting(self.deps)}
            except (OSError, ValueError, LookupError):
                counts = {}  # liczniki to dodatek: strona (także strona błędu) ma się pokazać bez nich
            active = _menu_key(urlsplit(self.path).path)
            if self.session is None:
                return Chrome(token=token, active=active, counts=counts)
            role = "Admin" if self.session.admin else "Editor" if self.session.access == "decide" else "Viewer"
            connection: dict[str, Any] | None = None
            if self.session.admin:
                try:
                    connection = suite_connections.github_connection(
                        self.deps.dispatch, self.deps.changes.all(status=None)
                    )
                except (OSError, ValueError, LookupError):
                    connection = None  # sekcja Connected to dodatek: strona ma się pokazać bez niej
            current = self.session.organization or suite_organization
            return Chrome(
                active=active, counts=counts, organization=current,
                person=self.session.name, role=role, read_only=self.session.access != "decide",
                suite_home=suite_home or "", connection=connection,
                apps=self._apps(current),
                organizations=tuple(m.organization for m in self.session.memberships) if shared else (),
            )  # fmt: skip

        def _apps(self, current: str) -> tuple[suite_apps.App, ...] | None:
            if apps is None or not suite_home or self.session is None:
                return None
            # Z jedną organizacją lista jak dotąd (organizacja konsoli); z kilkoma: organizacji bieżącej.
            return apps.for_person(self.session.sub, current) if shared else apps.for_person(self.session.sub)

        def _page(self, title: str, body: str) -> str:
            return _render_page(title, body, self._chrome())

        def _cookie(self, name: str) -> str:
            jar: SimpleCookie = SimpleCookie()
            try:
                jar.load(self.headers.get("cookie") or "")
            except CookieError:
                return ""
            morsel = jar.get(name)
            return morsel.value if morsel is not None else ""

        def _site(self) -> str:
            """Adres konsoli widziany przez przeglądarkę: publiczny albo lokalny `http://<host>:<port>`."""
            return public_url or f"http://{host}:{cast(ThreadedHTTPServer, self.server).server_port}"

        def _redirect_uri(self) -> str:
            return f"{self._site()}/callback"

        def _same_site(self, value: str) -> bool:
            site = self._site()
            return value == site or value.startswith(f"{site}/")

        def _host_refused(self) -> bool:
            """Za proxy żądanie musi nieść publiczny `Host` (inaczej np. DNS rebinding); odpowiada 421."""
            if public_host is None or (self.headers.get("host") or "").lower() == public_host.lower():
                return False
            self._html(421, "<h1>421</h1><p>Unknown console address.</p>")
            return True

        def _decider(self) -> str:
            if self.session is not None:
                return self.session.name
            return os.environ.get("PDI_DECIDED_BY") or "console"

        def _decider_id(self) -> dict[str, str]:
            """`decided_by_id` (kontrakt 0.25.0): `sub` osoby z sesji suity; bez sesji — pole pominięte."""
            return {"decided_by_id": self.session.sub} if self.session is not None else {}

        def _redirect(self, location: str, cookies: list[str] | None = None) -> None:
            self.send_response(302)
            self.send_header("location", location)
            for cookie in cookies or []:
                self.send_header("set-cookie", cookie)
            self.send_header("content-length", "0")
            self.send_header("cache-control", "no-store")
            self.end_headers()

        def _suite_get(self, path: str, params: Mapping[str, str]) -> bool:
            """Logowanie przez suitę: `/login`, `/callback` i sesja przed każdą stroną; True, gdy odpowiedź poszła."""
            assert suite is not None  # noqa: S101 — wołane tylko w trybie suity
            if path == "/login":
                try:
                    location, state = suite.begin(self._redirect_uri())
                except suite_login.SuiteSignInError as e:
                    sys.stderr.write(f"pdi-console: wystawca suity nieosiągalny: {e}\n")
                    self._html(
                        502, "<h1>502</h1><p>The suite's identity service does not answer. Try again in a moment.</p>"
                    )
                    return True
                ttl = suite_login.LOGIN_TTL_SECONDS
                cookie = f"{LOGIN_COOKIE}={state}; Path=/callback; Max-Age={ttl}; {cookie_attrs}"
                self._redirect(location, [cookie])
                return True
            if path == "/callback":
                clear = f"{LOGIN_COOKIE}=; Path=/callback; Max-Age=0; {cookie_attrs}"
                try:
                    session_id, signed_in = suite.complete(
                        self._redirect_uri(), code=params.get("code", ""), state=params.get("state", ""),
                        cookie_state=self._cookie(LOGIN_COOKIE),
                    )  # fmt: skip
                except KeyError:
                    self._html(
                        400,
                        "<h1>400</h1><p>The sign-in expired or did not start here. "
                        '<a href="/login">Sign in again</a>.</p>',
                    )
                    return True
                except suite_login.Refused as e:
                    self._html(403, f"<h1>403</h1><p>{_escape(str(e))}</p>")
                    return True
                except suite_login.SuiteSignInError as e:
                    sys.stderr.write(f"pdi-console: logowanie przez suitę odrzucone: {e}\n")
                    self._html(
                        502,
                        '<h1>502</h1><p>Signing in through the suite failed. <a href="/login">Try again</a>.</p>',
                    )
                    return True
                # „Ask team” (T4): kto logował się do tej konsoli, żeby dało się go zapytać (bez e-maila, DI3); w każdej
                # organizacji osoby z jej rolą w tej organizacji.
                for member in signed_in.memberships:
                    orgs.of(member.organization).people.seen(
                        consult.Person(sub=signed_in.sub, name=signed_in.name),
                        decides=member.access == "decide",
                        admin=member.admin,
                    )
                ttl = suite_login.SESSION_TTL_SECONDS
                session = f"{SESSION_COOKIE}={session_id}; Path=/; Max-Age={ttl}; {cookie_attrs}"
                self._redirect("/", [clear, session])
                return True
            self.session = suite.session(self._cookie(SESSION_COOKIE))
            if self.session is None:
                self._redirect("/login")
                return True
            if not self._use_organization():
                return True
            wanted = params.get("org", "")
            if shared and wanted and wanted != self.session.organization:
                # `?org=` niczego nie wybiera: organizacja z sesji dostaje przycisk przełączenia, obca zwykłe 404.
                if self.session.membership(wanted) is None:
                    self._html(404, "<h1>404</h1><p>No such page.</p>")
                    return True
                self._html(200, self._page("Another organization", _other_organization_body(wanted, self.path)))
                return True
            return False

        def _use_organization(self) -> bool:
            """Źródła danych organizacji bieżącej sesji; False, gdy odpowiedź poszła (rejestr zniknął)."""
            assert self.session is not None  # noqa: S101 — wołane po sprawdzeniu sesji
            try:
                self.deps = orgs.of(self.session.organization)
            except tenancy.UnknownOrganization:
                self._html(403, "<h1>403</h1><p>This organization has no registry in DI Decision here.</p>")
                return False
            return True

        def do_GET(self) -> None:  # noqa: N802
            if self._host_refused():
                return None
            url = urlsplit(self.path)
            params = {k: v[-1] for k, v in parse_qs(url.query).items() if v}
            given = params.get("t", "")
            if url.path.startswith(console_assets.PREFIX):
                # Arkusz, czcionka i znak: bez tokenu i sesji (strona logowania i strony błędów też ich potrzebują).
                found = console_assets.asset(url.path)
                if found is None:
                    return self._html(404, "<h1>404</h1>")
                return self._raw(200, found.body, found.content_type, cache="public, max-age=31536000, immutable")
            if suite is not None:
                if self._suite_get(url.path, params):
                    return None
                if shared:
                    params.pop("org", None)  # sprawdzone w `_suite_get`; trasy go nie znają
            elif not _token_ok(token, given):
                return self._html(404, "<h1>404</h1><p>No such page.</p>")
            self.token_ok = suite is None

            path = url.path
            try:
                if path == "/now":
                    body = _now_body(self.deps, token, params.get("who", ""), clock())
                    return self._html(200, self._page("Now", body))
                if path == "/discuss/results" and suite is not None:
                    # Wyniki pokoju sprintdecka: podgląd; zapis dopiero formularzem z tej strony (POST).
                    try:
                        results = sprintdeck.verify_results(
                            tenancy.connections(self.deps.registry).sprintdeck,
                            params.get("d", ""),
                            params.get("s", ""),
                            now=clock(),
                        )
                    except sprintdeck.ResultsRefused as e:
                        return self._html(400, _results_refused(e))
                    decides = self.session is not None and self.session.access == "decide"
                    preview = _room_results_preview(
                        self.deps, results, decides=decides, d=params.get("d", ""), s=params.get("s", "")
                    )
                    return self._html(200, self._page("Results from sprintdeck", preview))
                if path == "/discuss":
                    body = _discuss_body(self.deps, self.session, clock(), token if suite is None else "")
                    return self._html(200, self._page("Discuss with team", body))
                if path == "/" or path == "/board":
                    return self._html(200, self._page("Change trace", _board_body(self.deps, token)))
                if path == "/inbox":
                    return self._html(
                        200, self._page("Gate inbox", _inbox_body(self.deps, token, self.session, clock()))
                    )
                if path == "/problems":
                    return self._html(200, self._page("Problem reports", _problems_body(self.deps, token)))
                gate_page = re.match(r"^/(gate|inbox)/([A-Za-z0-9._-]{1,128})$", path)
                if gate_page is not None:
                    q = f"?t={token}" if suite is None else ""
                    if gate_page.group(1) == "inbox":
                        # Stary adres pozycji (linki z powiadomień i `source.url` zapisanych decyzji) prowadzi na
                        # stronę bramki.
                        return self._redirect(f"/gate/{gate_page.group(2)}{q}")
                    try:
                        body = _gate_body(
                            self.deps, gate_page.group(2), token if suite is None else "", self.session, clock()
                        )
                    except ItemNotFound:
                        return self._html(404, "<h1>404</h1><p>No such item.</p>")
                    item_now = self.deps.inbox.get(gate_page.group(2))
                    crumb = _gate_title(item_now) + (f" · {item_now['change']}" if item_now.get("change") else "")
                    return self._html(200, self._page(crumb, body))
                if path == "/decisions":
                    try:
                        chosen = decision_views.Filters.parse(params)
                    except decision_views.BadFilter as e:
                        return self._html(400, self._page("Decision log", f"<h1>Decision log</h1><p>{_escape(e)}</p>"))
                    body = _decisions_body(self.deps, token if suite is None else "", chosen)
                    return self._html(200, self._page("Decision log", body))
                if path == "/decisions/export":  # P7: stan decyzji projektu, każda rola
                    fmt = params.get("format", "")
                    if fmt not in ("", "md"):
                        return self._html(400, "<h1>400</h1><p>format: md, or leave it out for this page.</p>")
                    project = _sanitize_text(params.get("project", ""), limit=100) or None
                    if fmt == "md":
                        text = export.markdown(self.deps.registry, project=project)
                        return self._raw(200, text.encode("utf-8"), "text/markdown; charset=utf-8", cache="no-store")
                    body = _export_body(self.deps, token if suite is None else "", project)
                    return self._html(200, self._page("Decision log", body))
                if path == "/decisions/hints/stats":  # DP7: miary podpowiedzi, każda rola
                    return self._html(
                        200, self._page("Decision log", _hints_stats_body(self.deps, token if suite is None else ""))
                    )
                hint_open = re.match(r"^/hints/(hs-[0-9a-f]{12})/([A-Za-z0-9._-]{1,128})$", path)
                if hint_open is not None:  # DP7: kliknięcie w podpowiedź, potem strona pozycji
                    shown_id, ref = hint_open.groups()
                    if not hints.feedback(self.deps.registry, shown_id, ref, "click"):
                        return self._html(404, "<h1>404</h1><p>No such hint.</p>")
                    query = [f"t={token}"] if suite is None else []
                    if ref.startswith("DEC-"):
                        query.append(f"hint={shown_id}")
                    return self._redirect(hints.target(ref) + ("?" + "&".join(query) if query else ""))
                if path == "/decisions/topics":  # P6: propozycje tematów od modelu; zatwierdza decydujący
                    decides = suite is None or (self.session is not None and self.session.access == "decide")
                    body = _topics_body(self.deps, token if suite is None else "", decides=decides)
                    return self._html(200, self._page("Decision log", body))
                one_decision = re.match(r"^/decisions/(DEC-[0-9]{1,9})$", path)
                if one_decision is not None:
                    page = _decision_page(self.deps, one_decision.group(1), token if suite is None else "")
                    if page is None:
                        return self._html(404, "<h1>404</h1><p>No such decision.</p>")
                    shown_id = params.get("hint", "")
                    if hints.was_shown(self.deps.registry, shown_id, one_decision.group(1)):  # z podpowiedzi (DP7)
                        page += (
                            "<p><small>You came here from a hint before a decision. If it has nothing to do with "
                            "what you asked:</small> "
                            f"{_irrelevant_form(token if suite is None else '', shown_id, one_decision.group(1))}</p>"
                        )
                    return self._html(200, self._page(one_decision.group(1), page))
                if path == "/review":  # P5: decyzje do przeglądu, każda rola; przyciski tylko dla decydujących
                    decides = suite is None or (self.session is not None and self.session.access == "decide")
                    body = _review_body(self.deps, token if suite is None else "", decides=decides)
                    return self._html(200, self._page("Review", body))
                if path == "/connect":  # P3: jak podłączyć pdi w narzędziu z MCP, dla każdej roli
                    return self._html(200, self._page("Connect", self._connect_body(params.get("tool", ""))))
                if path == "/autonomy":
                    return self._html(200, self._page("Autonomy", _autonomy_body(self.deps, token)))
                if path == "/operating-model":
                    body = _operating_model_body(self.deps, token, self.session, edit=params.get("type"))
                    return self._html(200, self._page("Operating model", body))
                if (
                    path == "/ai"
                ):  # AN15: inwentarz AI, każda rola; „Add” i „Edit” tylko dla admina w trybie suity (DO4)
                    admin = suite is not None and self.session is not None and self.session.admin
                    body = ai_views.inventory_html(
                        self.deps.registry, token if suite is None else "", clock().date(), admin=admin
                    )
                    return self._html(200, self._page("AI inventory", body))
                if path == "/ai/changes":  # DO4: historia zmian inwentarza z konsoli, każda rola
                    body = ai_views.changes_html(self.deps.registry, token if suite is None else "")
                    return self._html(200, self._page("AI inventory", body))
                ai_form = re.match(r"^/ai/systems/(new|[a-z0-9]+(?:-[a-z0-9]+)*)$", path) if suite is not None else None
                if ai_form is not None and len(ai_form.group(1)) <= 64:  # DO4: formularz wpisu, tylko admin
                    return self._ai_form(None if ai_form.group(1) == "new" else ai_form.group(1))
                if path == "/ai/log":  # AN15: dziennik działań agentów, każda rola, tylko odczyt
                    filters = ai_views.log_filters(params)
                    # AN16: z logowaniem przez suitę wpisy powyżej poziomu agenta według macierzy organizacji.
                    matrix_reading = (
                        permissions.for_organization(self.deps.registry.organization or suite.config.organization)
                        if permissions is not None and suite is not None
                        else None
                    )
                    body = ai_views.log_html(
                        self.deps.registry, token if suite is None else "", filters, permissions=matrix_reading
                    )
                    return self._html(200, self._page("Agent log", body))
                if path == "/flow":
                    body = _flow_body(self.deps, token, clock())
                    return self._html(200, self._page("Flow", body))
                if path == "/incidents":  # AN2: incydenty, każda rola; zgłasza każda rola
                    return self._incidents_page(token if suite is None else "")
                one_incident = re.match(r"^/incidents/(INC-[0-9]{1,9})$", path)
                if one_incident is not None:  # AN2: rozwiązanie i powiązania tylko editor i admin
                    return self._incident_page(one_incident.group(1), token if suite is None else "")
                if path == "/value":  # AN3: miary wartości, każda rola; „Propose baseline” tylko dla decydujących
                    decides = suite is None or (self.session is not None and self.session.access == "decide")
                    body = _value_body(self.deps, token if suite is None else "", params, decides=decides)
                    return self._html(200, self._page("Value", body))
                if path == "/run-review":  # AN9: przegląd przebiegów, każda rola; zapis tylko editor i admin
                    return self._run_review_page(token if suite is None else "", params.get("month", ""))
                if path == "/drafts":
                    body = _drafts_body(self.deps, token if suite is None else "")
                    return self._html(200, self._page("Drafts", body))
                draft_page = re.match(r"^/drafts/(DRF-[0-9]{1,9})$", path)
                if draft_page is not None:
                    decides = suite is None or (self.session is not None and self.session.access == "decide")
                    try:
                        body = _draft_body(
                            self.deps, draft_page.group(1), token if suite is None else "", decides=decides
                        )
                    except drafts.DraftNotFound:
                        return self._html(404, "<h1>404</h1><p>No such draft.</p>")
                    return self._html(200, self._page(draft_page.group(1), body))
                if path.startswith("/trace/"):
                    return self._trace_route(path, params, token)
                if path == "/sse/progress":
                    return self._sse_progress(params, token)
                return self._html(404, "<h1>404</h1><p>No such page.</p>")
            except Refused as e:
                return self._html(403, f"<h1>403</h1><p>{_escape(str(e))}</p>")
            except Exception as e:  # noqa: BLE001
                return self._html(500, f"<h1>500</h1><p>{_escape(type(e).__name__)}</p>")

        def _trace_route(self, path: str, params: Mapping[str, str], token: str) -> None:
            parts = path.split("/", 4)
            # /trace/<CHG>, /trace/<CHG>/file, /trace/<CHG>/diff
            if len(parts) < 3 or not parts[2]:
                return self._html(404, "<h1>404</h1>")
            change = parts[2]
            if not re.match(r"^CHG-[0-9]+$", change):
                return self._html(404, "<h1>404</h1>")
            if len(parts) == 3:
                return self._html(200, self._page(f"Change trace {change}", _trace_body(self.deps, change, token)))
            action = parts[3]
            if action == "file":
                if self.deps.files is None:
                    return self._html(404, "<h1>404</h1><p>no access to the change's files</p>")
                try:
                    data = _read_artifact(self.deps, change, params.get("path", ""))
                except Refused as e:
                    return self._html(403, f"<h1>403</h1><p>{_escape(str(e))}</p>")
                return self._raw(200, data, "text/plain; charset=utf-8")
            if action == "diff":
                if self.deps.files is None:
                    return self._html(404, "<h1>404</h1><p>no access to the change's files</p>")
                try:
                    state = self.deps.changes.get(change)
                except LookupError:
                    state = {"change": change, "dispatch": {}}
                diff = _diff_of_current_cut(state, self.deps.files)
                return self._raw(200, diff.encode("utf-8")[:FILE_SIZE_LIMIT], "text/plain; charset=utf-8")
            return self._html(404, "<h1>404</h1>")

        def _sse_progress(self, params: Mapping[str, str], token: str) -> None:
            change = params.get("change", "")
            if not re.match(r"^CHG-[0-9]+$", change):
                return self._html(404, "<h1>404</h1>")
            try:
                state = self.deps.changes.get(change)
            except LookupError:
                state = None
            log_path: Path | None = None
            if state is not None:
                raw = (state.get("dispatch") or {}).get("log") or ""
                if raw:
                    log_path = Path(raw)
            self.send_response(200)
            self.send_header("content-type", "text/event-stream; charset=utf-8")
            self.send_header("cache-control", "no-store")
            self.send_header("content-security-policy", _csp())
            self.send_header("x-content-type-options", "nosniff")
            self.end_headers()
            self.wfile.write(f"retry: {SSE_RETRY_MS}\n\n".encode())
            if log_path is None:
                self.wfile.write(_sse_line({"status": "no-progress"}, event="status"))
                return
            progress = dispatch_local.progress_path(log_path)
            if not progress.exists():
                progress.parent.mkdir(parents=True, exist_ok=True)
                progress.touch()
            # Śledź plik aż do rozłączenia klienta (max ok. 15 min; limit w testach: 1 iteracja).
            with progress.open("r", encoding="utf-8") as f:
                f.seek(0, 2)
                deadline = time.monotonic() + 15 * 60
                while time.monotonic() < deadline:
                    line = f.readline()
                    if line:
                        try:
                            row = json.loads(line)
                        except ValueError:
                            continue
                        try:
                            self.wfile.write(_sse_line(row, event="progress"))
                            self.wfile.flush()
                        except (BrokenPipeError, ConnectionResetError):
                            return
                    else:
                        try:
                            self.wfile.write(b": ping\n\n")
                            self.wfile.flush()
                        except (BrokenPipeError, ConnectionResetError):
                            return
                        time.sleep(POLL_SECONDS)

        def _connect_body(self, tool: str, fresh: str | None = None, error: str = "") -> str:
            """Connect (P3a) i, z logowaniem suity, tokeny osobiste osoby (P3b)."""
            several = shared and self.session is not None and len(self.session.memberships) > 1
            body = connect.connect_html(
                os.environ.get("PDI_MCP_PUBLIC_URL"), tool=tool[:64], token=token if suite is None else "",
                organization=self.session.organization if several and self.session is not None else None,
            )  # fmt: skip
            if suite is None or self.session is None:
                return body
            store = personal_tokens.PersonalTokens.for_registry(self.deps.registry)
            scope = "draft" if self.session.access == "decide" else "read"
            return body + connect.tokens_html(
                store.mine(self.session.sub), scope=scope, now=store.now(), fresh=fresh, error=error
            )

        def _personal_token(self, revoke: str | None, one: Callable[[str], str]) -> None:
            if self.session is None:  # tylko w suicie, po sprawdzeniu sesji
                return self._redirect("/login")
            store = personal_tokens.PersonalTokens.for_registry(self.deps.registry)
            if revoke is not None:
                if not store.revoke(self.session.sub, revoke):
                    return self._html(404, "<h1>404</h1><p>No such token of yours.</p>")
                self.send_response(303)  # po POST: GET strony Connect
                self.send_header("location", "/connect")
                self.send_header("content-length", "0")
                self.end_headers()
                return None
            scope: personal_tokens.Scope = "draft" if self.session.access == "decide" else "read"
            try:
                days = int(one("days")) if one("days").isdigit() else 0
                secret, _ = store.issue(
                    sub=self.session.sub, name=self.session.name, label=one("label"), scope=scope, days=days
                )
            except personal_tokens.TokenRefused as e:
                return self._html(400, self._page("Connect", self._connect_body("", error=str(e))))
            return self._html(200, self._page("Connect", self._connect_body("", fresh=secret)))

        def _switch(self, alias: str, back: str) -> None:
            """`POST /organization`: tylko organizacja z sesji, inaczej 403; potem 303 na `next` (tylko ścieżka)."""
            assert suite is not None  # noqa: S101 — tylko w trybie suity
            try:
                suite.switch(self._cookie(SESSION_COOKIE), alias)
            except suite_login.Refused:
                return self._html(403, "<h1>403</h1><p>You have no access to that organization in DI Decision.</p>")
            location = back if back.startswith("/") and not back.startswith("//") and "\\" not in back else "/"
            self.send_response(303)
            self.send_header("location", location)
            self.send_header("content-length", "0")
            self.send_header("cache-control", "no-store")
            self.end_headers()
            return None

        def do_POST(self) -> None:  # noqa: N802
            if self._host_refused():
                return None
            url = urlsplit(self.path)
            # /inbox/<ID>/decide albo /problems/<PRB>/triage
            match = re.match(r"^/inbox/([A-Za-z0-9._-]{1,128})/decide$", url.path)
            triage = re.match(r"^/problems/(PRB-[0-9]{1,9})/triage$", url.path)
            stale_review = re.match(r"^/problems/(PRB-[0-9]{1,9})/stale$", url.path)  # DV6
            # DI Team T4 „Ask team”: pytanie, odpowiedź zapytanego i wcześniejsze zamknięcie (tylko w trybie suity).
            team = (
                re.match(r"^/inbox/([A-Za-z0-9._-]{1,128})/(ask|answer|close-ask|escalate|give-back)$", url.path)
                if suite is not None
                else None
            )
            reorder = re.match(r"^/discuss/([A-Za-z0-9._-]{1,128})/(up|down)$", url.path)  # T5
            room_results = suite is not None and url.path == "/discuss/results"  # wyniki pokoju sprintdecka
            logout = suite is not None and url.path == "/logout"
            switch = shared and url.path == "/organization"  # przełącznik organizacji (decyzja 3), każda rola
            hints_ask = url.path == "/decisions/hints"  # P2: każda rola
            hint_irrelevant = re.match(  # DP7: „nietrafne”, każda rola
                r"^/hints/(hs-[0-9a-f]{12})/([A-Za-z0-9._-]{1,128})/irrelevant$", url.path
            )
            token_action = (  # P3b: tokeny osobiste osoby z sesji suity, każda rola (zakres z roli)
                re.match(r"^/connect/tokens(?:/(pat-[0-9a-f]{8})/revoke)?$", url.path) if suite is not None else None
            )
            draft_action = re.match(r"^/drafts/(DRF-[0-9]{1,9})/(approve|reject|replace)$", url.path)
            review_action = re.match(r"^/review/(DEC-[0-9]{1,9})/(confirm|replace|withdraw)$", url.path)  # P5
            topic_action = re.match(r"^/decisions/topics/(DEC-[0-9]{1,9})/(approve|reject)$", url.path)  # P6
            agents_action = re.match(r"^/agents/(pause|resume)$", url.path)  # AN6
            value_baseline = url.path == "/value/baseline"  # AN3: pozycja „zamrozić baseline?” w skrzynce
            incident_open = url.path == "/incidents"  # AN2: zgłoszenie incydentu, każda rola
            run_review_prepare = url.path == "/run-review/prepare"  # AN9: editor, admin
            run_review_action = re.match(r"^/run-review/([0-9]{4}-[0-9]{2})/(note|close)$", url.path)
            run_review_factory = url.path == "/run-review/factory"  # AN9: kategoria do fabryki (PRB), editor, admin
            incident_action = re.match(  # AN2: editor, admin
                r"^/incidents/(INC-[0-9]{1,9})/(resolve|links|report|action)$", url.path
            )
            absence = (  # N1: nieobecność decydenta (tylko suita: potrzebna osoba)
                re.match(r"^/operating-model/absences(?:/(abs-[0-9]{1,6})/cancel)?$", url.path)
                if suite is not None
                else None
            )
            om_rule = (  # edycja operating modelu przez admina (tylko suita: autor z sesji)
                re.match(r"^/operating-model/rule(/remove)?$", url.path) if suite is not None else None
            )
            ai_system = (  # DO4: dodanie albo zmiana wpisu inwentarza AI przez admina (tylko suita)
                re.match(r"^/ai/systems(?:/([a-z0-9]+(?:-[a-z0-9]+)*))?$", url.path) if suite is not None else None
            )
            if ai_system is not None and len(ai_system.group(1) or "") > 64:
                ai_system = None
            if (
                ai_system is None
                and om_rule is None
                and absence is None
                and agents_action is None
                and not value_baseline
                and not incident_open
                and not run_review_prepare
                and run_review_action is None
                and not run_review_factory
                and incident_action is None
                and draft_action is None
                and review_action is None
                and topic_action is None
                and match is None
                and triage is None
                and stale_review is None
                and team is None
                and reorder is None
                and not room_results
                and not logout
                and not switch
                and not hints_ask
                and hint_irrelevant is None
                and token_action is None
            ):
                return self._html(404, "<h1>404</h1>")
            origin = self.headers.get("origin") or ""
            referer = self.headers.get("referer") or ""
            if origin and not self._same_site(origin):
                return self._html(403, "<h1>403</h1><p>origin</p>")
            if referer and not self._same_site(referer):
                return self._html(403, "<h1>403</h1><p>referer</p>")
            if suite is not None:
                # Sesja jedzie w ciasteczku, więc zmiana musi przyjść z tej strony: Origin albo Referer jest wymagany.
                if not origin and not referer:
                    return self._html(403, "<h1>403</h1><p>missing Origin header</p>")
                self.session = suite.session(self._cookie(SESSION_COOKIE))
                if logout:
                    suite.end(self._cookie(SESSION_COOKIE))
                    return self._redirect("/login", [f"{SESSION_COOKIE}=; Path=/; Max-Age=0; {cookie_attrs}"])
                if self.session is None:
                    return self._redirect("/login")
                if not self._use_organization():
                    return None
                # Odpowiedzieć może każdy zapytany, także z rolą viewer; resztę zmian robi editor albo admin.
                if (
                    self.session.access != "decide"
                    and not (team is not None and team.group(2) == "answer")
                    and not hints_ask
                    and hint_irrelevant is None
                    and token_action is None
                    and not incident_open
                    and not switch
                ):
                    return self._html(403, "<h1>403</h1><p>Only an editor or admin in DI Decision decides.</p>")
            length = self.headers.get("content-length", "")
            if not length.isdigit() or int(length) > MAX_BODY:
                return self._html(413, "<h1>413</h1><p>request body too large</p>")
            body = self.rfile.read(int(length))
            try:
                fields = parse_qs(body.decode("utf-8"), keep_blank_values=True, max_num_fields=100)
            except (UnicodeDecodeError, ValueError):
                return self._html(400, "<h1>400</h1><p>bad request body</p>")

            def one(name: str) -> str:
                values = fields.get(name) or []
                return values[0] if values else ""

            def many(name: str) -> list[str]:
                return list(fields.get(name) or [])

            if suite is None and not _token_ok(token, one("t")):
                return self._html(404, "<h1>404</h1>")
            self.token_ok = suite is None
            if switch:
                return self._switch(one("organization"), one("next"))
            if shared and self.session is not None and one("org") != self.session.organization:
                # Formularz z karty innej organizacji (albo sprzed przełączenia) zapisałby się pod tym samym numerem
                # w organizacji bieżącej; pole tylko porównujemy, niczego nie wybiera (decyzja 3).
                return self._html(
                    409,
                    "<h1>409</h1><p>This page belongs to another organization than the one you work in now. "
                    'Nothing was saved. <a href="/">Open the console again</a>.</p>',
                )
            if token_action is not None:
                return self._personal_token(token_action.group(1), one)
            if ai_system is not None:
                return self._ai_save(ai_system.group(1), one, many)
            if hint_irrelevant is not None:
                shown_id, ref = hint_irrelevant.group(1), hint_irrelevant.group(2)
                if not hints.feedback(self.deps.registry, shown_id, ref, "irrelevant"):
                    return self._html(404, "<h1>404</h1><p>No such hint.</p>")
                q = f"?t={token}" if suite is None else ""
                body_html = (
                    "<h1>Decision log</h1><p>Noted as not relevant — thank you. This tunes when hints show.</p>"
                    f'<p><a href="/decisions{q}">Decision log</a> · <a href="/decisions/hints/stats{q}">Hint '
                    "measures</a></p>"
                )
                return self._html(200, self._page("Decision log", body_html))
            if hints_ask:
                text = one("text")[: hints.MAX_TEXT]
                project = _sanitize_text(one("project"), limit=100)
                body_html = _hints_body(self.deps, token if suite is None else "", text, project)
                return self._html(200, self._page("Decision log", body_html))
            if agents_action is not None:
                try:
                    if agents_action.group(1) == "pause":
                        reason = _sanitize_text(one("reason"), limit=agents_pause.REASON_MAX)
                        agents_pause.pause(self.deps.inbox.registry, by=self._decider(), reason=reason)
                    else:
                        agents_pause.resume(self.deps.inbox.registry, by=self._decider())
                except ValueError as e:
                    return self._html(400, f"<h1>400</h1><p>{_escape(str(e))}</p>")
                self.send_response(303)
                self.send_header("location", f"/inbox?t={token}" if suite is None else "/inbox")
                self.send_header("content-length", "0")
                self.end_headers()
                return None
            if value_baseline:
                return self._value_baseline(one)
            if incident_open:
                return self._incident_open(one, many)
            if run_review_prepare:
                return self._run_review_prepare(one("month"))
            if run_review_action is not None:
                return self._run_review_action(run_review_action.group(1), run_review_action.group(2), one)
            if run_review_factory:
                return self._run_review_factory(one("category"), one("month"))
            if incident_action is not None:
                return self._incident_action(incident_action.group(1), incident_action.group(2), one, many)
            if absence is not None:
                return self._absence(absence.group(1), one)
            if om_rule is not None:
                return self._om_rule(bool(om_rule.group(1)), one)
            if draft_action is not None:
                return self._draft_action(draft_action.group(1), draft_action.group(2), one)
            if review_action is not None:
                return self._review_action(review_action.group(1), review_action.group(2), one)
            if topic_action is not None:
                return self._topic_action(topic_action.group(1), topic_action.group(2), one)
            if team is not None:
                return self._team(team.group(1), team.group(2), fields, one)
            if room_results:
                try:
                    results = sprintdeck.verify_results(
                        tenancy.connections(self.deps.registry).sprintdeck, one("d"), one("s"), now=clock()
                    )
                except sprintdeck.ResultsRefused as e:
                    return self._html(400, _results_refused(e))
                open_items = {i["id"] for i in self.deps.inbox.items(status="open")}
                self.deps.sprint_results.save(results, now=clock(), open_items=open_items)
                self.send_response(303)
                self.send_header("location", "/discuss")
                self.send_header("content-length", "0")
                self.end_headers()
                return None
            if reorder is not None:
                entries = agenda.build(
                    self.deps.inbox.items(status="open"), self.deps.consults, order=self.deps.agenda.get(), now=clock()
                )
                self.deps.agenda.set(agenda.moved([e["item_id"] for e in entries], reorder.group(1), reorder.group(2)))
                self.send_response(303)
                self.send_header("location", f"/discuss?t={token}" if suite is None else "/discuss")
                self.send_header("content-length", "0")
                self.end_headers()
                return None
            if triage is not None:
                return self._triage(triage.group(1), one)
            if stale_review is not None:
                return self._stale(stale_review.group(1), one)
            if match is None:  # pragma: no cover — jedno z dwóch dopasowań jest zawsze ustawione
                return self._html(404, "<h1>404</h1>")
            item_id = match.group(1)
            try:
                item = self.deps.inbox.get(item_id)
            except LookupError:
                return self._html(404, "<h1>404</h1>")
            holder = self.deps.escalations.holder(item_id)
            if holder is not None and (self.session is None or self.session.sub != holder):
                to = (self.deps.escalations.view(item_id) or {}).get("to", {}).get("name", holder)
                return self._html(
                    403, f"<h1>403</h1><p>This item was escalated to {_escape(to)}; only they decide.</p>"
                )
            loaded_at = one("loaded_at")
            if loaded_at and loaded_at != item.get("received_at"):
                msg = "The item changed after this page was loaded. Reload and try again."
                return self._html(409, f"<h1>409</h1><p>{msg}</p>")
            outcome = one("outcome") or None
            artifact = _artifact_bytes(self.deps, item) if item.get("kind") == "gate" else None
            changed = (
                _artifact_changed(self.deps, item, current=artifact)
                if item.get("kind") == "gate" and outcome == "approved"
                else None
            )
            if changed:
                return self._html(409, f"<h1>409</h1><p>{_escape(changed)}</p>")
            statement = _sanitize_text(one("statement"), limit=800)
            why = _sanitize_text(one("why"), limit=2000)
            if not statement or not why:
                return self._html(400, "<h1>400</h1><p>The decision statement or the reason is missing.</p>")
            try:
                answers = _collect_answers(item, fields)
            except Refused as e:
                return self._html(403, f"<h1>403</h1><p>{_escape(str(e))}</p>")
            draft: Decision = {
                "statement": statement,
                "why": why,
                "decided_by": self._decider(),
                **self._decider_id(),
                "decided_at": clock().date().isoformat(),
                # Kontrakt pdi: `draft_edited` tylko przy `drafted_by: ai` (decision.schema.json allOf, 2026-11-06).
                "drafted_by": "human",
                "kind": "other",
                "source": {
                    "kind": "console",
                    "url": f"http://{host}:{port}/inbox/{item_id}",
                    "excerpt": _sanitize_text(item.get("summary"), limit=200),
                }
                if one("via") != "agenda"
                else {  # T5: decyzja ze spotkania, z agendy „Discuss with team”
                    "kind": "meeting",
                    "url": f"http://{host}:{port}/discuss",
                    "excerpt": f"Discuss with team, {clock().date().isoformat()}: "
                    + _sanitize_text(item.get("summary"), limit=150),
                },
            }
            if answers is not None:
                draft["answers"] = answers
            consulted = self.deps.consults.consulted(item_id) if suite is not None else None
            if consulted:
                draft["consulted"] = consulted  # kogo zapytano i co odpowiedział (kontrakt 0.26.0)
            accuracy = one("accuracy") or None if item.get("kind") == guardian.KIND else None
            if item.get("kind") == guardian.KIND and accuracy not in ACCURACY_CHOICES:
                msg = "Rate the accuracy of the alert first: accurate, inaccurate, already known or irrelevant."
                return self._html(409, f"<h1>409</h1><p>{msg}</p>")
            read = None
            if one("via") != "agenda":  # AN8: decyzja ze spotkania bez pomiaru (czytano wcześniej i razem)
                read = self._read_time(item_id, one("shown"), artifact)
            try:
                result = self.deps.inbox.decide(item_id, draft, outcome=outcome, accuracy=accuracy, read=read)
            except operating_model.NotYours as e:
                return self._html(403, f"<h1>403</h1><p>{_escape(str(e))}</p>")
            except (InvalidDecision, ItemClosed) as e:
                return self._html(409, f"<h1>409</h1><p>{_escape(str(e))}</p>")
            except ItemNotFound as e:
                return self._html(404, f"<h1>404</h1><p>{_escape(str(e))}</p>")
            if consulted:
                self.deps.consults.close(item_id)
            self.deps.first_shown.take(item_id)
            back = f"/inbox?t={given_token(given=one('t'))}"
            warning = result.get("warning")
            if result.get("decision") is None:  # pozycja zamknięta bez wpisu w rejestrze (pr_ready, odrzucony szkic)
                info = f"<h1>Item closed</h1><p>{_escape(item_id)}: {_escape(result['item'].get('outcome'))}</p>"
            else:
                info = (
                    f"<h1>Decision recorded</h1><p>{_escape(result['decision']['id'])}: "
                    f"{_escape(result['decision']['statement'])}</p>"
                )
            problem = result.get("problem")
            if problem:  # DM10: „reconsider” zakłada zgłoszenie
                info += (
                    f"<p>Problem report {_escape(problem['id'])} opened: {_escape(problem.get('title'))} "
                    f'<a href="/problems?t={given_token(given=one("t"))}">problem reports</a></p>'
                )
            if warning:
                info += f'<p class="dd-warn">{_escape(warning)}</p>'
            info += f'<p><a href="{back}">back to the inbox</a></p>'
            return self._html(200, self._page("Decision recorded", info))

        def _read_time(self, item_id: str, shown: str, artifact: bytes | None) -> dict[str, int] | None:
            """AN8: `read` decyzji z wcześniejszej z dwóch chwil pierwszego pokazania (pamięć konsoli, podpisane pole
            formularza); bez żadnej (restart z innym kluczem, zły podpis) decyzja nie ma pomiaru."""
            now = clock()
            starts = [
                at
                for at in (
                    self.deps.first_shown.peek(item_id),
                    reading.verify(self.deps.shown_key, item_id, shown, now=now),
                )
                if at is not None
            ]
            if not starts:
                return None
            return reading.measure(min(starts), now, reading.words(artifact) if artifact is not None else None)

        def _triage_authority(self, problem_id: str, draft: Decision) -> Decision | None:
            """N1: triaż zgłoszenia (typ `triage`) według operating modelu: szkic z `authority` albo odpowiedź
            403 / 409 i None."""
            try:
                checked: Decision = operating_model.check(
                    self.deps.registry, {"id": problem_id, "kind": "problem"}, draft
                )
            except operating_model.NotYours as e:
                self._html(403, f"<h1>403</h1><p>{_escape(str(e))}</p>")
                return None
            except operating_model.InvalidModel as e:
                self._html(409, f"<h1>409</h1><p>{_escape(str(e))}</p>")
                return None
            return checked

        def _value_baseline(self, one: Callable[[str], str]) -> None:
            """AN3: „Propose baseline” — pozycja w skrzynce z miarami; zapisuje dopiero decyzja człowieka (DW2)."""
            raw = one("project").strip()
            project = value_views.project_of(raw) if raw else None
            if raw and project is None:
                return self._html(400, "<h1>400</h1><p>A project name is lower-case letters, digits and hyphens.</p>")
            created = self.deps.inbox.propose_value_baseline(project)
            if created:
                location = f"/gate/{quote(created[0]['id'])}"
            else:  # już jest otwarta pozycja albo dzisiejszy baseline: strona to pokaże
                location = "/value" + (f"?project={project}" if project else "")
            if suite is None:
                location += ("&" if "?" in location else "?") + f"t={quote(token)}"
            self.send_response(303)
            self.send_header("location", location)
            self.send_header("content-length", "0")
            self.end_headers()
            return None

        def _known_services(self) -> list[str]:
            """Nazwy usług z katalogu (AN4) do formularzy incydentu; bez katalogu albo przy złym pusto."""
            try:
                catalog = service_catalog.load(self.deps.registry)
            except service_catalog.InvalidCatalog:
                return []
            return [str(s["name"]) for s in (catalog or {}).get("services", [])]

        def _incident_items(self) -> dict[str, dict[str, Any]]:
            """Pozycje „Rollback czy naprawa do przodu?” po numerze incydentu (otwarte i zamknięte)."""
            return {str(i["incident"]): i for i in self.deps.inbox.items(status=None) if i.get("kind") == "incident"}

        def _manages_incidents(self) -> bool:
            return suite is None or (self.session is not None and self.session.access == "decide")

        def _incidents_page(self, page_token: str, *, draft: dict[str, Any] | None = None, error: str = "") -> None:
            body = incident_views.page_html(
                self.deps.inbox.incidents.all(),
                self._incident_items(),
                known_services=self._known_services(),
                token=page_token,
                draft=draft,
                error=error,
                regression=self._regression(),
            )
            return self._html(400 if error else 200, self._page("Incidents", body))

        def _regression(self) -> dict[str, dict[str, Any]]:
            """DV8: stan testu regresji każdego incydentu (`di_quality.regression_status`) po numerze."""
            results = self.deps.test_results.all()
            now = self.deps.registry.now()
            return {
                str(r["id"]): di_quality.regression_status(r, results, now=now) for r in self.deps.inbox.incidents.all()
            }

        def _incident_page(
            self, incident_id: str, page_token: str, *, error: str = "", report_draft: str | None = None
        ) -> None:
            try:
                record = self.deps.inbox.incidents.get(incident_id)
            except incidents.IncidentNotFound:
                return self._html(404, self._page("Incidents", "<h1>404</h1><p>No such incident.</p>"))
            report = self.deps.inbox.incidents.read_report(incident_id)
            known = self.deps.inbox.problems.all()
            problems = {
                a: prb
                for a in incidents.report_actions(report or "")
                if (prb := incidents.action_problem(known, record, a)) is not None
            }
            body = incident_views.incident_html(
                record,
                self._incident_items().get(incident_id),
                known_services=self._known_services(),
                manages=self._manages_incidents(),
                token=page_token,
                error=error,
                report=report,
                problems=problems,
                report_draft=report_draft,
                regression=di_quality.regression_status(
                    record, self.deps.test_results.all(), now=self.deps.registry.now()
                ),
            )
            return self._html(400 if error else 200, self._page(incident_id, body))

        def _incident_open(self, one: Callable[[str], str], many: Callable[[str], list[str]]) -> None:
            """AN2: zgłoszenie incydentu (każda rola); sev1–sev2 otwiera pozycję w skrzynce z powiadomieniem."""
            page_token = token if suite is None else ""
            person = {"name": self._decider(), **({"id": self.session.sub} if self.session is not None else {})}
            draft, problems = incident_views.draft_from_form(one, many, person=person, now=clock())
            if problems:
                return self._incidents_page(page_token, draft=draft, error=" ".join(problems))
            try:
                opened = self.deps.inbox.open_incident(draft)
            except incidents.InvalidIncident as e:
                return self._incidents_page(page_token, draft=draft, error=str(e))
            return self._see_other(f"/incidents/{opened['incident']}")

        def _incident_action(
            self, incident_id: str, action: str, one: Callable[[str], str], many: Callable[[str], list[str]]
        ) -> None:
            """AN2: rozwiązanie albo powiązania incydentu (editor, admin; konsola odmówiła wcześniej innym rolom)."""
            page_token = token if suite is None else ""
            store = self.deps.inbox.incidents
            if action == "report":
                return self._incident_report(incident_id, one("report"))
            if action == "action":
                return self._incident_action_problem(incident_id, one("action"))
            try:
                if action == "resolve":
                    at = incident_views.moment(one("resolved_at"), clock())
                    if at is None:
                        return self._incident_page(
                            incident_id, page_token, error="Resolved at is YYYY-MM-DD HH:MM (UTC), not in the future."
                        )
                    status, record, path = store.resolve(incident_id, resolved_at=at)
                else:
                    fields, problems = incident_views.links_from_form(one, many)
                    if problems:
                        return self._incident_page(incident_id, page_token, error=" ".join(problems))
                    status, record, path = store.link(incident_id, fields)
            except incidents.IncidentNotFound:
                return self._html(404, self._page("Incidents", "<h1>404</h1><p>No such incident.</p>"))
            except incidents.InvalidIncident as e:
                return self._incident_page(incident_id, page_token, error=str(e))
            if status in ("resolved", "updated"):
                message = (
                    incidents.commit_message(status, record)
                    if status == "resolved"
                    else (f"incident {record['id']}: links updated")
                )
                self.deps.registry.commit([path], message)
            return self._see_other(f"/incidents/{incident_id}")

        def _incident_report(self, incident_id: str, text: str) -> None:
            """AN2: raport po incydencie `incidents/INC-n.md` (editor, admin), commit razem z rekordem."""
            page_token = token if suite is None else ""
            try:
                status, record, paths = self.deps.inbox.incidents.write_report(incident_id, text)
            except incidents.IncidentNotFound:
                return self._html(404, self._page("Incidents", "<h1>404</h1><p>No such incident.</p>"))
            except incidents.InvalidIncident as e:
                return self._incident_page(incident_id, page_token, error=str(e), report_draft=text)
            if status == "updated":
                self.deps.registry.commit(paths, f"incident {record['id']}: report by {self._decider()}"[:120])
            return self._see_other(f"/incidents/{incident_id}")

        def _incident_action_problem(self, incident_id: str, raw: str) -> None:
            """AN2: działanie z raportu jako zgłoszenie problemu (PRB, kanał `postmortem`); drugie kliknięcie nie
            zakłada drugiego zgłoszenia."""
            page_token = token if suite is None else ""
            try:
                record = self.deps.inbox.incidents.get(incident_id)
            except incidents.IncidentNotFound:
                return self._html(404, self._page("Incidents", "<h1>404</h1><p>No such incident.</p>"))
            actions = incidents.report_actions(self.deps.inbox.incidents.read_report(incident_id) or "")
            index = int(raw) if raw.isdigit() else 0
            if not 1 <= index <= len(actions):
                return self._incident_page(incident_id, page_token, error="This action is not in the report any more.")
            action = actions[index - 1]
            if incidents.action_problem(self.deps.inbox.problems.all(), record, action) is None:
                try:
                    self.deps.inbox.problems.record(
                        incidents.action_problem_draft(record, action, reporter=self._decider())
                    )
                except InvalidProblem as e:
                    return self._incident_page(incident_id, page_token, error=str(e))
            return self._see_other(f"/incidents/{incident_id}")

        def _run_review_page(
            self,
            page_token: str,
            month: str,
            *,
            error: str = "",
            drafts: Mapping[str, Mapping[str, Any]] | None = None,
            status: int = 200,
        ) -> None:
            body = run_review_views.page_html(
                run_review.RunReviewStore(self.deps.registry).all(),
                selected=month or None,
                now=clock(),
                token=page_token,
                manages=self._manages_incidents(),
                error=error,
                drafts=drafts,
                reported=run_review.factory_reports(
                    self.deps.inbox.problems.all(), run_review.RunReviewStore(self.deps.registry).all()
                ),
            )
            return self._html(status, self._page("Run review", body))

        def _run_review_prepare(self, month: str) -> None:
            """AN9: próbka miesiąca (editor, admin; konsola odmówiła wcześniej innym rolom), jeden commit rejestru;
            drugi raz ten sam miesiąc tylko prowadzi do rundy."""
            page_token = token if suite is None else ""
            store = run_review.RunReviewStore(self.deps.registry)
            try:
                store.prepare(
                    month,
                    self.deps.inbox.changes.all(status=None),
                    self.deps.inbox.runs.list(),
                    self.deps.inbox.incidents.all(),
                    [i for i in self.deps.inbox.items(status=None) if i.get("kind") == "gate"],
                )
            except run_review.InvalidRound as e:
                return self._run_review_page(page_token, "", error=str(e), status=400)
            except run_review.AlreadyPrepared:
                pass
            return self._see_other(f"/run-review?month={month}")

        def _run_review_action(self, month: str, action: str, one: Callable[[str], str]) -> None:
            """AN9: notatka do zmiany z próbki albo zamknięcie rundy (editor, admin)."""
            page_token = token if suite is None else ""
            store = run_review.RunReviewStore(self.deps.registry)
            change = one("change").strip()
            note = {k: one(k) for k in ("what", "first_step", "category", "fix", "missed_question")}
            try:
                if action == "close":
                    store.close(month)
                else:
                    store.save_note(month, change, note)
            except run_review.RoundNotFound:
                return self._html(404, self._page("Run review", "<h1>404</h1><p>No such review round.</p>"))
            except run_review.InvalidRound as e:
                return self._run_review_page(page_token, month, error=str(e), drafts={change: note}, status=400)
            except run_review.RoundClosed as e:
                return self._run_review_page(page_token, month, error=str(e), status=409)
            return self._see_other(f"/run-review?month={month}", f"note-{change}" if action == "note" else "")

        def _run_review_factory(self, category: str, month: str) -> None:
            """AN9: kategoria z naprawą jako zgłoszenie problemu do fabryki (PRB, kanał `postmortem`; editor,
            admin); drugie kliknięcie nie zakłada drugiego zgłoszenia."""
            page_token = token if suite is None else ""
            back = month if run_review.valid_month(month) else ""
            rounds = run_review.RunReviewStore(self.deps.registry).all()
            if run_review.factory_problem(self.deps.inbox.problems.all(), category) is None:
                try:
                    draft = run_review.factory_problem_draft(
                        rounds,
                        category,
                        reporter=self._decider(),
                        run_urls=run_review.run_urls(self.deps.inbox.runs.list()),
                    )
                    self.deps.inbox.problems.record(draft)
                except (run_review.InvalidRound, InvalidProblem) as e:
                    return self._run_review_page(page_token, back, error=str(e), status=400)
            return self._see_other(f"/run-review?month={back}" if back else "/run-review", "categories")

        def _see_other(self, location: str, fragment: str = "") -> None:
            if suite is None:
                location += ("&" if "?" in location else "?") + f"t={quote(token)}"
            location += f"#{fragment}" if fragment else ""
            self.send_response(303)
            self.send_header("location", location)
            self.send_header("content-length", "0")
            self.end_headers()
            return None

        def _absence(self, absence_id: str | None, one: Callable[[str], str]) -> None:
            """Zapis albo odwołanie nieobecności (N1, OM1 §5.3): za siebie, admin także za innych."""
            assert self.session is not None  # noqa: S101 — trasa istnieje tylko w trybie suity, po sesji
            me = {"sub": self.session.sub, "name": self.session.name}
            store = operating_model.Absences(self.deps.registry.root, now=self.deps.registry.now)
            try:
                if absence_id is not None:
                    store.cancel(absence_id, by=me, admin=self.session.admin)
                else:
                    person = me
                    chosen = one("person").strip()
                    if chosen and chosen != me["sub"]:
                        if not self.session.admin:
                            return self._html(403, "<h1>403</h1><p>Only an admin records someone else's absence.</p>")
                        known = self.deps.people.get(chosen)
                        if known is None:
                            return self._html(400, "<h1>400</h1><p>No such person signed in here.</p>")
                        person = {"sub": chosen, "name": str(known.get("name") or chosen)}
                    try:
                        start, end = date.fromisoformat(one("from")), date.fromisoformat(one("to"))
                    except ValueError:
                        return self._html(400, "<h1>400</h1><p>From and To are dates (YYYY-MM-DD).</p>")
                    store.add(person=person, start=start, end=end, by=me, note=one("note"))
            except PermissionError as e:
                return self._html(403, f"<h1>403</h1><p>{_escape(str(e))}</p>")
            except LookupError as e:
                return self._html(404, f"<h1>404</h1><p>{_escape(str(e))}</p>")
            except ValueError as e:
                return self._html(400, f"<h1>400</h1><p>{_escape(str(e))}</p>")
            self.send_response(303)
            self.send_header("location", "/operating-model")
            self.send_header("content-length", "0")
            self.end_headers()
            return None

        def _ai_refusal(self) -> str | None:
            """Dlaczego ta osoba nie zmieni tu inwentarza AI (DO4), albo None."""
            if self.session is None or not self.session.admin:
                return "Only an admin of the organization changes the AI inventory."
            if not ai_inventory.editable(self.deps.registry):
                return f"The AI inventory comes from {ai_inventory.ENV_PATH}; change it where that file is managed."
            return None

        def _ai_people(self) -> list[tuple[str, str]]:
            return [(p.sub, p.name) for p in self.deps.people.all()]

        def _ai_form(self, sid: str | None) -> None:
            """GET formularza wpisu inwentarza AI (dodanie albo zmiana); tylko admin, plik w rejestrze i czytelny."""
            refusal = self._ai_refusal()
            if refusal is not None:
                status = 403 if self.session is None or not self.session.admin else 409
                return self._html(status, self._page("AI inventory", f"<h1>{status}</h1><p>{_escape(refusal)}</p>"))
            try:
                inventory = ai_inventory.load(self.deps.registry)
            except ai_inventory.InvalidInventory as e:
                return self._html(409, self._page("AI inventory", f"<h1>409</h1><p>{_escape(str(e))}</p>"))
            system = None
            if sid is not None:
                system = next((s for s in (inventory or {}).get("systems", []) if s.get("id") == sid), None)
                if system is None:
                    return self._html(404, self._page("AI inventory", "<h1>404</h1><p>No such AI system.</p>"))
            body = ai_views.system_form_html(
                system, people=self._ai_people(), base=str((inventory or {}).get("updated_at") or ""), new=sid is None
            )
            return self._html(200, self._page("AI inventory", body))

        def _ai_save(self, sid: str | None, one: Callable[[str], str], many: Callable[[str], list[str]]) -> None:
            """POST wpisu inwentarza AI: sprawdzenie, zapis z historią i commitem; błąd wraca w formularzu."""
            assert self.session is not None and suite is not None  # noqa: S101 — trasa istnieje tylko w trybie suity
            refusal = self._ai_refusal()
            if refusal is not None:
                status = 403 if not self.session.admin else 409
                return self._html(status, self._page("AI inventory", f"<h1>{status}</h1><p>{_escape(refusal)}</p>"))
            try:
                inventory = ai_inventory.load(self.deps.registry)
            except ai_inventory.InvalidInventory as e:
                return self._html(409, self._page("AI inventory", f"<h1>409</h1><p>{_escape(str(e))}</p>"))
            old = None
            if sid is not None:
                old = next((s for s in (inventory or {}).get("systems", []) if s.get("id") == sid), None)
                if old is None:
                    return self._html(404, self._page("AI inventory", "<h1>404</h1><p>No such AI system.</p>"))
            people = self._ai_people()
            system, problems = ai_views.system_from_form(one, many, old=old, people=people)

            def again(status: int, error: str) -> None:
                body = ai_views.system_form_html(system, people=people, base=one("base"), new=sid is None, error=error)
                return self._html(status, self._page("AI inventory", body))

            if problems:
                return again(400, "; ".join(problems))
            me = {"sub": self.session.sub, "name": self.session.name}
            try:
                checked = ai_inventory.check_change(old, system, clock().date())
                new = ai_inventory.with_system(
                    inventory,
                    checked,
                    organization=self.session.organization or suite.config.organization,
                    new=old is None,
                )
                _, warning = ai_inventory.save(
                    self.deps.registry, new, by=me, base=one("base"), what=ai_views.describe_change(old, checked)
                )
            except ai_inventory.Conflict as e:
                return again(409, str(e))
            except ai_inventory.NotEditable as e:
                return self._html(409, self._page("AI inventory", f"<h1>409</h1><p>{_escape(str(e))}</p>"))
            except ai_inventory.InvalidInventory as e:
                return again(400, str(e))
            if warning:
                body = ai_views.inventory_html(self.deps.registry, "", clock().date(), admin=True, notice=warning)
                return self._html(200, self._page("AI inventory", body))
            self.send_response(303)  # po POST: GET inwentarza przy zapisanym wpisie
            self.send_header("location", f"/ai#system-{checked['id']}")
            self.send_header("content-length", "0")
            self.end_headers()
            return None

        def _om_rule(self, remove: bool, one: Callable[[str], str]) -> None:
            """Zmiana reguły operating modelu (domyślnej albo typu) albo usunięcie reguły typu; tylko admin."""
            assert self.session is not None  # noqa: S101 — trasa istnieje tylko w trybie suity, po sesji
            if not self.session.admin:
                return self._html(403, "<h1>403</h1><p>Only an admin changes the operating model.</p>")
            me = {"sub": self.session.sub, "name": self.session.name}
            dtype = one("type").strip() or None
            try:
                model = operating_model.load(self.deps.registry)
                if remove:
                    if dtype is None or model is None:
                        return self._html(400, "<h1>400</h1><p>Which type?</p>")
                    new = operating_model.without_type(model, dtype)
                    what = f"removed the rule for {dtype}"
                else:
                    rule = _om_rule_from_form(self.deps, model, dtype, one)
                    new = operating_model.with_rule(model, dtype, rule)
                    what = f"set the rule for {dtype}" if dtype else "set the default rule"
                    what += ": " + _om_describe(rule)
                operating_model.save(self.deps.registry, new, by=me, base=one("base"), what=what)
            except operating_model.NotEditable as e:
                return self._html(409, f"<h1>409</h1><p>{_escape(str(e))}</p>")
            except operating_model.Conflict as e:
                return self._html(409, f"<h1>409</h1><p>{_escape(str(e))}</p>")
            except LookupError as e:
                return self._html(404, f"<h1>404</h1><p>{_escape(str(e))}</p>")
            except ValueError as e:  # InvalidModel i złe pola formularza
                return self._html(400, f"<h1>400</h1><p>{_escape(str(e))}</p>")
            self.send_response(303)
            self.send_header("location", "/operating-model")
            self.send_header("content-length", "0")
            self.end_headers()
            return None

        def _draft_action(self, draft_id: str, action: str, one: Callable[[str], str]) -> None:
            """Zatwierdzenie albo odrzucenie szkicu decyzji przez człowieka (rola decydująca sprawdzona wyżej)."""
            by = {"name": self._decider(), **({"sub": self.session.sub} if self.session is not None else {})}
            store = drafts.DecisionDrafts(self.deps.registry)
            try:
                if action == "approve":
                    store.approve(draft_id, one("sha256"), by=by)
                    info = (
                        f"<h1>Draft {_escape(draft_id)} approved</h1><p>The agent can now record it with "
                        "<code>record_decision</code> — within an hour, exactly this content.</p>"
                    )
                elif action == "replace":  # P4: ta sama treść jako zastąpienie podobnej decyzji
                    target = one("supersedes")
                    if not re.match(r"^DEC-[0-9]{1,9}$", target):
                        return self._html(400, "<h1>400</h1><p>Choose the decision to replace.</p>")
                    new = store.approve_replacing(draft_id, one("sha256"), target, by=by)
                    info = (
                        f"<h1>Draft {_escape(draft_id)} approved as replacing {_escape(target)}</h1><p>It is now "
                        f"<strong>{_escape(new['id'])}</strong>; the agent learns that from {_escape(draft_id)} and "
                        "records it with <code>record_decision</code> — within an hour, exactly this content.</p>"
                    )
                else:
                    if not one("reason").strip():
                        return self._html(400, "<h1>400</h1><p>Say why — the reason goes back to the agent.</p>")
                    store.reject(draft_id, one("sha256"), by=by, reason=one("reason"))
                    info = f"<h1>Draft {_escape(draft_id)} rejected</h1><p>The agent gets your reason.</p>"
            except drafts.DraftNotFound:
                return self._html(404, "<h1>404</h1><p>No such draft.</p>")
            except (drafts.DraftRefused, InvalidDecision, DecisionNotFound, CannotSupersede) as e:
                return self._html(409, f"<h1>409</h1><p>{_escape(str(e))}</p>")
            t = f"?t={_escape(one('t'))}" if suite is None else ""
            info += f'<p><a href="/drafts{t}">all drafts</a></p>'
            return self._html(200, self._page("Draft", info))

        def _topic_action(self, decision_id: str, action: str, one: Callable[[str], str]) -> None:
            """P6: człowiek zatwierdza tematy (może poprawić, po przecinku) albo odrzuca propozycję modelu."""
            by = {"name": self._decider(), **({"sub": self.session.sub} if self.session is not None else {})}
            try:
                if action == "approve":
                    names = [n for n in one("topics").split(",") if n.strip()]
                    topics.approve(self.deps.registry, decision_id, names, by=by)
                else:
                    topics.reject(self.deps.registry, decision_id, by=by)
            except topics.TopicRefused as e:
                code = 409 if "obowiązuje" in str(e) else 404 if "Nie ma" in str(e) else 400
                return self._html(code, f"<h1>{code}</h1><p>{_escape(str(e))}</p>")
            self.send_response(303)  # po POST: GET listy propozycji
            self.send_header("location", f"/decisions/topics?t={token}" if suite is None else "/decisions/topics")
            self.send_header("content-length", "0")
            self.end_headers()
            return None

        def _review_action(self, decision_id: str, action: str, one: Callable[[str], str]) -> None:
            """P5: wynik przeglądu decyzji — nadal obowiązuje, zastąp albo wycofaj (DR5); rola decydująca wyżej."""
            by = {"name": self._decider(), **({"sub": self.session.sub} if self.session is not None else {})}
            try:
                if action == "confirm":
                    review.confirm(self.deps.registry, decision_id, by=by, note=one("note"))
                elif action == "replace":
                    review.replace(self.deps.registry, decision_id, statement=one("statement"), why=one("why"), by=by)
                else:
                    review.withdraw(self.deps.registry, decision_id, why=one("why"), by=by)
            except review.ReviewRefused as e:
                code = 400 if "Podaj" in str(e) else 404 if "Nie ma" in str(e) else 409
                return self._html(code, f"<h1>{code}</h1><p>{_escape(str(e))}</p>")
            except (InvalidDecision, CannotSupersede) as e:
                return self._html(409, f"<h1>409</h1><p>{_escape(str(e))}</p>")
            self.send_response(303)  # po POST: GET listy przeglądu
            self.send_header("location", f"/review?t={token}" if suite is None else "/review")
            self.send_header("content-length", "0")
            self.end_headers()
            return None

        def _stale(self, problem_id: str, one: Callable[[str], str]) -> None:
            """DV6: decyzja o porzuconym zgłoszeniu — ten sam `ProblemStore.review_stale` co MCP."""
            outcome = one("outcome")
            statement = _sanitize_text(one("statement"), limit=800)
            why = _sanitize_text(one("why"), limit=2000)
            if not statement or not why:
                return self._html(400, "<h1>400</h1><p>The decision statement or the reason is missing.</p>")
            draft: Decision = {
                "statement": statement,
                "why": why,
                "decided_by": self._decider(),
                **self._decider_id(),
                "decided_at": clock().date().isoformat(),
                "drafted_by": "human",
                "kind": "triage",
                "source": {"kind": "console", "url": f"http://{host}:{port}/inbox", "excerpt": problem_id},
            }
            checked = self._triage_authority(problem_id, draft)
            if checked is None:
                return None
            draft = checked
            try:
                result = self.deps.inbox.problems.review_stale(problem_id, outcome, draft)
            except InvalidDecision as e:
                return self._html(409, f"<h1>409</h1><p>{_escape(str(e))}</p>")
            except LookupError as e:
                return self._html(404, f"<h1>404</h1><p>{_escape(str(e))}</p>")
            decision = result.get("decision") or {}
            return self._html(
                200,
                f"<h1>Decision recorded</h1><p>{_escape(decision.get('id'))}: {_escape(decision.get('statement'))}</p>",
            )

        def _triage(self, problem_id: str, one: Callable[[str], str]) -> None:
            """Triaż zgłoszenia przyciskiem (`ProblemStore.triage`); jedyna droga triażu."""
            outcome = one("outcome")
            if outcome not in ("accepted", "rejected", "parked", "duplicate"):
                return self._html(400, "<h1>400</h1><p>outcome: accepted, rejected, parked or duplicate.</p>")
            return_when = _sanitize_text(one("return_when"), limit=200) or None
            duplicate_of = one("duplicate_of").strip() or None
            if outcome == "parked" and not return_when:
                return self._html(409, "<h1>409</h1><p>Parking needs a return condition.</p>")
            if outcome == "duplicate" and not (duplicate_of and re.fullmatch(r"PRB-[0-9]{1,9}", duplicate_of)):
                return self._html(409, "<h1>409</h1><p>A duplicate needs its original (PRB-n).</p>")
            statement = _sanitize_text(one("statement"), limit=800)
            why = _sanitize_text(one("why"), limit=2000)
            if not statement or not why:
                return self._html(400, "<h1>400</h1><p>The decision statement or the reason is missing.</p>")
            reason = one("rejection_reason") or None
            if outcome == "rejected" and reason not in {v for v, _ in REJECTION_REASONS}:
                return self._html(409, "<h1>409</h1><p>A rejection needs a reason from the list.</p>")
            no_code = None
            if outcome == "rejected" and reason == "no_code":
                kind, how = one("no_code_kind"), _sanitize_text(one("no_code_how"), limit=2000)
                if kind not in {v for v, _ in NO_CODE_KINDS} or not how:
                    return self._html(409, "<h1>409</h1><p>“No code” needs a kind and what to do.</p>")
                no_code = {"kind": kind, "how": how}
            draft: Decision = {
                "statement": statement,
                "why": why,
                "decided_by": self._decider(),
                **self._decider_id(),
                "decided_at": clock().date().isoformat(),
                "drafted_by": "human",
                "kind": "triage",
                "source": {"kind": "console", "url": f"http://{host}:{port}/inbox", "excerpt": problem_id},
            }
            checked = self._triage_authority(problem_id, draft)
            if checked is None:
                return None
            draft = checked
            try:
                result = self.deps.inbox.problems.triage(
                    problem_id,
                    outcome,
                    draft,
                    rejection_reason=reason if outcome == "rejected" else None,
                    rejection_note=why if outcome == "rejected" else None,
                    return_when=return_when if outcome == "parked" else None,
                    duplicate_of=duplicate_of if outcome == "duplicate" else None,
                    no_code=no_code,
                )
            except InvalidDecision as e:
                return self._html(409, f"<h1>409</h1><p>{_escape(str(e))}</p>")
            except LookupError as e:
                return self._html(404, f"<h1>404</h1><p>{_escape(str(e))}</p>")
            decision = result.get("decision") or {}
            change = result.get("change") or (result.get("problem") or {}).get("change")
            info = (
                f"<h1>Decision recorded</h1><p>{_escape(decision.get('id'))}: {_escape(decision.get('statement'))}</p>"
            )
            if change:
                info += f'<p>Change <a href="/trace/{_escape(change)}?t={_escape(token)}">{_escape(change)}</a>.</p>'
            info += f'<p><a href="/problems?t={_escape(token)}">back to the reports</a></p>'
            return self._html(200, self._page("Decision recorded", info))

        def _team(self, item_id: str, action: str, fields: Mapping[str, list[str]], one: Callable[[str], str]) -> None:
            """„Ask team” (T4): `ask` i `close-ask` — decydent, `answer` — zapytany; potem z powrotem do skrzynki."""
            assert self.session is not None  # noqa: S101 — trasa tylko w trybie suity, po sprawdzeniu sesji
            me = consult.Person(sub=self.session.sub, name=self.session.name)
            try:
                item = self.deps.inbox.get(item_id)
            except LookupError:
                return self._html(404, "<h1>404</h1>")
            if item.get("status") != "open":
                return self._html(409, "<h1>409</h1><p>This item is already decided.</p>")
            try:
                if action == "ask":
                    known = {p.sub: p for p in _ask_candidates(self.deps, item, me.sub)[0]}
                    asked = [known[k[4:]] for k in fields if k.startswith("ask_") and k[4:] in known]
                    hours = int(one("hours")) if one("hours").isdigit() else 0
                    c = self.deps.consults.ask(
                        item_id, decider=me, asked=asked, options=list(_options_for(item["kind"])), hours=hours
                    )
                    # T6: zapytani dostają wiadomość w Slacku (DI Channels); błąd wysyłki nie cofa pytania.
                    channels = self.deps.inbox.channels
                    if channels.url:
                        at = self.deps.registry.now().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
                        self.deps.consults.record_notice(item_id, team_notify.notify_asked(channels, item, c, at=at))
                elif action == "answer":
                    self.deps.consults.answer(item_id, me, option=one("option"), reason=one("reason"))
                elif action in ("escalate", "give-back"):
                    return self._escalate(item, action, me, one)
                else:
                    view = self.deps.consults.view(item_id, me.sub)
                    if view is None or view["decider_sub"] != me.sub:
                        return self._html(403, "<h1>403</h1><p>Only the person who asked can close the question.</p>")
                    self.deps.consults.close(item_id)
            except consult.ConsultError as e:
                status = 403 if "not asked" in str(e) else 409
                return self._html(status, f"<h1>{status}</h1><p>{_escape(str(e))}</p>")
            self.send_response(303)
            self.send_header("location", "/inbox")
            self.send_header("content-length", "0")
            self.end_headers()

        def _escalate(self, item: dict[str, Any], action: str, me: consult.Person, one: Callable[[str], str]) -> None:
            """„Escalate” (T7, OM2): przekazanie decyzji o tej sprawie albo jej oddanie przez adresata."""
            item_id = item["id"]
            try:
                if action == "escalate":
                    to_sub = one("to")
                    target = self.deps.people.get(to_sub)
                    to = consult.Person(sub=to_sub, name=str((target or {}).get("name") or to_sub))
                    e = self.deps.escalations.escalate(
                        item, by=me, to=to, reason=one("reason"), question=one("question"), people=self.deps.people
                    )
                    view = self.deps.consults.view(item_id, me.sub)
                    if view is not None and view["status"] == "open":
                        self.deps.consults.close(item_id)  # pytanie do zespołu zamyka się z tym, co zebrano
                    channels = self.deps.inbox.channels
                    if channels.url:
                        at = self.deps.registry.now().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
                        self.deps.escalations.record_notice(
                            item_id, team_notify.notify_escalated(channels, item, e, at=at)
                        )
                else:
                    self.deps.escalations.give_back(item_id, me, note=one("note"))
            except escalate.EscalationError as err:
                status = 403 if "only the person" in str(err) else 409
                return self._html(status, f"<h1>{status}</h1><p>{_escape(str(err))}</p>")
            self.send_response(303)
            self.send_header("location", "/inbox")
            self.send_header("content-length", "0")
            self.end_headers()
            return None

        def _html(self, status: int, body: str) -> None:
            page = body if body.startswith("<!doctype") else self._page(_status_title(status), body)
            if shared and self.session is not None and self.session.organization:
                page = _with_organization(page, self.session.organization)
            data = page.encode("utf-8")
            self.send_response(status)
            self.send_header("content-type", "text/html; charset=utf-8")
            self.send_header("content-length", str(len(data)))
            self.send_header("content-security-policy", _csp())
            self.send_header("x-frame-options", "DENY")
            self.send_header("referrer-policy", "same-origin")
            self.send_header("x-content-type-options", "nosniff")
            self.send_header("cache-control", "no-store")  # strony z danymi rejestru i jednorazowym tokenem (P3b)
            self.end_headers()
            self.wfile.write(data)

        def _raw(self, status: int, data: bytes, content_type: str, *, cache: str = "") -> None:
            self.send_response(status)
            self.send_header("content-type", content_type)
            self.send_header("content-length", str(len(data)))
            if cache:
                self.send_header("cache-control", cache)
            self.send_header("content-security-policy", _csp())
            self.send_header("x-frame-options", "DENY")
            self.send_header("referrer-policy", "same-origin")
            self.send_header("x-content-type-options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            path = urlsplit(self.path).path
            sys.stderr.write(f"pdi-console: {self.command} {path} {args[1] if len(args) > 1 else ''}\n")

    return ThreadedHTTPServer((host, port), Handler)


def given_token(*, given: str) -> str:
    """Pomocniczo w widokach: zwraca `given` (do użycia jako wartość `?t=`), żeby mypy nie marudził."""
    return given


def _collect_answers(item: dict[str, Any], fields: Mapping[str, list[str]]) -> list[dict[str, str]] | None:
    """Odpowiedzi na pytania pozycji skrzynki; obsługuje stringi i kształt N19 (options/other)."""
    questions = item.get("questions") or []
    if not questions:
        return None
    collected: list[dict[str, str]] = []
    for i, q in enumerate(questions):
        raw_values = fields.get(f"answer_{i}") or []
        raw = raw_values[0] if raw_values else ""
        if not raw:
            raise Refused(f"question {i + 1} has no answer")
        if isinstance(q, dict) and isinstance(q.get("options"), list):
            text = q.get("question") or ""
            if raw == "__other__":
                if not q.get("other"):
                    raise Refused(f"question {i + 1} does not allow “other”")
                other_values = fields.get(f"answer_{i}_other") or []
                other = other_values[0] if other_values else ""
                answer = _sanitize_text(other, limit=800)
                if not answer:
                    raise Refused(f"question {i + 1}: “other” has no text")
            else:
                known = {str(opt.get("value")): opt for opt in q["options"] if isinstance(opt, dict)}
                if raw not in known:
                    raise Refused(f"question {i + 1}: unknown option")
                option = known[raw]
                answer = _sanitize_text(option.get("label") or option.get("value"), limit=800)
            collected.append({"question": str(text), "answer": answer})
        else:
            collected.append({"question": str(q), "answer": _sanitize_text(raw, limit=800)})
    return collected


def sessions_file(path: Path) -> Path:
    """Plik sesji obok wskazanego w `PDI_CONSOLE_SESSIONS_FILE`: `<nazwa>-v2<rozszerzenie>` (wielodostępność, krok 3).

    Starszy obraz po wycofaniu czyta dalej swój plik i nie widzi sesji z organizacją."""
    return path.with_name(f"{path.stem}-v2{path.suffix}")


def main() -> None:
    try:
        tenants = tenancy.Tenants.from_env()
        tenants.check()  # pliki połączeń otwierają się, żaden sekret się nie powtarza (krok 5)
    except RuntimeError as e:
        raise SystemExit(str(e)) from e
    registry = tenants.default
    try:
        suite_config = suite_login.config_from_env(os.environ)
    except ValueError as e:
        raise SystemExit(str(e)) from e
    token = os.environ.get("PDI_CONSOLE_TOKEN") or ""
    if not token and suite_config is None:
        raise SystemExit("Brak PDI_CONSOLE_TOKEN — token sesji konsoli (albo PDI_SUITE_* — logowanie przez suitę).")
    try:
        service = service_config(os.environ, suite=suite_config is not None)
    except ValueError as e:
        raise SystemExit(str(e)) from e
    checkout_raw = os.environ.get("PDI_DISPATCH_CHECKOUT")
    checkout = Path(checkout_raw) if checkout_raw else None
    if service.public_url and (os.environ.get("PDI_DISPATCH") == "local" or checkout is not None):
        # Za proxy nie ma klonu produktu ani piaskownicy faz: fazy uruchamia workflow GitHuba, pliki są z GitHuba.
        raise SystemExit(
            "Konsola za proxy (PDI_CONSOLE_PUBLIC_URL) nie uruchamia faz lokalnie i nie czyta klonu: usuń "
            "PDI_DISPATCH=local i PDI_DISPATCH_CHECKOUT; fazy i pliki zmiany idą przez PDI_DISPATCH_REPO."
        )
    try:
        files = change_files.from_env(os.environ, checkout=checkout, git=_git_run)
    except ValueError as e:
        raise SystemExit(str(e)) from e
    try:
        home = suite_home_url(os.environ) if suite_config is not None else None
    except ValueError as e:
        raise SystemExit(str(e)) from e
    dispatch = tenancy.connections(registry).dispatch
    deps = Deps(registry, checkout=checkout, inbox=inbox_from_env(registry), files=files, dispatch=dispatch)
    organizations = Organizations(
        deps, tenants, default_alias=suite_config.organization if suite_config is not None else ""
    )
    sessions = os.environ.get("PDI_CONSOLE_SESSIONS_FILE") or ""
    store = (
        sessions_file(Path(sessions)) if sessions else (registry.root / SESSIONS_FILE if service.public_url else None)
    )
    suite = (
        suite_login.SuiteLogin(suite_config, store=store, usable=organizations.usable)
        if suite_config is not None
        else None
    )
    switcher = (
        suite_apps.SuiteApps(suite_config, suite_apps.applications_url(home))
        if suite_config is not None and home
        else None
    )
    server = make_server(
        deps, token=token or secrets.token_urlsafe(32), host=service.listen, port=service.port, suite=suite,
        public_url=service.public_url, suite_home=home, apps=switcher, organizations=organizations,
        permissions=agent_permissions.SuiteAgentPermissions(suite_config) if suite_config is not None else None,
    )  # fmt: skip
    where = service.public_url or f"http://{service.listen}:{service.port}"
    sys.stderr.write(f"pdi-console: nasłuchuje na {service.listen}:{service.port}, adres {where}/\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
