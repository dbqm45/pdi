# DV8: zaufanie do testów, testy zbędne, testy niestabilne i test z błędu produkcyjnego: plan

Stan: decyzje 1–8 przyjęte 2026-12-31 z rekomendacjami; kroki 1–6 zrobione 2026-12-31 (di-contract 0.47.0,
DI Quality 0.2.1 i 0.2.2, qa 0.3.4, DI Decision `sha-9101742`, dokumentacja). Źródło: wiersz DV8 w
[`plan-budowy-suity.md`](plan-budowy-suity.md) („wiarygodność i wartość testów z historii wyników; test regresji
z błędu produkcyjnego”, zależności: `test-result` w kontrakcie (pytanie 7) i AN2 dla błędów produkcyjnych). Obie
zależności są spełnione: wynik przebiegu to zdarzenie `tests.completed` (kontrakt 0.28.0, w pdi od 2026-12-01,
`dbqm45/pdi#243`), a incydenty są w DI Decision od AN2 (kontrakt 0.41.0). Plan usługi DI Quality
(`docs/plan-quality-service.pl.md` w qa-platform, §9) odsyła tu „metryki wiarygodności testów” i blokowanie bramki
wynikiem testów.

## Po co

Wynik testów stoi dziś przy bramce w DI Decision, ale nie mówi, ile jest wart. Czerwony przebieg może znaczyć błąd
w aplikacji, niedostępne środowisko albo test, który pada co piąty raz bez powodu. Zielony może pochodzić z zestawu,
w którym połowa przypadków jest pomijana. Człowiek przy bramce nie odróżni tych sytuacji, a ludzie szybko uczą się
ignorować testy, którym nie ufają. Druga luka: po incydencie produkcyjnym nikt nie sprawdza, czy powstał test, który
złapałby ten sam błąd następnym razem.

DV8 daje z historii wyników, którą DI Quality już przechowuje, cztery rzeczy:

1. **Zaufanie do testów:** jaka część przebiegów daje wiarygodny wynik i dlaczego reszta nie.
2. **Testy niestabilne:** które przypadki dają różny wynik na tym samym kodzie.
3. **Testy zbędne:** które przypadki nigdy nie dochodzą do wyniku albo powtarzają inne.
4. **Z produkcji do testu:** które incydenty nie mają jeszcze testu regresji.

Wszystko na poziomie testu, projektu i zmiany, nigdy osoby (zasada §3d planu budowy suity).

## Co jest dziś (sprawdzone 2026-12-31 na `main`)

- **qa** (`dbqm45/qa-platform`, 0.3.3): `results.json` przebiegu (`ExecutionReport`, `schema_version: 1`) ma dla każdego
  przypadku `test_case_id` (stały), `status` (`passed` / `failed` / `error` / `cancelled`; statusu „pominięty” qa nie
  ma, a `skipped` w liczbach DI Quality i w zdarzeniu to przypadki `cancelled`), `duration_ms` i przy
  porażce `failure.classification`: `application_bug`, `test_implementation_error`, `environment_error`,
  `test_data_error`, `dependency_error`, `requirement_ambiguity`. `fingerprint.test_cases` to skrót kroków
  i parametrów każdego przypadku, a `fingerprint.repositories` commit testowanego repozytorium. `qa rerun` zapisuje
  `rerun_of` (powtórka wcześniejszego przebiegu, także samych nieudanych przypadków). Tagi `@KEY` i `@KEY:AC-n` trafiają
  do `items` (klucz `^[A-Z][A-Z0-9]+-[0-9]+$`, więc także `INC-n`). Po przebiegu qa najpierw wysyła go do DI Quality,
  a dopiero potem `tests.completed` do pdi, z `report_url` z odpowiedzi DI Quality (`apps/cli/qa_cli/main.py`).
- **DI Quality** (`dbqm45/di-quality`, 0.2.0): tabela `executions` (status, liczby, środowisko, repo, commit,
  zmiana, `items`), pliki przebiegu w `execution_files` (`results.json`, `report.html`, `junit.xml`, najwyżej 90 dni,
  `QUALITY_RETENTION_DAYS`, najnowszy przebieg projektu i środowiska zostaje) i `criterion_results` (wynik każdego
  przypadku otagowanego kryterium, krok Q4). Strona przebiegu czyta przypadki z zapisanego `results.json`. Nie ma
  tabeli wyników pojedynczych przypadków w czasie ani niczego, co porównuje przebiegi ze sobą.
- **Kontrakt** (0.46.0): `tests.completed` ma `outcome`, `counts`, `subject` (`repo`, `commit`, `environment`),
  `change`, `items`, do 20 `failures` (`test`, `classification`, `message`), `fingerprint`, `mocked`, `report_url`.
  O wiarygodności testu nie mówi nic.
- **DI Decision** (`dbqm45/pdi`, pin 0.46.0): `di_quality.ResultStore` zapisuje każde `tests.completed` i wiąże wynik ze
  zmianą po `change` albo po wspólnym kluczu w `items`. Bramka i ślad zmiany pokazują najnowszy wynik na commit wobec
  `artifact_commit`, bez blokowania (pytanie 7). Incydenty (`pdi.incidents`) mają `change`, `services`, raport
  `incidents/INC-n.md` z działaniami, z których powstają PRB (AN2 krok 4b). Żadne z nich nie patrzy, czy po incydencie
  pojawił się test.

## Decyzje (przyjęte 2026-12-31)

Przy każdej rekomendacja pierwsza; w nawiasie, jak trudno ją cofnąć (`local`, `broad`, `one_way`).

1. **Gdzie liczyć zaufanie i niestabilność.**
   - **A (rekomendacja): DI Quality.** Tylko usługa ma historię wszystkich przebiegów projektu, z `results.json`
     każdego przypadku. Reguły są czystymi funkcjami nad nową tabelą wyników przypadków, wypełnianą przy wysyłce
     (`local`).
   - B: qa lokalnie (`qa history`). qa widzi tylko przebiegi z jednej maszyny; CI zaczyna zawsze od zera.
   - C: DI Decision. pdi dostaje tylko do 20 nieudanych testów z przebiegu, bez zielonych przypadków, więc nie zobaczy
     testu, który raz przechodzi, a raz nie.

2. **Co to znaczy „test niestabilny”.**
   - **A (rekomendacja): reguła bez statystyki.** Przypadek jest niestabilny, gdy w oknie (decyzja 8) ten sam
     `test_case_id` z tym samym skrótem kroków (`fingerprint.test_cases`) na tym samym commicie i w tym samym
     środowisku dał i `passed`, i `failed` albo `error`. Powtórka przez `qa rerun`, w której nieudany przypadek
     przeszedł, liczy się tak samo. Porażki z klasyfikacją `environment_error` i `dependency_error` liczą się osobno
     jako szum środowiska, nie jako niestabilność testu. Każde oznaczenie ma dowód: dwa przebiegi z linkami (`local`).
   - B: częstość zmian wyniku między kolejnymi przebiegami (bez warunku tego samego commita). Łapie więcej, ale
     myli niestabilny test z kodem, który się zmieniał; byłaby tylko sygnałem „podejrzany”, bez dowodu.
   - C: ocena modelu na podstawie komunikatów błędów. Kosztuje i nie da się jej sprawdzić; odrzucam.

3. **Jak pokazać zaufanie.**
   - **A (rekomendacja): kilka liczb bez jednej oceny.** Dla projektu i środowiska w oknie: odsetek przebiegów
     z wynikiem wiarygodnym (bez `error` i bez porażek wyłącznie środowiskowych), liczba niestabilnych przypadków,
     odsetek porażek według klasyfikacji, odsetek przypadków przerwanych (`cancelled`). Dla przypadku: przebiegi, wyniki,
     niestabilność z dowodem, ostatnia porażka. Każdą liczbę da się rozwinąć do przebiegów (`local`).
   - B: jedna ocena 0–100 („Test Trust Score”). Łatwo ją pokazać, trudno wyjaśnić i łatwo ją „poprawiać” bez poprawy
     testów.

4. **Testy zbędne.**
   - **A (rekomendacja): tylko propozycje, z dwoma pewnymi regułami.** (a) przypadek przerwany (`cancelled`) we
     wszystkich co najmniej 5 przebiegach w oknie, czyli taki, który nigdy nie dochodzi do wyniku; (b) dwa różne `test_case_id` z identycznym skrótem kroków i
     parametrów w tym samym projekcie (duplikat). Lista na stronie projektu z przyciskiem „Ignore” (osoba, data, powód,
     zapis w dzienniku). DI Quality niczego nie usuwa ani nie wyłącza. Najwolniejsze przypadki, które w oknie nigdy nie
     padły, pokazuje osobno jako koszt, bez etykiety „zbędny”: brak porażek nie dowodzi, że test jest niepotrzebny
     (`local`).
   - B: także „nigdy nie padł w 90 dni” jako zbędny. Myli testy chroniące przed rzadkim błędem z martwymi; odrzucam.

5. **Kontrakt.**
   - **A (rekomendacja): 0.47.0, jedno opcjonalne pole `failures[].flaky` (boolean) w `tests.completed`.** DI Quality
     odpowiada na wysyłkę listą nieudanych przypadków tego przebiegu, które już uznała za niestabilne; qa wpisuje to do
     zdarzenia. Bez pola wszystko działa jak dziś (zgodnie wstecz). Przykład i odrzucane warianty w
     `tools/check_contract.py` (`broad`).
   - B: bez zmiany kontraktu; pdi pyta DI Quality o każdy test przy wyświetlaniu bramki. Nowe połączenie usług i nowy
     sekret dla jednej etykiety.
   - C: pełne podsumowanie zaufania projektu w zdarzeniu. Za dużo w zdarzeniu jednego przebiegu; zaufanie żyje
     w DI Quality.

6. **Bramka w DI Decision.**
   - **A (rekomendacja): dalej nie blokuje.** Przy wyniku testów bramka i ślad zmiany oznaczają nieudany test
     z `flaky: true` jako „Known flaky” z linkiem do strony przypadku w DI Quality i liczą osobno porażki
     niestabilne i pozostałe („2 failed, 1 of them known flaky”). Decyzja o blokowaniu bramki zostaje na później,
     po danych z DV8, jak mówi pytanie 7 (`local`).
   - B: przebieg, w którym padły tylko testy niestabilne, traktować jak zielony. Ukrywa porażki, zanim zobaczymy,
     jak często reguła się myli.

7. **Z produkcji do testu.**
   - **A (rekomendacja): tag `@INC-n` i `items`, bez zmiany kontraktu.** Test regresji po incydencie dostaje tag
     `@INC-n` (w scenariuszu qa albo w nazwie testu przez JUnit); qa wpisuje klucz do `items`. DI Decision uznaje
     incydent za pokryty, gdy przyszło `tests.completed` z `INC-n` w `items` i przypadek z tym tagiem przeszedł.
     Rozwiązany incydent `sev1` albo `sev2` bez takiego wyniku pokazuje „No regression test yet” na stronie
     incydentu, w raporcie po incydencie i w Queue (po 7 dniach od rozwiązania), a `pdi-stats` liczy odsetek
     incydentów z testem regresji. Incydent z odpowiedzią `none` (bez zmiany kodu) nie wymaga testu (`local`).
   - B: DI Quality przechowuje incydenty i sama je pokazuje. Druga kopia incydentów w innej usłudze; incydenty żyją
     w DI Decision (DO7).
   - C: fabryka pisze test regresji automatycznie z raportu incydentu. Może być krokiem później (tf ma już
     reprodukcję błędu w planie skilli), ale najpierw trzeba widzieć, których testów brakuje.

8. **Okno i progi.**
   - **A (rekomendacja): stałe w kodzie DI Quality.** Okno 30 dni (krótsze niż retencja 90), co najmniej 5 przebiegów
     dla „zawsze przerwany”, jedna para przebiegów wystarcza do niestabilności (reguła z decyzji 2 nie zgaduje).
     Zmiana progów to zmiana kodu i tego planu (`local`).
   - B: ustawienia projektu w DI Quality. Na razie nie ma danych, żeby wiedzieć, czego zespoły będą chciały zmieniać.

## Kroki (każdy to jeden PR i wdrożenie, gdy zmienia serwer)

1. **di-contract 0.47.0:** opcjonalne `failures[].flaky` w `tests.completed`, przykład zdarzenia z tym polem, wpis
   w historii `contract/README.md`, odrzucane warianty w `tools/check_contract.py`.
2. **DI Quality, dane i reguły:** migracja `test_results` (projekt, przebieg, `test_case_id`, skrót kroków, status,
   klasyfikacja, czas, repo, commit, środowisko, `rerun_of`, chwila wysyłki), wypełniana przy wysyłce i jednorazowo
   z zapisanych `results.json` w oknie retencji; czyste reguły (decyzje 2–4, 8) z testami; odpowiedź na wysyłkę
   z listą `flaky` nieudanych przypadków przebiegu; pin 0.47.0. Wdrożenie.
3. **DI Quality, strony:** „Test trust” projektu (liczby z decyzji 3 per środowisko, lista niestabilnych z dowodem,
   propozycje testów zbędnych z „Ignore”), historia przypadku; axe-core i CSP jak na pozostałych stronach. Wdrożenie.
4. **qa:** pin 0.47.0; `failures[].flaky` w `tests.completed` z odpowiedzi DI Quality (bez DI Quality pola nie ma);
   wydanie.
5. **DI Decision:** pin 0.47.0; „Known flaky” przy wyniku testów na bramce i w śladzie zmiany (decyzja 6); incydent
   bez testu regresji na stronie incydentu, w raporcie i w Queue, wiersz w `pdi-stats` (decyzja 7). Wdrożenie.
6. **Dokumentacja:** README DI Quality i qa, instrukcja użytkownika pdi (zaufanie do testów, tag `@INC-n`), wiersz
   DV8 i ten plan.

Kolejność: 1 przed 2, 4 i 5; 2 przed 3 i 4. Kroki 3 i 5 mogą iść równolegle.

## Czego nie robi

- Nie blokuje bramki wynikiem testów ani niestabilnością (decyzja o blokowaniu po danych z DV8, pytanie 7).
- Nie usuwa, nie wyłącza i nie powtarza testów sam; propozycje zostają propozycjami.
- Nie mierzy ludzi: żadnych liczb według autora testu ani osoby uruchamiającej (`started_by` służy tylko do
  wyświetlenia przebiegu).
- Nie używa modelu: wszystkie reguły są deterministyczne i mają dowód w przebiegach.
- Nie czyta wyników spoza qa: JUnit z innych narzędzi wchodzi do DI Quality tak jak dziś, przez `qa`.

## Otwarte

- Blokowanie bramki wynikiem testów, gdy DV8 pokaże, jak często reguła niestabilności się myli.
- Test regresji pisany przez fabrykę z raportu incydentu (decyzja 7 C).
- Progi ustawiane per projekt, jeśli zespoły będą o to prosić (decyzja 8 B).
