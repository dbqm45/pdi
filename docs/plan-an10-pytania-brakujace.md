# AN10: pytania, których agent nie zadał: plan

Stan: zrobiony 2026-12-29 (decyzje 1–7 przyjęte z rekomendacjami; krok 1 `dbqm45/pdi#383`, krok 2 `#384`,
na serwerze od `dbqm45/di-deploy#134`–`#135`, krok 3 to dokumentacja). Źródło: wiersz AN10 w
[`plan-budowy-suity.md`](plan-budowy-suity.md) §3c („wskaźnik pytań brakujących per typ decyzji DA2 i zespół: zmiany
z revertem albo odrzuceniem na bramce, w których agent nie zadał żadnego pytania, a przyczyna (AN9 albo
`Rework-Cause: spec-gap`) wskazuje decyzję podjętą bez człowieka; przy progu szkic w skrzynce »obniż poziom autonomii
dla tego typu decyzji« (decyduje człowiek, jak w DV1)”) i punkt 3 „Otwarte” planu
[AN9](plan-an9-analiza-bledow.md) (AN10 czyta przyczyny z notatek przeglądu przebiegów).

## Po co

Licznik akceptacji A3 przesuwa autonomię tylko w jedną stronę na podstawie dobrych danych: szkice zatwierdzane bez
poprawek prowadzą do propozycji „obniżyć poziom” (więcej autonomii). Gdy typ zejdzie na poziom 2 albo 1, człowiek nie
widzi już szkicu przed wykonaniem, więc poprawek nie ma z czego liczyć i licznik nie widzi, że automat zaczął się
mylić. Tak samo agent faz tf, który zdecydował sam zamiast zapytać na bramce, zostawia ślad dopiero wtedy, gdy zmiana
wraca z bramki albo po wdrożeniu. AN10 daje sygnał w drugą stronę: decyzja podjęta bez człowieka, która potem wróciła,
ma zmniejszać autonomię albo przynajmniej trafić do fabryki jako brakujące pytanie.

W tym planie „mniej autonomii” znaczy wyższy numer poziomu (1 → 2 → 3), jak w kontrakcie (`autonomy.levels`).

## Co jest dziś (sprawdzone 2026-12-29 na `main`)

- **A3** (`pdi.autonomy.report`, `Inbox.propose_autonomy_changes`): dla każdego typu z katalogu DA2 okno ostatnich 30
  szkiców AI z `draft_edited`. Co najmniej 95% bez poprawek → propozycja `lower` (o jeden poziom niżej, najniżej 1).
  Na poziomie poniżej 3 więcej niż 10% poprawionych (`raise_when.max_edited_share`) → propozycja `raise` od razu na
  poziom 3, bez pełnego okna. Typy chronione (DA2) zostają na 3. Propozycja to pozycja skrzynki `kind: autonomy`,
  decyduje człowiek.
- **Decyzje automatu** przychodzą zdarzeniem `decision.recorded` z polem `automation` (`level` 0–2, `rule`,
  `veto_until`, `vetoed_by`); pdi oznacza `autonomy:outside-policy`, gdy automat działał niżej, niż pozwala polityka.
  Wycofanie zapisuje się jako nowa decyzja z `supersedes` (od kontraktu 0.23.0 nie ma statusu `reverted`). Ta sama
  decyzja w nowej wersji od tej samej aplikacji też przychodzi z `supersedes`.
- **Bramki** to typy `gate.<bramka>`, zawsze u człowieka. Pozycja bramki ma `questions` (pytania z sekcji „Pytania do
  bramki” artefaktu), a decyzja `answers`. Historia zmiany ma `gate.decided` (`approved`, `changes_requested`,
  `rejected`) i `impact.reviewed` (`met`, `not_met`, `unknown`).
- **AN9** (`pdi.run_review`): miesięczna próbka zmian z powodami (zatrzymanie na bramce, rundy `not_met`, incydent,
  nieudany przebieg, koszt, losowe), notatka (`what`, `first_step`, `category`, `fix`) bez autora, kategorie liczone
  przez rundy i repozytoria, kategoria z naprawą jako PRB fabryki w kanale `postmortem`.
- **Brakuje:** pdi nie łączy wycofań z typem decyzji i poziomem, a notatka AN9 nie mówi, czy agent powinien był
  zapytać. pdi nie czyta gita, więc nie widzi revertów ani trailera `Rework-Cause` (to samo ograniczenie co punkt 1
  „Otwarte” AN9).
- **Na serwerze** wszystkie typy są najpewniej na poziomie 3, więc sygnał z decyzji 1A zacznie coś pokazywać dopiero
  po pierwszym obniżeniu poziomu. Taki jest cel: zabezpieczenie ma być gotowe, zanim ktoś obniży pierwszy typ.

## Decyzje (przyjęte 2026-12-29)

1. **Dwa źródła sygnału.**
   - **A. Decyzja automatu, którą cofnął człowiek** (per typ decyzji DA2). Liczy się decyzja z `automation`, którą
     człowiek zawetował (`automation.vetoed_by`) albo zastąpił decyzją bez `automation` (`supersedes`). Nowa wersja
     tej samej decyzji od automatu (też z `automation`) się nie liczy, bo to nie jest cofnięcie.
   - **B. Pytanie, którego agent faz nie zadał** (per bramka i repozytorium). Liczy się zmiana z próbki AN9 zatrzymana
     na bramce (`rejected` albo `changes_requested`) albo z co najmniej dwiema rundami `not_met`, jeśli prośba o tę
     bramkę nie miała pytań (`questions` puste), a osoba czytająca przebieg zaznaczyła w notatce „agent zdecydował
     sam, a powinien był zapytać”.
2. **Próg dla A:** w ostatnich 30 decyzjach automatu danego typu co najmniej 2 cofnięte i więcej niż 10% (ten sam
   próg co dla poprawionych szkiców, `raise_when.max_edited_share`). Dwie, a nie jedna, żeby pojedyncza pomyłka nie
   cofała poziomu. Propozycja: **o jeden poziom w górę** (1 → 2, 2 → 3), z liczbą cofniętych i ich numerami `DEC`
   w powodzie (nie od razu na 3, jak przy poprawionych szkicach).
3. **Skrzynka bez nowego rodzaju pozycji.** Propozycja z A to ta sama pozycja `kind: autonomy` co dziś; decyduje
   człowiek, a dowód (`autonomy.evidence`) podaje cofnięte decyzje. Typ z cofnięciem w oknie nie dostaje propozycji
   `lower`, nawet jeśli szkice przechodzą bez poprawek. Otwarta propozycja dla typu blokuje kolejną, jak dziś.
4. **B nie zmienia poziomu.** Bramki zostają u człowieka (poziom 3), a autonomia agentów faz żyje w fabryce
   (`autonomy.operations` tf), nie w polityce pdi. B daje liczby na stronie Run review (bramka, repozytorium, liczba
   zmian) i trafia do zgłoszenia do fabryki z AN9 jako „brakujące pytanie na bramce X”, żeby tf dodał pytanie do
   szablonu albo skilla. Zmiana autonomii agentów faz z tych liczb przychodzi z AN16 (uprawnienia agentów
   w organizacji), nie tutaj.
5. **Bez revertów z gita i bez `Rework-Cause` w tym kroku.** pdi nie czyta gita repozytoriów zmian; reverty i trailer
   dojdą, gdy będzie dostawca danych (jak w AN9). Do tego czasu B opiera się na zatrzymaniach z historii zmiany
   i notatkach.
6. **Bez zmiany kontraktu (zostaje 0.44.0).** Próg z decyzji 2 to stałe w `pdi.autonomy` obok
   `DEFAULT_VETO_WINDOW`; pole notatki AN9 jest wewnętrzne dla pdi. Do kontraktu (`autonomy.raise_when`) przeniesiemy
   je, gdy będzie ich potrzebować inna aplikacja.
7. **Liczby o typach, bramkach i zespołach, nigdy o osobach.** Raport i strona pokazują numery decyzji, typy, bramki
   i repozytoria, bez tego, kto zawetował, kto zatwierdził bramkę ani kto napisał notatkę. Odczyt: nowe pola
   w `autonomy_report` (MCP) i na stronie `/autonomy`, liczby B w `run_review` (MCP) i na `/run-review`, wiersz
   w `pdi-stats`. Agent niczego tu nie zapisuje.

## Kroki

1. **Cofnięte decyzje automatu** (`pdi.autonomy`): wykrywanie cofnięć (weto, zastąpienie przez człowieka, nowa wersja
   automatu się nie liczy), kolumny raportu (`automated`, `withdrawn`, ich `DEC`), rekomendacja z decyzji 2 i blokada
   `lower` z decyzji 3, kolumna na stronie `/autonomy`; testy bez sieci (weto, zastąpienie, nowa wersja automatu,
   próg 1 z 30 i 2 z 30, typ chroniony, blokada `lower`, bez nowej funkcji raport jak dziś). Wdrożenie.
2. **Brakujące pytania** (`pdi.run_review`): pole notatki `missed_question` (tak albo nie, domyślnie nie), liczby per
   bramka i repozytorium z warunkiem z decyzji 1B, kolumna na `/run-review`, pole w MCP `run_review`, wzmianka
   w zgłoszeniu do fabryki i wiersz w `pdi-stats`; testy (bramka z pytaniami się nie liczy, zmiana bez zatrzymania się
   nie liczy, stare notatki bez pola czytają się jak „nie”). Wdrożenie.
3. **Dokumentacja:** README, rozdziały o autonomii i przeglądzie przebiegów w `instrukcja-uzytkownika.md`, wiersz
   AN10 w planie suity.

## Czego nie robi

- Nie zmienia poziomu sam: każda zmiana to decyzja człowieka w skrzynce.
- Nie ocenia osób i nie liczy, kto wetuje, zatwierdza bramki albo pisze notatki.
- Nie czyta transkryptów ani nie zgaduje modelem, czy agent powinien był zapytać: rozstrzyga osoba czytająca przebieg.
- Nie zmienia autonomii agentów faz w fabryce (AN16) ani polityki bramek (DV2 część 2, która może kiedyś czytać te
  liczby).

## Otwarte

1. **Reverty i `Rework-Cause`.** Odczyt z gita repozytoriów zmian albo rollbacki per pozycja z ShipScope; osobny krok.
2. **Próg po danych.** 2 cofnięte i 10% to założenie bez danych; po pierwszych typach na poziomie 2 przeglądamy,
   ile cofnięć się zdarza, i zmieniamy próg decyzją.
