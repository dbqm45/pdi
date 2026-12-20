"""DV1: bramki do uproszczenia (docs/plan-dv1-bramki-do-uproszczenia.md).

Z osi zmian DV4 (`pdi.delays.timeline`) liczy dla każdej bramki, jak często w ostatnich decyzjach przeszła bez uwag,
a jak często zatrzymała zmianę (`changes_requested`, `rejected`). Bramka, która w pełnym oknie prawie nigdy nie
zatrzymuje zmian, dostaje rekomendację `challenge` — szkic decyzji „uprościć?” w skrzynce
(`Inbox.propose_process_changes`). Okno i próg jak licznik akceptacji szkiców (kontrakt `autonomy.lower_when`).
Decyduje człowiek.

AN8 (docs/plan-an8-zmeczenie-zatwierdzaniem.md, krok 2): zatwierdzenie szybsze, niż da się przeczytać artefakt
(`read` z konsoli, próg `read_threshold`), to pieczątka. Przy `challenge` udział pieczątek wzmacnia uzasadnienie;
bramka, która czasem zatrzymuje zmiany, a w co najmniej połowie zmierzonych zatwierdzeń jest pieczątką, dostaje
`reduce` („zmniejszyć liczbę pytań w bramce”), nie „usunąć”. B5 nie dostaje propozycji, tylko ostrzeżenie. Liczymy
per bramka, nigdy per osoba.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from math import ceil
from statistics import median
from typing import Any

from pdi import contract, delays

GATE_CHANGE_TYPE = "process.gate_change"
# Bramki, których pdi nigdy nie proponuje upraszczać: B5 to wydanie na PROD (typ chroniony release.go, DA2).
PROTECTED_GATES = ("B5",)
STOPPING = ("changes_requested", "rejected")
# AN8: próg „za szybko, żeby przeczytać” = max(30 s, słowa / 10 na sekundę, czyli 600 słów na minutę). Przegląd na
# danych po pełnym oknie zmierzonych decyzji bramki; zmiana progu to decyzja, nie poprawka po cichu.
MIN_READ_SECONDS = 30
WORDS_PER_SECOND = 10
MIN_MEASURED_APPROVALS = 10  # mniej zmierzonych zatwierdzeń w oknie: bez wniosku o pieczątkach
STAMP_SHARE = 0.5  # od tylu pieczątek wśród zmierzonych zatwierdzeń bramka „bywa zatwierdzana odruchowo”


def _thresholds() -> tuple[int, float]:
    lower = contract.settings()["autonomy"]["lower_when"]
    return int(lower["last_decisions"]), float(lower["min_unedited_share"])


def _pct(share: float) -> str:
    value = round(share * 100, 1)
    return f"{int(value)}%" if value.is_integer() else f"{value:.1f}%".replace(".", ",")


def read_threshold(words: int | None) -> int:
    """Sekundy potrzebne co najmniej na przejrzenie artefaktu o tylu słowach (bez artefaktu: próg minimalny)."""
    return max(MIN_READ_SECONDS, ceil((words or 0) / WORDS_PER_SECOND))


def is_stamp(gate: dict[str, Any]) -> bool:
    """Zatwierdzenie z pomiarem szybsze niż próg czytania (pieczątka); bez pomiaru nigdy."""
    read = gate.get("read")
    if gate.get("outcome") != "approved" or not isinstance(read, dict) or not isinstance(read.get("seconds"), int):
        return False
    words = read.get("words")
    return int(read["seconds"]) < read_threshold(words if isinstance(words, int) else None)


def _stamps(window: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Pieczątki w oknie: zmierzone zatwierdzenia, ile szybszych niż czytanie, udział (None przy za małej podstawie)
    i mediana sekund od pokazania formularza do decyzji wśród zmierzonych decyzji."""
    measured = [g for g in window if isinstance(g.get("read"), dict) and isinstance(g["read"].get("seconds"), int)]
    approvals = [g for g in measured if g.get("outcome") == "approved"]
    stamped = sum(1 for g in approvals if is_stamp(g))
    enough = len(approvals) >= MIN_MEASURED_APPROVALS
    return {
        "measured_approvals": len(approvals),
        "stamped": stamped,
        "stamped_share": round(stamped / len(approvals), 4) if enough else None,
        "median_read_seconds": round(median(g["read"]["seconds"] for g in measured)) if measured else None,
    }


def _stamp_text(st: dict[str, Any]) -> str:
    return f"{st['stamped']}/{st['measured_approvals']} zmierzonych zatwierdzeń szybciej, niż da się przeczytać"


def report(states: Sequence[dict[str, Any]], *, now: datetime) -> list[dict[str, Any]]:
    """Dla każdej bramki z historii zmian: okno ostatnich decyzji, przeszła / zatrzymała, mediana czekania
    i rekomendacja."""
    size, min_share = _thresholds()
    decided: dict[str, list[dict[str, Any]]] = {}
    for state in states:
        for g in delays.timeline(state, now=now)["gates"]:
            if g["decided_at"] is not None:
                decided.setdefault(g["gate"], []).append(g)
    rows = []
    for gate in sorted(decided, key=delays.gate_order):
        all_of = sorted(decided[gate], key=lambda g: str(g["decided_at"]))
        window = all_of[-size:]
        stopped = sum(1 for g in window if g["outcome"] in STOPPING)
        passed = len(window) - stopped
        share = passed / len(window)
        protected = gate in PROTECTED_GATES
        st = _stamps(window)
        stamping = st["stamped_share"] is not None and st["stamped_share"] >= STAMP_SHARE
        rec: dict[str, Any]
        if protected:
            rec = {"action": "keep", "reason": "bramka chroniona (wydanie na PROD, DA2)"}
            if stamping:
                rec["warning"] = f"{_stamp_text(st)}; bramki chronionej pdi nie proponuje upraszczać"
        elif len(window) < size:
            rec = {"action": "keep", "reason": f"za mało danych: {len(window)}/{size}"}
        elif share >= min_share:
            reason = f"{passed}/{len(window)} decyzji bez uwag ({_pct(share)}) ≥ {_pct(min_share)} w ostatnich {size}"
            rec = {"action": "challenge", "reason": reason + (f"; {_stamp_text(st)} (pieczątki)" if stamping else "")}
        elif stamping:
            rec = {
                "action": "reduce",
                "reason": (
                    f"zatrzymała {stopped}/{len(window)} zmian, ale {_stamp_text(st)} — zmniejszyć liczbę pytań "
                    "(część do automatu wg ryzyka, DV2), nie usuwać"
                ),
            }
        else:
            rec = {"action": "keep", "reason": f"zatrzymała {stopped}/{len(window)} zmian — zmniejsza ryzyko"}
        rows.append(
            {
                "gate": gate,
                "protected": protected,
                "decided": len(all_of),
                "measured": len(window),
                "passed": passed,
                "stopped": stopped,
                "passed_share": round(share, 4),
                "median_hours": round(median(float(g["hours"]) for g in window), 1),
                "window": size,
                **st,
                "recommendation": rec,
            }
        )
    return rows


_MEASUREMENT = (
    "decided", "measured", "passed", "stopped", "median_hours", "window",
    "measured_approvals", "stamped", "stamped_share", "median_read_seconds",
)  # fmt: skip


def proposals(states: Sequence[dict[str, Any]], *, now: datetime) -> list[dict[str, Any]]:
    """Rekomendacje `challenge` i `reduce` w kształcie pozycji skrzynki (bez id i czasu — nadaje je skrzynka)."""
    out = []
    for r in report(states, now=now):
        action = r["recommendation"]["action"]
        if action == "challenge":
            ask = "uprościć (obniżyć poziom albo usunąć krok)?"
            head = f"{r['passed']}/{r['measured']} bez uwag"
        elif action == "reduce":
            ask = "zmniejszyć liczbę pytań w tej bramce?"
            head = f"{r['stamped']}/{r['measured_approvals']} zatwierdzeń szybciej, niż da się przeczytać"
        else:
            continue
        out.append(
            {
                "gate": r["gate"],
                "action": action,
                "measurement": {k: r[k] for k in _MEASUREMENT},
                "reason": r["recommendation"]["reason"],
                "summary": f"Bramka {r['gate']}: {head}, mediana czekania {r['median_hours']} h — {ask}",
            }
        )
    return out


def evidence(item: dict[str, Any]) -> dict[str, str]:
    """Pomiar z propozycji jako dowód decyzji o bramce."""
    m = item["measurement"]
    stamps = (
        f" Pieczątki (AN8): {m['stamped']}/{m['measured_approvals']} zmierzonych zatwierdzeń szybciej niż próg "
        f"czytania, mediana {m['median_read_seconds']} s."
        if m.get("stamped_share") is not None
        else ""
    )
    text = (
        f"pdi, pomiar bramki {item['gate']} (DV1): {m['passed']}/{m['measured']} decyzji bez uwag, zatrzymała "
        f"{m['stopped']}, mediana czekania {m['median_hours']} h, w ostatnich {m['window']} z {m['decided']}.{stamps} "
        f"{item['reason']}."
    )
    return {"text": text, "epistemic_status": "observation"}
