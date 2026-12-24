"""Duplikaty i sprzeczności przy zapisie szkicu decyzji (P4, docs/plan-przegladanie-decyzji.md; DP3).

- **Podobne** (`similar`) — obowiązujące decyzje bliskie szkicowi: co najmniej `MIN_SHARED` wspólnych słów treści
  (te same rdzenie co podpowiedzi P2, DP7) albo wspólny kod (`applies_to`: ścieżki i komponenty); ten sam projekt
  albo ogólne; trafienie w decyzję zastąpioną prowadzi do obowiązującej. Najwyżej `LIMIT`, najbliższe pierwsze.
  Człowiek wybiera w konsoli: zastąp (`DecisionDrafts.approve_replacing`), zapisz obok (zwykła zgoda), odrzuć.
- **Sprzeczność** (`flag_contradiction`) — proponuje ją model z dosłownym cytatem ze szkicu i z decyzji; pdi
  sprawdza oba cytaty (jak w A5) i odkłada propozycję przy szkicu; rozstrzyga człowiek, nigdy automat (DP3).
  Propozycja nie zmienia treści szkicu ani jego skrótu.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from pdi import applies_to
from pdi.capture import MIN_QUOTE, normalize
from pdi.drafts import DecisionDrafts, DraftNotFound, stamp
from pdi.hints import _console, _decision_text, _in_project, _matched, _short, _strings, content_stems
from pdi.registry import Decision, Registry, project_slug

LIMIT = 3
MIN_SHARED = 3
MAX_CONTRADICTIONS = 5
MAX_REASONING = 1000
MAX_QUOTE = 500


class ContradictionRefused(ValueError):
    """Propozycja sprzeczności nie przeszła sprawdzenia; powód w komunikacie."""


def _prefix(pattern: str) -> str:
    """Stała część wzorca ścieżki (do pierwszego znaku globu), bez końcowego ukośnika."""
    cut = min((i for i, c in enumerate(pattern) if c in "*?["), default=len(pattern))
    return applies_to.normalize(pattern[:cut]).rstrip("/")


def same_code(draft: Mapping[str, Any], decision: Mapping[str, Any]) -> list[str]:
    """Wzorce i komponenty decyzji, które dotyczą tego samego kodu co szkic."""
    mine = draft.get("applies_to") or {}
    theirs = decision.get("applies_to") or {}
    hits: list[str] = []
    for pattern in theirs.get("paths") or ():
        base = _prefix(pattern)
        for other in mine.get("paths") or ():
            own = _prefix(other)
            if (
                applies_to.matches(pattern, other)
                or applies_to.matches(other, pattern)
                or (base and own and (own == base or own.startswith(base + "/") or base.startswith(own + "/")))
            ):
                hits.append(pattern)
                break
    names = set(mine.get("components") or ())
    hits += [c for c in theirs.get("components") or () if c in names]
    return hits


def _in_force(decisions: Mapping[str, Decision], decision: Decision) -> Decision | None:
    current = decision
    for _ in range(20):
        nxt = current.get("superseded_by")
        if current.get("status") == "recorded" or not nxt or nxt not in decisions:
            break
        current = decisions[nxt]
    return current if current.get("status") == "recorded" else None


def similar(
    registry: Registry, draft: Mapping[str, Any], supersedes: str | None = None, *, limit: int = LIMIT
) -> list[dict[str, Any]]:
    """Obowiązujące decyzje podobne do szkicu (bez tej, którą szkic zastępuje)."""
    if not registry.root.is_dir():
        return []
    wanted = content_stems(_decision_text(draft))
    slug = project_slug(str(draft["project"])) if draft.get("project") else None
    decisions = {d["id"]: d for d in registry.decisions()}
    found: dict[str, tuple[int, dict[str, Any]]] = {}
    for d in decisions.values():
        if not _in_project(d, slug):
            continue
        code = same_code(draft, d)
        words = _matched(wanted, _decision_text(d))
        if len(words) < MIN_SHARED and not code:
            continue
        current = _in_force(decisions, d)
        if current is None or current["id"] == supersedes:
            continue
        score = len(words) + (MIN_SHARED if code else 0)
        if current["id"] in found and found[current["id"]][0] >= score:
            continue
        found[current["id"]] = (
            score,
            {
                "id": current["id"],
                "statement": _short(current.get("statement")),
                "decided_at": str(current.get("decided_at") or ""),
                "project": current.get("project"),
                "matched": code or words,
                "url": _console(f"/decisions/{current['id']}", registry),
            },
        )
    ranked = sorted(found.values(), key=lambda kv: (kv[0], kv[1]["decided_at"]), reverse=True)
    return [hit for _, hit in ranked[: max(0, limit)]]


def _text(decision: Mapping[str, Any]) -> str:
    return normalize(" ".join(_strings(decision)))


def _quote(quote: str, text: str, where: str) -> str:
    q = normalize(str(quote or ""))[:MAX_QUOTE]
    if len(q) < MIN_QUOTE:
        raise ContradictionRefused(f"Cytat z {where} „{quote}” jest za krótki (najmniej {MIN_QUOTE} znaków).")
    if q not in text:
        raise ContradictionRefused(f"Cytatu „{quote}” nie ma w treści {where} — podaj dosłowny fragment.")
    return str(quote)


def flag_contradiction(
    drafts: DecisionDrafts,
    draft_id: str,
    decision_id: str,
    *,
    draft_quote: str,
    decision_quote: str,
    reasoning: str,
    by: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Sprawdza cytaty i odkłada propozycję sprzeczności przy szkicu (jedna na decyzję, najwyżej pięć)."""
    try:
        entry = drafts.get(draft_id)
    except DraftNotFound as e:
        raise ContradictionRefused(str(e)) from e
    if entry.get("status") != "pending":
        raise ContradictionRefused(f"Szkic {draft_id} już rozstrzygnięty ({entry.get('status')}).")
    registry = drafts.registry
    decisions = {d["id"]: d for d in registry.decisions()} if registry.root.is_dir() else {}
    decision = decisions.get(decision_id)
    if decision is None:
        raise ContradictionRefused(f"Nie ma decyzji {decision_id}.")
    current = _in_force(decisions, decision)
    if current is None or current["id"] != decision_id:
        now = f" — obowiązuje {current['id']}" if current is not None else ""
        raise ContradictionRefused(f"Decyzja {decision_id} już nie obowiązuje{now}.")
    flagged = {
        "decision_id": decision_id,
        "draft_quote": _quote(draft_quote, _text(entry.get("decision") or {}), "szkicu"),
        "decision_quote": _quote(decision_quote, _text(decision), f"decyzji {decision_id}"),
        "reasoning": " ".join(str(reasoning or "").split())[:MAX_REASONING],
        "flagged_at": stamp(registry.now()),
        "flagged_by": by or {"name": "stdio"},
    }
    if not flagged["reasoning"]:
        raise ContradictionRefused("Podaj jednym, dwoma zdaniami, na czym polega sprzeczność.")
    kept = [c for c in entry.get("contradictions") or () if c.get("decision_id") != decision_id]
    if len(kept) >= MAX_CONTRADICTIONS:
        raise ContradictionRefused(f"Przy szkicu jest już {MAX_CONTRADICTIONS} sprzeczności — niech człowiek je oceni.")
    if drafts.get(draft_id).get("status") != "pending":  # człowiek mógł rozstrzygnąć w międzyczasie
        raise ContradictionRefused(f"Szkic {draft_id} został właśnie rozstrzygnięty.")
    entry["contradictions"] = [*kept, flagged]
    drafts.save(entry)
    return flagged


def contradictions(entry: Mapping[str, Any]) -> Iterable[dict[str, Any]]:
    return [c for c in entry.get("contradictions") or () if isinstance(c, dict)]
