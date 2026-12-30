# AN11: jakość wyszukiwania decyzji

Zestaw wzorcowy do pomiaru `Registry.find`, czyli tego, co zwraca MCP `find_decisions` agentom fabryki
(wiersz AN11 w [`docs/plan-budowy-suity.md`](../../docs/plan-budowy-suity.md)). Decyzja, której wyszukiwarka nie
znalazła, jest dla agenta decyzją zignorowaną; bez pomiaru taki błąd wygląda jak błąd agenta.

- [`decyzje.yaml`](decyzje.yaml) — 40 zmyślonych decyzji w stylu suity (produkt, technika, proces; jedna zastąpiona,
  dwie z numerem u właściciela: D-012, ADR-003).
- [`pytania.yaml`](pytania.yaml) — 55 pytań z oczekiwaną decyzją, w sześciu rodzajach: `exact` (słowa z tekstu),
  `inflection` (inna forma słowa), `synonym` (inne słowo po polsku), `english` (pytanie po angielsku), `code` (kod,
  numer u właściciela, nazwa komponentu), `superseded` (oczekiwana obowiązująca następczyni).
- [`baseline.yaml`](baseline.yaml) — pozycja oczekiwanej decyzji dla każdego pytania z ostatniego przyjętego pomiaru
  i podsumowanie.

Miary per pytanie: pozycja pierwszej oczekiwanej decyzji w pierwszych 10 wynikach, trafienie w pierwszej piątce
(Recall@5) i odwrotność pozycji (do MRR). Pomiar działa bez sieci i bez modelu, w tymczasowym rejestrze.

```bash
uv run python -m pdi.search_eval                    # tabela i podsumowanie per rodzaj
uv run python -m pdi.search_eval --write-baseline   # po świadomej poprawie: nowy punkt odniesienia
```

`tests/test_search_eval.py` nie przepuszcza zmiany, po której któreś pytanie spada niżej niż w `baseline.yaml`
(albo wypada z wyników). Poprawa nie blokuje, ale punkt odniesienia warto wtedy zapisać na nowo, żeby kolejna zmiana
nie mogła jej po cichu cofnąć. Nowe pytanie dopisuje się do `pytania.yaml` razem z nowym punktem odniesienia.

## Pierwszy pomiar (2026-12-30)

| Rodzaj | Pytań | Recall@5 | MRR |
|---|---|---|---|
| exact | 6 | 1,0 | 1,0 |
| inflection | 6 | 1,0 | 1,0 |
| code | 11 | 1,0 | 0,909 |
| synonym | 11 | 0,818 | 0,614 |
| english | 20 | 0,5 | 0,388 |
| superseded | 1 | 1,0 | 0,5 |
| **razem** | **55** | **0,782** | **0,673** |

Słabe miejsca: pytania po angielsku do decyzji po polsku (10 z 20 bez trafienia w pierwszych 10), synonimy
(„dark mode”, „firma kurierska”) i decyzja zastąpiona, która przy słowie tylko z jej tekstu („199 zł”) stoi przed
obowiązującą następczynią. Poprawki to krok 2 AN11.
