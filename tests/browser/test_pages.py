"""Strony konsoli w Chromium (docs/plan-redesign-suity.md, zasada 9 i krok P2): prawdziwy serwer konsoli na
127.0.0.1 z danymi testów jednostkowych, każda strona w szerokości komputera i telefonu. Strona musi przejść reguły
WCAG 2.2 A i AA z axe-core (także kontrast), przewijać się tylko w pionie i nie zapisać błędu w konsoli przeglądarki
(odmowa CSP jest takim błędem). Zrzut każdej strony trafia do `tests/browser/screenshots/`; CI trzyma je jako artefakt.

Uruchomienie: `uv sync --group browser`, potem `uv run pytest tests/browser`. Chromium bierze Playwright
(`uv run playwright install chromium`) albo zmienna `CHROMIUM_PATH`.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import Browser, Page, sync_playwright
from playwright.sync_api import Error as PlaywrightError

from pdi import console, tenancy
from pdi.dispatch import DispatchConfig
from pdi.drafts import DecisionDrafts
from pdi.inbox import Inbox
from pdi.problems import ProblemStore
from pdi.registry import Registry
from pdi.run_review import RunReviewStore
from tests.conftest import draft
from tests.test_ai_views import seed_ai
from tests.test_ask_team import people
from tests.test_console import TOKEN, _problem_draft, _seed_runs, _write_change, _write_inbox_gate
from tests.test_console_organizations import Multi, roles
from tests.test_console_suite import APPS, Console, FakeIssuer, StubApps, _person
from tests.test_incidents import opened
from tests.test_test_trust import flaky_event

SHOTS = Path(__file__).parent / "screenshots"
SUITE_HOME = "https://identity.example.test/admin"
VIEWPORTS = {"desktop": {"width": 1360, "height": 900}, "phone": {"width": 390, "height": 844}}
WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
NOW = datetime(2026, 11, 22, 12, 0, tzinfo=UTC)
QUESTIONS = [
    "Czy próg zostaje na 199 zł?",
    {
        "question": "Który wariant?",
        "options": [{"value": "a", "label": "A: jeden krok"}, {"value": "b", "label": "B: dwa kroki"}],
        "recommended": "a",
        "other": True,
    },
]


def _sample(registry: Registry) -> None:
    """Dane, przy których każda strona ma co pokazać: zmiany w trzech pasach, bramki z pytaniami, zgłoszenia do
    triażu, decyzje w dzienniku, przebiegi agentów i szkic decyzji."""
    registry.root.mkdir(parents=True, exist_ok=True)
    progress = {"message": "B2", "status": "waiting_gate", "cost_usd": 0.42, "phase": "requirements"}
    done = {"mode": "local", "status": "done"}
    _write_change(
        registry, "CHG-1", waiting=["B2"], dispatch={**done, "phase": "requirements", "last_progress": progress}
    )
    _write_change(registry, "CHG-2", waiting=["B5"], dispatch={**done, "phase": "delivery"})
    _write_change(registry, "CHG-3", waiting=["B6"])
    _write_change(registry, "CHG-12", dispatch={**done, "phase": "design"})
    # AN8: B5 zatwierdzana kilkanaście razy w kilka sekund — na stronie Flow ostrzeżenie przy bramce chronionej
    stamps = []
    for day in range(1, 13):
        stamps.append({"at": f"2026-12-{day:02d}T08:00:00Z", "what": "gate.requested", "gate": "B5"})
        stamps.append({"at": f"2026-12-{day:02d}T08:10:00Z", "what": "gate.decided", "gate": "B5",
                       "outcome": "approved", "decision": "DEC-1", "read": {"seconds": 6, "words": 900}})  # fmt: skip
    _write_change(registry, "CHG-20", status="done", history=stamps)
    _write_inbox_gate(registry, questions=QUESTIONS)
    _write_inbox_gate(registry, change="CHG-2", gate="B5", item_id="evt-2")
    # DV2 część 2, krok 1: zamknięta B1 z oceną ryzyka — pełny wiersz tabeli „Risk and gate outcome” na stronie Flow
    risk = {"level": "medium", "files": 3, "base": "origin/main", "items": [
        {"level": "medium", "category": "evidence-adr", "file": "src/retry/", "reason": "a new module without an ADR"},
        {"level": "low", "category": "dependencies", "reason": "a new dependency"}]}  # fmt: skip
    decided = _write_inbox_gate(registry, change="CHG-12", gate="B1", item_id="evt-ro")
    decided.update(status="decided", outcome="changes_requested", decided_at="2026-12-02T09:00:00Z", risk=risk)
    (registry.root / "inbox" / "evt-ro.yaml").write_text(json.dumps(decided), encoding="utf-8")
    ProblemStore(registry).record(_problem_draft())
    ProblemStore(registry).record(_problem_draft(title="Eksport do CSV gubi polskie znaki"))
    registry.record(draft(links={"chg": "CHG-1", "prb": "PRB-1", "tsk": "TSK-1"}))  # ślad CHG-1 ma decyzję
    registry.record(draft(statement="Bramka B5 wymaga wyniku testów z DI Quality dla commita artefaktu."))
    DecisionDrafts(registry).present(draft(statement="Limit kosztu przebiegu zostaje na 10 USD."))
    _seed_runs(registry)
    seed_ai(registry)
    inbox = Inbox(registry)  # AN2: otwarty incydent sev1 z pozycją „Rollback czy naprawa do przodu?” i rozwiązany
    inbox.receive(opened())
    inbox.receive(opened("evt-inc-2", source_id="alertmanager:search", severity="sev3", title="Search is slow"))
    inbox.incidents.resolve("INC-2", resolved_at="2026-12-19T09:52:00Z")
    inbox.incidents.write_report("INC-2", "# INC-2: Search is slow\n\n## Cause\n\nA missing index.\n\n"
                                 "## Actions\n\n- Add an alert on search latency\n")  # fmt: skip
    # DV8: rozwiązany sev2 bez testu regresji (strona incydentu, lista, Flow) i wynik z porażką „Known flaky”
    inbox.receive(opened("evt-inc-3", source_id="alertmanager:upload", title="Upload fails", detected_at=None,
                         opened_at="2026-11-01T09:00:00Z"))  # fmt: skip
    inbox.incidents.resolve("INC-3", resolved_at="2026-11-01T10:00:00Z")
    inbox.receive(flaky_event(change="CHG-1"))
    # AN9: runda listopada z jedną notatką — strona Run review ma próbkę, notatkę, formularze i kategorię
    reviews = RunReviewStore(registry)
    record, _ = reviews.prepare("2026-11", inbox.changes.all(status=None), inbox.runs.list(), inbox.incidents.all())
    reviews.save_note("2026-11", record["changes"][0]["change"], {"first_step": "delivery", "what": "Tests timed out",
                      "category": "slow tests", "fix": "Split the suite"})  # fmt: skip


@dataclass
class Opened:
    page: Page
    status: int
    errors: list[str] = field(default_factory=list)


@dataclass
class Site:
    """Konsola pod `base`; `query` dokleja token trybu lokalnego, `cookies` niosą sesje trybu suity."""

    base: str
    query: str = ""
    cookies: dict[str, str] = field(default_factory=dict)

    def url(self, path: str, *, bare: bool = False) -> str:
        return f"{self.base}{path}{'' if bare else self.query}"


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    """Przeglądarka na czas tego modułu, nie sesji: synchroniczny Playwright trzyma w wątku pętlę asyncio, a przy niej
    testy asynchroniczne reszty zestawu (`asyncio.run`) nie ruszają."""
    with sync_playwright() as p:
        path = os.environ.get("CHROMIUM_PATH")
        chromium = p.chromium.launch(executable_path=path) if path else p.chromium.launch()
        yield chromium
        chromium.close()


@pytest.fixture(scope="module")
def local(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Site]:
    """Konsola lokalna (token w adresie), zegar zatrzymany, żeby tablica Now i zrzuty nie zależały od dnia."""
    registry = Registry(tmp_path_factory.mktemp("local") / "registry", clock=lambda: NOW)
    _sample(registry)
    server = console.make_server(console.Deps(registry, checkout=None), token=TOKEN, port=0, clock=lambda: NOW)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield Site(f"http://127.0.0.1:{server.server_port}", query=f"?t={TOKEN}")
    server.shutdown()


@dataclass
class Suite:
    site: Site
    app: Console


@pytest.fixture(scope="module")
def suite(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Suite]:
    """Konsola w trybie suity (sesja z logowania) z trzema osobami: decydentką, adminem i kimś z rolą viewer."""
    registry = Registry(tmp_path_factory.mktemp("suite") / "registry")
    _sample(registry)
    patch = pytest.MonkeyPatch()
    # Z adresem suity i ustawieniami GitHuba: pasek górny ma przełącznik aplikacji, a admin sekcję Connected (P5).
    github = DispatchConfig(repo="acme/shop", token="test")  # noqa: S106 — token testowy
    app = Console(registry, FakeIssuer(), patch, suite_home=SUITE_HOME, dispatch=github)
    try:
        yield Suite(Site(app.site, cookies=people(app)), app)
    finally:
        app.close()
        patch.undo()


@pytest.fixture(scope="module")
def menu(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Suite]:
    """Konsola suity z listą aplikacji z usługi tożsamości (kontrakt 0.38.0): siatka otwiera menu aplikacji."""
    registry = Registry(tmp_path_factory.mktemp("menu") / "registry")
    _sample(registry)
    patch = pytest.MonkeyPatch()
    app = Console(
        registry, FakeIssuer(), patch, suite_home=SUITE_HOME, apps=StubApps(APPS[:5])
    )  # bez aplikacji z testu escapowania
    try:
        yield Suite(Site(app.site, cookies=people(app)), app)
    finally:
        app.close()
        patch.undo()


def _open(browser: Browser, url: str, size: str, cookie: str = "") -> Opened:
    """Otwiera stronę i zbiera błędy konsoli przeglądarki oraz żądania, które się nie udały."""
    context = browser.new_context(viewport=VIEWPORTS[size])  # type: ignore[arg-type]
    if cookie:
        name, _, value = cookie.partition("=")
        context.add_cookies([{"name": name, "value": value, "url": url}])
    page = context.new_page()
    opened = Opened(page, 0)
    page.on("console", lambda m: opened.errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: opened.errors.append(str(e)))
    page.on("requestfailed", lambda r: opened.errors.append(f"{r.url}: {r.failure}"))
    response = page.goto(url, wait_until="load")
    page.evaluate("() => document.fonts.ready.then(() => true)")
    opened.status = response.status if response else 0
    return opened


def _violations(page: Page) -> list[str]:
    """axe-core idzie przez protokół DevTools, więc CSP strony (żadnego skryptu) zostaje, jakie jest."""
    found: list[dict[str, Any]] = (
        Axe()
        .run(page, options={"runOnly": {"type": "tag", "values": WCAG}, "resultTypes": ["violations"]})
        .response["violations"]
    )
    return [
        f"{v['id']} ({v['impact']}): {v['help']} — " + ", ".join(" ".join(n["target"]) for n in v["nodes"][:3])
        for v in found
    ]


# Szerokości strony i pierwsze elementy, które wystają za prawą krawędź okna (żeby było wiadomo, co poprawić).
_MEASURE = """() => {
    const client = document.documentElement.clientWidth;
    const past = (e) => e.getBoundingClientRect().right > client + 1;
    const outer = [...document.querySelectorAll('body *')]
        .filter((e) => past(e) && !(e.parentElement && past(e.parentElement)));
    const name = (e) => e.tagName.toLowerCase() + (e.className ? '.' + String(e.className).split(' ').join('.') : '');
    return { scroll: document.documentElement.scrollWidth, client, past: outer.slice(0, 5).map(name) };
}"""
_LOADED_FONTS = "() => [...document.fonts].filter((f) => f.status === 'loaded').map((f) => f.family)"


def _sideways(page: Page) -> str:
    """Pusty napis, gdy strona mieści się w oknie; inaczej szerokości i pierwsze elementy za prawą krawędzią."""
    measured = page.evaluate(_MEASURE)
    if measured["scroll"] <= measured["client"]:
        return ""
    return f"{measured['scroll']}px in {measured['client']}px ({', '.join(measured['past'])})"


def _shot(page: Page, name: str) -> None:
    """Zrzut całej strony. Chromium bez okna bywa raz na wiele przebiegów bez gotowej klatki („Unable to capture
    screenshot”); wtedy jedna ponowna próba po chwili. Drugi błąd przerywa test."""
    SHOTS.mkdir(exist_ok=True)
    target = str(SHOTS / f"{name}.png")
    try:
        page.screenshot(path=target, full_page=True)
    except PlaywrightError:
        page.wait_for_timeout(500)
        page.screenshot(path=target, full_page=True)


def _check(opened: Opened, name: str, size: str, *, status: int = 200) -> None:
    page = opened.page
    assert opened.status == status
    _shot(page, f"{name}-{size}")
    # Odmowę (403, 404) Chromium zapisuje jako nieudane wczytanie; każdy inny wpis jest błędem.
    assert [e for e in opened.errors if not (status != 200 and f"status of {status}" in e)] == []
    assert _sideways(page) == "", "the page scrolls sideways"
    assert _violations(page) == []


LOCAL_PAGES = {
    "inbox": "/inbox",
    "problems": "/problems",
    "decisions": "/decisions",
    "board": "/board",
    "trace": "/trace/CHG-1",
    "gate": "/gate/evt-1",
    "autonomy": "/autonomy",
    "now": "/now",
    "discuss": "/discuss",
    "drafts": "/drafts",
    "draft": "/drafts/DRF-1",
    "flow": "/flow",
    "incidents": "/incidents",
    "incident": "/incidents/INC-1",
    "incident-report": "/incidents/INC-2",  # AN2 krok 4: raport, działania, formularz raportu
    "incident-no-regression-test": "/incidents/INC-3",  # DV8: „No regression test yet”
    "incident-gate": "/gate/incident-INC-1",
    "value": "/value",
    "run-review": "/run-review",
    "operating-model": "/operating-model",
    "ai": "/ai",
    "ai-log": "/ai/log",
}
# Strony, które w trybie suity pokazują więcej albo co innego: osoba i rola w menu, pytanie do zespołu, eskalacja,
# zatwierdzanie szkicu, reguły modelu operacyjnego; viewer widzi to samo bez formularzy decyzji.
SUITE_PAGES = {
    "suite-inbox": ("/inbox", "ola"),
    "suite-inbox-viewer": ("/inbox", "viewer"),
    "suite-gate": ("/gate/evt-1", "ola"),
    "suite-gate-viewer": ("/gate/evt-1", "viewer"),
    "suite-problems-viewer": ("/problems", "viewer"),
    "suite-draft": ("/drafts/DRF-1", "ola"),
    "suite-discuss": ("/discuss", "ola"),
    "suite-operating-model": ("/operating-model", "adm"),
    "suite-autonomy": ("/autonomy", "adm"),
    "suite-ai-viewer": ("/ai", "viewer"),
    "suite-ai-admin": ("/ai", "adm"),  # DO4: „Add AI system” i „Edit” tylko dla admina
    "suite-ai-new": ("/ai/systems/new", "adm"),
    "suite-ai-edit": ("/ai/systems/agent-jan", "adm"),
    "suite-ai-changes-viewer": ("/ai/changes", "viewer"),
    "suite-ai-log-viewer": ("/ai/log", "viewer"),
    "suite-value-viewer": ("/value", "viewer"),
    "suite-run-review-viewer": ("/run-review", "viewer"),  # AN9: odczyt bez formularzy
    "suite-run-review": ("/run-review", "ola"),
    "suite-incidents-viewer": ("/incidents", "viewer"),  # AN2: zgłoszenie każdej roli, bez rozwiązywania
    "suite-incident": ("/incidents/INC-1", "ola"),
    "suite-incident-gate": ("/gate/incident-INC-1", "ola"),
}


@pytest.mark.parametrize("size", VIEWPORTS)
@pytest.mark.parametrize("name", LOCAL_PAGES)
def test_a_local_page_passes_wcag_fits_the_window_and_logs_no_error(
    browser: Browser, local: Site, name: str, size: str
) -> None:
    opened = _open(browser, local.url(LOCAL_PAGES[name]), size)
    try:
        _check(opened, name, size)
    finally:
        opened.page.context.close()


@pytest.mark.parametrize("size", VIEWPORTS)
@pytest.mark.parametrize("name", SUITE_PAGES)
def test_a_suite_page_passes_wcag_fits_the_window_and_logs_no_error(
    browser: Browser, suite: Suite, name: str, size: str
) -> None:
    path, who = SUITE_PAGES[name]
    opened = _open(browser, suite.site.url(path), size, suite.site.cookies[who])
    try:
        _check(opened, name, size)
    finally:
        opened.page.context.close()


@pytest.mark.parametrize("size", VIEWPORTS)
def test_the_answer_without_a_token_is_a_card_that_passes_too(browser: Browser, local: Site, size: str) -> None:
    opened = _open(browser, local.url("/board", bare=True), size)
    try:
        _check(opened, "no-token", size, status=404)
        assert opened.page.locator(".dis-sidebar").count() == 0
    finally:
        opened.page.context.close()


@pytest.mark.parametrize("size", VIEWPORTS)
def test_a_refused_sign_in_is_a_card_that_passes_too(browser: Browser, suite: Suite, size: str) -> None:
    """Osoba spoza organizacji wraca od wystawcy pod `/callback` i dostaje odmowę: samą kartę, bez menu."""
    app = suite.app
    app.fake.claims = _person(["viewer"], organization=["globex"])
    status, headers, _, cookies = app.request("GET", "/login")
    assert status == 302
    login = next(c for c in cookies if c.startswith("pdi_login=")).split(";")[0]
    opened = _open(browser, suite.site.url(f"/callback?{app.fake.approve(headers['location'])}"), size, login)
    try:
        _check(opened, "sign-in-refused", size, status=403)
        assert opened.page.locator(".dis-sidebar").count() == 0
    finally:
        opened.page.context.close()


def test_the_text_is_set_in_the_suite_font_from_assets(browser: Browser, local: Site) -> None:
    opened = _open(browser, local.url("/inbox"), "desktop")
    try:
        loaded = opened.page.evaluate(_LOADED_FONTS)
        assert loaded and {f.strip("\"'") for f in loaded} == {"Inter"}
        family = opened.page.evaluate("() => getComputedStyle(document.querySelector('h1')).fontFamily")
        assert family.split(",")[0].strip("\"' ") == "Inter"
    finally:
        opened.page.context.close()


def test_on_a_phone_the_menu_folds_under_the_menu_button_and_opens_by_click_or_keyboard(
    browser: Browser, local: Site
) -> None:
    phone = _open(browser, local.url("/decisions"), "phone")
    try:
        page = phone.page
        entry = page.locator(".dis-sidebar a.dis-snav", has_text="Decision log")
        button = page.locator("label.dis-menu-button")
        assert not entry.is_visible(), "folded at first"
        assert button.is_visible()
        box = page.locator(".dis-sidebar").bounding_box()
        assert box is not None and box["height"] < 80, "the folded sidebar is one row"
        button.click()
        assert entry.is_visible(), "open after a click"
        _shot(page, "menu-open-phone")
        assert _sideways(page) == "" and _violations(page) == []
        button.click()
        assert not entry.is_visible(), "folded again"
        assert phone.errors == []
    finally:
        phone.page.context.close()
    keys = _open(browser, local.url("/decisions"), "phone")
    try:
        keys.page.keyboard.press("Tab")
        assert keys.page.evaluate("() => document.activeElement && document.activeElement.id") == "dd-menu"
        keys.page.keyboard.press("Space")
        assert keys.page.locator(".dis-sidebar a.dis-snav", has_text="Decision log").is_visible()
    finally:
        keys.page.context.close()
    desk = _open(browser, local.url("/decisions"), "desktop")
    try:
        assert not desk.page.locator("label.dis-menu-button").is_visible()
        assert desk.page.locator(".dis-sidebar a.dis-snav", has_text="Decision log").is_visible()
    finally:
        desk.page.context.close()


def test_a_viewer_sees_no_decision_form_and_a_decider_does(browser: Browser, suite: Suite) -> None:
    """Formularze decyzji chowa klasa na `<body>` z arkusza spod `/assets/`, nie styl w stronie."""
    form = 'form[action^="/inbox/evt-2/decide"]'
    viewer = _open(browser, suite.site.url("/inbox"), "desktop", suite.site.cookies["viewer"])
    try:
        assert viewer.page.locator(form).count() == 1 and not viewer.page.locator(form).is_visible()
        assert viewer.page.get_by_text(console.READ_ONLY_NOTE).is_visible()
    finally:
        viewer.page.context.close()
    decider = _open(browser, suite.site.url("/inbox"), "desktop", suite.site.cookies["ola"])
    try:
        assert decider.page.locator(form).is_visible()
    finally:
        decider.page.context.close()


@pytest.mark.parametrize("size", VIEWPORTS)
def test_the_switcher_and_the_connected_section_show_for_the_right_people(
    browser: Browser, suite: Suite, size: str
) -> None:
    """P5: ikona siatki prowadzi do strony startowej suity dla każdej roli; Connected z „Manage ›” widzi tylko admin.
    Na telefonie sekcja jest w menu pod przyciskiem, a przełącznik mieści się w pasku."""
    connections = f"{SUITE_HOME}/o/acme/connections"
    admin = _open(browser, suite.site.url("/inbox"), size, suite.site.cookies["adm"])
    try:
        page = admin.page
        switcher = page.get_by_role("link", name="DI Suite applications")
        assert switcher.is_visible() and switcher.get_attribute("href") == SUITE_HOME
        box = switcher.bounding_box()
        assert box is not None and box["width"] >= 24 and box["height"] >= 24  # cel dotyku, WCAG 2.5.8
        if size == "phone":
            page.locator("label.dis-menu-button").click()
        section = page.get_by_role("navigation", name="Connected")
        assert section.get_by_role("link", name="Manage ›").get_attribute("href") == connections
        row = section.get_by_role("link", name="GitHub")
        assert row.is_visible() and row.get_attribute("href") == f"{connections}#tool-github"
        assert row.locator("img.dis-snav__logo").evaluate("i => i.complete && i.naturalWidth > 0")
        assert row.locator(".dis-pill--ok").inner_text() == "Connected"
        _shot(page, f"suite-connected-{size}")
        assert _sideways(page) == "" and _violations(page) == [] and admin.errors == []
    finally:
        admin.page.context.close()
    editor = _open(browser, suite.site.url("/inbox"), size, suite.site.cookies["ola"])
    try:
        assert editor.page.get_by_role("link", name="DI Suite applications").is_visible()
        assert editor.page.get_by_role("navigation", name="Connected").count() == 0
    finally:
        editor.page.context.close()


@pytest.mark.parametrize("size", VIEWPORTS)
def test_the_grid_opens_the_applications_menu(browser: Browser, menu: Suite, size: str) -> None:
    """Krok 3 menu (W5): siatka to przycisk menu bez skryptu (`<details>`); menu pokazuje aplikacje osoby ze znakami,
    linki prowadzą pod adresy z usługi tożsamości, a otwarte menu mieści się w oknie i przechodzi axe."""
    opened = _open(browser, menu.site.url("/inbox"), size, menu.site.cookies["viewer"])
    try:
        page = opened.page
        assert page.get_by_role("link", name="DI Suite applications").count() == 0
        grid = page.locator("summary.dis-iconbtn")
        box = grid.bounding_box()
        assert box is not None and box["width"] >= 24 and box["height"] >= 24  # cel dotyku, WCAG 2.5.8
        switcher = page.locator(".dis-switcher")
        assert not switcher.is_visible()
        grid.click()
        assert switcher.is_visible()
        release = switcher.get_by_role("link", name="DI Release")
        assert release.is_visible() and release.get_attribute("href") == "https://release.example.test/"
        assert release.locator("img").evaluate("i => i.complete && i.naturalWidth > 0")
        assert switcher.get_by_role("link", name="DI Definition").count() == 0
        assert switcher.get_by_text("No access").is_visible() and switcher.get_by_text("No page here").is_visible()
        current = switcher.locator('[aria-current="page"]')
        assert current.inner_text() == "DI Decision"
        menu_box = switcher.bounding_box()
        width = page.evaluate("() => document.documentElement.clientWidth")
        assert menu_box is not None and menu_box["x"] >= 0 and menu_box["x"] + menu_box["width"] <= width + 1
        _shot(page, f"suite-apps-menu-{size}")
        assert _sideways(page) == "" and _violations(page) == [] and opened.errors == []
    finally:
        opened.page.context.close()


def test_the_gate_page_has_one_main_button_and_a_viewer_has_none(browser: Browser, suite: Suite) -> None:
    """Jeden czarny przycisk na ekranie (zasada 2); widzowi chowa go ta sama klasa na `<body>` co formularz."""
    main = ".dd-content .dis-btn--primary"
    decider = _open(browser, suite.site.url("/gate/evt-1"), "desktop", suite.site.cookies["ola"])
    try:
        assert decider.page.locator(main).count() == 1
        assert decider.page.get_by_role("button", name="Record decision").is_visible()
        assert decider.page.locator("form#dd-gate").is_visible()
    finally:
        decider.page.context.close()
    viewer = _open(browser, suite.site.url("/gate/evt-1"), "desktop", suite.site.cookies["viewer"])
    try:
        assert not viewer.page.locator(main).is_visible() and not viewer.page.locator("form#dd-gate").is_visible()
        assert viewer.page.get_by_text(console.READ_ONLY_NOTE).is_visible()
    finally:
        viewer.page.context.close()


def test_a_gate_is_decided_on_its_own_page_by_choosing_a_card(
    browser: Browser, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Strona bramki (D4): karta wyboru, uzasadnienie i przycisk poza formularzem (`form=`) wysyłają tę samą decyzję
    co karta w skrzynce; bez wybranej karty przeglądarka formularza nie wyśle."""
    registry = Registry(tmp_path / "registry")
    registry.root.mkdir(parents=True)
    _write_change(registry, "CHG-2", waiting=["B5"])
    _write_inbox_gate(registry, change="CHG-2", gate="B5", item_id="evt-2")
    deps = console.Deps(registry, checkout=None)
    monkeypatch.setattr(deps.inbox, "_check_pr", lambda item: None)
    server = console.make_server(deps, token=TOKEN, port=0, clock=lambda: NOW)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    opened = _open(browser, f"http://127.0.0.1:{server.server_port}/inbox/evt-2?t={TOKEN}", "desktop")
    try:
        page = opened.page
        assert page.url.endswith(f"/gate/evt-2?t={TOKEN}")  # stary adres pozycji prowadzi na stronę bramki
        page.locator('textarea[name="statement"]').fill("Plan wraca do poprawki.")
        page.locator('textarea[name="why"]').fill("Brakuje wyniku testów dla commita artefaktu.")
        record = page.get_by_role("button", name="Record decision")
        record.click()  # nic nie wybrano: pole wymagane zatrzymuje wysłanie
        assert page.url.endswith(f"/gate/evt-2?t={TOKEN}") and Inbox(registry).items(status="decided") == []
        card = page.locator("label.dd-choice", has_text="Ask for changes")
        card.click()
        assert page.locator('input[name="outcome"][value="changes_requested"]').is_checked()
        violet = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--violet').trim()")
        probe = "c => { const p = document.createElement('i'); p.style.color = c; document.body.append(p); "
        probe += "const v = getComputedStyle(p).color; p.remove(); return v; }"
        assert card.evaluate("e => getComputedStyle(e).borderTopColor") == page.evaluate(probe, violet)
        _shot(page, "gate-chosen-desktop")
        with page.expect_navigation() as navigation:
            record.click()
        opened.status = navigation.value.status
        _check(opened, "gate-decided", "desktop")
        decided = Inbox(registry).items(status="decided")
        assert [(i["id"], i["outcome"]) for i in decided] == [("evt-2", "changes_requested")]
        # pozycja zamknięta: strona bramki pokazuje wynik, bez formularza i bez głównego przycisku
        opened.status = (
            page.goto(f"http://127.0.0.1:{server.server_port}/gate/evt-2?t={TOKEN}") or navigation.value
        ).status
        _check(opened, "gate-closed", "desktop")
        assert page.locator("form").count() == 0 and page.locator(".dd-content .dis-btn--primary").count() == 0
    finally:
        opened.page.context.close()
        server.shutdown()


def test_a_gate_is_decided_from_the_page_under_the_content_security_policy(
    browser: Browser, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Formularz ze strony dochodzi do serwera (`form-action 'self'`, nagłówek Origin z przeglądarki), a strona
    z wynikiem spełnia te same warunki co pozostałe."""
    registry = Registry(tmp_path / "registry")
    registry.root.mkdir(parents=True)
    _write_change(registry, "CHG-2", waiting=["B5"])
    _write_inbox_gate(registry, change="CHG-2", gate="B5", item_id="evt-2")
    deps = console.Deps(registry, checkout=None)
    monkeypatch.setattr(deps.inbox, "_check_pr", lambda item: None)
    server = console.make_server(deps, token=TOKEN, port=0, clock=lambda: NOW)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    opened = _open(browser, f"http://127.0.0.1:{server.server_port}/inbox?t={TOKEN}", "desktop")
    try:
        form = opened.page.locator('form[action^="/inbox/evt-2/decide"]')
        form.locator('textarea[name="statement"]').fill("Bramka B5 zatwierdzona.")
        form.locator('textarea[name="why"]').fill("Testy przeszły na commicie artefaktu.")
        with opened.page.expect_navigation() as navigation:
            form.locator('button[name="outcome"][value="approved"]').click()
        opened.status = navigation.value.status
        _check(opened, "decided", "desktop")
        assert [i["id"] for i in Inbox(registry).items(status="decided")] == ["evt-2"]
    finally:
        opened.page.context.close()
        server.shutdown()


@pytest.fixture(scope="module")
def organizations(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Suite]:
    """Konsola nad dwiema organizacjami (wielodostępność, krok 3) z listą aplikacji: przełącznik obok menu suity."""
    root = tmp_path_factory.mktemp("organizations")
    (root / "registries").mkdir()
    tenants = tenancy.Tenants(Registry(root / "registry", organization="acme"), root / "registries")
    _sample(tenants.default)
    _sample(tenants.create("globex"))
    patch = pytest.MonkeyPatch()
    app = Multi(tenants, FakeIssuer(), patch)
    try:
        session = app.as_person(roles(acme=["editor"], globex=["viewer"]))
        yield Suite(Site(app.site, cookies={"ola": session}), app)
    finally:
        app.close()
        patch.undo()


@pytest.mark.parametrize("size", VIEWPORTS)
def test_the_organization_switcher_opens_passes_wcag_and_switches(
    browser: Browser, organizations: Suite, size: str
) -> None:
    """Przełącznik to `<details>` bez skryptu z formularzem na organizację; otwarty mieści się w oknie i przechodzi
    axe, a wybór drugiej organizacji pokazuje jej nazwę i rolę osoby w niej."""
    opened = _open(browser, organizations.site.url("/inbox"), size, organizations.site.cookies["ola"])
    try:
        page = opened.page
        toggle = page.locator("details.dd-orgs > summary")
        box = toggle.bounding_box()
        assert box is not None and box["height"] >= 24  # cel dotyku, WCAG 2.5.8
        listing = page.locator("details.dd-orgs .dis-pop")
        assert not listing.is_visible()
        toggle.click()
        assert listing.is_visible()
        assert listing.locator('[aria-current="true"]').inner_text() == "acme"
        menu_box = listing.bounding_box()
        width = page.evaluate("() => document.documentElement.clientWidth")
        assert menu_box is not None and menu_box["x"] >= 0 and menu_box["x"] + menu_box["width"] <= width + 1
        _shot(page, f"suite-organizations-{size}")
        assert _sideways(page) == "" and _violations(page) == [] and opened.errors == []
        listing.get_by_role("button", name="globex").click()
        page.wait_for_load_state("load")
        assert page.locator(".dis-ws__name").inner_text() == "globex"
        assert page.locator(".dis-sidebar__user-role").inner_text() == "Viewer"
        assert _violations(page) == [] and opened.errors == []
        page.locator("details.dd-orgs > summary").click()
        page.locator("details.dd-orgs .dis-pop").get_by_role("button", name="acme").click()
        page.wait_for_load_state("load")
        assert page.locator(".dis-ws__name").inner_text() == "acme"
    finally:
        opened.page.context.close()
