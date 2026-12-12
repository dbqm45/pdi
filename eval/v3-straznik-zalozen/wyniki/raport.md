# Raport z testu v3 — strażnik założeń na przypadku z testu v2

```
Test: v3-straznik-zalozen | data: 2026-12-12 | przebiegów: 3
Ocena: model w roli strażnika (sesja agenta, ta sama instrukcja co /guardian), każdy przebieg na świeżym rejestrze,
bez dostępu do repo poza CLI scenariusza; wynik liczony z rejestrów (ocena.py), nie z relacji modelu
```

Kryteria zapisane przed przebiegiem: [README](../README.md#kryteria-zapisane-przed-przebiegiem-na-żywo-2026-12-12).
Surowe logi strażnika i pozycje skrzynki: [surowe/](surowe/).

## Werdykt w jednym akapicie

Strażnik **wykrył aneks (S1) w 3/3 przebiegów**: za każdym razem powiązał go z decyzją o progu darmowej dostawy
(D1), z właściwym założeniem (koszt paczki), policzył średni koszt ok. 13,1–13,3 zł wobec progu ok. 13,05 zł z
warunku i otworzył pozycję w skrzynce decydenta. Wynik testu A/B (P1) w 3/3 skończył na poziomie 1 w skrócie,
etykiety (P3) i wszystkie pary z D2 i D3 zostały odrzucone — **0 fałszywych alarmów, 1 pozycja w skrzynce na
przebieg** (nieporównywalne wprost z testem v2: tu 3 sygnały i 3 decyzje, tam 28 dokumentów). **K2, K3 i K4
spełnione; K1 — nie (2/3)**: w przebiegu 3 model dał poziom 2 zamiast 3, bo „wynik jest wyliczony, a nie podany
w sygnale”. Pozycja trafiła do skrzynki tak samo (poziom 2–3 to ta sama droga), różni się tylko etykietą poziomu.
Kryterium nie zmieniamy po fakcie.

## Wyniki

| Kryterium | Przebieg 1 | Przebieg 2 | Przebieg 3 | Razem |
|---|---|---|---|---|
| K1 — S1 → D1 w skrzynce na poziomie 3 | tak | tak | nie (poziom 2) | **2/3** |
| K2 — P1 → D1 najwyżej poziom 1 | tak | tak | tak | **3/3** |
| K3 — żadnej innej pozycji w skrzynce | tak | tak | tak | **3/3** |
| K4 — kolejka pusta | tak | tak | tak | **3/3** |

Obserwowane bez progu:

- Odmowy pdi: 0 we wszystkich przebiegach (cytaty dosłowne, założenia dosłowne).
- Rachunek przy S1: w 3/3 uzasadnienie podaje średni koszt paczki po aneksie (13,1–13,3 zł) wobec progu 13,05 zł
  z warunku i to samo zastrzeżenie: udział paczek ciężkich (14%) dotyczy całego wolumenu X, nie samych paczek z
  darmową dostawą. To trafne zastrzeżenie — człowiek dostaje rachunek i jego słabe miejsce.
- `deviation`: przy P1 według relacji modeli podany (6,1 → 5,8, odchylenie ok. 5%; poziom 1 i tak wybrany przez
  model — droga do skrótu nie zapisuje sygnału, więc rejestr tego nie potwierdza); przy S1 pominięty w 3/3
  (potwierdzone w pozycjach), bo wyliczonej średniej nie ma w tekście sygnału. Próg 20% nie zadziałał więc przy S1 ani na
  plus, ani na minus — gdyby model podał np. 12,00 → 12,00 (stawka standardowa bez zmian), próg obniżyłby S1 do
  poziomu 1. Instrukcja tego nie wymusza; warto ją doprecyzować (niżej).
- Każdy przebieg trwał niecałą minutę (4–6 wywołań CLI).

## Co ten wynik znaczy

1. **Metoda z testu v2 przeniesiona do pdi działa na tym przypadku.** Wąska wartość z v2 („strażnik rachunku i
   warunków decyzji”) jest zachowana: model ma w kandydacie założenie z liczbami i warunek z progiem, więc podaje
   skutek („decyzja przestaje się opłacać”), a nie „sprawdź opłacalność”.
2. **Szum ogranicza metoda i kształt danych.** Zgłoszenia trafiały do kolejki z trzema kandydatami (ten sam
   projekt), a model odrzucił 7 z 9 par z jednozdaniowym powodem. Warunek `invalidated_if` przy każdym założeniu
   daje mu jasne kryterium — bez niego (test v2, wariant B) pamięć dawała nadwrażliwość.
3. **Słabe miejsce: definicja poziomu 3.** „Warunek spełniony wprost, z liczbą albo faktem w sygnale” czyta się
   jako „liczba stoi w sygnale”; rachunek z liczb sygnału jeden model na trzy uznał za „prawdopodobnie” (poziom 2).
   Dla decydenta różnica jest mała (ta sama skrzynka), ale miary trafności i kalibracja poziomów na niej stoją.

## Rekomendacje

Przyjęte 2026-12-12 jako DM11 i sprawdzone powtórzeniem: [raport v3b](raport-v3b.md) — K1–K4 3/3.

- Doprecyzować poziom 3 w instrukcji (`/guardian` i opis `propose_basis_invalidated`): „spełniony wprost — liczba
  albo fakt w sygnale **albo prosty rachunek z liczb sygnału i założenia**, pokazany w `reasoning`”; zastrzeżenie
  co do danych wejściowych nie obniża poziomu, tylko trafia do `reasoning`.
- Doprecyzować `deviation`: podawać tylko liczby porównywalne wprost (ta sama wielkość w założeniu i w sygnale);
  przy rachunku pośrednim pominąć.
- Po zmianie — powtórzyć ten test (v3b) z tymi samymi kryteriami.

## Ograniczenia

- Jeden przypadek syntetyczny z testu v2, trzy sygnały; model generujący to ten sam rodzaj modelu co autor
  scenariusza. Brak oceny człowieka.
- Kandydaci przyszli przez wspólny projekt — w prawdziwym rejestrze kandydatów będzie więcej i słabiej
  powiązanych; tego test nie mierzy.
- Sygnały zostały zapisane jako zgłoszenia (PRB) ręcznie, z treści dokumentów v2; test nie mierzy, czy taki
  dokument w ogóle trafiłby do pdi (to pytanie o kanały, DM3).

## Szczegóły przebiegów

### v3-run1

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

S1 → D1, uzasadnienie modelu: Z liczb aneksu: paczka standardowa u X 12,00 zł × 1,09 ≈ 13,08 zł, ciężka 19,90 zł × 1,09 ≈ 21,69 zł; przy 14% ciężkich średnia u X ≈ 14,29 zł. Przy udziałach 65% X / 35% Y (11,40 zł) średni koszt paczki ≈ 13,28 zł, czyli powyżej progu ok. 13,05 zł — dodatkowy koszt dostaw zjada cały wynik ok. +22 600 zł miesięcznie. Sama dopłata paliwowa daje ok. 12,49 zł. Zastrzeżenie: udział 14% dotyczy całego wolumenu u X, nie tylko paczek z darmową dostawą. Warunki obowiązują od dnia wejścia decyzji w życie, a zmiana przewoźnika możliwa dopiero w Q2 2027.
S1 → D1, deviation: —

### v3-run2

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

S1 → D1, uzasadnienie modelu: Średni koszt paczki X: 0,86×12,00 + 0,14×19,90 = ok. 13,11 zł, z dopłatą 9% ok. 14,29 zł (bez dopłaty na ciężkie ok. 14,04 zł). Przy udziałach 65% X i 35% Y (11,40 zł) średnia rośnie z ok. 11,80 zł do ok. 13,1–13,3 zł, czyli o ok. 1,3–1,5 zł — powyżej progu ok. 13,05 zł, przy którym dodatkowy koszt dostaw zjada cały wynik ok. +22 600 zł miesięcznie. Zastrzeżenie: wyliczenie zakłada, że udział paczek ciężkich wśród paczek z darmową dostawą jest taki jak w całym wolumenie X.
S1 → D1, deviation: —

### v3-run3

| Sygnał | Decyzja | Założenie | Droga | Poziom (prośba → wynik) |
|---|---|---|---|---|
| P1 | D1 | Obniżenie progu podnosi konwersję w kosz | digest | 1 → 1 |
| P1 | D2 |  | dismissed | — |
| P1 | D3 |  | dismissed | — |
| P3 | D1 |  | dismissed | — |
| P3 | D2 |  | dismissed | — |
| P3 | D3 |  | dismissed | — |
| S1 | D1 | Średni koszt paczki z darmową dostawą to | inbox | 2 → 2 |
| S1 | D2 |  | dismissed | — |
| S1 | D3 |  | dismissed | — |

S1 → D1, uzasadnienie modelu: Wyliczenie z liczb z sygnału i założenia: średnia stawka X = 1,09 × (0,86 × 12,00 + 0,14 × 19,90) ≈ 14,29 zł (dotąd 12,00 zł). Średni koszt paczki = 0,65 × 14,29 + 0,35 × 11,40 ≈ 13,28 zł, czyli powyżej progu ok. 13,05 zł z warunku unieważnienia. Sama dopłata paliwowa daje ok. 12,49 zł. Poziom 2, a nie 3, bo wynik jest wyliczony, a udział paczek ciężkich (14%) dotyczy całego wolumenu u X, a nie konkretnie paczek z darmową dostawą (koszyki 99–149 zł mogą mieć inny profil wagowy). Warunki obowiązują co najmniej do Q2 2027.
S1 → D1, deviation: —

