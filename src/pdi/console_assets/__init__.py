"""Pliki wyglądu konsoli: arkusz stylów, czcionka Inter, znaki aplikacji suity, ikony i logo GitHuba.

`design/` to przypięta kopia wyglądu suity (dbqm45/di-contract `design/`, `tools/design-pin.json`,
`tools/sync_design.py`): `tokens.css` i `components.css` (wspólne klasy `dis-*`), po nich `console.css` (własny układ
konsoli, klasy `dd-*`, wartości tylko z tokenów) idą do przeglądarki jako jeden plik. Każdy plik ma w nazwie skrót
swojej treści, więc może być trzymany w pamięci przeglądarki bez końca (`Cache-Control: immutable`). Konsola podaje je
spod `/assets/` sama, bez żadnego obcego adresu (docs/plan-redesign-suity.md, 6.2, decyzja D2); wspólne ikony trafiają
do stron wprost, żeby brały kolor tekstu obok.
"""

from __future__ import annotations

import hashlib
import html
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DESIGN = ROOT / "design"
PREFIX = "/assets/"
# Ikony wspólnych klas (design/icons/): pięć stanów pigułki, przyciski powłoki, etykieta AI.
SHARED_ICONS = ("ok", "progress", "waiting", "problem", "neutral", "menu", "chevron", "grid", "spark")
# Ikony pozycji menu konsoli: własne, w tej samej siatce 24 × 24 i kresce co wspólne.
MENU_ICONS = {
    "inbox": '<path d="M4 5h16v14H4z"/><path d="M4 13h4l1.5 3h5l1.5-3h4"/>',
    "problems": '<path d="M12 4 3 19h18L12 4z"/><path d="M12 10v4"/><path d="M12 16.5v.5"/>',
    "decisions": '<path d="M6 4h12v16H6z"/><path d="M9 8h6"/><path d="M9 12h6"/><path d="M9 16h3"/>',
    "review": '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/>',
    "board": '<circle cx="6" cy="6" r="2"/><circle cx="6" cy="18" r="2"/><circle cx="18" cy="8" r="2"/>'
    '<path d="M6 8v8"/><path d="M18 10c0 4-6 3-10 5"/>',
    "autonomy": '<path d="M4 7h8"/><path d="M16 7h4"/><circle cx="14" cy="7" r="2"/>'
    '<path d="M4 17h4"/><path d="M12 17h8"/><circle cx="10" cy="17" r="2"/>',
    "now": '<path d="M4 5h4v14H4z"/><path d="M10 5h4v9h-4z"/><path d="M16 5h4v11h-4z"/>',
    "discuss": '<path d="M5 5h14v11h-8l-5 4v-4H5z"/>',
    "drafts": '<path d="M7 4h7l4 4v12H7z"/><path d="M14 4v4h4"/>',
    "flow": '<path d="M3 12h4l3-7 4 14 3-7h4"/>',
    "incidents": '<path d="M12 3l9 16H3z"/><path d="M12 10v4"/><path d="M12 17h.01"/>',
    "value": '<path d="M4 20V10"/><path d="M10 20V4"/><path d="M16 20v-7"/><path d="M3 20h18"/><path d="M19 4l-3 3"/>',
    "run-review": '<path d="M4 5h9"/><path d="M4 10h5"/><path d="M4 15h4"/><circle cx="15" cy="14" r="4"/>'
    '<path d="M18 17l3 3"/>',
    "connect": '<path d="M9 7V3"/><path d="M15 7V3"/><path d="M6 7h12v5a6 6 0 0 1-12 0z"/><path d="M12 18v3"/>',
    "operating-model": '<path d="M9 4h6v4H9z"/><path d="M4 16h6v4H4z"/><path d="M14 16h6v4h-6z"/>'
    '<path d="M12 8v4"/><path d="M7 16v-2h10v2"/>',
    "ai": '<rect x="7" y="7" width="10" height="10" rx="2"/><path d="M10 3v4"/><path d="M14 3v4"/>'
    '<path d="M10 17v4"/><path d="M14 17v4"/><path d="M3 10h4"/><path d="M3 14h4"/><path d="M17 10h4"/>'
    '<path d="M17 14h4"/>',
}


@dataclass(frozen=True)
class Asset:
    content_type: str
    body: bytes


def _named(stem: str, ext: str, body: bytes) -> str:
    return f"{stem}-{hashlib.sha256(body).hexdigest()[:12]}.{ext}"


def _shapes(name: str) -> str:
    """Wnętrze `<svg>` wspólnej ikony: plik ma tylko path, circle i rect z geometrią (sprawdza to di-contract)."""
    text = (DESIGN / "icons" / f"{name}.svg").read_text(encoding="utf-8")
    return text[text.index(">") + 1 : text.rindex("</svg>")].strip()


# Logotypy narzędzi w sekcji Connected menu (W7): własne pliki konsoli, `logos/README.md` mówi skąd.
TOOL_LOGOS = ("github",)


def _build() -> tuple[dict[str, Asset], str, dict[str, str], dict[str, str]]:
    assets: dict[str, Asset] = {}
    own = (ROOT / "console.css").read_text(encoding="utf-8")
    for font in ("inter-latin", "inter-latin-ext"):
        body = (DESIGN / "fonts" / f"{font}.woff2").read_bytes()
        name = _named(font, "woff2", body)
        assets[name] = Asset("font/woff2", body)
        address = f"url({PREFIX}{font}.woff2)"
        if own.count(address) != 1:
            raise RuntimeError(f"console.css names {address} exactly once")
        own = own.replace(address, f"url({PREFIX}{name})")
    marks: dict[str, str] = {}
    for path in sorted((DESIGN / "marks").glob("*.svg")):
        body = path.read_bytes()
        name = _named(f"mark-{path.stem}", "svg", body)
        assets[name] = Asset("image/svg+xml", body)
        marks[path.stem] = PREFIX + name
    logos: dict[str, str] = {}
    for tool in TOOL_LOGOS:
        body = (ROOT / "logos" / f"{tool}.svg").read_bytes()
        name = _named(f"logo-{tool}", "svg", body)
        assets[name] = Asset("image/svg+xml", body)
        logos[tool] = PREFIX + name
    css = "\n".join(
        [
            (DESIGN / "tokens.css").read_text(encoding="utf-8"),
            (DESIGN / "components.css").read_text(encoding="utf-8"),
            own,
        ]
    ).encode("utf-8")
    sheet = _named("console", "css", css)
    assets[sheet] = Asset("text/css; charset=utf-8", css)
    return assets, PREFIX + sheet, marks, logos


# Czytane raz przy imporcie: pliki jadą z pakietem i nie zmieniają się, gdy konsola działa. `MARKS`: znaki aplikacji
# suity po identyfikatorze klienta (przełącznik aplikacji, kontrakt 0.38.0); `MARK` to znak samej konsoli.
ASSETS, STYLESHEET, MARKS, LOGOS = _build()
MARK = MARKS["di-decision"]
_ICONS = {**{name: _shapes(name) for name in SHARED_ICONS}, **MENU_ICONS}


def asset(path: str) -> Asset | None:
    """Plik spod `/assets/<nazwa>`; tylko nazwy z białej listy, nic z dysku po nazwie z żądania."""
    return ASSETS.get(path[len(PREFIX) :]) if path.startswith(PREFIX) else None


def icon(name: str, size: int = 20) -> str:
    """Ikona wprost w stronie (kreska w kolorze tekstu obok); ozdoba, więc schowana przed czytnikiem ekranu."""
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">{_ICONS[name]}</svg>'
    )


def pill(state: str, text: str) -> str:
    """StatusPill suity: zawsze ikona i słowo; `state` to ok, progress, waiting, problem albo neutral."""
    if state not in ("ok", "progress", "waiting", "problem", "neutral"):
        raise ValueError(f"unknown pill state: {state}")
    return f'<span class="dis-pill dis-pill--{state}">{icon(state, 14)}{html.escape(text)}</span>'
