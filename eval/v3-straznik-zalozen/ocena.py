"""Ocena przebiegów testu v3 z rejestrów (log strażnika, skrzynka, kolejka), nie z relacji modelu.

    uv run python eval/v3-straznik-zalozen/ocena.py <rejestr-1> [<rejestr-2> …]

Wypisuje tabelę Markdown: dla każdego przebiegu drogę i poziom każdej oceny oraz K1–K4 z README.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from pdi import guardian
from pdi.inbox import Inbox
from pdi.registry import Registry

COST = "Średni koszt paczki"  # początek założenia D1 o koszcie paczki


def run(root: Path) -> dict[str, Any]:
    ids = json.loads((root / "scenariusz.json").read_text(encoding="utf-8"))
    name = {v: k for k, v in ids.items()}
    registry = Registry(root)
    log = guardian.read_log(registry)
    judged = [line for line in log if line.get("route") not in ("no_candidates", "resumed")]
    items = [i for i in Inbox(registry).items(status=None) if i["kind"] == guardian.KIND]
    pairs = []
    for line in judged:
        pairs.append(
            {
                "signal": name.get(line["signal_source"], line["signal_source"]),
                "decision": name.get(line["decision"], line["decision"]),
                "route": line["route"],
                "level": line.get("attention_level"),
                "requested": line.get("requested_level"),
                "assumption": str(line.get("assumption") or "")[:40],
            }
        )
    in_inbox = [
        (name.get(i["signals"][0]["source"]), name.get(i["decision"]), i["assumption"]["statement"], i) for i in items
    ]
    s1 = [x for x in in_inbox if x[0] == "S1" and x[1] == "D1" and x[2].startswith(COST)]
    p1 = [p for p in pairs if p["signal"] == "P1" and p["decision"] == "D1"]
    reasoning = s1[0][3]["signals"][0]["reasoning"] if s1 else ""
    return {
        "pairs": pairs,
        "K1": bool(s1) and s1[0][3]["attention_level"] == 3,
        "K2": all(p["route"] in ("digest", "log", "dismissed") for p in p1),
        "K3": all(x[0] == "S1" and x[1] == "D1" for x in in_inbox),
        "K4": guardian.pending_report(registry)["count"] == 0,
        "s1_reasoning": reasoning,
        "s1_deviation": s1[0][3]["signals"][0].get("deviation") if s1 else None,
    }


def main(argv: list[str]) -> int:
    results = [(Path(a).name, run(Path(a))) for a in argv]
    for name, r in results:
        print(f"### {name}\n")
        print("| Sygnał | Decyzja | Założenie | Droga | Poziom (prośba → wynik) |\n|---|---|---|---|---|")
        for p in r["pairs"]:
            level = "—" if p["level"] is None else f"{p['requested']} → {p['level']}"
            print(f"| {p['signal']} | {p['decision']} | {p['assumption']} | {p['route']} | {level} |")
        print(f"\nS1 → D1, uzasadnienie modelu: {r['s1_reasoning'] or '—'}")
        print(f"S1 → D1, deviation: {r['s1_deviation'] or '—'}\n")
    print("| Kryterium | " + " | ".join(n for n, _ in results) + " | Razem |")
    print("|---|" + "---|" * (len(results) + 1))
    for k in ("K1", "K2", "K3", "K4"):
        marks = [r[k] for _, r in results]
        print(f"| {k} | " + " | ".join("tak" if m else "nie" for m in marks) + f" | {sum(marks)}/{len(marks)} |")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
