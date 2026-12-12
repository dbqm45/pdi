# pdi jako pamięć decyzji suity (Decision Memory)

Data: 2026-12-12 · Status: **kierunek przyjęty 2026-12-12 (DM1): pamięć decyzji, nie ogólna pamięć firmy**;
architektura i kroki to propozycja do dyskusji · Powiązane: [pdi jako agent](18-pdi-jako-agent.md),
[analiza konkurencji](10-analiza-konkurencji.md), [propozycja wartości](11-propozycja-wartosci.md),
[wyszukiwarka decyzji suity (D4)](plan-d4-wyszukiwanie-suity.md), [tożsamość suity](17-tozsamosc-suity.md).

Miejsca oznaczone **[do decyzji]** wymagają odpowiedzi właściciela.

## 1. Skąd ten dokument

Rozważany był szerszy pomysł: „AI Company Memory”, czyli agent, który pamięta wszystko z całej organizacji (Slack,
Teams, Jira, Confluence, Figma, GitHub, e-mail), łączy fakty i sam reaguje. Właściciel wybrał wersję zawężoną:
**pdi jest pamięcią decyzji, z której korzystają aplikacje suity, ludzie i zewnętrzni asystenci AI**. Ten dokument
opisuje, dlaczego, co z szerszego pomysłu przejmujemy i jak to mogłoby wyglądać.

## 2. Dlaczego zawężona wersja

**Ogólna pamięć firmy to kategoria, w której pdi przegra.** [Analiza konkurencji](10-analiza-konkurencji.md)
nazywa ogólnych asystentów (Glean, Atlassian Rovo, M365 Copilot, Notion Agents) najsilniejszym zamiennikiem. Mają
konektory do tych samych źródeł, uprawnienia ze źródeł i wyszukiwanie po całej firmie. Zbudowanie tego od zera przez
jedną osobę to wyścig nie do wygrania.

**Przewaga pdi leży gdzie indziej.** Ta sama analiza (U4): infrastruktura monitoringu staje się powszechna, a nadal
nikt nie wie, *co* monitorować i *kiedy* to istotne, bo to wymaga trwałego modelu decyzji. Ogólny asystent pamięta,
co ktoś napisał. pdi wie, że to była decyzja DEC-41, podjęta przez Anię na podstawie założenia o 5% ruchu, które
właśnie przestało być prawdą, i że od 2 grudnia zastępuje ją DEC-57.

**Mniejszy koszt zaufania.** Pamięć wszystkiego (rozmowy, e-maile, spotkania) każe ludziom przenosić rozmowy do
wiadomości prywatnych i w UE jest przede wszystkim pytaniem prawnym (RODO). Pamięć decyzji zapisuje cytat przy
decyzji, nie całą rozmowę, więc łatwo ją uzasadnić i obronić.

**Pdi nie musi konkurować z asystentami, może być ich źródłem.** Firma z Rovo albo Copilotem podłącza pdi przez MCP
i jej asystent wie, które ustalenia są obowiązującymi decyzjami. To łatwiej sprzedać niż „wymieńcie swojego
asystenta na nasz”.

## 3. Co przejmujemy z szerszego pomysłu

| Zasada | Jak to wygląda w pdi | Stan |
|---|---|---|
| Pamięć rozumie czas i status: propozycja ≠ decyzja, zastąpiona ≠ obowiązująca | `status: recorded` / `superseded`, `supersedes`, `superseded_by`, data i `authority` | jest w kontrakcie |
| Każda odpowiedź ze źródłem, datą i linkiem | cytaty przy szkicach (A5), `origin.url` i `source.url` (D4) | jest |
| Agent rozróżnia opinię, ustalenie i zatwierdzoną decyzję i nie zmienia statusu sam | szkice w skrzynce, zatwierdzenie przyciskiem, typy chronione (DA2, DI4) | jest |
| Ostrzeżenie o konflikcie z decyzją w miejscu pracy (Jira, PR) | `applies_to` + `find_decisions` z `paths`; komentarz w PR | zapytanie jest, komentarz w PR do zrobienia |
| „Ten pomysł już był i został odrzucony” | odrzucone opcje decyzji (`options[].chosen: false`) z uzasadnieniem; `plan_choice` dla planów tf | częściowo |
| Agent mówi „nie wiem” | brak decyzji w rejestrze to odpowiedź „nie ma zapisanej decyzji”, nie zgadywanie | do zapisania w instrukcji agenta |
| Jeden mózg, wiele punktów dostępu | jeden rejestr na organizację; MCP, Slack, PR, konsola | MCP i konsola są |

## 4. Czego świadomie nie robimy

- **Nie pamiętamy wszystkiego.** Żadnego indeksowania całych kanałów, skrzynek pocztowych ani wszystkich spotkań.
  Agent czyta źródło po to, żeby znaleźć decyzję albo jej podstawę, i zapisuje tylko cytat przy decyzji lub
  zgłoszeniu.
- **Nie rozpoznajemy ośmiu osobnych typów pamięci.** Wymagania, ograniczenia i umowy to części decyzji
  (`assumptions`, `consequences`, ograniczenia jako warunki decyzji), własność to katalog usług (AN4), historia to
  łańcuch `supersedes`. Jeden model zamiast ośmiu.
- **Nie odpowiadamy na pytania o całą wiedzę organizacji** (luki w dokumentacji, powtarzające się problemy w ogóle).
  To robota ogólnych asystentów. pdi może im dostarczyć decyzje jako źródło.
- **Nie budujemy nowego stosu.** Bez Kafki, Neo4j i Temporala: zostaje stos z DA4 (Postgres, jeden host). Graf
  powiązań w Postgresie, tak jak dziś graf śladu; wyszukiwanie semantyczne, jeśli okaże się potrzebne, w pgvector.
  Model: Claude, jak w całej suicie.

## 5. Jak to mogłoby wyglądać

### 5.1. Warstwy

| Warstwa | W pdi |
|---|---|
| **Wejście** | zdarzenia kontraktu z aplikacji suity (już są: tf, ci_for_sdlc, ShipScope, DI Quality, DI Channels) + konektory tylko tam, gdzie zapadają decyzje: Slack (DI Channels), GitHub (PR i review), Jira i Confluence (ADR-y, komentarze z ustaleniami) |
| **Pamięć** | rejestr decyzji: ustalenie, uzasadnienie, opcje (także odrzucone), założenia z `invalidated_if`, `applies_to`, status i historia zastąpień, `authority`, `consulted`, cytaty ze źródeł |
| **Powiązania** | graf śladu PRB → DEC → CHG → PR → wydanie; `applies_to` (ścieżki i komponenty); katalog usług (właściciele, zależności) |
| **Inicjatywa** | strażnik założeń ([dokument 18](18-pdi-jako-agent.md) §6, krok 1); konflikt zmiany z decyzją przez `applies_to`; ponowna propozycja odrzuconej opcji |
| **Dostęp** | MCP dla każdego agenta (Claude, Rovo, Copilot i inne), Slack (DI Channels), komentarz w PR, konsola |

### 5.2. Przykłady

**Konflikt w Pull Requeście.** PR zmienia pliki w `services/auth/**`. pdi znajduje decyzję z pasującym `applies_to`
i komentuje:

> Ta zmiana dotyka obszaru objętego DEC-41 (12 listopada, zatwierdził: Ania): zostajemy przy obecnym mechanizmie
> autoryzacji ze względu na kompatybilność z integracjami. Źródła: [DEC-41], [wątek w Slacku], [PROJ-1234].
> Czy ten PR oznacza ponowne otwarcie tej decyzji? Jeśli tak, zgłoś to w skrzynce pdi.

**Odrzucony pomysł wraca.** Ktoś w wątku Slacka z agentem proponuje rozwiązanie, które było opcją odrzuconą w
DEC-27. Agent podaje: kiedy, kto zdecydował, z jakiego powodu i czy założenia tamtej decyzji nadal obowiązują. Jeśli
nie obowiązują, to jest powód, żeby wrócić do tematu, a nie powód, żeby odmówić.

**Zewnętrzny asystent pyta pdi.** Pracownik pyta Rovo: „dlaczego mamy dwa mechanizmy logowania?”. Rovo wywołuje
`find_decisions` w pdi przez MCP i odpowiada historią: DEC-41 (zastąpiona), DEC-57 (obowiązuje), z linkami.

**Historia decyzji w czasie.** Odpowiedź zawsze pokazuje stan aktualny i łańcuch:

> Autoryzacja — stan aktualny: migracja do OAuth (DEC-57, 2 grudnia, zatwierdzona). Wcześniej: DEC-41
> (12 listopada) — pozostajemy przy obecnym mechanizmie; zastąpiona przez DEC-57. Między nimi: propozycja z
> 25 listopada (nie decyzja).

## 6. Proponowana kolejność

1. **Decision Intelligence na tym, co jest.** Odpowiedzi `find_decisions` zawsze ze stanem aktualnym i łańcuchem
   zastąpień; instrukcja serwera MCP: „nie wiem” przy braku decyzji, rozróżnienie decyzji, szkicu i propozycji.
   W dużej części już zrobione (D4, `applies_to`).
2. **Strażnik założeń** (dokument 18, krok 1).
3. **Komentarz w PR przy konflikcie z `applies_to`.** Przez aplikację GitHub produktu (DS4, DS4a), tylko odczyt
   plików PR i jeden komentarz; bez blokowania merge'a na start.
4. **pdi jako źródło dla zewnętrznych asystentów.** Zdalny serwer MCP ([plan](plan-mcp-zdalny.md)) z tokenem
   organizacji i uprawnieniami osoby; opis dla administratorów Rovo i Copilota, jak podłączyć pdi.
5. **Konektory do miejsc, gdzie zapadają decyzje:** Jira i Confluence (ADR-y, komentarze z ustaleniami), z
   szkicem decyzji z cytatem w skrzynce, jak `/decisions-from` dla Slacka.

## 7. Wymagania SaaS

Suita jest pomyślana jako SaaS dla wielu organizacji (organizacje w Keycloak, DI1; pakiety; wzorzec RLS z ShipScope,
DA4). Dla pamięci decyzji to oznacza:

- **pełną izolację organizacji**, także w indeksie wyszukiwania (RLS na wektorach, nie tylko na tabelach);
- **uprawnienia ze źródła:** cytat z prywatnego kanału albo repozytorium widzi tylko ktoś, kto ma do niego dostęp;
  przy odpowiedzi przez MCP dla zewnętrznego asystenta liczą się uprawnienia osoby, nie asystenta;
- **retencję i usuwanie na żądanie** dla każdej organizacji, także cytatów w decyzjach;
- **odrębność danych klienta od trenowania modeli:** dane organizacji nie trafiają do trenowania.

## 8. Ryzyka

| Ryzyko | Na czym polega | Jak ograniczyć |
|---|---|---|
| **Pusta pamięć** | wartość zależy od tego, czy decyzje są zapisywane; bez nich agent nic nie wie | szkice z rozmów (A5, `/decisions-from`), decyzje z bramek i zdarzeń suity zapisują się same; miara: odsetek decyzji ze źródła automatycznego |
| **Nieaktualne decyzje podane jako obowiązujące** | ktoś zmienił ustalenie, ale nie zapisał nowej decyzji | `review_by`, strażnik założeń, wykrywanie niezapisanych decyzji w rozmowach; odpowiedź zawsze z datą |
| **Fałszywe alarmy w PR** | `applies_to` za szerokie, komentarze przy każdym PR | komentarz tylko przy decyzjach z `applies_to` po ścieżkach; miara trafności alarmów; bez blokowania merge'a |
| **Wyciek przez zewnętrznego asystenta** | Rovo albo Copilot pokazuje decyzję osobie bez dostępu | MCP z tokenem osoby, nie asystenta; filtrowanie po uprawnieniach przed zwróceniem wyniku |
| **Dostawcy ogólnych asystentów dodają model decyzji** | Rovo albo Glean dorabia rejestr decyzji | przewaga w kontrakcie wspólnym dla suity (bramki, zmiany, wydania, ocena skutku), nie w samym rejestrze; obserwować przy przeglądzie konkurencji |

## 9. Otwarte pytania

- **[do decyzji]** Który zewnętrzny asystent jest pierwszy do sprawdzenia (Rovo, M365 Copilot, Glean)? Od tego
  zależy, który konektor i który opis podłączenia powstaną najpierw.
- **[do decyzji]** Czy komentarz w PR ma kiedyś blokować merge (wymagany check), czy zawsze tylko ostrzegać?
- **[do decyzji]** Jira i Confluence czy Teams jako drugi kanał po Slacku?
- Czy wyszukiwanie semantyczne (pgvector) jest potrzebne, czy wystarczy obecne wyszukiwanie po polach z D4?
  Sprawdzić na zapytaniach z walidacji na sobie, zanim powstanie indeks.
