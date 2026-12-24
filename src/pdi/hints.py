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

Miary trafności (DP7, P2b): każde pokazanie dostaje numer (`hs-…`), a link pozycji prowadzi przez konsolę
(`/hints/<numer>/<ID>`), która zapisuje kliknięcie i przekierowuje dalej. Człowiek może też oznaczyć pozycję jako
„nietrafną”. Kliknięcia i „nietrafne” idą do `hints/feedback.jsonl` (numer pokazania, ID, rodzaj — bez tekstu
prośby); `metrics` liczy pokazane / kliknięte / nietrafne, także osobno dla sygnału (słowa, pliki), żeby porównać
słowa z dopasowaniem po znaczeniu na tych samych prośbach.
"""

from __future__ import annotations

import json
import os
import re
import secrets
from collections.abc import Iterable, Mapping
from typing import Any

from pdi import applies_to, semantic, tenancy
from pdi.drafts import DecisionDrafts
from pdi.inbox import Inbox
from pdi.registry import Decision, Registry, project_slug

LIMIT = 3
MIN_WORDS = 2
MAX_TEXT = 20_000  # tyle znaków prośby wystarczy do dopasowania; reszta nie jest czytana
MAX_WORDS = 200
SHOWN_LOG = "shown.jsonl"
FEEDBACK_LOG = "feedback.jsonl"
FEEDBACK_KINDS = ("click", "irrelevant")
SHOWN_ID = re.compile(r"^hs-[0-9a-f]{12}$")
REF = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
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


def _console(path: str, registry: Registry) -> str | None:
    """Link do konsoli; z rejestrami innych organizacji z `?org=<alias>` (wielodostępność, krok 3)."""
    base = (os.environ.get("PDI_CONSOLE_URL") or "").rstrip("/")
    return f"{base}{path}{tenancy.link_query(registry)}" if base else None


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
    found: dict[str, tuple[tuple[float, str], dict[str, Any]]] = {}

    def offer(score: float, when: str, hint: dict[str, Any]) -> None:
        key = (score, when)
        if hint["ref"] not in found or key > found[hint["ref"]][0]:
            if hint["ref"] in found and "replaces" in found[hint["ref"]][1]:
                hint.setdefault("replaces", found[hint["ref"]][1]["replaces"])
            found[hint["ref"]] = (key, hint)

    decisions = {d["id"]: d for d in registry.decisions()} if registry.root.is_dir() else {}
    ready = registry.root.is_dir()
    pending = [e for e in DecisionDrafts(registry).all() if e.get("status") == "pending"] if ready else []
    items = Inbox(registry).items() if ready else []
    meaning = _meaning(registry, text or "", decisions, pending, items)

    def signals(words: list[str], hit_files: list[str], ref: str) -> list[str]:
        return [
            *(["words"] if len(words) >= MIN_WORDS else []),
            *(["files"] if hit_files else []),
            *(["meaning"] if ref in meaning else []),
        ]

    def score(words: list[str], hit_files: list[str], ref: str) -> float:
        return len(words) + (MIN_WORDS if hit_files else 0) + (MIN_WORDS + meaning[ref] if ref in meaning else 0)

    for d in decisions.values():
        if not _in_project(d, slug):
            continue
        hit_files = (applies_to.matched(d, files, ()) or {}).get("paths", []) if files else []
        words = _matched(wanted, _decision_text(d))
        if not signals(words, hit_files, d["id"]):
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
            "url": _console(f"/decisions/{current['id']}", registry),
            "signals": signals(words, hit_files, d["id"]),
        }
        if d["id"] in meaning:
            hint["similarity"] = meaning[d["id"]]
        if replaces:
            hint["replaces"] = replaces
        offer(score(words, hit_files, d["id"]), hint["at"], hint)

    for entry in pending:
        draft = entry.get("decision") or {}
        if not _in_project(draft, slug):
            continue
        words = _matched(wanted, _decision_text(draft))
        if not signals(words, [], entry["id"]):
            continue
        offer(
            score(words, [], entry["id"]),
            str(entry.get("presented_at") or ""),
            {
                "state": "in_progress",
                "kind": "draft",
                "ref": entry["id"],
                "statement": _short(draft.get("statement")),
                "at": str(entry.get("presented_at") or "")[:10],
                "matched": words,
                "action": "add",
                "url": _console(f"/drafts/{entry['id']}", registry),
                "signals": signals(words, [], entry["id"]),
                **({"similarity": meaning[entry["id"]]} if entry["id"] in meaning else {}),
            },
        )
    for item in items:
        ref = str(item["id"])
        words = _matched(wanted, _item_text(item))
        if not signals(words, [], ref):
            continue
        offer(
            score(words, [], ref),
            str(item.get("received_at") or ""),
            {
                "state": "in_progress",
                "kind": str(item.get("kind") or "item"),
                "ref": ref,
                "statement": _short(item.get("summary") or item.get("statement") or item.get("kind")),
                "at": str(item.get("received_at") or "")[:10],
                "matched": words,
                "action": "review",
                "url": _console(f"/inbox/{item['id']}", registry),
                "signals": signals(words, [], ref),
                **({"similarity": meaning[ref]} if ref in meaning else {}),
            },
        )

    ranked = [h for _, h in sorted(found.values(), key=lambda kv: kv[0], reverse=True)][: max(0, limit)]
    shown_id = _log(registry, source, ranked)
    if shown_id:
        for h in ranked:  # link przez konsolę: kliknięcie zapisane jako miara (DP7), potem strona pozycji
            if h.get("url"):
                h["url"] = _console(f"/hints/{shown_id}/{h['ref']}", registry)
    return {"hints": ranked, "count": len(ranked), "text": render(ranked), "shown": shown_id}


def _item_text(item: Mapping[str, Any]) -> str:
    return " ".join(_strings({k: v for k, v in item.items() if k != "id"}))


class NoModel(RuntimeError):
    """Brak modelu wektorowego: PDI_SEMANTIC=1 i pakiet pdi[semantic]."""


def embed_all(registry: Registry) -> dict[str, Any]:
    """Wektory wszystkich decyzji, czekających szkiców i pozycji skrzynki (po wdrożeniu albo zmianie modelu)."""
    embedder = semantic.from_env()
    if embedder is None:
        raise NoModel("No embedding model: set PDI_SEMANTIC=1 and install pdi[semantic] (fastembed).")
    decisions = {d["id"]: d for d in registry.decisions()}
    pending = [e for e in DecisionDrafts(registry).all() if e.get("status") == "pending"]
    known = semantic.vectors(registry, embedder, _texts(decisions, pending, Inbox(registry).items()))
    return {"model": embedder.name, "items": len(known)}


def _texts(
    decisions: Mapping[str, Decision], pending: list[dict[str, Any]], items: list[dict[str, Any]]
) -> dict[str, str]:
    texts = {ref: _decision_text(d) for ref, d in decisions.items()}
    texts |= {e["id"]: _decision_text(e.get("decision") or {}) for e in pending}
    texts |= {str(i["id"]): _item_text(i) for i in items}
    return texts


def _meaning(
    registry: Registry,
    text: str,
    decisions: Mapping[str, Decision],
    pending: list[dict[str, Any]],
    items: list[dict[str, Any]],
) -> dict[str, float]:
    """P2b(b): podobieństwo po znaczeniu powyżej progu (ID → podobieństwo); bez modelu albo przy błędzie — nic."""
    embedder = semantic.from_env()
    if embedder is None or not text.strip():
        return {}
    try:
        known = semantic.vectors(registry, embedder, _texts(decisions, pending, items))
        scores = semantic.similarities(embedder, text, known)
    except Exception:  # model to dodatek: podpowiedzi zostają na słowach
        return {}
    floor = semantic.threshold()
    return {ref: s for ref, s in scores.items() if s >= floor}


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


def _log(registry: Registry, source: str, found: list[dict[str, Any]]) -> str | None:
    """DP8: bez tekstu prośby — numer pokazania, chwila, źródło, liczba, ID i sygnały, które je pokazały."""
    if not registry.root.is_dir():
        return None
    folder = registry.root / "hints"
    folder.mkdir(exist_ok=True)
    shown_id = f"hs-{secrets.token_hex(6)}"
    entry = {
        "id": shown_id,
        "at": registry.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": re.sub(r"[^a-z0-9_-]", "", source.lower())[:32] or "api",
        "count": len(found),
        "refs": [h["ref"] for h in found],
        "signals": {h["ref"]: h.get("signals", []) for h in found},
    }
    with (folder / SHOWN_LOG).open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return shown_id


def shown(registry: Registry) -> list[Decision]:
    """Wpisy logu pokazanych podpowiedzi (miary DP7)."""
    path = registry.root / "hints" / SHOWN_LOG
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def target(ref: str) -> str:
    """Strona konsoli pozycji: decyzja, szkic albo pozycja skrzynki."""
    if re.match(r"^DEC-[0-9]{1,9}$", ref):
        return f"/decisions/{ref}"
    if re.match(r"^DRF-[0-9]{1,9}$", ref):
        return f"/drafts/{ref}"
    return f"/inbox/{ref}"


def _shown_entry(registry: Registry, shown_id: str) -> Decision | None:
    if not SHOWN_ID.match(shown_id or ""):
        return None
    return next((e for e in reversed(shown(registry)) if e.get("id") == shown_id), None)


def was_shown(registry: Registry, shown_id: str, ref: str) -> bool:
    """Czy pozycja `ref` była w pokazaniu `shown_id` (inaczej kliknięcia i „nietrafne” się nie liczą)."""
    entry = _shown_entry(registry, shown_id)
    return entry is not None and REF.match(ref or "") is not None and ref in (entry.get("refs") or [])


def feedback(registry: Registry, shown_id: str, ref: str, kind: str) -> bool:
    """Zapisuje kliknięcie albo „nietrafne” dla pozycji pokazania (raz na rodzaj); False, gdy jej tam nie było."""
    if kind not in FEEDBACK_KINDS or not was_shown(registry, shown_id, ref):
        return False
    if any(f == {"shown": shown_id, "ref": ref, "kind": kind} for f in _feedback_keys(registry)):
        return True
    entry = {"at": registry.now().strftime("%Y-%m-%dT%H:%M:%SZ"), "shown": shown_id, "ref": ref, "kind": kind}
    with (registry.root / "hints" / FEEDBACK_LOG).open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return True


def _feedback_keys(registry: Registry) -> list[dict[str, str]]:
    path = registry.root / "hints" / FEEDBACK_LOG
    if not path.is_file():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [{"shown": r["shown"], "ref": r["ref"], "kind": r["kind"]} for r in rows]


def metrics(registry: Registry, *, since: str | None = None) -> dict[str, Any]:
    """Miary DP7: prośby, pokazane pozycje, kliknięte i nietrafne — razem i według sygnału (words, files)."""
    entries = [e for e in shown(registry) if not since or str(e.get("at") or "") >= since]
    marks = {(f["shown"], f["ref"], f["kind"]) for f in _feedback_keys(registry)}

    def blank() -> dict[str, int]:
        return {"shown": 0, "clicked": 0, "irrelevant": 0}

    total, by_signal = blank(), dict[str, dict[str, int]]()
    for e in entries:
        for ref in e.get("refs") or []:
            signals = (e.get("signals") or {}).get(ref) or ["words"]  # wpisy sprzed miar: tylko słowa
            for bucket in (total, *(by_signal.setdefault(s, blank()) for s in signals)):
                bucket["shown"] += 1
                bucket["clicked"] += (e.get("id"), ref, "click") in marks
                bucket["irrelevant"] += (e.get("id"), ref, "irrelevant") in marks
    return {
        "requests": len(entries),
        "silent": sum(1 for e in entries if not e.get("refs")),
        **total,
        "by_signal": dict(sorted(by_signal.items())),
    }
