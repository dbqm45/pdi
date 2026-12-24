"""Przegląd okresowy decyzji (P5, docs/plan-przegladanie-decyzji.md; DP4, DR5).

Obowiązująca decyzja trafia na listę „do przeglądu” z co najmniej jednym powodem:

- `age` — minął termin: `review_by` z decyzji albo próg dla rodzaju (miesiące od decyzji lub od ostatniego
  przeglądu „nadal obowiązuje”);
- `silent_assumptions` — ma założenia nośne, a od połowy progu strażnik nie sparował z nią żadnego sygnału
  (`guardian/pending/*.json`): nikt nie sprawdził ich z rzeczywistością;
- `area_changed` — później zapadła inna obowiązująca decyzja o tym samym kodzie (`applies_to`).

Progi (DP4): domyślnie `technical` 6 miesięcy, `product` i `intent` 3, reszta 12; zmienia je `review.yaml`
w katalogu rejestru (`months: {technical: 4, other: 9}`). Model operacyjny suity ma kontrakt bez tego pola, więc
progi leżą obok niego. Wynik przeglądu robi człowiek z rolą decydującą:

- „nadal obowiązuje” — wpis w `decision-reviews/log.jsonl` (commit w rejestrze); treść decyzji bez zmian;
- „zastąp” — nowa decyzja z `supersedes` (treść i uzasadnienie od człowieka);
- „wycofaj” — DR5: nowa decyzja „Wycofujemy DEC-n…”, która ją zastępuje (statusu `reverted` nie ma).
"""

from __future__ import annotations

import calendar
import json
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from pdi import overlap
from pdi.hints import _console, _short
from pdi.registry import Decision, Registry, project_slug

FILE = "review.yaml"
LOG = Path("decision-reviews") / "log.jsonl"
DEFAULT_MONTHS = {"technical": 6, "product": 3, "intent": 3, "other": 12}
OUTCOMES = ("still_valid",)
MAX_NOTE = 1000
MAX_STATEMENT = 800
MAX_WHY = 2000


class InvalidReviewConfig(ValueError):
    """Zły `review.yaml`; powód w komunikacie."""


class ReviewRefused(ValueError):
    """Przeglądu nie da się zapisać; powód w komunikacie."""


def thresholds(registry: Registry) -> dict[str, int]:
    """Miesiące do przeglądu według rodzaju decyzji (`other` dla pozostałych)."""
    months = dict(DEFAULT_MONTHS)
    path = registry.root / FILE
    if not path.is_file():
        return months
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    given = data.get("months") if isinstance(data, dict) else None
    if not isinstance(given, dict) or set(data) - {"months"}:
        raise InvalidReviewConfig(f"{FILE}: oczekuję tylko `months: {{rodzaj: liczba miesięcy}}`.")
    for kind, value in given.items():
        if not isinstance(kind, str) or not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 60:
            raise InvalidReviewConfig(f"{FILE}: {kind}: liczba miesięcy od 1 do 60.")
        months[kind] = value
    return months


def _add_months(day: date, months: int) -> date:
    year, month = divmod(day.month - 1 + months, 12)
    year, month = day.year + year, month + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _day(text: Any) -> date | None:
    try:
        return date.fromisoformat(str(text or "")[:10])
    except ValueError:
        return None


def _today(registry: Registry) -> date:
    return registry.now().date()


def history(registry: Registry, decision_id: str | None = None) -> list[dict[str, Any]]:
    """Wpisy przeglądów (najstarsze pierwsze), wszystkie albo jednej decyzji."""
    path = registry.root / LOG
    if not path.is_file():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, dict) and (decision_id is None or entry.get("decision_id") == decision_id):
            entries.append(entry)
    return entries


def _signalled(registry: Registry) -> dict[str, date]:
    """Ostatni dzień, w którym strażnik sparował sygnał z decyzją."""
    seen: dict[str, date] = {}
    folder = registry.root / "guardian" / "pending"
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else ():
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        day = _day(entry.get("queued_at")) if isinstance(entry, dict) else None
        if day is None:
            continue
        for candidate in entry.get("candidates") or ():
            ref = candidate.get("decision") if isinstance(candidate, dict) else None
            if isinstance(ref, str) and (ref not in seen or seen[ref] < day):
                seen[ref] = day
    return seen


def due(registry: Registry, *, project: str | None = None) -> list[dict[str, Any]]:
    """Obowiązujące decyzje do przeglądu, najdłużej po terminie pierwsze."""
    if not registry.root.is_dir():
        return []
    months = thresholds(registry)
    today = _today(registry)
    slug = project_slug(project) if project else None
    reviewed: dict[str, date] = {}
    for entry in history(registry):
        day = _day(entry.get("at"))
        ref = entry.get("decision_id")
        if day is not None and isinstance(ref, str) and (ref not in reviewed or reviewed[ref] < day):
            reviewed[ref] = day
    signalled = _signalled(registry)
    in_force = [d for d in registry.decisions() if d.get("status") == "recorded"]
    found = []
    for d in in_force:
        if slug is not None and d.get("project") != slug:
            continue
        decided = _day(d.get("decided_at")) or today
        last = reviewed.get(d["id"])
        base = max(decided, last) if last else decided
        term = months.get(str(d.get("kind") or ""), months["other"])
        pinned = _day(d.get("review_by"))
        due_on = pinned if pinned and (last is None or last < pinned) else _add_months(base, term)
        reasons: list[dict[str, Any]] = []
        if due_on <= today:
            reasons.append({"code": "age", "detail": due_on.isoformat()})
        load_bearing = [a for a in d.get("assumptions") or () if a.get("load_bearing") is True]
        heard = signalled.get(d["id"])
        if load_bearing and (heard is None or heard < base) and _add_months(base, max(1, term // 2)) <= today:
            reasons.append({"code": "silent_assumptions", "detail": len(load_bearing)})
        later = [
            o["id"]
            for o in in_force
            if o["id"] != d["id"] and (_day(o.get("decided_at")) or decided) > base and overlap.same_code(o, d)
        ]
        if later:
            reasons.append({"code": "area_changed", "detail": later})
        if not reasons:
            continue
        found.append(
            {
                "id": d["id"],
                "statement": _short(d.get("statement"), 200),
                "kind": d.get("kind"),
                "project": d.get("project"),
                "decided_at": decided.isoformat(),
                "last_reviewed": last.isoformat() if last else None,
                "due_on": due_on.isoformat(),
                "reasons": reasons,
                "url": _console(f"/decisions/{d['id']}", registry),
            }
        )
    found.sort(key=lambda f: (f["due_on"], f["id"]))
    return found


def _in_force(registry: Registry, decision_id: str) -> Decision:
    try:
        decision = registry.get(decision_id)
    except LookupError as e:
        raise ReviewRefused(f"Nie ma decyzji {decision_id}.") from e
    if decision.get("status") != "recorded":
        now = f" — zastąpiła ją {decision['superseded_by']}" if decision.get("superseded_by") else ""
        raise ReviewRefused(f"Decyzja {decision_id} już nie obowiązuje{now}.")
    return decision


def confirm(registry: Registry, decision_id: str, *, by: dict[str, str], note: str = "") -> dict[str, Any]:
    """„Nadal obowiązuje”: wpis w historii przeglądów (commit), treść decyzji bez zmian."""
    _in_force(registry, decision_id)
    entry = {
        "decision_id": decision_id,
        "outcome": "still_valid",
        "at": registry.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "by": by,
        "note": " ".join(str(note or "").split())[:MAX_NOTE],
    }
    path = registry.root / LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    registry.commit([path], f"Przegląd {decision_id}: nadal obowiązuje")
    return entry


def _successor(registry: Registry, old: Decision, statement: str, why: str, by: dict[str, str]) -> Decision:
    statement = " ".join(str(statement or "").split())[:MAX_STATEMENT]
    why = " ".join(str(why or "").split())[:MAX_WHY]
    if not statement or not why:
        raise ReviewRefused("Podaj, co teraz obowiązuje, i dlaczego.")
    draft: Decision = {
        "statement": statement,
        "why": why,
        "decided_by": by.get("name") or "console",
        "decided_at": _today(registry).isoformat(),
        "drafted_by": "human",
        "kind": old.get("kind") or "other",
        "source": {"kind": "console", "excerpt": f"przegląd {old['id']}"},
    }
    link = _console(f"/decisions/{old['id']}", registry)
    if link:
        draft["source"]["url"] = link
    if by.get("sub"):
        draft["decided_by_id"] = by["sub"]
    for field in ("project", "decision_type"):
        if old.get(field):
            draft[field] = old[field]
    return registry.supersede(old["id"], draft)


def replace(registry: Registry, decision_id: str, *, statement: str, why: str, by: dict[str, str]) -> Decision:
    """„Zastąp”: nowa decyzja od człowieka, która zastępuje przeglądaną."""
    return _successor(registry, _in_force(registry, decision_id), statement, why, by)


def withdraw(registry: Registry, decision_id: str, *, why: str, by: dict[str, str]) -> Decision:
    """„Wycofaj” (DR5): nowa decyzja „Wycofujemy DEC-n…”, która ją zastępuje."""
    old = _in_force(registry, decision_id)
    statement = f"Wycofujemy {decision_id}: {_short(old.get('statement'), 300)}"
    return _successor(registry, old, statement, why, by)
