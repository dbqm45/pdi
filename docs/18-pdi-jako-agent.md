# pdi jako agent — rozmowa z pdi jak z drugą osobą przy decyzji (wizja)

Data: 2026-12-12 · Status: **propozycja do dyskusji**; kierunek pamięci decyzji przyjęty w [dokumencie 19](19-pamiec-decyzji-suity.md) (DM1), pierwszy krok z §6 — strażnik założeń — zbudowany 2026-12-12 ([plan](plan-straznik-zalozen.md), [test v3](../eval/v3-straznik-zalozen/wyniki/raport.md)); reszta otwarta · Powiązane:
[operating model](16-operating-model.md), [tożsamość suity §2.6 (DI4)](17-tozsamosc-suity.md#26-agent-jako-podmiot-an1-dopisane-2026-11-23),
[decyzje tylko przyciskiem](plan-decyzje-tylko-przyciskiem.md), [plan automatyzacji](plan-automatyzacja-i-konsola.md),
[pierwotna wizja](01-wizja.md) (tryby Active Copilot i Continuous Guardian).

Miejsca oznaczone **[do decyzji]** wymagają odpowiedzi właściciela.

## 1. Pomysł

Dziś pdi obsługuje decyzje, które przychodzą z innych aplikacji suity (tf, ci_for_sdlc, ShipScope, DI Quality,
DI Channels): zapisuje je, pokazuje w skrzynce, pilnuje terminów i uruchamia następne fazy. Pomysł: niech pdi
stanie się **agentem AI, z którym rozmawia się tak jak z drugą osobą, która współdecyduje**. Powinien pamiętać,
mieć zdanie, sam się odzywać i prowadzić sprawy, a nie tylko odpowiadać na wywołania narzędzi.

## 2. Wniosek w skrócie

- **Warto.** pdi ma już prawie cały „mózg” takiego agenta (§3). Brakuje warstwy rozmowy i inicjatywy, więc koszt
  jest mniejszy, niż wygląda, a wartość jest dokładnie tą, którą obiecuje [propozycja wartości](11-propozycja-wartosci.md):
  strażnik podstaw decyzji z ochroną uwagi.
- **Agent jako uczestnik, nie jako decydent.** Pełnoprawny w rozmowie: pamięta, ma zdanie, przejmuje inicjatywę
  i prowadzi sprawy. Decyduje tylko tam, gdzie pozwala mu operating model i poziom autonomii typu decyzji.
  Zatwierdzenie zostaje jawnym aktem człowieka. To zgodne z DA1, DA2, DI4 i z planem „decyzje tylko przyciskiem”;
  pomysł w wersji „agent decyduje jak człowiek” cofnąłby te cztery ustalenia.
- **Rola docelowa:** bardziej szef sztabu z doskonałą pamięcią niż drugi decydent. W RACI agent to C i R
  (konsultowany, przygotowujący), a A dostaje tylko dla typów, którym człowiek świadomie oddał autonomię.
- **Pierwszy krok:** strażnik założeń (§6, krok 1), bo nie wymaga nowego kontraktu ani nowego kanału, a od razu
  daje dane o trafności agenta, potrzebne do każdej dalszej decyzji.

## 3. Co pdi już ma

| Co agent powinien umieć | Co już jest w pdi |
|---|---|
| Pamiętać, co i dlaczego zdecydowano | rejestr decyzji (`why`, opcje, `assumptions` z `load_bearing` i `invalidated_if`), `applies_to`, `find_decisions` |
| Wiedzieć, kto decyduje i do kiedy | operating model (N1, OM3), katalog usług i właścicieli (AN4), terminy i eskalacje (T7) |
| Zebrać zdanie zespołu | Ask team (T4), agenda Discuss with team (T5) |
| Słuchać rozmów | `/decisions-from`, `/problems-from`, DI Channels (Slack, `problem.reported`, `decision.recorded`) |
| Widzieć skutki | ocena skutku, graf śladu, prognoza zmiany (G3), wyniki z DI Quality |
| Stopniować samodzielność | poziomy autonomii DA1/DA2 i ich odpowiednik L0–L5 ([operating model §13](16-operating-model.md#13-poziomy-l0l5-a-poziomy-autonomii-an7)) |
| Być rozliczalnym podmiotem | konto agenta z właścicielem-człowiekiem, `kind: agent` w tokenie (DI4), wyłącznik (AN6) |

Dziś to są **narzędzia, które ktoś wywołuje**. Zmiana polega na tym, że pdi staje się **uczestnikiem z własną
inicjatywą**: ma pamięć, zdanie i powód, żeby się odezwać.

## 4. Jak mogłoby to wyglądać

### 4.1. Rozmowa jak ze współdecydującym

Człowiek pisze: „Chcę przesunąć flagę X na PROD do 100%”. Agent odpowiada tak, jak zrobiłby to doświadczony
kolega:

> W październiku przyjęliśmy DEC-41. Jej założenie nośne: ruch z X to mniej niż 5% i nie dotyczy klientów
> enterprise. Ostatni wynik z DI Quality (CHG-118, commit `a1b2c3`) pokazuje 12%. Czy to założenie nadal
> obowiązuje?
>
> Ta decyzja należy do Ani (`flag.stage_advance`). Ty jesteś jej zastępcą dopiero od jutra.
>
> Pytałem Tomka i Kasię (Ask team). Tomek się zgadza, Kasia chce porozmawiać na żywo, więc sprawa jest na agendzie.

Każde twierdzenie o przeszłości ma odnośnik (DEC, PRB, CHG, wynik testu), tak jak szkice z cytatami w A5.

### 4.2. Agent odzywa się sam, gdy ma powód

To tryb Continuous Guardian z [pierwotnej wizji](01-wizja.md), oparty na danych, które pdi już zbiera:

- **założenie decyzji przestało być prawdą:** nowe zdarzenie (DI Quality, ShipScope, metryka) spełnia
  `invalidated_if` przyjętej decyzji;
- **dwie decyzje sobie przeczą:** zmiana rusza obszar objęty `applies_to` decyzji, której autor zmiany nie
  sprawdził (przypadek z artykułu o ADR-ach: dwa poprawne PR-y razem odwracają decyzję);
- **decyzja zapadła w rozmowie, ale nikt jej nie zapisał:** wątek w Slacku albo transkrypcja spotkania zawiera
  ustalenie, którego nie ma w rejestrze;
- **decyzji mija `review_by`**, a warunki się zmieniły.

Zasada: agent odzywa się wtedy, gdy ma nową informację, która zmienia podstawę decyzji. Samo przypomnienie, że
coś czeka, to zadanie istniejących powiadomień (N5).

### 4.3. Agent kłóci się, a nie tylko przytakuje

Na prośbę albo przy decyzjach o dużej odwracalności (`reversibility: one_way`) agent gra adwokata diabła:

- podaje najmocniejszy argument za opcją, którą człowiek odrzuca;
- przypomina podobne decyzje z rejestru i ich ocenę skutku („ostatnio przy podobnej decyzji bez danych z testów
  skutek oceniono jako negatywny, DEC-27”);
- wskazuje założenia nośne bez dowodu.

To Decision Risk Radar z [dokumentu 3](03-decision-risk-radar.md), ale w formie rozmowy zamiast raportu.

### 4.4. Agent prowadzi sprawy

Agent pilnuje wątku decyzji przez kilka dni:

1. otwiera sprawę (z rozmowy, zdarzenia albo prośby człowieka);
2. ustala z operating modelu, kto decyduje, i z katalogu usług, kogo to dotyczy;
3. zbiera zdanie zespołu przez Ask team;
4. przed terminem przypomina decydentowi, a po terminie stosuje regułę eskalacji z operating modelu;
5. składa szkic decyzji z opcjami, założeniami, cytatami i zdaniami konsultowanych;
6. podaje szkic decydentowi do zatwierdzenia przyciskiem.

### 4.5. Gdzie się rozmawia

| Kanał | Rola | Stan dziś |
|---|---|---|
| Slack przez DI Channels | wątek z agentem przy każdej sprawie, główny kanał rozmowy | DI Channels przyjmuje zgłoszenia i decyzje z wątków |
| Claude (MCP) | rozmowa z kontekstem zmiany, dla osób pracujących w Claude | serwer MCP z `change_context`, `find_decisions` |
| konsola | zatwierdzenie, historia rozmowy przy pozycji skrzynki | przyciski skrzynki i triażu |
| spotkania (transkrypcje) | agent słucha i po spotkaniu proponuje zapis decyzji | `/decisions-from` na żądanie |

## 5. Granica: kto decyduje

27 listopada agent stracił możliwość zamykania spraw po samym „tak” w czacie
([plan](plan-decyzje-tylko-przyciskiem.md)). Typy chronione (DA2) nigdy nie schodzą poniżej poziomu 3, a agent
nie zatwierdza bramek ani decyzji poziomu 3 (DI4). Ta wizja tego nie zmienia:

| Agent może | Agent nie może |
|---|---|
| rozmawiać, pytać, przypominać, spierać się | zamknąć sprawy na podstawie zdania w rozmowie |
| zebrać zdania zespołu i złożyć szkic decyzji | zatwierdzić bramki ani decyzji poziomu 3 |
| sam otworzyć sprawę w skrzynce | zdecydować w typie chronionym |
| decydować w typach na poziomie 2 lub 1, gdy człowiek je tam przeniósł (DA2) | sam obniżyć poziomu autonomii typu |

Dlaczego zdanie w rozmowie nie może być zatwierdzeniem: z „no dobra, róbmy” agent nie odróżni decyzji od
myślenia na głos, a decyzja potrzebuje jednoznacznego podmiotu (`authority`) i chwili. Odpowiednikiem przycisku
w Slacku może być jawny przycisk w wiadomości z tożsamością z suity, ale nie samo zdanie.

**[do decyzji]** Czy przycisk zatwierdzenia w wątku Slacka (DI Channels, z tożsamością z suity) ma równą wagę jak
przycisk w konsoli?

## 6. Proponowana kolejność

1. **Strażnik założeń (Guardian).** Agent w tle porównuje `invalidated_if` przyjętych decyzji z nowymi
   zdarzeniami (DI Quality, ShipScope, metryki) i sam wystawia pozycję do skrzynki z powodem i odnośnikami.
   Kontrakt jest na to gotowy. Miara: odsetek takich pozycji, które człowiek uznał za trafne.
2. **Wątek z agentem w Slacku.** Dla każdej sprawy w skrzynce wątek w DI Channels, w którym agent pyta,
   przypomina i składa szkic; zatwierdzenie jest jawnym przyciskiem.
3. **Agent jako konsultowany w Ask team.** Jego zdanie (z uzasadnieniem i źródłami) jest ukryte tak samo jak zdania
   ludzi i odsłania się dopiero po zamknięciu pytania, żeby nie zakotwiczało zespołu. Daje dane o trafności rad
   agenta w porównaniu z ostateczną decyzją.
4. **Słuchanie spotkań i wątków w tle** (decyzje niezapisane), dopiero gdy reguły prywatności z §7 są przyjęte.
5. **Rozmowa o autonomii agenta** dla konkretnych typów decyzji według DA2, dopiero na danych z kroków 1 i 3.

## 7. Ryzyka

| Ryzyko | Na czym polega | Jak ograniczyć |
|---|---|---|
| **Autorytet pozorny** | agent, który mówi jak człowiek, brzmi pewniej, niż na to zasługuje | każde twierdzenie o przeszłości z odnośnikiem do DEC, PRB, CHG albo wyniku; „nie wiem” zamiast zgadywania; miara trafności z kroków 1 i 3 |
| **Szum** | agent, który odzywa się za często, zabija kanał „decydujesz” | inicjatywy agenta wliczone do czystości kanału w `pdi-stats` (próg 20%); odzywa się tylko przy nowej informacji (§4.2) |
| **Zakotwiczenie zespołu** | zdanie agenta przesuwa zdania ludzi, zanim je wyrażą | w Ask team zdanie agenta ukryte do zamknięcia pytania, jak zdania ludzi |
| **Rozmyta odpowiedzialność** | „agent tak doradził” staje się wymówką | agent jawnie w `consulted`; `authority` zawsze wskazuje człowieka albo poziom autonomii; konto agenta ma właściciela-człowieka (DI4) |
| **Prywatność rozmów** | agent słucha Slacka i spotkań i pamięta więcej, niż ludzie się spodziewają | jawna reguła, czego słucha (kanały z zaproszeniem agenta), co zapamiętuje (cytaty przy decyzjach, nie całe rozmowy) i komu to pokazuje; krok 4 dopiero po jej przyjęciu |
| **Pełzająca autonomia** | wygoda prowadzi do oddawania agentowi coraz więcej bez danych | obniżenie poziomu tylko decyzją człowieka i tylko po progu 95% (DA2); typy chronione bez zmian; wyłącznik (AN6) |
| **Koszt i opóźnienie** | rozmowa i praca w tle kosztują tokeny | budżet na organizację; strażnik działa na zdarzeniach, nie na ciągłym przeglądaniu rejestru |

## 8. Otwarte pytania

- **[do decyzji]** Czy agent ma jedną personę dla całej organizacji, czy po jednej na zespół lub produkt? DI4
  przewiduje konto na personę z właścicielem-człowiekiem.
- **[do decyzji]** Przycisk zatwierdzenia w Slacku (§5).
- **[do decyzji]** Reguły prywatności słuchania rozmów (§7) przed krokiem 4.
- Jak mierzyć trafność rad agenta: zgodność z ostateczną decyzją to słaba miara (agent może mieć rację, gdy
  człowiek się z nim nie zgodził). Lepsza: ocena skutku decyzji (F5) w porównaniu z tym, co agent radził.
