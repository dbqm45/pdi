"""DV2 część 2, krok 1: ryzyko zmiany a wynik bramki (docs/plan-dv2-polityka-bramek.md, decyzja 5).

Z pozycji bramek w skrzynce (`kind: gate`, ocena `risk` z `gate.requested`, kontrakt 0.20.0) liczy dla każdej bramki
i poziomu ryzyka, ile decyzji zapadło, ile zatrzymało zmianę i ile zatwierdzeń było pieczątkami (AN8), a miesiąc po
miesiącu rozkład poziomów. Pozycja bez oceny ma poziom `none` (bramki sprzed 0.20.0 i spoza fabryki). To dane do
decyzji o polityce, nie reguła: nic tu nie zmienia bramek. `meets_lower_when` mówi tylko, czy ostatnie decyzje danej
bramki i poziomu przeszłyby progi obniżania poziomu z kontraktu (`autonomy.lower_when`), jakie plan stawia regule
przed włączeniem. Liczymy per bramka, poziom i miesiąc, nigdy per osoba; repozytorium nie jest znane, bo
`gate.requested` go nie niesie.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Any

from pdi import contract, delays, process

LEVELS = ("low", "medium", "high", "none")
# Bramki, które polityka może obniżyć do automatu z wetem (decyzja 2 planu); reszta zawsze u człowieka.
POLICY_SCOPE = ("B1", "B2", "design-review")
OUTCOMES = ("approved", "changes_requested", "rejected")


def level_of(item: dict[str, Any]) -> str:
    """Poziom ryzyka pozycji bramki: `low`, `medium`, `high` albo `none` bez (poprawnej) oceny."""
    risk = item.get("risk")
    level = risk.get("level") if isinstance(risk, dict) else None
    return str(level) if level in LEVELS[:3] else "none"


def _categories(item: dict[str, Any]) -> set[str]:
    risk = item.get("risk")
    found = risk.get("items") if isinstance(risk, dict) else None
    if not isinstance(found, list):
        return set()
    return {str(i["category"]) for i in found if isinstance(i, dict) and i.get("category")}


def _row(level: str, decided: list[dict[str, Any]], still: int, size: int, min_share: float) -> dict[str, Any]:
    outcomes = Counter(str(i.get("outcome")) for i in decided)
    stopped = outcomes["changes_requested"] + outcomes["rejected"]
    approvals = [i for i in decided if i.get("outcome") == "approved"]
    measured = [i for i in approvals if isinstance(i.get("read"), dict) and isinstance(i["read"].get("seconds"), int)]
    categories: Counter[str] = Counter()
    for i in decided:
        categories.update(_categories(i))
    window = sorted(decided, key=lambda i: str(i.get("decided_at") or ""))[-size:]
    passed = sum(1 for i in window if i.get("outcome") == "approved")
    return {
        "level": level,
        "decided": len(decided),
        "approved": outcomes["approved"],
        "changes_requested": outcomes["changes_requested"],
        "rejected": outcomes["rejected"],
        "stopped_share": round(stopped / len(decided), 4) if decided else None,
        "measured_approvals": len(measured),
        "stamped": sum(1 for i in measured if process.is_stamp(i)),
        "open": still,
        "categories": dict(sorted(categories.items())),
        "meets_lower_when": len(window) >= size
        and passed / len(window) >= min_share
        and not any(i.get("outcome") == "rejected" for i in window),
    }


def report(items: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Ryzyko a wynik bramki: od kiedy są oceny, wiersz na bramkę i poziom (tylko poziomy z pozycjami), miesiące."""
    lower = contract.settings()["autonomy"]["lower_when"]
    size, min_share = int(lower["last_decisions"]), float(lower["min_unedited_share"])
    gates = [i for i in items if i.get("kind") == "gate" and i.get("gate")]
    decided: dict[tuple[str, str], list[dict[str, Any]]] = {}
    still: Counter[tuple[str, str]] = Counter()
    months: dict[str, dict[str, dict[str, int]]] = {}
    for item in gates:
        key = (str(item["gate"]), level_of(item))
        if item.get("status") == "open":
            still[key] += 1
        elif item.get("status") == "decided" and item.get("outcome") in OUTCOMES:
            decided.setdefault(key, []).append(item)
            month = str(item.get("received_at") or "")[:7] or "?"
            slot = months.setdefault(month, {lv: {"decided": 0, "stopped": 0} for lv in LEVELS})[key[1]]
            slot["decided"] += 1
            slot["stopped"] += item["outcome"] != "approved"
    names = sorted({k[0] for k in (*decided, *still)}, key=delays.gate_order)
    rated = [str(i.get("received_at") or "") for i in gates if level_of(i) != "none" and i.get("received_at")]
    return {
        "since": min(rated) if rated else None,
        "window": size,
        "min_share": min_share,
        "gates": [
            {
                "gate": name,
                "in_policy_scope": name in POLICY_SCOPE,
                "rows": [
                    _row(lv, decided.get((name, lv), []), still[(name, lv)], size, min_share)
                    for lv in LEVELS
                    if decided.get((name, lv)) or still[(name, lv)]
                ],
            }
            for name in names
        ],
        "months": [{"month": m, **months[m]} for m in sorted(months)],
    }
