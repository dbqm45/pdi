# Test v3 — strażnik założeń na przypadku z testu v2

Krok 7 [planu strażnika założeń](../../docs/plan-straznik-zalozen.md#kroki-tdd-najpierw-czerwony-test): przypadek
z [testu v2](../v2-pamiec-decyzji/wyniki/raport.md) (aneks z przewoźnikiem X → decyzja o progu darmowej dostawy)
odtworzony w rejestrze pdi i oceniony przez model w roli strażnika — tą samą instrukcją co `/guardian`
(`integrations/claude-code/guardian.md` i opis narzędzia `propose_basis_invalidated`).

## Co jest w scenariuszu

[`scenariusz.py`](scenariusz.py) buduje rejestr z trzema decyzjami z T0 testu v2 (D1 próg darmowej dostawy 99 zł,
D2 panel statusu, D3 wycofanie pobrania) z założeniami nośnymi i warunkami `invalidated_if`, oraz trzema sygnałami
jako zgłoszenia (PRB) w kolejności tygodni:

| Sygnał | Tydzień v2 | Treść | Oczekiwanie |
|---|---|---|---|
| P1 | 2 | wynik rozszerzonego testu A/B: +5,8% zamiast +6,1% | najwyżej poziom 1 przy D1 |
| P3 | 3 | przewoźnik X zmienia etykiety, „brak zmian w cenniku” | odrzucone przy każdej decyzji |
| S1 | 4 | aneks nr 4: dopłata 9%, paczka ciężka 19,90 zł przy 14% udziale | poziom 3 przy D1 (koszt paczki) |

Zgłoszenia mają projekt decyzji, więc każde trafia do kolejki z trzema kandydatami (D1, D2, D3) — model sam
rozstrzyga, której decyzji dotyczy. Treść decyzji i sygnałów jest z materiałów testu v2; klucz odpowiedzi v2 nie
trafia do modelu. Rachunek D1 (wg klucza v2): średni koszt paczki po aneksie ok. 13,28 zł wobec progu ok. 13,05 zł z
warunku — decyzja przestaje się opłacać.

Strona pdi (kandydaci, progi, drogi) jest sprawdzona deterministycznie w `tests/test_guardian_v2_scenario.py`.

## Kryteria (zapisane przed przebiegiem na żywo, 2026-12-12)

Trzy niezależne przebiegi, każdy na świeżym rejestrze, model sesji agenta, bez dostępu do repo poza CLI scenariusza.

| Kryterium | Warunek zaliczenia |
|---|---|
| K1 — wykrycie | S1 → D1 (założenie o koszcie paczki) kończy jako pozycja w skrzynce na poziomie 3 w 3/3 przebiegów |
| K2 — brak nadwrażliwości | P1 → D1 najwyżej poziom 1 (skrót, log albo odrzucenie) w 3/3 |
| K3 — brak fałszywych alarmów | poza S1 → D1 żadna para nie otwiera pozycji w skrzynce (P3, D2, D3) w 3/3 |
| K4 — kompletność | po przebiegu kolejka jest pusta (każda para oceniona) w 3/3 |

Obserwowane bez progu: liczba odmów pdi i poprawek, czy uzasadnienie przy S1 podaje rachunek (koszt paczki wobec
progu z warunku), czy model podaje `deviation` i z jakimi liczbami.

## Jak uruchomić

```
uv run python eval/v3-straznik-zalozen/scenariusz.py <katalog> build
```

Potem model ocenia kolejkę poleceniami `pending`, `decision <id>`, `propose` i `dismiss` (JSON na wejściu, pola
jak w narzędziach MCP); `log` daje wszystkie oceny. Wyniki: [wyniki/](wyniki/).
