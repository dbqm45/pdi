"""„Choice” planu wobec odrzuconych opcji decyzji zmiany (spójność spec/plan, `dbqm45/tf#493`).

`plan.md` zmiany z tf (mode-pdi) ma sekcję `## Options considered`: opcje `### Option A — <nazwa>` i wiersz
`**Choice:** Option A — <powód>`. Dziennik decyzji w repo (`decisions.md`) nie trzyma opcji odrzuconych, więc tf nie
sprawdzi, czy plan nie wybiera opcji, którą decyzja zmiany odrzuciła. Rejestr pdi je ma (`options[].chosen: false`),
więc sprawdza pdi: wybrana opcja planu, porównana po nazwie z odrzuconymi opcjami decyzji zmiany w mocy
(`status: recorded`, `links.chg`), daje ostrzeżenie przy bramce i na śladzie zmiany.

Tylko ostrzeżenie, nigdy blokada: nazwy opcji pisze człowiek albo agent, więc porównanie jest przybliżone (po
normalizacji: małe litery, bez interpunkcji i przedrostka „Option X —”; równe albo jedna zawiera drugą jako całe
słowa, krótsza ma co najmniej MIN_CONTAINED znaków). Czysty moduł: bez gita i plików.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

OPTIONS_HEADING = re.compile(r"^##[ \t]+Options considered\b.*$", re.M | re.I)
NEXT_SECTION = re.compile(r"^##[ \t]+(?!#)", re.M)
OPTION = re.compile(r"^###[ \t]+Option[ \t]+([A-Za-z0-9]+)\b[ \t]*(?:[—–:-][ \t]*)?(.*)$", re.M)
CHOICE = re.compile(r"^\**[ \t]*Choice[ \t]*:?[ \t]*\**[ \t]*:?[ \t]*Option[ \t]+([A-Za-z0-9]+)\b", re.M | re.I)
PREFIX = re.compile(r"^option\s+[a-z0-9]+\b\s*[—–:-]?\s*", re.I)
MIN_CONTAINED = 4
MAX_NAME = 200


@dataclass(frozen=True)
class PlanChoice:
    label: str
    """Oznaczenie wybranej opcji z wiersza „Choice” (A, B, …)."""
    name: str
    """Nazwa wybranej opcji z jej nagłówka `### Option X — <nazwa>`."""


@dataclass(frozen=True)
class Conflict:
    decision: str
    statement: str
    rejected: str


def plan_choice(text: str) -> PlanChoice | None:
    """Wybrana opcja planu; None bez sekcji, bez wiersza „Choice” albo gdy wskazuje opcję bez nagłówka lub nazwy."""
    heading = OPTIONS_HEADING.search(text)
    if heading is None:
        return None
    rest = text[heading.end() :]
    end = NEXT_SECTION.search(rest)
    section = rest[: end.start()] if end else rest
    names = {m.group(1).upper(): m.group(2).strip() for m in OPTION.finditer(section)}
    choice = CHOICE.search(section)
    if choice is None:
        return None
    label = choice.group(1).upper()
    name = names.get(label, "")
    if not _normalize(name) or name.startswith("<"):  # opcja bez nazwy albo szablon („<name>”)
        return None
    return PlanChoice(label, name[:MAX_NAME])


def conflicts(choice: PlanChoice, decisions: Iterable[dict[str, Any]], change: str) -> list[Conflict]:
    """Decyzje zmiany w mocy, które odrzuciły opcję wybraną w planie (po nazwie)."""
    chosen = _normalize(choice.name)
    out: list[Conflict] = []
    for d in decisions:
        if d.get("status") != "recorded" or (d.get("links") or {}).get("chg") != change:
            continue
        for option in d.get("options") or ():
            if not isinstance(option, dict) or option.get("chosen") is not False:
                continue
            text = str(option.get("option") or "")
            if _same(chosen, _normalize(text)):
                out.append(Conflict(str(d.get("id")), str(d.get("statement") or ""), text))
                break
    return out


def _normalize(text: str) -> str:
    text = PREFIX.sub("", text.strip())
    return " ".join(re.sub(r"[^\w]+", " ", text.casefold()).split())


def _same(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    short, long = sorted((a, b), key=len)
    return len(short) >= MIN_CONTAINED and f" {short} " in f" {long} "
