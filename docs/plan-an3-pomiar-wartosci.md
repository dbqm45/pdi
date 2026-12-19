# AN3 — pomiar wartości i baseline — plan

**Data:** 2026-12-18 · **Źródło:** [plan budowy suity, AN3](plan-budowy-suity.md) · **Zależy od:** D2 (indeks decyzji,
zrobione), A3 (licznik akceptacji), G7 (kolejka a jakość), G3 (prognoza i czas przepływu) · **Stan:** przyjęty 2026-12-18
(decyzje V1–V5 jako DW1–DW5 w [decyzjach](decyzje.md)); kroki 1–5 zrobione 2026-12-19 (`src/pdi/value.py`,
`src/pdi/value_store.py`, `src/pdi/value_views.py`).

## Cel

Mamy w suicie oba sygnały, o które prosi opis programu: ile pracy przejmuje automat i czy jakość przy tym nie spada.
Nikt ich jednak nie zestawia w jednym widoku, a przed pierwszym zespołem pilotażu nie ma zapisanego punktu
odniesienia, z którym dałoby się porównać „po”. AN3 składa istniejące dane w jeden widok w konsoli DI Decision i
pozwala zamrozić baseline. Nie zbiera nowych danych od ludzi i nie ocenia osób: wszystkie miary opisują system,
tydzień po tygodniu.

## Co jest dziś (sprawdzone 2026-12-18 na `main`)

- **Decyzje** (`decisions/…`, kontrakt `decision.schema.json`): `drafted_by` (`ai` / `human`), `draft_edited` (czy
  człowiek poprawił szkic AI), `automation.level` (0–2, gdy decyzję podjął automat; brak pola = decyzja człowieka,
  poziom 3), `decision_type`, `decided_at`.
- **Licznik akceptacji** (`pdi.autonomy`, A3): dla każdego typu decyzji udział szkiców zatwierdzonych bez zmian w oknie
  ostatnich N decyzji i rekomendacja poziomu. Strona `/autonomy`.
- **Kolejka a jakość** (`pdi.quality`, G7): 8 tygodni ISO, prośby o bramkę, decyzje, mediana czekania, kolejka na koniec
  tygodnia, a z ShipScope wdrożenia PROD, nieudane, rollbacki i CFR. Sekcja na `/flow`, narzędzie MCP `flow_quality`.
- **Przebiegi agentów** (`pdi.runs`, `agent-runs/<run>.yaml`): `change`, `repo`, `phase`, `cost_usd`, `duration_s`,
  stan przeglądu PR.
- **Rundy poprawek PR** (`pdi.pr_loop`): liczba rund przeglądu i poprawek na cięcie, limit 2 (jak DZ6).
- **Ocena skutku** (`pdi.impact`, `flow.impact_reviewed`): wynik `met` / `not_met` / `unknown` potwierdzony przez
  człowieka w stanie zmiany.
- **Czas przepływu** z ShipScope (`GET /api/service/v1/flow`, `forecast.read_flow`): od pierwszego commita do pierwszego
  PROD, dla pozycji i zmian z repo.
- **Podsumowanie rejestru** (`pdi-stats`): decyzje na tydzień, kto szkicował, kanał decyzji.

Czego nie ma: jednego widoku, zapisanego baseline'u i miary zmian obejmujących kilka repozytoriów. Pętla DZ6
(powrót do fazy po `not_met`) jest zapisana jako decyzja, ale nie ma licznika powrotów.

## Miary

Wszystkie w tygodniach ISO (poniedziałek–niedziela, UTC), jak w G7. „—” zamiast liczby, gdy w tygodniu nie było
danych. Każda miara pokazuje swoją podstawę (np. „12 decyzji”), żeby mały mianownik było widać od razu.

| # | Miara | Wzór | Źródło | Luka |
|---|---|---|---|---|
| M1 | Autonomia | decyzje z `automation` / wszystkie decyzje, także per `decision_type` | decyzje | brak |
| M2 | Interwencja | decyzje automatu zastąpione później decyzją człowieka (`superseded`) / decyzje automatu | decyzje | samo weto w oknie weta nie zostawia dziś śladu w rejestrze; do tego czasu M2 liczy tylko zastąpienia |
| M3 | Szkice bez poprawek | szkice AI z `draft_edited: false` / szkice AI ze znanym `draft_edited` | decyzje, A3 | brak |
| M4 | Skutek nieosiągnięty | oceny `not_met` / oceny `met` + `not_met` | stan zmian | brak; `unknown` pokazane osobno |
| M5 | PR oddane człowiekowi | przebiegi z PR w stanie `needs_human` / przebiegi z PR; obok werdykty przeglądu AI | `review` w `run.finished` | liczba rund jest tylko w lokalnym logu pętli PR, nie na serwerze (zob. niżej) |
| M6 | Koszt na zmianę | suma `cost_usd` zakończonych przebiegów z tym samym `change`, mediana w tygodniu zamknięcia zmiany | przebiegi | przebiegi bez `change` (np. ręczne) liczone osobno, nie gubione |
| M7 | Czas przepływu | mediana dni od pierwszego commita do pierwszego PROD | ShipScope `/flow` | bez ShipScope puste, z powodem bez tokenu |
| M8 | CFR | (nieudane + rollbacki) / (udane + nieudane) na PROD | ShipScope `/metrics`, jak G7 | MTTR czeka na G8 (AN2) |
| M9 | Zmiany w kilku repo | zmiany, których przebiegi mają więcej niż jedno `repo` / zmiany z przebiegami; dla obu grup osobno M4, M5 i mediana kosztu | przebiegi, stan zmian | definicja z przebiegów (decyzja V4); bez rollbacków (zob. niżej) |

M9 odpowiada na pytanie z notatki z 2026-12-11 (ModulithBench), czy wielorepo jest u nas realnym kosztem. Wynik
porównuje dwie grupy zmian i nie rozstrzyga niczego sam: przy kilku zmianach w grupie strona mówi „za mało danych”.

## Baseline

- **Co to jest:** zamrożony wynik miar M1–M9 z ustalonego okna (domyślnie ostatnie 8 pełnych tygodni ISO przed datą
  zamrożenia), zapisany w rejestrze jako `value/baseline-<data>.yaml` wraz z datą, oknem, wersją pdi i podstawą każdej
  miary. Plik się nie zmienia; kolejny baseline to nowy plik.
- **Kto zamraża:** człowiek, decyzją w skrzynce (`kind: process`, `decision_type: value.baseline`), tak jak zmianę
  poziomu autonomii. Konsola i MCP tylko proponują pozycję w skrzynce z policzonymi miarami jako dowodem.
- **Porównanie:** widok pokazuje bieżące tygodnie obok ostatniego baseline'u. Bez baseline'u strona mówi, że
  porównania jeszcze nie ma, i jak go zapisać.
- **Zasady:** tylko liczby dla systemu. Bez nazwisk, loginów i treści decyzji. Bez kosztu pojedynczej osoby.

## Gdzie widać

- Strona **„Value”** (`/value`) w konsoli DI Decision, w grupie organizacji, dla każdej roli, tylko do odczytu; przycisk
  „Propose baseline” tylko dla ról, które decydują. Tabela tygodni (8 kolumn), kolumna baseline'u, podstawa przy każdej
  liczbie, pigułki stanów z `dis-*` jak na `/flow`.
- Narzędzie MCP **`value_report`** z tymi samymi danymi w JSON i sekcja w raporcie `pdi-stats`.
- Bez zmiany kontraktu: plik baseline'u jest wewnętrzny dla pdi. Gdy dane będą potrzebne w DI AI Registry (R4), schemat
  trafi do kontraktu osobnym krokiem.

## Decyzje do podjęcia

| # | Pytanie | Rekomendacja |
|---|---|---|
| V1 | Okno widoku i baseline'u | 8 tygodni ISO, jak G7; baseline z 8 pełnych tygodni przed zamrożeniem |
| V2 | Kto zamraża baseline | człowiek decyzją w skrzynce (`value.baseline`); automat nigdy (DA2) |
| V3 | Zakres: cała organizacja czy projekt | cała organizacja (rejestr), z filtrem projektu, gdy decyzje mają `project` |
| V4 | Kiedy zmiana obejmuje kilka repo | gdy jej przebiegi mają więcej niż jedno `repo`; zmiany bez przebiegów poza M9 |
| V5 | Kiedy zamrozić pierwszy baseline | przed pierwszym zespołem pilotażu, z danych suity z ostatnich 8 tygodni; przy zbyt małej liczbie decyzji strona to pokaże, a baseline i tak zostaje zapisany z podstawą |

## Kroki

1. **Czyste reguły i testy:** `src/pdi/value.py` (tygodnie, M1–M9, podstawa, „za mało danych”), czerwone testy
   `tests/test_value.py` najpierw; dane z rejestru testowego, ShipScope przez atrapę.
2. **Baseline:** pozycja w skrzynce `kind: value`, decyzja `value.baseline`, zapis `value/baseline-<data>.yaml`,
   odczyt ostatniego; testy, że plik się nie zmienia i że bez decyzji nic się nie zapisuje.
3. **Widok:** strona `/value`, narzędzie MCP `value_report`, sekcja w `pdi-stats`; test przeglądarki z axe-core jak dla
   pozostałych stron konsoli.
4. **Na żywo:** lokalny rejestr z przykładowymi decyzjami, przebiegami i ShipScope; potem wdrożenie przez di-deploy
   (`PDI_TAG`) i `suite.yaml`.
5. **Dokumentacja:** README, instrukcja użytkownika, wiersz AN3 w planie budowy suity.

Poza zakresem: MTTR (AN2, czeka na G8), hotfiksy (ShipScope ich nie odróżnia, jak w G7), księga wartości w DI AI
Registry (później), koszt modelu organizacji z bramki (pdi widzi tylko `cost_usd` przebiegów).

## Co wyszło przy wykonaniu

- **Krok 1 (2026-12-18):** `src/pdi/value.py` (`report`, `window`), testy `tests/test_value.py` (V-01–V-14) napisane
  przed kodem. Każda miara to `{"value", "basis"}`; bez danych `value` jest None, nigdy 0%.
- **M5 zmienione:** rundy poprawek zapisuje dziś tylko lokalny przebieg (`*.pr_loop.json` obok logu,
  `dispatch_local`), na serwer nie trafiają. Serwer zna z `run.finished` stan przeglądu PR (`review.status`, w tym
  `needs_human` po limicie rund) i werdykt przeglądu AI (`ai_verdict`). M5 to udział PR oddanych człowiekowi; liczba
  rund wróci, gdy tf zacznie ją wysyłać w zdarzeniu (osobny krok w kontrakcie).
- **M6:** tydzień zmiany to tydzień końca jej ostatniego zakończonego przebiegu (zmiana nie musi dojść do oceny
  skutku, by mieć koszt). Przebiegi bez `change` są sumowane osobno (`cost_without_change`).
- **M9 bez rollbacków:** ShipScope podaje rollbacki dziennie dla całego PROD, nie dla zmiany. Grupy porównują skutek
  (M4), PR oddane człowiekowi (M5) i medianę kosztu; grupa ma `enough`, gdy liczy co najmniej 5 zmian.
- **Krok 2 (2026-12-19):** pozycja `kind: value` w skrzynce (`Inbox.propose_value_baseline`, MCP
  `propose_value_baseline`), decyzja `kind: process`, `decision_type: value.baseline` z miarami jako dowodem
  (approve / reject w konsoli), plik `value/baseline-<data>.yaml` (`pdi.value_store`, tylko nowy plik) i odczyt
  ostatniego. Raport ma też `total`, te same miary dla całego okna: baseline porównuje się z nim. Najwyżej jedna otwarta
  pozycja i jeden baseline na dzień (na organizację albo projekt). Decyzja z polem `automation` jest odrzucana (DW2).
  Narzędzie MCP `value_report` (z ostatnim baseline'em) weszło już w tym kroku; w kroku 3 zostają strona `/value` i
  `pdi-stats`. Testy `tests/test_value_baseline.py` (V-15–V-25).
- **Krok 3 (2026-12-19):** strona **Value** (`/value`, `pdi.value_views`) w grupie Team menu, dla każdej roli:
  tabela miar z kolumnami ośmiu tygodni (nagłówek `W44` z pełnym tygodniem w `abbr`, żeby tabela zmieściła się na
  ekranie biurkowym), „8 weeks” i „Baseline”, podstawa pod każdą liczbą, pigułki stanu baseline'u i ShipScope, M1 per typ
  decyzji i M9 z „Too few data”. Filtr projektu w adresie (`?project=`), ta sama nazwa co w decyzjach. „Propose
  baseline” (`POST /value/baseline`, tylko role decydujące) tworzy pozycję w skrzynce i prowadzi na jej stronę bramki;
  przy otwartej pozycji strona pokazuje link do niej zamiast przycisku. `pdi-stats` ma sekcję „Wartość (AN3)” z
  `describe()` i ostatnim baseline'em (zegar ścienny, jak strażnik). Testy `tests/test_value_views.py` (V-26–V-31), wpis
  w `tests/test_stats.py` i strony `/value` (lokalnie i viewer w suicie) w teście przeglądarki z axe-core.
- **Krok 4 (2026-12-19, na żywo):** lokalny rejestr z 24 decyzjami z ośmiu tygodni (trzy typy, co trzecia przez
  automat, jedna zastąpiona decyzją człowieka, część w projekcie `billing`), prawdziwy `pdi-receiver` z podpisanymi
  zdarzeniami tf `run.started`/`run.finished` dla 12 zmian (co czwarta w dwóch repozytoriach, `cost_usd`, przegląd PR
  z `needs_human` i `ai_verdict`, jeden przebieg bez zmiany), oceny skutku i atrapa ShipScope (`/flow`, `/metrics`) z
  tokenem. Odbiornik przyjął wszystkie zdarzenia dopiero po sprawdzeniu kontraktu (wcześniej odrzucił
  `ai_verdict: approve` spoza `approved`/`needs_attention`/`rejected`). W przeglądarce: `/value` → Propose baseline →
  strona bramki → Approve → plik `value/baseline-<data>.yaml` dopiero po decyzji, dla organizacji i dla projektu;
  `pdi-stats` z ShipScope i bez niego. Poprawione po sprawdzeniu: nagłówek pozycji jest krótki („Zamrozić baseline
  wartości (2026-W43–2026-W50)?”), a liczby stoją na stronie bramki jako dowód (tabela miar okna bez kolumny Baseline
  i bez „current”, `value_views.evidence_html`) i nadal w dowodzie zapisanej decyzji (`value.evidence`); po dzisiejszym
  baseline'ie `/value` mówi „Today's baseline is frozen” zamiast przycisku, który nic by nie dał; nieustawiony ShipScope
  to stan „ShipScope not set”, a nie błąd „No data from ShipScope” (`pdi-stats`: „bez ShipScope (M7, M8): nie
  ustawiony”). Testy V-32, V-33. Uwaga: decyzja `value.baseline` sama liczy się w M1 jak każda decyzja człowieka.
- **Krok 4 na serwerze:** `dbqm45/pdi#342`, od `dbqm45/di-deploy#78` (pdi `sha-59d7b6e`, wpis w `suite.yaml`).
- **Krok 5 (2026-12-19):** README (ustawienia ShipScope dla M7 i M8, tabela miar na stronie bramki, jeden baseline na
  dzień), instrukcja użytkownika (kroki zamrażania z etykietami konsoli, stany ShipScope) i wiersz AN3 w
  [planie budowy suity](plan-budowy-suity.md). Zostaje działanie, nie kod: pierwszy baseline na serwerze przed
  pierwszym zespołem pilotażu (DW5) zamraża człowiek z rolą decydującą.
