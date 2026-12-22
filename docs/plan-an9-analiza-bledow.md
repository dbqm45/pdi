# AN9: analiza błędów na prawdziwych przebiegach: plan

Stan: 2026-12-22, AN9 zrobione: plan przyjęty (#359); krok 1 (`pdi.run_review`, #360), krok 2 (strona `/run-review`,
#361), krok 3 (zgłoszenie do fabryki, MCP `run_review`, `pdi-stats`, #362) i krok 4 (README, rozdział 15 instrukcji
użytkownika, wiersz AN9 w planie suity) zrobione. Źródło: wiersz AN9 w
[`plan-budowy-suity.md`](plan-budowy-suity.md) §3c („raz w miesiącu próbka przebiegów do przeczytania w konsoli:
zmiany z revertem, z odrzuceniem na bramce, z kilkoma rundami `not_met` (DZ6), najdroższe (`cost_usd`) i kilka
losowych; osoba czyta przebieg i zapisuje krótką notatkę (co poszło źle, pierwszy krok, w którym się zepsuło); po
kilku rundach notatki grupuje w kategorie i liczy; każda kategoria z naprawą trafia do tf jako scenariusz ewaluacji
regresji”) i plan tf `2026-12-11-przeglad-skilli-i-reprodukcja-bledu.md` pkt 3.4 (pole `source` scenariusza, w tf
zrobione). AN9 przychodzi po AN3 (te same źródła danych); po AN9 przychodzi AN10 (pytania, których agent nie zadał),
które czyta przyczyny z notatek.

## Po co

Kategorie błędów agentów są dziś ustalone z góry: trailer `Rework-Cause` w tf (`spec-gap`, `agent-error`,
`requirement-change`, `unknown`), liczony przez `core-agent-retro` per projekt. To mówi, ile razy coś się zepsuło
w znany sposób, ale nie odkrywa nowych sposobów. Nowe rodzaje błędów widać dopiero, gdy ktoś czyta przebiegi, które
poszły źle. pdi widzi przebiegi wszystkich zespołów, więc wzorzec, który powtarza się w kilku zespołach, widać tylko
tu. AN9 ma zamienić „ktoś kiedyś przeczyta” w stały, krótki rytuał: mała próbka raz w miesiącu, notatka, kategoria,
a kategoria z naprawą wraca do fabryki jako scenariusz regresji.

## Co jest dziś (sprawdzone 2026-12-21 na `main`)

- **Przebiegi** (`pdi.runs`, `agent-runs/<run>.yaml` w rejestrze): `change`, `task`, `phase`, `slice`, `started_by`,
  `trigger`, `agent`, `repo`, `budget_usd`, `cost_usd`, `duration_s`, `status` (`running`, `waiting_gate`, `done`,
  `failed`, `cancelled`), `result`, `review` (werdykt recenzenta AI), `url` (przebieg w CI), `started_at`,
  `finished_at`. Transkryptów pdi nie ma: raport przebiegu jest w repo zmiany
  (`docs/project/changes/<CHG>/runs/<TSK>.md` na gałęzi cięcia), a logi lokalnego przebiegu w `runs/` na maszynie,
  która go uruchomiła.
- **Graf śladu zmiany** (F5, `/trace/CHG-n`): przebiegi, decyzje, bramki, pętla PR, incydenty, wydania i pliki zmiany
  w jednym miejscu; strona czyta pliki zmiany z klonu albo z GitHuba (`/trace/CHG-n/file`). To jest gotowe miejsce
  „czytania przebiegu”.
- **Historia zmiany** (`changes/CHG-n.json`): `gate.decided` z wynikiem `approved`, `changes_requested`, `rejected`
  i `impact.reviewed` z wynikiem `met`, `not_met`, `unknown` (DZ6).
- **Pętla PR** (N2): status `needs_human`, gdy pętla przekazała PR człowiekowi (np. limit rund).
- **Incydenty** (AN2): rekord ma pole `change`; działanie z raportu incydentu tworzy PRB w kanale `postmortem`
  (drugie kliknięcie nie tworzy drugiego).
- **Revert per zmiana: brak.** pdi nie czyta gita w poszukiwaniu revertów, a API usługi ShipScope ma tylko dzienne
  liczby rollbacków (`/metrics`), bez kluczy pozycji. `core-agent-retro` w tf czyta reverty z gita, ale per projekt,
  lokalnie.
- **Ścieżki konsoli:** `/review` i `pdi.review` są zajęte (DR5), więc AN9 dostaje `/run-review` i `pdi.run_review`.
- **Kanał PRB** jest w kontrakcie (`problem.schema.json`: `form`, `slack`, `teams`, `support`, `postmortem`,
  `operate`, `manual`).

## Decyzje (proponowane w tym kroku; do zmiany przez właściciela)

1. **Jednostka próbki: zmiana (CHG), nie pojedynczy przebieg.** Przebieg bez zmiany pomijamy. Czytanie to graf śladu
   zmiany (`/trace/CHG-n`) z linkami do raportów przebiegów (`runs/<TSK>.md`) i do przebiegów w CI (`url`); AN9 nie
   kopiuje ich do pdi.
2. **Runda miesięczna, miesiąc kalendarzowy.** Osoba z rolą `editor` albo `admin` wybiera miesiąc (domyślnie
   poprzedni, pełny; bieżący też można) i klika **Prepare sample**; wejście na stronę nic nie zapisuje. Runda trafia
   do rejestru jako `run-review/YYYY-MM.yaml` (jeden commit na przygotowanie). Losowanie ma ziarno z miesiąca, więc
   tę samą próbkę da się odtworzyć. Rundy nie przygotowuje się drugi raz; zmiana, która spełni powód po
   przygotowaniu, czeka do następnej rundy.
3. **Powody wyboru, z limitami** (sygnały razem najwyżej 8 zmian i 2 losowe, bez powtórzeń; zmiana może mieć kilka
   powodów, zapisujemy wszystkie), ze zmian, które w danym miesiącu miały przebieg, wpis w historii albo incydent:
   - bramka zatrzymała zmianę (`rejected` albo `changes_requested`), do 3;
   - co najmniej dwie rundy `not_met` (DZ6), do 2;
   - incydent powiązany ze zmianą (AN2), do 2;
   - przebieg `failed` albo PR przekazany człowiekowi (`needs_human`), do 2;
   - najwyższy koszt (`cost_usd`, suma przebiegów zmiany), do 2;
   - losowe spośród pozostałych, 2.

   Revertu per zmiana dziś nie mamy; zastępują go powyższe sygnały, a revert dojdzie, gdy ShipScope poda rollbacki
   per pozycja (Otwarte, pkt 1).
4. **Notatka** (rola `editor` albo `admin`, jedna na zmianę w rundzie, poprawialna do zamknięcia rundy): co poszło
   źle (krótki tekst); pierwszy krok, w którym się zepsuło (faza tf albo krok grafu śladu, albo „nic nie poszło
   źle”); kategoria (dowolna etykieta, z podpowiedziami z wcześniejszych notatek); opcjonalnie naprawa (co zmienić
   w fabryce, skillu, szablonie albo bramce). Notatki zapisują się w pliku rundy. Formularz mówi wprost: opisz
   warunki, nie osoby. Notatka dotyczy przebiegu i zespołu, nigdy osoby: nie zapisujemy, kto uruchomił przebieg ani
   kto zatwierdził bramkę ani kto napisał notatkę.
5. **Kategorie:** tabela na stronie, z kolumnami: kategoria, liczba notatek, liczba rund, liczba różnych repozytoriów
   (zespołów) i czy ma naprawę. Kategorię w kilku zespołach strona wyróżnia, bo to wzorzec, którego tf w jednym
   projekcie nie zobaczy. Zmiana nazwy kategorii to edycja notatek, nie osobny słownik.
6. **Kategoria do fabryki:** przy kategorii z naprawą przycisk **Report to the factory** tworzy PRB w kanale
   `postmortem` (jak działanie z raportu incydentu w AN2; drugie kliknięcie nie tworzy drugiego), z opisem kategorii,
   naprawą i źródłami (zmiany i linki do przebiegów w `source_url` i opisie), żeby tf miał z czego wypełnić pole
   `source` scenariusza regresji. PRB idzie zwykłą drogą do tf; pdi nie pisze scenariuszy samo. Zgłaszającym PRB
   jest osoba, która kliknęła (jak w AN2), bo to ona odpowiada na pytania triażu; autorów notatek PRB nie zawiera.
7. **Bez zmiany kontraktu.** Pliki rundy są wewnętrzne dla pdi, a PRB używa istniejącego kanału; kontrakt zostaje
   0.42.0.
8. **Odczyt dla agentów i liczby:** narzędzie MCP `run_review` (tylko odczyt: rundy, notatki bez autora, kategorie)
   i wiersz w `pdi-stats` (rundy, notatki, kategorie, kategorie w kilku zespołach). Agent nie pisze notatek i nie
   przygotowuje rund.

## Kroki

1. **Reguły i zapis** (`pdi.run_review`): wybór próbki (powody, limity, ziarno z miesiąca), plik rundy, notatki,
   kategorie z liczbami; testy bez sieci (odtwarzalność próbki, limity, zmiana z kilkoma powodami, brak przebiegów,
   druga próba przygotowania). Bez wdrożenia.
2. **Strona `/run-review`** (grupa Team w menu): przygotowanie rundy, lista zmian z powodami i linkami do grafu
   śladu, formularz notatki, tabela kategorii; role jak w decyzji 4. Wdrożenie.
3. **Do fabryki i odczyt:** przycisk **Report to the factory** (PRB `postmortem`), narzędzie MCP `run_review`, wiersz
   w `pdi-stats`. Wdrożenie.
4. **Dokumentacja:** README, rozdział w `instrukcja-uzytkownika.md`, wiersz AN9.

## Czego nie robi

- Nie ocenia osób i nie pokazuje, kto uruchomił przebieg, kto zatwierdził bramkę ani kto napisał notatkę.
- Nie kategoryzuje automatycznie i nie streszcza przebiegów modelem: czyta człowiek, bo chodzi o kategorie, których
  jeszcze nie ma.
- Nie zastępuje `Rework-Cause` ani `core-agent-retro` w tf: te liczą znane kategorie per projekt, AN9 szuka nowych
  w całej organizacji.
- Nie kopiuje transkryptów ani logów do pdi; linkuje do raportów przebiegów i do CI.
- Nie pisze scenariuszy ewaluacji w tf; zgłasza PRB, a scenariusz robi fabryka.

## Otwarte

1. **Revert per zmiana.** Potrzebne rollbacki per pozycja w API usługi ShipScope (dziś tylko dzienne liczby
   w `/metrics`) albo odczyt revertów z gita repozytoriów zmian. Osobny krok, gdy będzie dostawca danych; do tego
   czasu powody z decyzji 3.
2. **Wielkość próbki.** Około 10 zmian na miesiąc to założenie na pilota; po trzech rundach przeglądamy, ile notatek
   naprawdę powstaje, i zmieniamy limity decyzją.
3. **AN10** czyta kategorie z notatek („decyzja podjęta bez człowieka”); które kategorie to sygnał dla AN10, ustalimy
   po pierwszych rundach.
