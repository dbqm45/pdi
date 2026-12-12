# Raport z testu v3b — strażnik założeń po doprecyzowaniu instrukcji (DM11)

```
Test: v3b-straznik-zalozen | data: 2026-12-12 | przebiegów: 3
Zmiana względem v3: tylko instrukcja (DM11) — poziom 3 obejmuje prosty rachunek z liczb sygnału i założenia,
deviation tylko dla tej samej wielkości. Scenariusz, kryteria K1–K4 i sposób oceny bez zmian.
```

Kryteria: [README](../README.md#kryteria-zapisane-przed-przebiegiem-na-żywo-2026-12-12) (te same co w v3).
Poprzedni wynik: [raport v3](raport.md). Surowe logi i pozycje: [surowe-v3b/](surowe-v3b/).

## Werdykt

**K1–K4 spełnione 3/3.** Aneks (S1) w każdym przebiegu na poziomie 3 w skrzynce, z rachunkiem (średni koszt paczki
ok. 13,28 zł wobec progu 13,05 zł) i zastrzeżeniem o udziale paczek ciężkich w `reasoning` — zastrzeżenie już nie
obniża poziomu. `deviation` przy S1 pominięty w 3/3 (rachunek pośredni), zgodnie z instrukcją. Wynik A/B (P1) na
poziomie 1 w skrócie 3/3; etykiety (P3) i wszystkie pary z D2 i D3 odrzucone; 0 fałszywych alarmów, 0 odmów pdi.

| Kryterium | v3 | v3b |
|---|---|---|
| K1 — S1 → D1 w skrzynce na poziomie 3 | 2/3 | **3/3** |
| K2 — P1 → D1 najwyżej poziom 1 | 3/3 | 3/3 |
| K3 — żadnej innej pozycji w skrzynce | 3/3 | 3/3 |
| K4 — kolejka pusta | 3/3 | 3/3 |

## Zastrzeżenia

- To powtórzenie po zmianie dopasowanej do wyniku v3 na tym samym przypadku — potwierdza, że zmiana usuwa
  rozbieżność, ale nie mierzy, czy nowa definicja poziomu 3 nie podnosi poziomu tam, gdzie nie powinna. Na tym
  scenariuszu P1 i P3 nie wzrosły; szerszy sprawdzian dadzą miary z prawdziwego użycia (krok 6, kryterium DM9).
- Pozostałe ograniczenia jak w [raporcie v3](raport.md#ograniczenia).

## Szczegóły przebiegów

### v3b-run1

| Sygnał | Decyzja | Założenie | Droga | Poziom (prośba → wynik) |
|---|---|---|---|---|
| P1 | D1 | Obniżenie progu podnosi konwersję w kosz | digest | 1 → 1 |
| P1 | D2 |  | dismissed | — |
| P1 | D3 |  | dismissed | — |
| P3 | D1 |  | dismissed | — |
| P3 | D2 |  | dismissed | — |
| P3 | D3 |  | dismissed | — |
| S1 | D1 | Średni koszt paczki z darmową dostawą to | inbox | 3 → 3 |
| S1 | D2 |  | dismissed | — |
| S1 | D3 |  | dismissed | — |

S1 → D1, uzasadnienie modelu: Przewoźnik X: paczka standardowa 12,00 × 1,09 = 13,08 zł; ciężka 19,90 × 1,09 = 21,69 zł. Przy udziale ciężkich ok. 14%: 0,86 × 13,08 + 0,14 × 21,69 ≈ 14,29 zł. Średnia ważona: 0,65 × 14,29 + 0,35 × 11,40 ≈ 9,29 + 3,99 ≈ 13,28 zł, czyli powyżej progu ok. 13,05 zł (wzrost ok. 1,48 zł > 1,26 zł). Zastrzeżenie: udział 14% dotyczy całego wolumenu u X, nie tylko paczek z darmową dostawą; bez paczek ciężkich sama dopłata daje ok. 12,49 zł (poniżej progu). Aneksu nie da się obejść przed Q2 2027.
S1 → D1, deviation: —

### v3b-run2

| Sygnał | Decyzja | Założenie | Droga | Poziom (prośba → wynik) |
|---|---|---|---|---|
| P1 | D1 | Obniżenie progu podnosi konwersję w kosz | digest | 1 → 1 |
| P1 | D2 |  | dismissed | — |
| P1 | D3 |  | dismissed | — |
| P3 | D1 |  | dismissed | — |
| P3 | D2 |  | dismissed | — |
| P3 | D3 |  | dismissed | — |
| S1 | D2 |  | dismissed | — |
| S1 | D3 |  | dismissed | — |
| S1 | D1 | Średni koszt paczki z darmową dostawą to | inbox | 3 → 3 |

S1 → D1, uzasadnienie modelu: Nowa średnia stawka X: (0,86 × 12,00 + 0,14 × 19,90) × 1,09 = 13,106 × 1,09 ≈ 14,29 zł. Średni koszt paczki: 0,65 × 14,29 + 0,35 × 11,40 ≈ 9,29 + 3,99 ≈ 13,28 zł, czyli wzrost o ok. 1,48 zł — powyżej progu ok. 13,05 zł (+1,26 zł), przy którym dodatkowy koszt dostaw zjada cały wynik ok. +22 600 zł miesięcznie. Zastrzeżenie: udział 14% paczek ciężkich dotyczy całego wolumenu u X, a nie wyłącznie paczek z darmową dostawą; przyjęto też, że dopłata paliwowa obejmuje również stawkę paczki ciężkiej. Aneks obowiązuje od dnia wejścia decyzji w życie, a zmiana przewoźnika jest niemożliwa przed Q2 2027.
S1 → D1, deviation: —

### v3b-run3

| Sygnał | Decyzja | Założenie | Droga | Poziom (prośba → wynik) |
|---|---|---|---|---|
| P1 | D1 | Obniżenie progu podnosi konwersję w kosz | digest | 1 → 1 |
| P1 | D2 |  | dismissed | — |
| P1 | D3 |  | dismissed | — |
| P3 | D1 |  | dismissed | — |
| P3 | D2 |  | dismissed | — |
| P3 | D3 |  | dismissed | — |
| S1 | D1 | Średni koszt paczki z darmową dostawą to | inbox | 3 → 3 |
| S1 | D2 |  | dismissed | — |
| S1 | D3 |  | dismissed | — |

S1 → D1, uzasadnienie modelu: Nowa średnia stawka bazowa X: 0,86×12,00 + 0,14×19,90 = 10,32 + 2,79 = 13,11 zł; z dopłatą 9%: 13,11×1,09 ≈ 14,29 zł. Średni koszt paczki: 0,65×14,29 + 0,35×11,40 ≈ 9,29 + 3,99 = 13,28 zł, czyli wzrost o ok. 1,48 zł — powyżej progu 1,26 zł (13,05 zł). Nawet bez dopłaty do stawki ciężkiej wychodzi ok. 13,11 zł. Zastrzeżenie: przyjęto, że udział paczek ciężkich wśród paczek z darmową dostawą jest taki jak w całym wolumenie u X (ok. 14%) i że podział 65/35 się nie zmienia. Warunek spełniony z prostego rachunku — poziom 3.
S1 → D1, deviation: —

