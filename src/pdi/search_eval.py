"""AN11: jakość wyszukiwania decyzji na zestawie wzorcowym (docs/plan-budowy-suity.md, wiersz AN11).

Rejestr wzorcowy (`eval/an11-wyszukiwanie/decyzje.yaml`) trafia do tymczasowego rejestru, a każde pytanie
z `pytania.yaml` idzie przez to samo `Registry.find`, z którego korzysta MCP `find_decisions`. Dla każdego pytania:
pozycja pierwszej oczekiwanej decyzji w wynikach (1 = pierwsza, None = poza `LIMIT`), trafienie w pierwszej piątce
(Recall@5) i odwrotność pozycji (do MRR). `baseline.yaml` trzyma pozycje z ostatniego przyjętego pomiaru; test
(`tests/test_search_eval.py`) nie przepuszcza zmiany, po której któreś pytanie spada niżej.

Uruchomienie: `uv run python -m pdi.search_eval` (tabela) albo `--write-baseline` po świadomej poprawie.
"""

from __future__ import annotations

import argparse
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from pdi.registry import Registry

EVAL_DIR = Path(__file__).resolve().parents[2] / "eval" / "an11-wyszukiwanie"
LIMIT = 10  # tyle wyników prosi agent (domyślne `limit` w find_decisions)
TOP = 5
KINDS = ("exact", "inflection", "synonym", "english", "code", "superseded")
SETS = ("main", "control")  # control: pytania dopisane po słowniku odpowiedników (pdi.search_text), bez strojenia
_NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
_DEFAULTS = {"decided_by": "zespół", "source": {"kind": "manual"}, "drafted_by": "human"}


def load(eval_dir: Path = EVAL_DIR) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Decyzje i pytania zestawu."""
    decisions = yaml.safe_load((eval_dir / "decyzje.yaml").read_text(encoding="utf-8"))["decisions"]
    queries = yaml.safe_load((eval_dir / "pytania.yaml").read_text(encoding="utf-8"))["queries"]
    return list(decisions), list(queries)


def check(decisions: Sequence[Mapping[str, Any]], queries: Sequence[Mapping[str, Any]]) -> list[str]:
    """Błędy zestawu: powtórzony klucz albo id, nieznany klucz w `expected` albo `supersedes`, nieznany rodzaj."""
    problems = []
    keys = [str(d["key"]) for d in decisions]
    problems += [f"key {k} twice" for k in sorted({k for k in keys if keys.count(k) > 1})]
    ids = [str(q["id"]) for q in queries]
    problems += [f"query {i} twice" for i in sorted({i for i in ids if ids.count(i) > 1})]
    known = set(keys)
    for d in decisions:
        if d.get("supersedes") and d["supersedes"] not in keys[: keys.index(str(d["key"]))]:
            problems.append(f"{d['key']}: supersedes {d['supersedes']} must name an earlier decision")
    for q in queries:
        if q.get("kind") not in KINDS:
            problems.append(f"{q['id']}: kind {q.get('kind')!r}")
        if q.get("set", "main") not in SETS:
            problems.append(f"{q['id']}: set {q.get('set')!r}")
        problems += [f"{q['id']}: unknown decision {k}" for k in q.get("expected") or [] if k not in known]
        if not q.get("expected"):
            problems.append(f"{q['id']}: no expected decision")
    return problems


def build(root: Path, decisions: Iterable[Mapping[str, Any]]) -> tuple[Registry, dict[str, str]]:
    """Rejestr z decyzjami zestawu (bez gita) i mapa klucz → numer DEC."""
    registry = Registry(root, clock=lambda: _NOW)
    ids: dict[str, str] = {}
    for d in decisions:
        draft = {**_DEFAULTS, **{k: v for k, v in d.items() if k not in ("key", "supersedes")}}
        if d.get("supersedes"):
            recorded = registry.supersede(ids[str(d["supersedes"])], draft)
        else:
            recorded = registry.record(draft)
        ids[str(d["key"])] = recorded["id"]
    return registry, ids


def measure(registry: Registry, ids: Mapping[str, str], queries: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Wynik każdego pytania: id, rodzaj, pozycja pierwszej oczekiwanej decyzji (None poza `LIMIT`), recall@5, rr."""
    out = []
    for q in queries:
        found = [d["id"] for d in registry.find(str(q["query"]), limit=LIMIT)]
        wanted = {ids[k] for k in q["expected"]}
        rank = next((i for i, dec in enumerate(found, 1) if dec in wanted), None)
        out.append(
            {
                "id": q["id"],
                "kind": q["kind"],
                "set": q.get("set", "main"),
                "query": q["query"],
                "rank": rank,
                "hit_at_5": rank is not None and rank <= TOP,
                "rr": round(1 / rank, 4) if rank else 0.0,
            }
        )
    return out


def summary(results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Recall@5 i MRR razem, per rodzaj pytania i per zestaw (zaokrąglone do 3 miejsc)."""

    def score(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        n = len(rows)
        return {
            "queries": n,
            "recall_at_5": round(sum(1 for r in rows if r["hit_at_5"]) / n, 3) if n else 0.0,
            "mrr": round(sum(r["rr"] for r in rows) / n, 3) if n else 0.0,
        }

    return {
        "all": score(results),
        "by_kind": {k: score([r for r in results if r["kind"] == k]) for k in KINDS},
        "by_set": {k: score([r for r in results if r.get("set", "main") == k]) for k in SETS},
    }


def run(eval_dir: Path = EVAL_DIR) -> list[dict[str, Any]]:
    """Cały pomiar w tymczasowym katalogu."""
    decisions, queries = load(eval_dir)
    problems = check(decisions, queries)
    if problems:
        raise ValueError("; ".join(problems))
    with tempfile.TemporaryDirectory() as tmp:
        registry, ids = build(Path(tmp) / "registry", decisions)
        return measure(registry, ids, queries)


def baseline(eval_dir: Path = EVAL_DIR) -> dict[str, int | None]:
    """Pozycje z ostatniego przyjętego pomiaru: id pytania → pozycja (None = poza wynikami)."""
    data = yaml.safe_load((eval_dir / "baseline.yaml").read_text(encoding="utf-8"))
    return {str(k): v for k, v in (data.get("ranks") or {}).items()}


def regressions(results: Sequence[Mapping[str, Any]], before: Mapping[str, int | None]) -> list[str]:
    """Pytania, które spadły niżej niż w punkcie odniesienia (wypadnięcie z wyników też), albo których w nim nie ma."""
    out = []
    for r in results:
        if r["id"] not in before:
            out.append(f"{r['id']}: not in baseline.yaml (run --write-baseline)")
            continue
        was, now = before[r["id"]], r["rank"]
        if was is not None and (now is None or now > was):
            out.append(f"{r['id']} {r['query']!r}: rank {was} → {now if now is not None else 'not found'}")
    return out


def write_baseline(results: Sequence[Mapping[str, Any]], eval_dir: Path = EVAL_DIR) -> None:
    """Zapisuje pozycje i podsumowanie jako nowy punkt odniesienia."""
    data = {
        "summary": summary(results),
        "ranks": {r["id"]: r["rank"] for r in results},
    }
    header = (
        "# AN11: punkt odniesienia wyszukiwania decyzji (pdi.search_eval). Zmieniany tylko po świadomej poprawie:\n"
        "# uv run python -m pdi.search_eval --write-baseline. Test nie przepuszcza pytania, które spadło niżej.\n"
    )
    text = header + yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
    (eval_dir / "baseline.yaml").write_text(text, encoding="utf-8")


def _table(results: Sequence[Mapping[str, Any]]) -> str:
    lines = [f"{'id':4} {'kind':11} {'rank':>4}  query"]
    for r in results:
        lines.append(f"{r['id']:4} {r['kind']:11} {r['rank'] if r['rank'] else '—':>4}  {r['query']}")
    s = summary(results)
    lines.append("")
    lines.append(f"all: recall@5 {s['all']['recall_at_5']}, MRR {s['all']['mrr']} ({s['all']['queries']} queries)")
    for name, k in (*s["by_kind"].items(), *s["by_set"].items()):
        lines.append(f"  {name}: recall@5 {k['recall_at_5']}, MRR {k['mrr']} ({k['queries']})")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="pdi.search_eval", description="AN11: decision search quality")
    parser.add_argument("--write-baseline", action="store_true", help="save the ranks as the new baseline")
    args = parser.parse_args(argv)
    results = run()
    print(_table(results))
    if args.write_baseline:
        write_baseline(results)
        print("baseline.yaml written")


if __name__ == "__main__":
    main()
