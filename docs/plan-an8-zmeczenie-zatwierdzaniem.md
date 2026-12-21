# AN8: zmęczenie zatwierdzaniem: plan

Stan: 2026-12-21, plan przyjęty (#354); krok 1 zrobiony (#355, na serwerze od di-deploy#83), krok 2 zrobiony (#356, na serwerze od di-deploy#84), krok 3 zrobiony (#357, na serwerze od di-deploy#85), krok 4 (dokumentacja) zrobiony. Źródło: wiersz AN8
w [`plan-budowy-suity.md`](plan-budowy-suity.md) §3c („rozszerzenie `pdi.process` z DV1 o czas: odsetek decyzji
szybszych niż czas potrzebny na przeczytanie artefaktu; bramka zatwierdzana bez uwag i szybciej, niż da się
przeczytać, to pieczątka; liczymy per typ bramki i zespół, nigdy per osoba”) i
[`ocena-pokrycia-2026-12-15.md`](ocena-pokrycia-2026-12-15.md) („AN8 z czasów bramek, które DI Decision już
zapisuje”). Po AN8 przychodzi AN16 (decyzja DO5).

## Po co

DV1 mówi, że bramka prawie zawsze przechodzi bez uwag, ale nie mówi dlaczego. Bramka może przechodzić, bo artefakty
są dobre, albo dlatego, że nikt ich już nie czyta. W tym drugim wypadku ręczna zgoda chroni gorzej, niż się wydaje:
zmęczony człowiek klika „Approve” odruchowo. AN8 ma odróżnić te dwa przypadki z danych, które pdi już ma albo może
zapisać bez nowych pytań do ludzi, i dać DV1 lepszy powód do propozycji „uprościć bramkę” albo „zmniejszyć liczbę
pytań w bramce”.

## Co jest dziś (sprawdzone 2026-12-20 na `main`)

- **DV1** (`pdi.process.report`, `Inbox.propose_process_changes`): dla każdej bramki z osi zmian okno ostatnich 30
  decyzji (kontrakt `autonomy.lower_when`), ile przeszło (`approved`), ile zatrzymało zmianę
  (`changes_requested`, `rejected`), mediana czekania. Rekomendacja `challenge` przy co najmniej 95% bez uwag. B5
  (wydanie na PROD) zawsze `keep`. Propozycja w skrzynce to pozycja `kind: process`, typ `process.gate_change`.
- **DV4** (`pdi.delays.timeline`): z historii zmiany (`gate.requested`, `gate.decided`) czas od prośby o bramkę do
  decyzji. To czas czekania w kolejce, nie czas czytania: bramka może czekać dwa dni, a potem zostać zatwierdzona
  w pięć sekund.
- **Jedna droga decyzji:** każdą decyzję o pozycji skrzynki zapisuje formularz strony bramki w konsoli
  (`/gate/<id>`, przycisk **Record decision**, jedno wywołanie `Inbox.decide` w `console.py`). Agent nie decyduje
  (decyzje tylko przyciskiem), a Slack prowadzi linkiem na tę samą stronę. Decyzja ze spotkania idzie przez agendę
  (`via=agenda`, źródło `meeting`).
- **Artefakt bramki:** pozycja ma `artifact` (ścieżka pliku zmiany), `artifact_sha256` i `artifact_commit`; konsola
  czyta plik z klonu albo z GitHuba (`_read_artifact`), gdy ma źródło plików.
- **Historia zmiany** (`changes/CHG-n.json`, wpis `gate.decided`) i rekord pozycji skrzynki są wewnętrzne dla pdi, nie
  w kontrakcie: nowe pole nie wymaga nowej wersji kontraktu.
- **Brakuje:** pdi nie wie, kiedy decydent zobaczył stronę bramki, ani ile było do przeczytania.

## Decyzje (proponowane w tym kroku; do zmiany przez właściciela)

1. **Co mierzymy: czas od pokazania formularza decyzji.** Od pierwszego pokazania formularza decyzji pozycji osobie,
   która może podjąć decyzję (rola `editor` albo `admin`, a w trybie lokalnym właściciel konsoli), do zapisu decyzji.
   Formularz jest na stronie bramki i na karcie pozycji w skrzynce (`/inbox`), więc zegar startuje na tej z nich,
   którą osoba zobaczyła pierwszą (poprawione w kroku 1: karta w skrzynce też zapisuje decyzję; to liczy ostrożniej,
   czyli z mniejszą liczbą fałszywych pieczątek). Nie czas od prośby
   o bramkę (to DV4) i nie czas spędzony w innych kartach. Decyzje ze spotkania (`via=agenda`) nie mają pomiaru:
   tam czytano wcześniej i razem.
2. **Jak zapisujemy, nie pisząc niczego przy odczycie.** Konsola pamięta w procesie pierwsze pokazanie strony
   każdej pozycji (słownik pozycja → chwila, bez osoby). Formularz niesie też tę chwilę w ukrytym polu podpisanym
   HMAC kluczem konsoli, żeby pomiar przetrwał przeładowanie strony. Przy zapisie decyzji pdi bierze wcześniejszą
   z obu wartości. Klucz podpisu pochodzi z sekretu klienta suity (lokalnie z tokenu konsoli), więc zwykły restart
   go nie zmienia. Gdy żadnej wartości nie ma albo podpis się nie zgadza, decyzja nie ma pomiaru
   i nie wchodzi do liczenia. Wejście na stronę nie zapisuje nic w rejestrze i nie tworzy commita.
3. **Ile było do przeczytania.** Przy zapisie decyzji konsola liczy słowa artefaktu bramki (`artifact`, gdy da się go
   przeczytać; ten sam odczyt, który sprawdza skrót zatwierdzanej wersji, więc pokazanie skrzynki nie pyta GitHuba
   o każdy plik); bez artefaktu zapisuje tylko sekundy i liczy się próg minimalny. Do decyzji zapisuje się
   `read: {seconds, words}`: w rekordzie pozycji i we wpisie `gate.decided` historii zmiany. Sekundy są zaokrąglone,
   powyżej godziny zapisuje się 3600.
4. **Próg „za szybko, żeby przeczytać”:** `max(30 s, słowa / 10)`, czyli tempo przeglądania (600 słów na minutę);
   to celowo łagodny próg, który łapie tylko decyzje na pewno nieprzeczytane. Próg jest w jednym miejscu
   (`pdi.process`). Po zebraniu pełnego okna (30 zmierzonych decyzji) dla bramki przeglądamy go na danych
   (rozkład czasów) i zmieniamy decyzją, nie po cichu.
5. **Pieczątka** = decyzja `approved` szybsza niż próg. W oknie DV1 liczymy udział pieczątek wśród zmierzonych
   zatwierdzeń (`stamped`, `measured_approvals`) i medianę czasu na stronie. Mniej niż 10 zmierzonych zatwierdzeń
   w oknie oznacza „za mało danych”, bez wniosku.
6. **Co pdi z tym robi (tylko propozycje, decyduje człowiek):**
   - bramka z rekomendacją `challenge` (≥ 95% bez uwag) i pieczątkami w co najmniej połowie zmierzonych zatwierdzeń:
     ta sama propozycja „uprościć?”, ale z uzasadnieniem „N z M zatwierdzeń szybciej, niż da się przeczytać”;
   - bramka, która czasem zatrzymuje zmiany (`keep`), a mimo to ma pieczątki w co najmniej połowie zatwierdzeń: nowa
     rekomendacja `reduce` i propozycja „zmniejszyć liczbę pytań w bramce X?” (część do automatu wg ryzyka, DV2
     część 2), nie „usunąć”; ten sam typ `process.gate_change`, ta sama zasada jednej otwartej propozycji na bramkę;
   - B5 (wydanie na PROD) dalej bez propozycji, ale strona **Flow** pokazuje przy niej udział pieczątek z dopiskiem,
     że tej bramki nie upraszcza się automatycznie.
7. **Zakres: bramka i projekt, nigdy osoba.** Raport liczy per bramka, a gdy zmiany mają projekt, też per bramka
   i projekt. Stan zmiany (`changes/CHG-n`) nie ma dziś pola projektu, więc krok 2 liczy per bramka; podział na
   projekty dojdzie, gdy zmiana dostanie projekt (sprawdzone w kroku 2). Konsola, MCP i `pdi-stats` nie pokazują czasów ani pieczątek przy osobach. Pojedynczy pomiar w rekordzie
   pozycji jest potrzebny do liczenia; nie trafia na żadną listę osób.
8. **Miara M11 w AN3:** „zatwierdzenia szybsze niż czytanie” tydzień po tygodniu na stronie **Value**,
   w `value_report` i w `pdi-stats`, z podstawą (liczba zmierzonych zatwierdzeń); bez pomiaru wartość jest pusta,
   nigdy 0%.
9. **Bez zmiany kontraktu.** Pomiar żyje w plikach wewnętrznych pdi; kontrakt zostaje 0.42.0. Gdyby inna aplikacja
   miała to czytać, to osobny krok z wersją kontraktu.

## Kroki

1. **Pomiar** (najpierw, żeby dane zaczęły się zbierać): pierwsze pokazanie strony w pamięci konsoli i podpisane
   pole formularza, słowa artefaktu, `read` w rekordzie pozycji i we wpisie `gate.decided`; decyzje z agendy bez
   pomiaru. Testy: przeładowanie, restart (zły podpis), brak artefaktu, agenda. Wdrożenie.
2. **Reguły DV1:** próg, pieczątki i mediana w `pdi.process.report`, rekomendacja `reduce` i uzasadnienie przy
   `challenge`, tekst propozycji w `Inbox.propose_process_changes`; kolumny w tabeli bramek na stronie **Flow**
   (w tym B5) i opis w `process_report` (MCP). Wdrożenie.
3. **M11:** wiersz na stronie **Value**, `value_report`, `pdi-stats`. Wdrożenie.
4. **Dokumentacja:** README, rozdział „Jak zobaczyć, co się dzieje” w `instrukcja-uzytkownika.md`, wiersz AN8.

## Czego nie robi

- Nie wymusza czekania przed zatwierdzeniem i nie blokuje szybkiej decyzji: pieczątka to sygnał dla zespołu, nie
  kara.
- Nie śledzi przewijania, kliknięć ani czasu w innych kartach; nie dodaje skryptu do strony bramki.
- Nie ocenia osób i nie pokazuje, kto zatwierdza szybko.
- Nie zmienia bramek samo: propozycja w skrzynce, decyzja człowieka, a zmiana przebiegu po decyzji to osobna praca
  (jak w DV1).
- Nie liczy wstecz: stare decyzje nie mają pomiaru, więc pierwsze wnioski będą po zebraniu okna.
