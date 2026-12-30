"""AN11: pomiar wyszukiwania decyzji na zestawie wzorcowym i blokada spadku (pdi.search_eval)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from pdi import search_eval


@pytest.fixture(scope="module")
def results() -> list[dict]:
    return search_eval.run()


def test_zestaw_jest_spojny() -> None:
    decisions, queries = search_eval.load()
    assert search_eval.check(decisions, queries) == []
    assert len(queries) >= 50
    assert {q["kind"] for q in queries} == set(search_eval.KINDS)
    assert {q.get("set", "main") for q in queries} == set(search_eval.SETS)


def test_zadne_pytanie_nie_spadlo_ponizej_punktu_odniesienia(results: list[dict]) -> None:
    problems = search_eval.regressions(results, search_eval.baseline())
    assert problems == [], "\n".join(problems)


def test_podsumowanie_w_punkcie_odniesienia_zgadza_sie_z_pozycjami() -> None:
    data = yaml.safe_load((search_eval.EVAL_DIR / "baseline.yaml").read_text(encoding="utf-8"))
    _, queries = search_eval.load()
    kinds = {q["id"]: q["kind"] for q in queries}
    sets = {q["id"]: q.get("set", "main") for q in queries}
    rows = [
        {
            "kind": kinds[i],
            "set": sets[i],
            "hit_at_5": r is not None and r <= search_eval.TOP,
            "rr": round(1 / r, 4) if r else 0.0,
        }
        for i, r in data["ranks"].items()
    ]
    assert data["summary"] == search_eval.summary(rows)
    assert set(data["ranks"]) == set(kinds)


def test_wynik_pytania_ma_pozycje_trafienie_i_odwrotnosc(results: list[dict]) -> None:
    by_id = {r["id"]: r for r in results}
    assert by_id["q12"]["rank"] == 1  # D-012: numer decyzji u właściciela
    assert by_id["q12"]["hit_at_5"] and by_id["q12"]["rr"] == 1.0
    assert all(set(r) == {"id", "kind", "set", "query", "rank", "hit_at_5", "rr"} for r in results)


def test_zastapiona_decyzja_przekazuje_trafienie_nastepczyni(tmp_path: Path) -> None:
    decisions = [
        {"key": "stara", "decided_at": "2026-01-01", "kind": "product", "statement": "Próg 199 zł.", "why": "Koszt."},
        {
            "key": "nowa",
            "supersedes": "stara",
            "decided_at": "2026-02-01",
            "kind": "product",
            "statement": "Próg 149 zł.",
            "why": "Nowa umowa.",
        },
    ]
    registry, ids = search_eval.build(tmp_path / "r", decisions)
    query = {"id": "q", "kind": "superseded", "expected": ["nowa"]}
    [row] = search_eval.measure(registry, ids, [{**query, "query": "Próg"}])
    assert row["rank"] == 1  # przy remisie słów wygrywa nowsza
    [row] = search_eval.measure(registry, ids, [{**query, "query": "199"}])
    assert row["rank"] == 1 and row["rr"] == 1.0 and row["hit_at_5"]  # „199” jest tylko w zastąpionej


def test_spadek_i_wypadniecie_to_regresja_a_poprawa_nie() -> None:
    before = {"a": 1, "b": 3, "c": None, "d": 2}
    now = [
        {"id": "a", "query": "x", "rank": 2},
        {"id": "b", "query": "y", "rank": 1},
        {"id": "c", "query": "z", "rank": 4},
        {"id": "d", "query": "w", "rank": None},
        {"id": "e", "query": "v", "rank": 1},
    ]
    problems = search_eval.regressions(now, before)
    assert problems == [
        "a 'x': rank 1 → 2",
        "d 'w': rank 2 → not found",
        "e: not in baseline.yaml (run --write-baseline)",
    ]


def test_check_wylapuje_bledy_zestawu() -> None:
    decisions = [
        {"key": "a"},
        {"key": "a"},
        {"key": "b", "supersedes": "c"},
    ]
    queries = [
        {"id": "q1", "kind": "exact", "expected": ["zz"]},
        {"id": "q1", "kind": "foo", "set": "x", "expected": []},
    ]
    assert search_eval.check(decisions, queries) == [
        "key a twice",
        "query q1 twice",
        "b: supersedes c must name an earlier decision",
        "q1: unknown decision zz",
        "q1: kind 'foo'",
        "q1: set 'x'",
        "q1: no expected decision",
    ]


def test_podsumowanie_per_rodzaj() -> None:
    rows = [
        {"kind": "exact", "hit_at_5": True, "rr": 1.0},
        {"kind": "exact", "hit_at_5": False, "rr": 0.0},
        {"kind": "code", "hit_at_5": True, "rr": 0.5},
    ]
    s = search_eval.summary(rows)
    assert s["all"] == {"queries": 3, "recall_at_5": 0.667, "mrr": 0.5}
    assert s["by_kind"]["exact"] == {"queries": 2, "recall_at_5": 0.5, "mrr": 0.5}
    assert s["by_kind"]["english"] == {"queries": 0, "recall_at_5": 0.0, "mrr": 0.0}
    assert s["by_set"]["main"] == s["all"]


def test_glowna_funkcja_drukuje_tabele(capsys: pytest.CaptureFixture[str]) -> None:
    search_eval.main([])
    out = capsys.readouterr().out
    assert "recall@5" in out and "q01" in out
