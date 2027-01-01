"""Skrzynka dla sesji lokalnej (L3 + L10 przeglądu luk tf, `tf docs/plans/2026-12-07-przeglad-luk-pdi-l1-l10.md`).

`pdi-records inbox [--since ZNACZNIK] [--change CHG …]` daje sesji tf przy starcie dwie rzeczy:

- `waiting` — otwarte pozycje skrzynki: co czeka na człowieka, od kiedy, na jakim etapie terminu (OM1) i kto
  decyduje według operating modelu (N1);
- `decided` — pozycje zamknięte decyzją od znacznika, z decyzją w kształcie, który przyjmuje
  `decision_record.py decision import` w tf (`id`, `statement`, `why`, `decided_at`, `decided_by`, `kind`,
  `source_kind`, `drafted_by`, `answers`), żeby wróciła do `changes/CHG-n/decisions.md` bez ręcznego importu;
  bramka przepuszczona regułą polityki bramek ma też `authority: policy` i `automation` (reguła, wersja polityki,
  koniec okna weta; kontrakt 0.48.0), które tf zapisuje we wpisie bramki.

`next` to znacznik na następne wywołanie. Tylko odczyt; do czasu pdi jako usługi (DA4) tf woła to polecenie lokalnie,
jak `pdi-records changes` (D7). Nie zwraca treści zdarzeń ani pól spoza listy niżej.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from pdi import operating_model, waiting
from pdi.inbox import Inbox
from pdi.registry import DecisionNotFound, Registry

MAX_LIMIT = 500
_MOMENT = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")


def _iso(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _stage(item: dict[str, Any], now: datetime) -> tuple[str, str | None]:
    """Etap terminu pozycji teraz (`new`, `reminder`, `due_today`, `overdue`, `paused`, `review`) i chwila terminu."""
    try:
        steps = waiting.stages(item)
    except (KeyError, ValueError):
        return "new", None
    current = "new"
    for name, at in steps:
        if at <= now:
            current = name
    due = next((at for name, at in steps if name == "overdue"), None)
    return current, _iso(due) if due else None


def _waiting(registry: Registry, item: dict[str, Any], now: datetime) -> dict[str, Any]:
    stage, due = _stage(item, now)
    out = {
        "item": item["id"],
        "kind": item.get("kind"),
        "change": item.get("change"),
        "gate": item.get("gate"),
        "summary": item.get("summary"),
        "received_at": item.get("received_at"),
        "stage": stage,
        "due_at": due,
        "decides": [p["name"] for p in operating_model.recipients(registry, item, now)],
    }
    return {k: v for k, v in out.items() if v is not None}


def _decision(registry: Registry, decision_id: str) -> dict[str, Any] | None:
    try:
        d = registry.get(decision_id)
    except DecisionNotFound:
        return None
    out = {
        "id": d["id"],
        "statement": d["statement"],
        "why": d["why"],
        "decided_at": str(d["decided_at"])[:10],
        "decided_by": d["decided_by"],
        "kind": d["kind"],
        "source_kind": (d.get("source") or {}).get("kind"),
        "drafted_by": d.get("drafted_by"),
        "answers": [{"question": a["question"], "answer": a["answer"]} for a in d.get("answers") or []],
    }
    for key in ("authority", "decision_type"):
        if d.get(key):
            out[key] = d[key]
    if d.get("authority") == "policy" and d.get("automation"):
        out["automation"] = dict(d["automation"])
    return out


def read(
    registry: Registry, since: str | None = None, *, changes: Iterable[str] = (), limit: int = 200
) -> dict[str, Any]:
    """Pozycje czekające i zamknięte decyzją od `since` włącznie (UTC, `RRRR-MM-DDTGG:MM:SSZ`), najstarsze pierwsze.

    `changes` zawęża do pozycji tych zmian. Zamknięte bez decyzji (odrzucona prośba, przejrzane bez decyzji) i
    zastąpione nowszą prośbą są pomijane: nie ma czego zapisać w zmianie.

    Raises:
        ValueError: zły znacznik albo limit.
    """
    if since is not None and not _MOMENT.match(since):
        raise ValueError(f"--since '{since}': chwila RRRR-MM-DDTGG:MM:SSZ (znacznik next z poprzedniego wywołania)")
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"--limit: od 1 do {MAX_LIMIT}")
    wanted = set(changes)
    now = registry.now()
    items = [i for i in Inbox(registry).items(status=None) if not wanted or i.get("change") in wanted]
    open_items = [_waiting(registry, i, now) for i in items if i["status"] == "open"]
    decided = []
    for item in items:
        at = str(item.get("decided_at") or "")
        if item["status"] != "decided" or not item.get("decision") or (since is not None and at < since):
            continue
        decision = _decision(registry, str(item["decision"]))
        if decision is None:
            continue
        entry = {"item": item["id"], "kind": item.get("kind"), "change": item.get("change"),
                 "gate": item.get("gate"), "outcome": item.get("outcome"), "decided_at": at,
                 "decision": decision}  # fmt: skip
        decided.append({k: v for k, v in entry.items() if v is not None})
    decided.sort(key=lambda e: (e["decided_at"], e["item"]))
    truncated = len(decided) > limit
    decided = decided[:limit]
    # Znacznik włącznie (`>=`): decyzja z tej samej sekundy co odczyt nie przepada; powtórzoną tf pomija po numerze.
    # Przy obciętej liście następny odczyt zaczyna się od ostatniej zwróconej decyzji.
    following = decided[-1]["decided_at"] if truncated else _iso(now)
    return {"now": _iso(now), "next": following, "waiting": open_items[:limit], "decided": decided,
            "truncated": truncated}  # fmt: skip
