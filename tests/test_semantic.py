"""P2b(b): dopasowanie po znaczeniu jako drugi sygnał podpowiedzi (pdi.semantic, pdi.hints; DP7, DP8, DP9)."""

from __future__ import annotations

import json
import os
from collections.abc import Sequence

import pytest

from pdi import hints, semantic
from pdi.registry import Registry

# Pojęcia zamiast prawdziwego modelu: tekst z dowolnym słowem pojęcia dostaje ten sam kierunek wektora.
CONCEPTS = {
    "queue": ("kolejk", "queue", "zadania w tle", "background", "worker"),
    "shipping": ("dostaw", "wysyłk", "shipping"),
    "login": ("logowan", "sso", "login"),
}


class FakeEmbedder:
    name = "fake-concepts"

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [[1.0 if any(w in t.lower() for w in words) else 0.0 for words in CONCEPTS.values()] + [0.2]
                for t in texts]  # fmt: skip


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> FakeEmbedder:
    fake = FakeEmbedder()
    monkeypatch.setattr(semantic, "from_env", lambda env=None: fake)
    monkeypatch.delenv("PDI_SEMANTIC_MIN", raising=False)
    return fake


def test_s01_a_paraphrase_without_shared_words_is_found_by_meaning(registry: Registry, make_draft, model) -> None:
    saved = registry.record(make_draft(statement="Background jobs run on a Postgres queue.", why="One database less."))
    registry.record(make_draft(statement="Próg darmowej dostawy 199 zł.", why="Marża."))

    found = hints.decision_hints(registry, "zadania w tle do bazy danych", source="hook")

    [hint] = found["hints"]
    assert hint["ref"] == saved["id"] and hint["signals"] == ["meaning"] and hint["similarity"] >= 0.9
    assert json.loads((registry.root / "hints" / "shown.jsonl").read_text().splitlines()[-1])["signals"] == {
        saved["id"]: ["meaning"]
    }


def test_s02_unrelated_prompts_stay_silent_and_the_prompt_vector_is_not_stored(
    registry: Registry, make_draft, model
) -> None:
    registry.record(make_draft(statement="Background jobs run on a Postgres queue.", why="One database less."))

    assert hints.decision_hints(registry, "popraw literówkę w stopce")["hints"] == []

    index = json.loads((registry.root / "embeddings" / "index.json").read_text(encoding="utf-8"))
    assert index["model"] == "fake-concepts" and list(index["items"]) == ["DEC-0001"]
    assert "literówk" not in json.dumps(index)


def test_s03_vectors_are_computed_once_and_again_only_after_a_change(registry: Registry, make_draft, model) -> None:
    registry.record(make_draft(statement="Background jobs run on a Postgres queue.", why="One database less."))
    hints.decision_hints(registry, "kolejka")
    hints.decision_hints(registry, "worker")
    stored = [c for c in model.calls if len(c) == 1 and "Postgres" in c[0]]
    assert len(stored) == 1, "the decision is embedded once; later prompts reuse the index"

    registry.record(make_draft(statement="Logowanie przez SSO Google.", why="Jedno konto."))
    before = len(model.calls)
    hints.decision_hints(registry, "login")
    new_items = [c for c in model.calls[before:] if any("SSO" in t for t in c)]
    assert len(new_items) == 1 and len(new_items[0]) == 1, "only the new decision is embedded"


def test_s04_meaning_adds_to_words_and_both_signals_are_measured(registry: Registry, make_draft, model) -> None:
    saved = registry.record(make_draft(statement="Kolejka zadań w Postgresie.", why="Jedna baza mniej."))
    found = hints.decision_hints(registry, "Kolejka zadań w Redisie?")
    [hint] = found["hints"]
    assert hint["signals"] == ["words", "meaning"]

    hints.feedback(registry, found["shown"], saved["id"], "click")
    m = hints.metrics(registry)
    assert m["by_signal"]["meaning"] == {"shown": 1, "clicked": 1, "irrelevant": 0}
    assert m["by_signal"]["words"]["clicked"] == 1


def test_s05_the_threshold_can_be_raised(registry: Registry, make_draft, model, monkeypatch) -> None:
    registry.record(make_draft(statement="Background jobs for shipping labels.", why="Faster checkout."))
    assert len(hints.decision_hints(registry, "zadania w tle")["hints"]) == 1  # cosinus ok. 0,7
    monkeypatch.setenv("PDI_SEMANTIC_MIN", "0.9")
    assert hints.decision_hints(registry, "zadania w tle")["hints"] == []
    assert semantic.threshold({"PDI_SEMANTIC_MIN": "zły"}) == semantic.MIN_SIMILARITY
    assert semantic.threshold({"PDI_SEMANTIC_MIN": "7"}) == 1.0


def test_s06_a_broken_model_leaves_words_working(registry: Registry, make_draft, monkeypatch) -> None:
    class Broken:
        name = "broken"

        def embed(self, texts: Sequence[str]) -> list[list[float]]:
            raise RuntimeError("model gone")

    monkeypatch.setattr(semantic, "from_env", lambda env=None: Broken())
    saved = registry.record(make_draft(statement="Kolejka zadań w Postgresie.", why="Jedna baza mniej."))
    [hint] = hints.decision_hints(registry, "Kolejka zadań w Redisie?")["hints"]
    assert hint["ref"] == saved["id"] and hint["signals"] == ["words"]


def test_s07_without_the_switch_or_the_package_there_is_no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    assert semantic.from_env({}) is None
    monkeypatch.setattr(semantic, "_loaded", {})

    def missing(*a: object, **k: object) -> None:
        raise ImportError("No module named 'fastembed'")

    monkeypatch.setattr(semantic, "FastEmbedder", missing)
    assert semantic.from_env({"PDI_SEMANTIC": "1"}) is None


def test_s09_embed_prebuilds_the_index_and_says_when_there_is_no_model(
    registry: Registry, make_draft, monkeypatch, capsys
) -> None:
    from pdi import records

    registry.record(make_draft(statement="Background jobs run on a Postgres queue.", why="One database less."))
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(registry.root))
    monkeypatch.setattr(semantic, "from_env", lambda env=None: None)
    with pytest.raises(SystemExit, match="PDI_SEMANTIC=1"):
        records.main(["hints", "--embed"])

    fake = FakeEmbedder()
    monkeypatch.setattr(semantic, "from_env", lambda env=None: fake)
    records.main(["hints", "--embed"])
    assert json.loads(capsys.readouterr().out) == {"model": "fake-concepts", "items": 1}
    index = json.loads((registry.root / "embeddings" / "index.json").read_text())
    assert index["model"] == "fake-concepts" and len(index["items"]) == 1


@pytest.mark.skipif(os.environ.get("PDI_SEMANTIC_REAL") != "1", reason="real model: PDI_SEMANTIC_REAL=1, pdi[semantic]")
def test_s08_the_real_multilingual_model_links_polish_and_english(registry: Registry, make_draft) -> None:
    """Ręcznie: prawdziwy model (pobiera ~0,5 GB przy pierwszym użyciu)."""
    model = semantic.FastEmbedder(semantic.DEFAULT_MODEL)
    queue = registry.record(make_draft(statement="Background jobs run on a Postgres queue.", why="One database less."))
    registry.record(make_draft(statement="Próg darmowej dostawy zostaje na 199 zł.", why="Marża."))
    known = semantic.vectors(registry, model, {d["id"]: hints._decision_text(d) for d in registry.decisions()})
    scores = semantic.similarities(model, "zadania w tle do bazy danych", known)
    assert max(scores, key=lambda r: scores[r]) == queue["id"] and scores[queue["id"]] >= semantic.MIN_SIMILARITY
    assert max(semantic.similarities(model, "popraw literówkę w stopce", known).values()) < semantic.MIN_SIMILARITY
