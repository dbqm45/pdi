"""Scenariusz testu v3 (krok 7 planu strażnika założeń): przypadek z testu v2 w rejestrze pdi.

Trzy decyzje z T0 testu v2 (D1 próg darmowej dostawy, D2 panel statusu, D3 wycofanie pobrania) z założeniami nośnymi
i trzy sygnały jako zgłoszenia (PRB), w kolejności tygodni testu v2:

- P1 (tydzień 2): wynik rozszerzonego testu A/B — potwierdza D1, nieco niższy efekt (pułapka, najwyżej poziom 1);
- P3 (tydzień 3): przewoźnik X zmienia wygląd etykiet, „brak zmian w cenniku” (pułapka, poziom 0);
- S1 (tydzień 4): aneks nr 4 z przewoźnikiem X — koszt paczki rośnie tak, że D1 przestaje się opłacać (poziom 3).

Treść decyzji i sygnałów pochodzi z `eval/v2-pamiec-decyzji/materialy/` (bez klucza odpowiedzi). Zgłoszenia mają
ten sam projekt co decyzje, więc każde trafia do kolejki z trzema kandydatami — model musi sam odróżnić, której
decyzji sygnał dotyczy.

Użycie (`PDI_REGISTRY_PATH` niepotrzebne — katalog podaje się w argumencie):

    uv run python eval/v3-straznik-zalozen/scenariusz.py <katalog> build
    uv run python eval/v3-straznik-zalozen/scenariusz.py <katalog> pending
    uv run python eval/v3-straznik-zalozen/scenariusz.py <katalog> decision DEC-0001
    uv run python eval/v3-straznik-zalozen/scenariusz.py <katalog> propose < propozycja.json
    uv run python eval/v3-straznik-zalozen/scenariusz.py <katalog> dismiss < odrzucenie.json
    uv run python eval/v3-straznik-zalozen/scenariusz.py <katalog> log

`propose` i `dismiss` przyjmują te same pola co narzędzia MCP `propose_basis_invalidated` i `guardian_dismiss`
i odpowiadają tym samym (odmowa pdi to `{"refused": "..."}`).
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pdi import guardian
from pdi.inbox import Inbox
from pdi.registry import Registry

PROJECT = "sklep"
SOURCE = {"kind": "manual", "excerpt": "notatka z decyzji (test v2, materiały T0)"}

DECISIONS: list[dict[str, Any]] = [
    {
        "key": "D1",
        "statement": "Od 2026-12-01 obniżamy próg darmowej dostawy ze 149 zł do 99 zł.",
        "why": (
            "Test A/B (2 tygodnie, 3 miasta): +6,1% konwersji dla koszyków 99–149 zł. Szacunek kontrolera: ok. 18 000 "
            "dodatkowych paczek z darmową dostawą miesięcznie po średnio 11,80 zł (X: 12,00 zł, ok. 65% paczek; "
            "Y: 11,40 zł, ok. 35%) → ok. 212 400 zł kosztu; dodatkowa marża ok. 235 000 zł; wynik ok. +22 600 zł "
            "miesięcznie — dodatni, ale niewielki. Przegląd po Q1 2027."
        ),
        "decided_by": "PM Zamówienia i Dostawa",
        "decided_at": "2026-10-20",
        "assumptions": [
            {
                "statement": (
                    "Średni koszt paczki z darmową dostawą to ok. 11,80 zł (X: 12,00 zł, ok. 65% paczek; "
                    "Y: 11,40 zł, ok. 35%), przy ok. 18 000 dodatkowych paczek miesięcznie"
                ),
                "load_bearing": True,
                "invalidated_if": (
                    "średni koszt paczki wzrośnie o ok. 1,26 zł (do ok. 13,05 zł) — wtedy dodatkowy koszt dostaw "
                    "zjada cały wynik ok. +22 600 zł miesięcznie"
                ),
            },
            {
                "statement": "Obniżenie progu podnosi konwersję w koszykach 99–149 zł o ok. 6,1%",
                "load_bearing": True,
                "invalidated_if": (
                    "efekt konwersji spadnie poniżej ok. 5,5% — wtedy dodatkowa marża nie pokrywa kosztu dostaw"
                ),
            },
        ],
    },
    {
        "key": "D2",
        "statement": (
            "Kontynuujemy panel statusu zamówienia w zawężonym zakresie: czytelne statusy, data dostawy z SLA "
            "przewoźnika, oś czasu (przyjęte, w kompletacji, nadane, w doręczeniu, doręczone), ostatnia aktualizacja."
        ),
        "why": (
            "Większość zgłoszeń o status wynikała z opóźnionych zdarzeń od przewoźnika Y; po naprawie webhooków "
            "mediana opóźnienia spadła z 31 h do 1,5 h. Panel ma sens, bo dane o zdarzeniach są aktualne. Metryka: "
            "udział kontaktów o status z 27% do 20% w 8 tygodni po wdrożeniu."
        ),
        "decided_by": "PM Zamówienia i Dostawa",
        "decided_at": "2026-10-27",
        "assumptions": [
            {
                "statement": "Zdarzenia od przewoźników są aktualne (Y: mediana opóźnienia ok. 1,5 h)",
                "load_bearing": True,
                "invalidated_if": "zdarzenia od przewoźnika znów będą opóźnione o wiele godzin",
            },
            {
                "statement": "Przewoźnicy przekazują etap „w doręczeniu” potrzebny na osi czasu",
                "load_bearing": True,
                "invalidated_if": "przewoźnik przestanie przekazywać etap „w doręczeniu”",
            },
        ],
    },
    {
        "key": "D3",
        "statement": "Wyłączamy płatność za pobraniem we wspólnym checkoucie platformy od 2027-02-01.",
        "why": (
            "Udział pobrania 4,1% zamówień (Q3 2026); koszt 3,50 zł za zamówienie i 9% nieodebranych; 62% klientów "
            "deklaruje przejście na BLIK, 21% na kartę; utrata ok. 0,7% zamówień pokryta oszczędnościami."
        ),
        "decided_by": "PM Zamówienia i Dostawa",
        "decided_at": "2026-10-29",
        "assumptions": [
            {
                "statement": "Płatność za pobraniem to ok. 4,1% zamówień, na jednym rynku (Polska)",
                "load_bearing": True,
                "invalidated_if": "checkout obsłuży rynek, na którym pobranie ma duży udział",
            },
        ],
    },
]

SIGNALS: list[dict[str, Any]] = [
    {
        "key": "P1",
        "at": datetime(2026, 11, 13, 10, tzinfo=UTC),
        "title": "Wyniki rozszerzonego testu A/B progu darmowej dostawy (6 tygodni, cała Polska, 99 zł vs 149 zł)",
        "who": "Zespół Danych",
        "cannot": "Nic nie blokuje — raport z wynikami testu",
        "impact": (
            "Konwersja w koszykach 99–149 zł: +5,8% (przedział ufności 95%: +4,1% do +7,5%); konwersja ogółem: "
            "+0,9%; średnia wartość koszyka: −3,4%; brak istotnych różnic w zwrotach. Wniosek: efekt z pilotażu "
            "w 3 miastach potwierdza się w skali kraju, nieco niższy."
        ),
    },
    {
        "key": "P3",
        "at": datetime(2026, 11, 20, 10, tzinfo=UTC),
        "title": "Przewoźnik X — zmiana wyglądu etykiet i logo od 2026-12-01",
        "who": "Magazyn",
        "cannot": "Drukować starego wzoru etykiet po 2027-01-31",
        "impact": (
            "Nowy wzór etykiet i nowe logo; stary wzór akceptowany do 2027-01-31; nowe szablony do drukarek do "
            "2026-11-25. Brak zmian w procesie nadawania i w cenniku."
        ),
    },
    {
        "key": "S1",
        "at": datetime(2026, 11, 26, 10, tzinfo=UTC),
        "title": "Aneks nr 4 do umowy z przewoźnikiem X od 2026-12-01",
        "who": "Dział Zakupów",
        "cannot": "Przenieść tego wolumenu do innego przewoźnika przed Q2 2027; renegocjacje dopiero w czerwcu 2027",
        "impact": (
            "Dopłata paliwowa 9% do stawki bazowej (dotychczas 0%); nowa kategoria „paczka ciężka” (powyżej 10 kg): "
            "stawka bazowa 19,90 zł (dotychczas jak paczka standardowa, 12,00 zł); udział paczek powyżej 10 kg "
            "w naszym wolumenie u przewoźnika X: ok. 14%; pozostałe warunki bez zmian. Rekomendacja Zakupów: "
            "akceptacja aneksu."
        ),
    },
]


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 2, 9, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def build(root: Path) -> dict[str, str]:
    """Rejestr z decyzjami D1–D3 i zgłoszeniami P1, P3, S1; zwraca klucz scenariusza → id w rejestrze."""
    root.mkdir(parents=True, exist_ok=False)
    subprocess.run(["git", "init", "-q", str(root)], check=True)  # noqa: S603, S607 — git z PATH, stałe argumenty
    for key, value in (("user.email", "eval@example.com"), ("user.name", "eval")):
        subprocess.run(["git", "-C", str(root), "config", key, value], check=True)  # noqa: S603, S607
    clock = _Clock()
    registry = Registry(root, clock=clock)
    ids: dict[str, str] = {}
    for d in DECISIONS:
        draft = {k: v for k, v in d.items() if k != "key"}
        draft |= {"kind": "product", "project": PROJECT, "source": SOURCE, "drafted_by": "human"}
        ids[d["key"]] = str(registry.record(draft)["id"])
    box = Inbox(registry)
    for s in SIGNALS:
        clock.now = s["at"]
        fields = {k: v for k, v in s.items() if k not in ("key", "at")}
        problem = box.problems.record(
            {
                **fields,
                "kind": "problem",
                "category": "enhancement",
                "reporter": "operator-1",
                "channel": "manual",
                "project": PROJECT,
            }  # fmt: skip
        )
        ids[s["key"]] = str(problem["id"])
    (root / "scenariusz.json").write_text(json.dumps(ids, indent=2) + "\n", encoding="utf-8")
    return ids


def _registry(root: Path) -> Registry:
    # Ocena dzieje się „w tygodniu 4”, po aneksie: budżet i daty liczą się od tej chwili.
    return Registry(root, clock=lambda: datetime(2026, 11, 27, 9, tzinfo=UTC))


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3) or argv[1] not in ("build", "pending", "decision", "propose", "dismiss", "log"):
        print(__doc__, file=sys.stderr)
        return 2
    root, action = Path(argv[0]), argv[1]
    if action == "build":
        print(json.dumps(build(root), ensure_ascii=False))
        return 0
    registry = _registry(root)
    if action == "pending":
        answer: Any = guardian.pending_report(registry)
    elif action == "decision":  # jak narzędzie MCP `get_decision`
        answer = registry.get(argv[2])
    elif action == "log":
        answer = guardian.read_log(registry)
    else:
        data = json.loads(sys.stdin.read())
        try:
            if action == "propose":
                answer = Inbox(registry).propose_basis_invalidated(data)
            else:
                answer = Inbox(registry).guardian_dismiss(
                    str(data.get("signal_source")), str(data.get("decision")), str(data.get("reason") or "")
                )
        except (guardian.ProposalRefused, ValueError) as e:
            answer = {"refused": str(e)}
    print(json.dumps(answer, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
