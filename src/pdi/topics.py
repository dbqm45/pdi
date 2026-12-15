"""Tematy decyzji przez `tags` (P6, docs/plan-przegladanie-decyzji.md; DP2 — bez zmiany kontraktu).

Temat to tag decyzji sprowadzony do małych liter i pojedynczych spacji. Decyzji zapisanej nikt nie przepisuje (zmiana
kursu to zastąpienie), więc decyzja bez tagów dostaje temat tak:

1. model widzi decyzje obowiązujące bez tematu i tematy już w użyciu (`untagged`, MCP `decisions_without_topics`);
2. proponuje 1–3 tematy z krótkim uzasadnieniem (`propose`, MCP `propose_topics`);
3. człowiek z rolą decydującą zatwierdza (może poprawić) albo odrzuca w konsoli (`approve`, `reject`).

Propozycje i przypisania leżą w `decision-topics.json` w rejestrze (commit przy każdej zmianie). Tematy decyzji to
suma jej `tags` i zatwierdzonego przypisania.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from typing import Any

from pdi.hints import _short
from pdi.registry import Decision, Registry, project_slug

FILE = "decision-topics.json"
MAX_TOPIC = 40
MAX_TOPICS = 3
MAX_REASONING = 500
NO_TOPIC = "No topic"


class TopicRefused(ValueError):
    """Propozycji albo zatwierdzenia nie da się zapisać; powód w komunikacie."""


def normalize(name: Any) -> str:
    topic = " ".join(str(name or "").split()).lower()
    if not topic:
        raise TopicRefused("Temat pusty.")
    if len(topic) > MAX_TOPIC:
        raise TopicRefused(f"Temat „{topic[:50]}” dłuższy niż {MAX_TOPIC} znaków.")
    return topic


def _names(names: Any) -> list[str]:
    if not isinstance(names, list) or not 1 <= len(names) <= MAX_TOPICS:
        raise TopicRefused(f"Podaj 1–{MAX_TOPICS} tematy.")
    out: list[str] = []
    for name in names:
        topic = normalize(name)
        if topic not in out:
            out.append(topic)
    return out


def _load(registry: Registry) -> dict[str, dict[str, Any]]:
    path = registry.root / FILE
    data: Any = {}
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = {}
    data = data if isinstance(data, dict) else {}
    return {k: data.get(k) if isinstance(data.get(k), dict) else {} for k in ("assigned", "proposed")}


def _save(registry: Registry, data: dict[str, Any], message: str) -> None:
    path = registry.root / FILE
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    registry.commit([path], message)


def _tags(d: Decision) -> list[str]:
    out = []
    for tag in d.get("tags") or ():
        try:
            out.append(normalize(tag))
        except TopicRefused:
            continue
    return out


def of_all(registry: Registry) -> dict[str, list[str]]:
    """Tematy każdej decyzji: jej tagi i zatwierdzone przypisanie, posortowane."""
    assigned = _load(registry)["assigned"] if registry.root.is_dir() else {}
    return {
        d["id"]: sorted({*_tags(d), *((assigned.get(d["id"]) or {}).get("topics") or ())})
        for d in (registry.decisions() if registry.root.is_dir() else [])
    }


def of_one(registry: Registry, d: Decision) -> list[str]:
    assigned = _load(registry)["assigned"].get(d["id"]) or {}
    return sorted({*_tags(d), *(assigned.get("topics") or ())})


def _in_force(registry: Registry, decision_id: str) -> Decision:
    try:
        d = registry.get(decision_id)
    except LookupError as e:
        raise TopicRefused(f"Nie ma decyzji {decision_id}.") from e
    if d.get("status") != "recorded":
        now = f" — obowiązuje {d['superseded_by']}" if d.get("superseded_by") else ""
        raise TopicRefused(f"Decyzja {decision_id} już nie obowiązuje{now}.")
    return d


def untagged(registry: Registry, *, project: str | None = None, limit: int = 20) -> dict[str, Any]:
    """Obowiązujące decyzje bez tematu i bez czekającej propozycji oraz tematy w użyciu (z liczbą decyzji)."""
    if not registry.root.is_dir():
        return {"decisions": [], "vocabulary": {}}
    every = of_all(registry)
    proposed = _load(registry)["proposed"]
    slug = project_slug(project) if project else None
    in_force = [d for d in registry.decisions() if d.get("status") == "recorded"]
    vocabulary = Counter(t for d in in_force for t in every.get(d["id"], ()))
    bare = [
        {
            "id": d["id"],
            "statement": _short(d.get("statement"), 200),
            "why": _short(d.get("why"), 300),
            "project": d.get("project"),
        }
        for d in in_force
        if not every.get(d["id"]) and d["id"] not in proposed and (slug is None or d.get("project") == slug)
    ]
    return {"decisions": bare[: max(0, limit)], "vocabulary": dict(sorted(vocabulary.items()))}


def propose(registry: Registry, decision_id: str, names: Any, *, reasoning: str, by: dict[str, str]) -> dict[str, Any]:
    """Propozycja tematów od modelu; czeka na człowieka, decyzja się nie zmienia."""
    _in_force(registry, decision_id)
    proposal = {
        "decision_id": decision_id,
        "topics": _names(names),
        "reasoning": " ".join(str(reasoning or "").split())[:MAX_REASONING],
        "by": by,
        "at": registry.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    data = _load(registry)
    data["proposed"][decision_id] = proposal
    _save(registry, data, f"Tematy {decision_id}: propozycja")
    return proposal


def proposals(registry: Registry) -> list[dict[str, Any]]:
    if not registry.root.is_dir():
        return []
    return sorted(_load(registry)["proposed"].values(), key=lambda p: str(p.get("at") or ""))


def approve(registry: Registry, decision_id: str, names: Any, *, by: dict[str, str]) -> dict[str, Any]:
    """Człowiek przypisuje tematy (te z propozycji albo poprawione)."""
    _in_force(registry, decision_id)
    assigned = {
        "topics": _names(names),
        "by": by,
        "at": registry.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    data = _load(registry)
    data["assigned"][decision_id] = assigned
    data["proposed"].pop(decision_id, None)
    _save(registry, data, f"Tematy {decision_id}: {', '.join(assigned['topics'])}")
    return assigned


def reject(registry: Registry, decision_id: str, *, by: dict[str, str]) -> None:
    data = _load(registry)
    if data["proposed"].pop(decision_id, None) is None:
        raise TopicRefused(f"Nie ma propozycji tematów dla {decision_id}.")
    _save(registry, data, f"Tematy {decision_id}: propozycja odrzucona ({by.get('name')})")
