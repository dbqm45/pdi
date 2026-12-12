# Strażnik założeń (Guardian) — plan

Stan: 2026-12-12, **kroki 1–8 zrobione (parowanie i kolejka, sprawdzenie propozycji, skrzynka, MCP i CLI, konsola, miary, test na żywo, dokumentacja; `pdi.guardian`); decyzje z sekcji „Do decyzji” przyjęte 2026-12-12 (DM8–DM10)**; Krok 1 z [dokumentu 18 §6](18-pdi-jako-agent.md#6-proponowana-kolejność)
i krok 2 z [dokumentu 19 §6](19-pamiec-decyzji-suity.md#6-proponowana-kolejność). Realizuje zdarzenie
`decision.basis_invalidated`, przyjęte 2026-10-23 (D-Z1, kontrakt od 0.3.0) i do dziś niewysyłane.

Wszystkie pytania rozstrzygnięte; zob. sekcję „Do decyzji”.

## Cel

Gdy nowa informacja z suity spełnia warunek `invalidated_if` założenia nośnego obowiązującej decyzji, decydent
dostaje w skrzynce pozycję: która decyzja, które założenie, jaki sygnał, skąd i jak pilne. Decyduje człowiek: czy
założenie nadal stoi, czy decyzję trzeba rozważyć ponownie. pdi samo niczego w decyzji nie zmienia.

To jedyna przewaga pamięci decyzji wykazana w teście v2 ([raport](../eval/v2-pamiec-decyzji/wyniki/raport.md)):
sygnał zależny od liczb w uzasadnieniu wykryły tylko warianty z pamięcią (3/3 wobec 0/3). Ten sam test pokazał
ryzyko: pamięć bez kalibracji progu daje nadwrażliwość. Plan traktuje szum jako wymaganie równorzędne z wykrywaniem.

## Co jest dziś

- **Kontrakt:** `assumptions[]` z `statement`, `load_bearing`, `invalidated_if` (tekst); `dependencies[]`;
  `success_metric`; `applies_to`; `links.chg`. Zdarzenie `decision.basis_invalidated` z `decision`, `assumption`,
  `signal`, `signal_source`, `attention_level` (0–3).
- **Sygnały, które pdi już przyjmuje:** `metric.breached` (tf; dziś tworzy pozycję `problem`), `tests.completed`
  (DI Quality; zapis w `test-results/`), `problem.reported` i nowe PRB (DI Channels, intake), `readiness.changed`,
  `feature.released`, `release.stage_changed`.
- **Wzorzec propozycji w skrzynce:** `propose_process_changes` (DV1), `propose_autonomy_changes` (A3) — pdi wylicza,
  tworzy pozycję, człowiek decyduje przez `Inbox.decide`.
- **Wzorzec oceny przez model:** A5 (`propose_captures`) — model ocenia w sesji, pdi sprawdza (cytat musi być w
  tekście) i dopiero wtedy tworzy pozycję. pdi samo nie wywołuje modelu.
- **Nic nie porównuje sygnałów z założeniami.** `decision.basis_invalidated` nie jest nigdzie wysyłane.

## Ustalenia (proponowane)

### 1. Dwa etapy: pdi paruje, model ocenia, pdi sprawdza

`invalidated_if` to tekst („gdy ruch z X przekroczy 5%”), więc o spełnieniu warunku musi rozstrzygnąć model. pdi
zostaje deterministyczne, jak w A5:

1. **Parowanie (pdi, bez modelu).** Przy każdym nowym sygnale pdi wybiera decyzje-kandydatów: obowiązujące
   (`status: recorded`), z co najmniej jednym założeniem nośnym, powiązane z sygnałem przynajmniej jedną drogą:
   - ta sama zmiana (`links.chg` decyzji = zmiana sygnału);
   - ta sama usługa: usługa zmiany sygnału (katalog usług, AN4) w `dependencies` albo `applies_to.components`
     decyzji;
   - metryka: `metric.breached.payload.metric` = `success_metric.metric` decyzji albo występuje w tekście założenia;
   - pliki: ścieżki z sygnału (gdy je niesie) pasują do `applies_to.paths`;
   - projekt — tylko dla zgłoszeń: nowe PRB zwykle nie ma jeszcze zmiany ani usługi, więc bez tego zgłoszenie nie
     miałoby żadnego kandydata (dopisane przy budowie kroku 1, najsłabsze powiązanie).

   Kandydaci od najsilniejszego powiązania (zmiana, usługa, metryka, ścieżka, projekt), potem nowsza decyzja;
   najwyżej 10 na sygnał. Zły katalog usług nie zatrzymuje strażnika (usług po repozytorium wtedy nie ma).

   Para (sygnał, kandydaci) trafia do kolejki `guardian/pending/<id sygnału>.json`. Sygnał bez kandydatów nie
   trafia nigdzie. Dzięki temu model ocenia kilka par, a nie cały rejestr.
2. **Ocena (model, w sesji agenta).** Narzędzie MCP `guardian_pending` podaje sygnały z kandydatami (decyzja,
   założenia nośne z `invalidated_if`, treść sygnału). Model ocenia każdą parę i wywołuje
   `propose_basis_invalidated` tylko dla par, w których warunek jest spełniony albo bliski spełnienia, a pozostałe
   zamyka `guardian_dismiss` z krótkim powodem (do pomiaru, nie do skrzynki).
3. **Sprawdzenie (pdi).** `propose_basis_invalidated` przyjmuje: `decision`, `assumption` (dosłowny `statement`),
   `signal_source` (ID sygnału z kolejki), `signal` (jedno zdanie), `quote` (fragment sygnału), `attention_level`,
   `reasoning`. pdi odmawia, gdy: decyzja nie jest obowiązująca; założenie nie istnieje dosłownie albo nie jest
   nośne; sygnału nie ma w kolejce; cytatu nie ma w treści sygnału; para jest już otwarta (deduplikacja).

### 2. Poziomy uwagi i szum

Według [dokumentu 05](05-attention-intelligence.md) i wniosków z testu v2:

| Poziom | Kiedy (instrukcja dla modelu) | Co się dzieje |
|---|---|---|
| 3 | warunek `invalidated_if` spełniony wprost, z liczbą albo faktem w sygnale | pozycja w skrzynce, powiadomienie „decydujesz” od razu |
| 2 | warunek prawdopodobnie spełniony albo spełniony częściowo | pozycja w skrzynce, w dziennym skrócie |
| 1 | odchylenie w stronę warunku, ale poniżej progu | bez pozycji; w skrócie „In your services” dla informowanych |
| 0 | sygnał dotyczy decyzji, ale nie założenia | tylko zapis w `guardian/log.jsonl` |

Zasady przeciw szumowi:
- **próg odchylenia:** odchylenie mniejsze niż próg względem wartości z założenia to najwyżej poziom 1 (wniosek
  z testu v2); próg w kodzie (propozycja: 20%), dopóki operating model go nie przejmie;
- **deduplikacja:** najwyżej jedna otwarta pozycja na parę (decyzja, założenie); kolejne sygnały dopisują się do niej
  jako dodatkowe dowody;
- **budżet:** najwyżej N pozycji poziomu 2–3 strażnika na decydenta na tydzień (propozycja: 3); nadmiar idzie do
  skrótu z dopiskiem, że budżet się wyczerpał;
- **zasada w instrukcji modelu:** „zbędne powiadomienie to błąd” (A+ z testu v2: 0 fałszywych alarmów).

### 3. Pozycja w skrzynce i decyzja

- Nowy rodzaj pozycji `kind: basis_invalidated`; adresat — decydent typu decyzji z operating modelu (N1), a bez
  operating modelu — `decided_by` decyzji; właściciele usług z katalogu jako informowani (N5).
- Karta w konsoli: decyzja (ustalenie, data, kto), założenie i jego `invalidated_if`, sygnał z cytatem i linkiem,
  poziom, uzasadnienie modelu.
- Wyniki (przyciskiem, jak każda decyzja):
  - `holds` — założenie nadal stoi (z powodem);
  - `reconsider` — decyzję trzeba rozważyć ponownie; pdi zakłada zgłoszenie (PRB) „ponownie rozważyć DEC-n” z
    odnośnikiem; nowa decyzja, która zastąpi starą, idzie zwykłą drogą (`supersedes`).
- Ocena trafności przy zamknięciu, obowiązkowa: **trafne / nietrafne / już wiedziałem / bez znaczenia** (dokument 12
  §4.3). Bez niej nie ma kalibracji.
- Decyzja trafia do rejestru z typem `decision.basis_review` (poziom 3, jak każdy nowy typ), sygnał i ocena modelu
  jako dowody (`epistemic_status: ai_inference` dla oceny, `observation` dla sygnału).
- Zdarzenie `decision.basis_invalidated` idzie do `outbox/` przy utworzeniu pozycji (poziom 2–3), dla tf
  i DI Channels.

### 4. Kto uruchamia ocenę

pdi nie wywołuje modelu (jak dziś). Ocenę robi sesja agenta z kontem agenta (DI4) i właścicielem-człowiekiem:
- lokalnie i na start: `pdi-records guardian pending` i hook startu sesji w tf (jak `inbox_sync.py`, L3) albo
  ręczne `/guardian` w Claude Code;
- docelowo: zaplanowana sesja agenta (np. co godzinę) na koncie agenta, z wyłącznikiem (AN6).

**Przyjęte (DM8):** na start komenda i hook w tf; zaplanowana sesja agenta później, po danych.

### 5. Zakres sygnałów w pierwszej wersji

`metric.breached`, `tests.completed` (tylko wynik inny niż `passed`) i nowe PRB (z intake i z DI Channels). To trzy
źródła wymienione w D-Z1 i dokumencie 12 §4.2, wszystkie już przychodzą do pdi. Później: `readiness.changed`,
`release.stage_changed`, nowe decyzje (sprzeczność decyzji to osobny przypadek — `applies_to`, dokument 19).

### 6. Kontrakt

- `decision.basis_invalidated` — bez zmian (jest od 0.3.0).
- Typ decyzji `decision.basis_review` w katalogu typów (`contract.json` → `autonomy`) — zmiana w
  `dbqm45/di-contract` (podbicie minor), potem `tools/sync_contract.py sync`; nie edytować `contract/` tutaj.
- Rodzaj pozycji skrzynki `basis_invalidated`, kolejka strażnika i ocena trafności to stan pdi, nie kontrakt.

## Do decyzji

1. ~~Kto uruchamia ocenę (§4).~~ **Przyjęte (DM8):** komenda i hook na start.
2. ~~Próg odchylenia i budżet tygodniowy.~~ **Przyjęte (DM9):** 20% i 3 pozycje na decydenta na tydzień, w kodzie,
   zmieniane po danych; kryterium zatrzymania z sekcji „Miary”.
3. ~~Czy `reconsider` od razu zakłada PRB.~~ **Przyjęte (DM10):** tak, PRB w statusie `new`.

## Kroki (TDD: najpierw czerwony test)

1. **Zrobione 2026-12-12.** **Parowanie** — `src/pdi/guardian.py`: czysta funkcja `candidates(signal, decisions, catalog) -> list`; testy dla
   każdej drogi powiązania i dla braku kandydatów. Kolejka `guardian/pending/` zapisywana przy przyjęciu sygnału
   w `Inbox.receive` i przy nowym PRB w `ProblemStore`.
2. **Zrobione 2026-12-12.** **Sprawdzenie propozycji** — `guardian.check_proposal(...)` z każdą odmową z §1 p. 3;
   deduplikacja; próg odchylenia i budżet. Szczegóły z budowy: odchylenie podaje model w opcjonalnym polu
   `deviation: {assumed, observed}`, a pdi sprawdza, że pierwsza liczba stoi w założeniu albo jego warunku, a druga
   w treści sygnału (inaczej odmowa); bez `deviation` próg nie działa (warunek nie musi być liczbowy). Droga
   propozycji: `inbox` (poziom 2–3), `digest` (poziom 1 albo wyczerpany budżet, z dopiskiem), `log` (poziom 0),
   `attach` (para decyzja–założenie już otwarta: sygnał dochodzi do niej jako dowód). Liczbę pozycji wysłanych
   decydentowi w tygodniu podaje wywołujący — liczenie przyjdzie z pozycjami w kroku 3.
3. **Zrobione 2026-12-12.** **Skrzynka** — `Inbox.propose_basis_invalidated`, `Inbox.guardian_dismiss`; `kind: basis_invalidated` w
   `Inbox.decide` (wyniki `holds` / `reconsider`, ocena trafności, typ `decision.basis_review`); zdarzenie do
   `outbox/`.
   Szczegóły z budowy: `decide(..., accuracy=...)` przyjmuje ocenę trafności (`accurate`, `inaccurate`,
   `already_known`, `irrelevant`), bez niej odmowa; decyzja przeglądu ma rodzaj decyzji przeglądanej, zależność od
   niej (`dependencies`), sygnały jako `observation` i ocenę modelu jako `ai_inference`. Zgłoszenie z `reconsider`
   ma kanał `operate`, zgłaszającego `pdi-guardian` i nie wraca do strażnika. Wpis kolejki zostaje w pliku z
   `done`, gdy model ocenił każdego kandydata (propozycja albo `guardian_dismiss`); każda ocena idzie do
   `guardian/log.jsonl`. Budżet liczy pozycje strażnika z tym samym `decided_by` decyzji z ostatnich 7 dni;
   adresaci według operating modelu — w kroku 5. Typ `decision.basis_review` działa bez zmiany kontraktu (katalog
   typów jest informacyjny); wpis w katalogu `dbqm45/di-contract` — przy najbliższej zmianie kontraktu. Do kroku 5
   konsola pokazuje pozycję jako zwykłą kartę, bez przycisków `holds` i `reconsider`.
4. **Zrobione 2026-12-12.** **MCP i CLI** — narzędzia `guardian_pending`, `propose_basis_invalidated`, `guardian_dismiss` z instrukcją oceny
   (poziomy, próg, „zbędne powiadomienie to błąd”, cytat obowiązkowy); `pdi-records guardian pending|log`.
   Szczegóły z budowy: instrukcja oceny jest w opisie `propose_basis_invalidated` i w komendzie
   `integrations/claude-code/guardian.md` (`/guardian`, tylko narzędzia strażnika i `get_decision`); serwer ma 38
   narzędzi (21 do odczytu, 17 do zapisu). Hook startu sesji w tf (DM8) to zmiana w repo tf — jeszcze niezrobiona;
   do tego czasu ocenę uruchamia `/guardian`. Zaplanowana sesja na koncie agenta będzie wymagała zmiany uprawnień:
   dziś agent przez HTTP tylko czyta (DI4), a `propose_basis_invalidated` i `guardian_dismiss` są narzędziami
   zapisu.
5. **Zrobione 2026-12-12.** **Konsola** — karta pozycji z przyciskami i oceną trafności; adresaci według operating
   modelu; powiadomienia N5.
   Szczegóły z budowy: karta w `/inbox` i strona `/gate/<id>` pokazują decyzję, założenie z `invalidated_if`,
   każdy sygnał z poziomem, cytatem, odchyleniem, uwagami pdi i oceną modelu podpisaną „Agent assessment (not a
   fact)”; wyniki `holds` / `reconsider`, ocena trafności wymagana (bez niej 409); po `reconsider` strona wyniku
   podaje numer założonego zgłoszenia. Adresat: reguła `types.decision.basis_review` z operating modelu, a bez niej
   reguła typu przeglądanej decyzji (`reviewed_type` w pozycji), a bez niej decydent domyślny; ta sama reguła
   decyduje, kto może zamknąć pozycję. Bez operating modelu „decydujesz” idzie do autora decyzji, gdy ma `sub`
   suity (`decider_id`). Właściciele i zastępcy usług zmiany decyzji dostają pozycję w skrócie „In your services”
   (N5, poziom informowany, wiersz z `kind`). Zamknięta pozycja zachowuje przeglądaną decyzję w
   `reviewed_decision` (pole `decision` dostaje id przeglądu) — do miar z kroku 6.
6. **Zrobione 2026-12-12.** **Miary** — w `pdi-stats`: trafność strażnika (§Miary), liczba pozycji na decydenta na
   tydzień, odsetek sygnałów z kandydatami.
   Szczegóły z budowy: `guardian.measures` / `guardian.report` liczą trafność, szum i „już wiedziałem” z ostatnich
   30 ocenionych pozycji (szum też z tego okna, nie ze wszystkich), obciążenie z ostatnich 7 dni na decydenta
   (ostrzeżenie powyżej budżetu 3) i odsetek sygnałów z kandydatami — sygnał bez kandydatów zostawia w logu wpis
   `no_candidates`. Kryterium zatrzymania (DM9) działa samo: po 30 ocenionych pozycjach trafność < 40% albo szum
   > 40% kieruje każdą propozycję do logu z poziomem 0 (z dopiskiem), a `guardian_pending` i `pdi-stats` pokazują
   powód. Wznowienie tylko przez człowieka: `pdi-records guardian resume --reason …` (wpis `resumed` w logu;
   liczenie zaczyna się od nowa); narzędzia MCP do wznowienia nie ma. `pdi-records guardian measures` daje miary
   jako JSON.
7. **Zrobione 2026-12-12.** **Na żywo** — przypadek z testu v2 (aneks z przewoźnikiem → decyzja o progu darmowej
   dostawy) odtworzony jako decyzja z założeniem nośnym i sygnał PRB; strażnik ma go wykryć na poziomie 3, a wynik
   testu A/B z v2 — najwyżej na poziomie 1.
   Wynik ([test v3](../eval/v3-straznik-zalozen/wyniki/raport.md), 3 przebiegi, kryteria zapisane przed): aneks
   wykryty i w skrzynce 3/3, z rachunkiem (13,1–13,3 zł wobec progu 13,05 zł), ale na poziomie 3 tylko 2/3 —
   raz poziom 2, bo „wynik wyliczony, nie podany w sygnale” (**K1 niespełnione**); wynik A/B na poziomie 1 w 3/3;
   0 fałszywych alarmów, 7 z 9 par odrzuconych; 0 odmów pdi. Rekomendacja w raporcie: doprecyzować poziom 3
   („albo prosty rachunek z liczb sygnału i założenia”) i `deviation` (tylko liczby porównywalne wprost) —
   przyjęta (DM11); powtórzenie [v3b](../eval/v3-straznik-zalozen/wyniki/raport-v3b.md): K1–K4 3/3.
8. **Zrobione 2026-12-12.** **Dokumentacja** — README, instrukcja użytkownika, `integrations/claude-code`, `TODO.md`,
   stan w dokumencie 18. Co zostało poza repo i do decyzji: `TODO.md`, „Strażnik założeń — co zostało”.

## Pliki

`src/pdi/guardian.py` (nowy), `src/pdi/inbox.py`, `src/pdi/problems.py`, `src/pdi/mcp_server.py`,
`src/pdi/records.py`, `src/pdi/console.py`, `src/pdi/team_notify.py`, `src/pdi/stats.py`; testy:
`tests/test_guardian.py` (nowy), `tests/test_inbox.py`, `tests/test_mcp_server.py`, `tests/test_console.py`.

## Miary

| Miara | Jak liczona | Cel startowy |
|---|---|---|
| Trafność | „trafne” / wszystkie zamknięte z oceną, ostatnie 30 | ≥ 60% |
| Szum | „nietrafne” + „bez znaczenia” / wszystkie zamknięte | ≤ 25% |
| Obciążenie | pozycje strażnika poziomu 2–3 na decydenta na tydzień | ≤ 3 |
| Wartość ponad wiedzę zespołu | „już wiedziałem” / „trafne” + „już wiedziałem” | obserwować; wysoki odsetek znaczy, że strażnik powtarza to, co ludzie już widzą |

**Kryterium zatrzymania:** jeśli po 30 zamkniętych pozycjach trafność jest poniżej 40% albo szum powyżej 40%,
strażnik przechodzi w tryb tylko-log (poziom 0 dla wszystkiego) do przeglądu metody. Te wartości mają być zapisane
przed pierwszym uruchomieniem, żeby nie zmieniać ich po fakcie (lekcja z testu v2).

## Ryzyka

| Ryzyko | Jak ograniczyć |
|---|---|
| Mało decyzji z założeniami nośnymi — strażnik nie ma czego pilnować | w kroku 6 policzyć odsetek decyzji z `load_bearing: true`; jeśli niski, persona tf przy B1 i szkice A5 mają pytać o założenia i `invalidated_if` |
| `invalidated_if` za ogólne („gdy rynek się zmieni”) | instrukcja oceny: przy ogólnym warunku najwyżej poziom 1; licznik takich założeń jako sygnał do poprawy szkiców |
| Nadwrażliwość przy cienkim marginesie decyzji (test v2) | próg odchylenia, budżet, ocena trafności, kryterium zatrzymania |
| Model myli się co do spełnienia warunku | cytat obowiązkowy i sprawdzany; decyzję podejmuje człowiek; „nietrafne” wchodzi do miary |
| Kolejka rośnie, gdy nikt nie uruchamia oceny | `pdi-records guardian pending` pokazuje wiek najstarszego sygnału; sygnał starszy niż 7 dni przechodzi do logu z poziomem 0 |

## Poza zakresem

- Sprzeczność nowej decyzji lub PR z obowiązującą decyzją (`applies_to`, komentarz w PR — dokument 19, krok 3).
- Warunki strukturalne (`invalidated_if` jako metryka, operator i liczba) oceniane bez modelu — możliwe później, gdy
  dane pokażą, ile warunków jest liczbowych.
- Lekcje z ocen trafności strażnika ([dokument 20](20-uczenie-sie-pdi.md)) — po zebraniu danych.
- `review_by` decyzji jako osobny sygnał (przypomnienie o przeglądzie) — prostsze, ale to inna funkcja.
