"""Wygląd konsoli (docs/plan-redesign-suity.md, 6.2, krok P1): arkusz, czcionka i znak spod `/assets/`, CSP bez
`'unsafe-inline'`, powłoka suity z dwiema grupami menu, klasy tylko z arkusza, wartości tylko z tokenów."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from pdi import console, console_assets
from pdi.problems import ProblemStore
from pdi.registry import Registry
from tests.test_ai_views import seed_ai
from tests.test_console import TOKEN, _get, _problem_draft, _serve, _write_change, _write_inbox_gate

PAGES = {
    "/inbox": "Gate inbox",
    "/problems": "Problem reports",
    "/decisions": "Decision log",
    "/review": "Review",
    "/board": "Change trace",
    "/autonomy": "Autonomy",
    "/now": "Now",
    "/discuss": "Discuss",
    "/drafts": "Drafts",
    "/flow": "Flow",
    "/value": "Value",
    "/run-review": "Run review",
    "/operating-model": "Operating model",
    "/ai": "AI inventory",
}
OWN_CSS = (console_assets.ROOT / "console.css").read_text(encoding="utf-8")
TOKENS_CSS = (console_assets.DESIGN / "tokens.css").read_text(encoding="utf-8")


@pytest.fixture
def registry(tmp_path: Path) -> Registry:
    r = Registry(tmp_path / "registry")
    r.root.mkdir(parents=True, exist_ok=True)
    return r


@pytest.fixture
def site(registry: Registry) -> object:
    """Konsola z jedną zmianą, jedną bramką w skrzynce i jednym zgłoszeniem do triażu."""
    _write_change(registry, "CHG-1", waiting=["B2"], dispatch={"mode": "local", "status": "done", "phase": "design"})
    _write_inbox_gate(registry)
    ProblemStore(registry).record(_problem_draft())
    seed_ai(registry)
    server, url = _serve(console.Deps(registry, checkout=None))
    yield url
    server.shutdown()


def _sheet() -> bytes:
    return console_assets.ASSETS[console_assets.STYLESHEET[len(console_assets.PREFIX) :]].body


def test_every_page_stands_in_the_shell_with_its_menu_item_marked(site: str) -> None:
    for path, label in PAGES.items():
        status, body, _ = _get(f"{site}{path}?t={TOKEN}")
        page = body.decode("utf-8")
        assert status == 200, path
        assert f'<link rel="stylesheet" href="{console_assets.STYLESHEET}">' in page
        assert "<style" not in page and "style=" not in page and "<script" not in page, path
        marked = re.findall(r'<a class="dis-snav is-active" aria-current="page" href="([^"]+)">', page)
        assert marked == [f"{path}?t={TOKEN}"], path
        assert f'<span class="dis-snav__label">{label}</span>' in page
        assert '<div class="dis-sidebar__label">Decisions</div>' in page
        assert '<div class="dis-sidebar__label">Team</div>' in page


def test_the_pages_are_in_english(registry: Registry) -> None:
    # Zasada 6 planu redesignu (krok P3). Rejestr jest pusty, więc na stronie są tylko słowa konsoli: dane i
    # komunikaty modułów domeny zostają po polsku i tu ich nie ma.
    server, url = _serve(console.Deps(registry, checkout=None))
    try:
        for path in (*PAGES, "/", "/no-such-page"):
            _, body, _ = _get(f"{url}{path}?t={TOKEN}")
            page = body.decode("utf-8")
            assert '<html lang="en">' in page, path
            assert not re.findall(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]\w*", page), path
        _, body, _ = _get(f"{url}/inbox")
        assert '<html lang="en">' in body.decode("utf-8") and not re.findall(r"[ąćęłńóśźż]", body.decode("utf-8"))
    finally:
        server.shutdown()


def test_the_shell_says_local_and_shows_no_person_without_the_suite(site: str) -> None:
    page = _get(f"{site}/inbox?t={TOKEN}")[1].decode("utf-8")

    assert '<span class="dis-ws__name">Local</span>' in page
    assert "dis-sidebar__user" not in page and "/logout" not in page
    assert '<span class="dis-snav__label">Gate inbox</span><span class="dis-count">1</span>' in page
    assert '<span class="dis-snav__label">Problem reports</span><span class="dis-count">1</span>' in page


def test_a_change_trace_marks_the_change_trace_item(site: str) -> None:
    page = _get(f"{site}/trace/CHG-1?t={TOKEN}")[1].decode("utf-8")

    assert f'<a class="dis-snav is-active" aria-current="page" href="/board?t={TOKEN}">' in page


def test_a_gate_page_marks_the_gate_inbox_item(site: str) -> None:
    page = _get(f"{site}/gate/evt-1?t={TOKEN}")[1].decode("utf-8")

    assert f'<a class="dis-snav is-active" aria-current="page" href="/inbox?t={TOKEN}">' in page


def test_a_table_is_the_shared_table_in_a_box_that_scrolls(site: str) -> None:
    page = _get(f"{site}/flow?t={TOKEN}")[1].decode("utf-8")

    assert page.count('<div class="dis-scroll" tabindex="0"><table class="dis-table">') == page.count("<table") > 0
    assert page.count("</table></div>") == page.count("</table>")


def test_a_preformatted_block_can_be_reached_from_the_keyboard() -> None:
    """Długa linia przewija blok w bok; bez `tabindex` klawiatura by go nie przewinęła (WCAG 2.1.1)."""
    page = console._render_page("Draft", "<pre>statement: &lt;pre&gt;</pre>")

    assert '<pre tabindex="0">statement: &lt;pre&gt;</pre>' in page and "<pre>" not in page


def test_the_pages_use_only_classes_the_stylesheet_has(site: str) -> None:
    known = set(re.findall(r"\.(-?[A-Za-z_][\w-]*)", _sheet().decode("utf-8")))
    used: set[str] = set()
    for path in [*PAGES, "/ai/log", "/trace/CHG-1", "/gate/evt-1"]:
        page = _get(f"{site}{path}?t={TOKEN}")[1].decode("utf-8")
        for value in re.findall(r'class="([^"]*)"', page):
            used.update(value.split())
        assert not re.search(r"class='|class=[a-z]", page), path

    assert used - known == set()
    assert {"dis-shell", "dis-snav", "dis-card", "dis-pill", "dis-tag", "dd-content", "dd-item"} <= used


def test_assets_are_served_without_the_token_and_may_be_cached_for_good(site: str) -> None:
    status, body, headers = _get(f"{site}{console_assets.STYLESHEET}")

    assert status == 200 and headers["content-type"] == "text/css; charset=utf-8"
    assert headers["cache-control"] == "public, max-age=31536000, immutable"
    assert headers["x-content-type-options"] == "nosniff"
    assert body == _sheet()
    css = body.decode("utf-8")
    assert ".dis-shell" in css and ".dd-content" in css and "--canvas" in css
    fonts = re.findall(r"url\((/assets/inter-latin(?:-ext)?-[0-9a-f]{12}\.woff2)\)", css)
    assert len(fonts) == 2 and "url(/assets/inter-latin.woff2)" not in css
    for address in fonts:
        status, font, headers = _get(f"{site}{address}")
        assert status == 200 and headers["content-type"] == "font/woff2" and font[:4] == b"wOF2"
        assert headers["cache-control"] == "public, max-age=31536000, immutable"
    status, mark, headers = _get(f"{site}{console_assets.MARK}")
    assert status == 200 and headers["content-type"] == "image/svg+xml" and mark.startswith(b"<svg")


def test_the_name_of_an_asset_carries_a_hash_of_its_content() -> None:
    import hashlib

    for name, found in console_assets.ASSETS.items():
        stem, ext = name.rsplit(".", 1)
        assert stem.rsplit("-", 1)[1] == hashlib.sha256(found.body).hexdigest()[:12], name
        assert ext in ("css", "woff2", "svg")
    # arkusz, dwa pliki czcionki, znaki aplikacji (przełącznik, kontrakt 0.38.0), logo GitHuba (Connected)
    assert len(console_assets.ASSETS) == 4 + len(console_assets.MARKS) and len(console_assets.MARKS) == 8


@pytest.mark.parametrize(
    "path", ["/assets/console.css", "/assets/", "/assets/../console.py", "/assets/design/tokens.css", "/assets/OFL.txt"]
)
def test_only_the_listed_assets_are_served(site: str, path: str) -> None:
    status, body, _ = _get(f"{site}{path}")

    assert status == 404 and b"dis-sidebar" not in body


def test_a_visitor_without_the_token_gets_a_card_without_the_menu(site: str) -> None:
    status, body, headers = _get(f"{site}/inbox")
    page = body.decode("utf-8")

    assert status == 404
    assert '<main class="dis-solo">' in page and "dis-sidebar" not in page and "/inbox?t=" not in page
    assert f'href="{console_assets.STYLESHEET}"' in page
    assert "unsafe-inline" not in headers["content-security-policy"]


def test_the_policy_allows_only_own_styles_fonts_and_images(site: str) -> None:
    for path in (f"/inbox?t={TOKEN}", console_assets.STYLESHEET, "/nothing"):
        csp = _get(f"{site}{path}")[2]["content-security-policy"]
        assert csp == (
            "default-src 'none'; style-src 'self'; font-src 'self'; img-src 'self'; "
            "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
        )


def test_a_pill_is_an_icon_and_a_word() -> None:
    html = console_assets.pill("waiting", "czeka <2 dni>")

    assert html.startswith('<span class="dis-pill dis-pill--waiting"><svg width="14" height="14"')
    assert 'aria-hidden="true"' in html and html.endswith("czeka &lt;2 dni&gt;</span>")
    with pytest.raises(ValueError, match="unknown pill state"):
        console_assets.pill("open", "x")


def test_the_own_stylesheet_takes_every_value_from_the_tokens() -> None:
    tokens = set(re.findall(r"(--[\w-]+)\s*:", TOKENS_CSS))
    rules = re.sub(r"/\*.*?\*/", "", OWN_CSS, flags=re.S)
    rules = re.sub(r"@font-face\s*\{[^}]*\}", "", rules)

    assert set(re.findall(r"var\((--[\w-]+)\)", rules)) - tokens == set()
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(", rules)  # żadnego koloru wpisanego wprost
    assert "!important" not in rules and "@import" not in rules and "http" not in rules


def test_the_own_stylesheet_names_only_its_own_and_the_shared_classes() -> None:
    rules = re.sub(r"/\*.*?\*/", "", OWN_CSS, flags=re.S)
    selectors = " ".join(re.findall(r"([^{}]+)\{", rules))
    classes = set(re.findall(r"\.(-?[A-Za-z_][\w-]*)", selectors))

    assert classes and all(c.startswith(("dd-", "dis-")) for c in classes), sorted(classes)
    shared = set(re.findall(r"\.(dis-[\w-]+)", (console_assets.DESIGN / "components.css").read_text(encoding="utf-8")))
    assert {c for c in classes if c.startswith("dis-")} <= shared
    for selector in selectors.split(","):  # a shared class is touched only inside the console's own scope
        assert ".dis-" not in selector or ".dd-" in selector, selector.strip()


def test_the_menu_icons_are_plain_shapes() -> None:
    for name, shapes in console_assets.MENU_ICONS.items():
        assert re.fullmatch(r'(<(path|circle|rect)( [a-z]+="[-\d. A-Za-z]+")+/>)+', shapes), name
    assert set(console_assets.MENU_ICONS) == {key for key, _, _ in (*console.MENU, *console.TEAM_MENU)}
