"""Dopasowanie po znaczeniu dla podpowiedzi (P2b(b), docs/plan-przegladanie-decyzji.md; DP7, DP8, DP9).

Słowa nie łapią parafraz („zadania w tle do bazy” ↔ „kolejka w Postgresie”) ani innego języka. Mały wielojęzyczny
model wektorowy (bez generowania tekstu) daje drugi sygnał obok słów: podobieństwo prośby do decyzji, szkicu albo
pozycji skrzynki. Ten sam limit 3 pozycji; próg `PDI_SEMANTIC_MIN` (domyślnie `MIN_SIMILARITY`) do kalibracji
miarami „pokazane / kliknięte / nietrafne” według sygnału (`hints.metrics`).

DP9: model działa lokalnie, w procesie pdi — tekst nie wychodzi do zewnętrznego dostawcy. Pakiet opcjonalny
(`pdi[semantic]`, fastembed z ONNX, bez PyTorcha); bez niego, albo bez `PDI_SEMANTIC=1`, zostają same słowa.
Wektory decyzji, szkiców i pozycji skrzynki są w `embeddings/index.json` rejestru (liczone przy pierwszej
podpowiedzi po zapisie albo `pdi-records hints --embed`); wektor prośby — tak jak jej tekst (DP8) — nigdy nie jest
zapisywany.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
from collections.abc import Mapping, Sequence
from typing import Protocol

from pdi.registry import Registry

DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
MIN_SIMILARITY = 0.45
INDEX = "index.json"
MAX_CHARS = 2_000  # dłuższy tekst i tak tnie model; tyle wystarcza do sedna decyzji


class Embedder(Protocol):
    """Model wektorowy: nazwa (zmiana modelu unieważnia indeks) i wektory dla tekstów."""

    name: str

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class FastEmbedder:
    """fastembed (ONNX) — ładowany raz na proces; pierwsze użycie pobiera model do pamięci podręcznej."""

    def __init__(self, model: str, cache_dir: str | None = None) -> None:
        from fastembed import TextEmbedding  # type: ignore[import-not-found,unused-ignore]  # pdi[semantic]

        self.name = model
        self._model = TextEmbedding(model, cache_dir=cache_dir)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [[float(x) for x in v] for v in self._model.embed(list(texts))]


_loaded: dict[str, Embedder | None] = {}
_lock = threading.Lock()


def from_env(env: Mapping[str, str] | None = None) -> Embedder | None:
    """Model z `PDI_SEMANTIC=1` (`PDI_SEMANTIC_MODEL`, `PDI_SEMANTIC_CACHE`), albo None: wtedy same słowa."""
    env = os.environ if env is None else env
    if env.get("PDI_SEMANTIC") != "1":
        return None
    model = env.get("PDI_SEMANTIC_MODEL") or DEFAULT_MODEL
    with _lock:
        if model not in _loaded:
            try:
                _loaded[model] = FastEmbedder(model, env.get("PDI_SEMANTIC_CACHE") or None)
            except Exception:  # brak pakietu albo modelu: podpowiedzi działają dalej na słowach
                _loaded[model] = None
        return _loaded[model]


def threshold(env: Mapping[str, str] | None = None) -> float:
    env = os.environ if env is None else env
    try:
        value = float(env.get("PDI_SEMANTIC_MIN") or MIN_SIMILARITY)
    except ValueError:
        return MIN_SIMILARITY
    return min(max(value, 0.0), 1.0)


def _unit(v: Sequence[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def vectors(registry: Registry, embedder: Embedder, texts: Mapping[str, str]) -> dict[str, list[float]]:
    """Wektory pozycji `texts` (ID → tekst) z indeksu rejestru; brakujące i zmienione liczy jednym wsadem i zapisuje.

    Indeks trzyma tylko pozycje z `texts` (usunięte i zamknięte wypadają) i należy do jednego modelu."""
    path = registry.root / "embeddings" / INDEX
    try:
        stored = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
        stored = {}
    items = stored.get("items", {}) if stored.get("model") == embedder.name else {}
    wanted = {ref: text[:MAX_CHARS] for ref, text in texts.items() if text.strip()}
    fresh = {ref: t for ref, t in wanted.items() if (items.get(ref) or {}).get("sha") != _digest(t)}
    if fresh:
        refs = list(fresh)
        for ref, v in zip(refs, embedder.embed([fresh[r] for r in refs]), strict=True):
            items[ref] = {"sha": _digest(fresh[ref]), "v": [round(x, 5) for x in _unit(v)]}
    kept = {ref: items[ref] for ref in wanted if ref in items}
    if fresh or len(kept) != len(items):
        path.parent.mkdir(exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"model": embedder.name, "items": kept}, separators=(",", ":")), encoding="utf-8")
        tmp.replace(path)
    return {ref: e["v"] for ref, e in kept.items()}


def similarities(embedder: Embedder, text: str, known: Mapping[str, Sequence[float]]) -> dict[str, float]:
    """Podobieństwo (cosinus) prośby do każdej pozycji; wektor prośby zostaje w pamięci (DP8)."""
    if not text.strip() or not known:
        return {}
    [query] = embedder.embed([text[:MAX_CHARS]])
    q = _unit(query)
    return {ref: round(sum(a * b for a, b in zip(q, v, strict=False)), 3) for ref, v in known.items()}
