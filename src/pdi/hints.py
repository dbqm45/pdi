"""Podpowiedzi decyzji do tekstu prośby (P2, docs/plan-przegladanie-decyzji.md; DP7, DP8).

Dla tekstu, który człowiek napisał do modelu AI (i opcjonalnie projektu oraz zmienianych plików), zwraca najwyżej
`LIMIT` pozycji związanych z prośbą, albo nic:

- **zapadła** (`decided`) — obowiązująca decyzja z rejestru; trafienie w decyzję zastąpioną prowadzi do jej
  następczyni (`replaces`); ruch: przejrzyj (`review`), zmiana kursu tylko przez zastąpienie;
- **w trakcie** (`in_progress`) — szkic czekający na zatwierdzenie (ruch: dodaj, `add`) albo otwarta pozycja
  skrzynki: bramka, szkic z rozmowy, konsultacja, eskalacja, alert strażnika (ruch: przejrzyj).

DP7: dopasowanie deterministyczne, bez modelu — wspólne słowa treści (po prostym obcięciu końcówek, bo polski
odmienia), co najmniej `MIN_WORDS` różne; trafienie w zmieniany plik (`applies_to`) wystarcza samo. Z projektem —
decyzje tego projektu i ogólne (bez projektu), cudze nie. Cisza, gdy nic nie przekracza progu.
DP8: tekst prośby służy tylko do dopasowania; w `hints/shown.jsonl` zostaje chwila, źródło, liczba i ID pozycji.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Mapping
from typing import Any

from pdi import applies_to
from pdi.drafts import DecisionDrafts
from pdi.inbox import Inbox
from pdi.registry import Decision, Registry, project_slug

LIMIT = 3
MIN_WORDS = 2
MAX_TEXT = 20_000  # tyle znaków prośby wystarczy do dopasowania; reszta nie jest czytana
MAX_WORDS = 200
SHOWN_LOG = "shown.jsonl"
_WORD = re.compile(r"\w{4,}")
# Słowa bez treści (polskie i angielskie), które łączyłyby prośbę z decyzją przypadkiem.
STOP = frozenset(
    [
        "albo",
        "ale",
        "aby",
        "bardzo",
        "będzie",
        "będą",
        "bez",
        "czy",
        "dla",
        "dlaczego",
        "dodaj",
        "dodajmy",
        "dzięki",
        "gdzie",
        "jak",
        "jaka",
        "jaki",
        "jakie",
        "jako",
        "jednak",
        "jego",
        "jest",
        "jeszcze",
        "już",
        "kiedy",
        "która",
        "które",
        "który",
        "których",
        "mamy",
        "może",
        "można",
        "musi",
        "nad",
        "nam",
        "nie",
        "niech",
        "nich",
        "niż",
        "oraz",
        "pod",
        "popraw",
        "proszę",
        "przed",
        "przez",
        "przy",
        "również",
        "sobie",
        "swoje",
        "tak",
        "także",
        "tam",
        "tego",
        "tej",
        "temu",
        "teraz",
        "też",
        "tutaj",
        "tylko",
        "tym",
        "wiec",
        "więc",
        "wszystko",
        "zamiast",
        "zawsze",
        "zrób",
        "zróbmy",
        "żeby",
        "napisz",
        "zmień",
        "zmieńmy",
        "chcę",
        "chcemy",
        "trzeba",
        "będziemy",
        "about",
        "after",
        "also",
        "and",
        "because",
        "been",
        "before",
        "both",
        "but",
        "can",
        "could",
        "does",
        "done",
        "for",
        "from",
        "have",
        "here",
        "into",
        "just",
        "like",
        "make",
        "more",
        "most",
        "must",
        "need",
        "only",
        "other",
        "over",
        "please",
        "should",
        "some",
        "such",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "under",
        "very",
        "want",
        "what",
        "when",
        "where",
        "which",
        "while",
        "will",
        "with",
        "would",
        "your",
    ]
)


def stem(word: str) -> str:
    """Prosty rdzeń: krótkie słowo całe, dłuższe bez ostatnich trzech znaków (co najmniej pięć) — kolejka/kolejkę."""
    return word if len(word) <= 5 else word[: max(5, len(word) - 3)]


def content_stems(text: str) -> list[str]:
    seen: dict[str, None] = {}
    for word in _WORD.findall(text[:MAX_TEXT].lower()):
        if word not in STOP and not word.isdigit():
            seen.setdefault(stem(word), None)
            if len(seen) >= MAX_WORDS:
                break
    return list(seen)


def _strings(value: Any, depth: int = 0) -> Iterable[str]:
    if depth > 3:
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for v in value.values():
            yield from _strings(v, depth + 1)
    elif isinstance(value, list):
        for v in value[:50]:
            yield from _strings(v, depth + 1)


def _decision_text(d: Mapping[str, Any]) -> str:
    parts = [str(d.get("statement") or ""), str(d.get("why") or ""), str(d.get("decision_type") or "")]
    parts += [str(o.get("option") or "") for o in d.get("options") or () if isinstance(o, Mapping)]
    parts += [str(a.get("statement") or "") for a in d.get("assumptions") or () if isinstance(a, Mapping)]
    parts += [str(t) for t in d.get("tags") or ()]
    return " ".join(parts)


def _matched(wanted: list[str], text: str) -> list[str]:
    tokens = set(_WORD.findall(text.lower()))
    return [s for s in wanted if any(t.startswith(s) or s.startswith(stem(t)) for t in tokens)]


def _console(path: str) -> str | None:
    base = (os.environ.get("PDI_CONSOLE_URL") or "").rstrip("/")
    return f"{base}{path}" if base else None


def _short(text: Any, limit: int = 140) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _in_project(d: Mapping[str, Any], wanted: str | None) -> bool:
    return wanted is None or not d.get("project") or d.get("project") == wanted


def decision_hints(
    registry: Registry,
    text: str,
    *,
    project: str | None = None,
    paths: Iterable[str] | None = None,
    source: str = "api",
    limit: int = LIMIT,
) -> dict[str, Any]:
    """Pozycje związane z prośbą (`hints`, najlepsze pierwsze), ich liczba i gotowy tekst do kontekstu modelu."""
    wanted = content_stems(text or "")
    files = [p for p in paths or () if isinstance(p, str) and p]
    slug = project_slug(project) if project else None
    found: dict[str, tuple[tuple[int, str], dict[str, Any]]] = {}

    def offer(score: int, when: str, hint: dict[str, Any]) -> None:
        key = (score, when)
        if hint["ref"] not in found or key > found[hint["ref"]][0]:
            if hint["ref"] in found and "replaces" in found[hint["ref"]][1]:
                hint.setdefault("replaces", found[hint["ref"]][1]["replaces"])
            found[hint["ref"]] = (key, hint)

    decisions = {d["id"]: d for d in registry.decisions()} if registry.root.is_dir() else {}
    for d in decisions.values():
        if not _in_project(d, slug):
            continue
        hit_files = (applies_to.matched(d, files, ()) or {}).get("paths", []) if files else []
        words = _matched(wanted, _decision_text(d))
        if len(words) < MIN_WORDS and not hit_files:
            continue
        current, replaces = d, None
        for _ in range(20):  # łańcuch zastąpień do decyzji obowiązującej
            nxt = current.get("superseded_by")
            if current.get("status") == "recorded" or not nxt or nxt not in decisions:
                break
            replaces, current = current["id"], decisions[nxt]
        if current.get("status") != "recorded":
            continue
        hint: dict[str, Any] = {
            "state": "decided",
            "kind": str(current.get("kind") or "decision"),
            "ref": current["id"],
            "statement": _short(current.get("statement")),
            "at": str(current.get("decided_at") or ""),
            "matched": hit_files or words,
            "action": "review",
            "url": _console(f"/decisions/{current['id']}"),
        }
        if replaces:
            hint["replaces"] = replaces
        offer(len(words) + (MIN_WORDS if hit_files else 0), hint["at"], hint)

    if registry.root.is_dir():
        for entry in DecisionDrafts(registry).all():
            draft = entry.get("decision") or {}
            if entry.get("status") != "pending" or not _in_project(draft, slug):
                continue
            words = _matched(wanted, _decision_text(draft))
            if len(words) < MIN_WORDS:
                continue
            offer(
                len(words),
                str(entry.get("presented_at") or ""),
                {
                    "state": "in_progress",
                    "kind": "draft",
                    "ref": entry["id"],
                    "statement": _short(draft.get("statement")),
                    "at": str(entry.get("presented_at") or "")[:10],
                    "matched": words,
                    "action": "add",
                    "url": _console(f"/drafts/{entry['id']}"),
                },
            )
        for item in Inbox(registry).items():
            words = _matched(wanted, " ".join(_strings({k: v for k, v in item.items() if k != "id"})))
            if len(words) < MIN_WORDS:
                continue
            offer(
                len(words),
                str(item.get("received_at") or ""),
                {
                    "state": "in_progress",
                    "kind": str(item.get("kind") or "item"),
                    "ref": str(item["id"]),
                    "statement": _short(item.get("summary") or item.get("statement") or item.get("kind")),
                    "at": str(item.get("received_at") or "")[:10],
                    "matched": words,
                    "action": "review",
                    "url": _console(f"/inbox/{item['id']}"),
                },
            )

    ranked = [h for _, h in sorted(found.values(), key=lambda kv: kv[0], reverse=True)][: max(0, limit)]
    _log(registry, source, ranked)
    return {"hints": ranked, "count": len(ranked), "text": render(ranked)}


def render(found: list[dict[str, Any]]) -> str:
    """Linie do kontekstu modelu (hook, narzędzie MCP): co zapadło albo jest w trakcie i jaki ruch zaproponować."""
    if not found:
        return ""
    lines = ["pdi — decyzje związane z tą prośbą (powiedz o nich człowiekowi, zanim zaproponujesz rozwiązanie):"]
    for h in found:
        link = f" {h['url']}" if h.get("url") else ""
        if h["state"] == "decided":
            was = f", zastąpiła {h['replaces']}" if h.get("replaces") else ""
            lines.append(
                f"- zapadła: {h['ref']} ({h['at']}{was}) — {h['statement']} → przejrzyj; zmiana kursu tylko przez "
                f"zastąpienie (present_decision_draft z supersedes){link}"
            )
        elif h["kind"] == "draft":
            lines.append(
                f"- w trakcie: szkic {h['ref']} czeka na zatwierdzenie — {h['statement']} → zapytaj, czy dodać coś "
                f"do tej decyzji, zamiast zaczynać nową{link}"
            )
        else:
            lines.append(f"- w trakcie: {h['kind']} {h['ref']} w skrzynce — {h['statement']} → przejrzyj{link}")
    return "\n".join(lines)


def _log(registry: Registry, source: str, found: list[dict[str, Any]]) -> None:
    """DP8: bez tekstu prośby — chwila, źródło, liczba i ID."""
    if not registry.root.is_dir():
        return
    folder = registry.root / "hints"
    folder.mkdir(exist_ok=True)
    entry = {
        "at": registry.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": re.sub(r"[^a-z0-9_-]", "", source.lower())[:32] or "api",
        "count": len(found),
        "refs": [h["ref"] for h in found],
    }
    with (folder / SHOWN_LOG).open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def shown(registry: Registry) -> list[Decision]:
    """Wpisy logu pokazanych podpowiedzi (miary DP7)."""
    path = registry.root / "hints" / SHOWN_LOG
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
