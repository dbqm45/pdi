# AN15: edycja inwentarza AI w konsoli (tylko admin): plan

Stan: 2026-12-19, plan przyjęty (`dbqm45/pdi#345`); tego samego dnia zrobione kroki 1 (reguły zapisu w
`pdi.ai_inventory`, `dbqm45/pdi#346`), 2 (formularz i zakładka Changes w konsoli, `dbqm45/pdi#347`, na serwerze od
`dbqm45/di-deploy#79`) i 3 (dokumentacja). Krok 4 zrobiony 2026-12-26: admin wpisał na serwerze według
karty sprawdzonej w kodzie 2026-12-25 (niżej) cztery systemy, `di-definition-assist`, `di-channels-assist`,
`qa-assist` i `pdi-second-review`; `tf-phase-agents` czeka na agentów person w DI Identity (konfiguracja
Sprintdecka, DO1). Źródło: decyzja DO4 w
[`decyzje.md`](decyzje.md) („inwentarz AI zmienia w konsoli tylko admin organizacji w DI Decision; pozostałe role
czytają”) i wiersz AN15 w [`plan-budowy-suity.md`](plan-budowy-suity.md) §3c.

## Po co

Dziś inwentarz (`ai-inventory.yaml` w rejestrze, `pdi.ai_inventory`) zmienia tylko ktoś, kto ma dostęp do plików
rejestru na serwerze, a konsola (`/ai`) go tylko pokazuje. Żeby inwentarz był prowadzony, a nie zakładany raz,
admin organizacji musi móc dodać system, zmienić etap, właściciela i klasę ryzyka tam, gdzie już go ogląda. Nikt
inny tego nie robi: inwentarz to rejestr zgodności (Akt o AI), nie praca zespołu.

## Decyzje (proponowane w tym kroku; do zmiany przez właściciela)

1. **Kto:** tylko osoba z rolą `admin` w DI Decision, zalogowana przez suitę (`viewer.admin`). Editor i viewer widzą
   stronę jak dziś, bez przycisków. Agent nie ma do tego narzędzia (ani MCP, ani odbiornika): system AI nie wpisuje się
   sam (DI4). Bez suity (konsola na tokenie) edycji nie ma; zostaje plik i `pdi-records inventory check`.
2. **Gdzie:** na `/ai`, zakładka Inventory: „Add AI system” nad tabelą i „Edit” przy wierszu. Edycja to osobna strona
   `/ai/systems/<id>` (i `/ai/systems/new`) z jednym formularzem. Zakładka „Changes” z historią zmian (kto, kiedy, co)
   jest widoczna dla każdej roli, jak dziennik decyzji.
3. **Formularz według wpisu `ai-system` kontraktu 0.40.1:** identyfikator (tylko przy dodaniu; potem stały, bo
   wskazuje go dziennik agentów), nazwa, opis, rodzaj, wersja, `agent_id` (wymagany dla rodzaju `agent`), etap,
   właściciel i zastępca (wybór z osób organizacji, które konsola zna; zapisuje się nazwa i `sub`, nigdy e-mail),
   gdzie działa (aplikacje, usługi z katalogu usług, repozytoria; lista w polu tekstowym, po jednej w linii), modele,
   ryzyko (klasa, rola dostawca/wdrażający, uzasadnienie, data oceny, termin przeglądu, decyzja), klasy danych i notka,
   DPIA (odnośnik i termin), powiązane decyzje. Pole `sources` (lista źródeł wiedzy z sumami SHA-256) formularz pokazuje
   i zostawia bez zmian; zmienia się je w pliku, jak dotąd.
4. **Reguły ponad schematem, w formularzu:** zmiana klasy ryzyka wymaga uzasadnienia (`risk.basis`), a data oceny
   ustawia się na dziś, gdy admin jej nie poda; system w pilotażu albo na produkcji nie zapisze się bez klasy (to już
   pilnuje schemat; formularz mówi to po ludzku przy polu). Klasa `high` pokazuje przypomnienie o DPIA, ale go nie
   wymusza (wymóg DPIA zależy od danych, nie od samej klasy).
5. **Bez usuwania:** system, którego już nie ma, dostaje etap `retired` („Retire” w formularzu). Wpis zostaje, bo
   wskazują go wpisy dziennika agentów i decyzje. Usunąć wpis można tylko w pliku.
6. **Zapis jak w operating modelu** (`operating_model.save`): całość sprawdzona przez `ai_inventory.problems` (schemat
   i odwołania do katalogu usług) przed zapisem; `base` = `updated_at`, które admin widział, więc dwie równoległe
   edycje kończą się 409 „inwentarz zmienił się, przeładuj”; nowe `updated_at`; zapis atomowy; wpis w
   `ai-inventory-history.jsonl` (kto, kiedy, co, plik przed i po) i commit rejestru, gdy rejestr jest repozytorium git.
   Zły plik na dysku konsola pokazuje z błędem i go nie nadpisuje (poprawia się ręcznie, `inventory check` mówi co).
   Plik spod `PDI_AI_INVENTORY` jest tylko do odczytu (jak `PDI_OPERATING_MODEL`).
7. **Pierwszy inwentarz:** bez pliku admin widzi „Add AI system”; pierwszy zapis tworzy plik z organizacją z
   `PDI_SUITE_ORGANIZATION`.
8. **Zabezpieczenia jak przy innych zapisach konsoli:** POST tylko `application/x-www-form-urlencoded`, `Origin`
   albo `Referer` tej konsoli, sesja suity, rola sprawdzana na serwerze (403 dla editor i viewer, nie tylko ukryty
   przycisk); wartości na stronie wyłącznie przez escape; bez stylu w atrybutach (CSP `style-src 'self'`).

## Kroki

1. **Reguły zapisu** w `pdi.ai_inventory`: `with_system()` (dodanie albo zamiana wpisu, identyfikator stały),
   `save()` z konfliktem i historią, `editable()`, `history()`; testy jednostkowe (konflikt, zły plik, plik spoza
   rejestru, odwołanie do usługi spoza katalogu, commit).
2. **Konsola:** strony formularza, trasy POST, zakładka Changes, przyciski tylko dla admina; testy konsoli (403 dla
   editor i viewer, brak Origin, błąd walidacji wraca z wpisanymi wartościami, escape) i sprawdzenie strony formularza
   w przeglądarce z axe-core.
3. **Dokumentacja** (README, `instrukcja-uzytkownika.md`, wiersz AN15), wdrożenie przez di-deploy (`PDI_TAG`) i wpis
   w `suite.yaml`.
4. **Pierwszy prawdziwy inwentarz** wpisuje admin na serwerze (zrobione 2026-12-26, bez `tf-phase-agents`). Punkt
   wyjścia: systemy AI samej suity, które już działają albo są przygotowane (klasę ryzyka i dane ocenia admin;
   propozycja poniżej to tylko hipoteza):

| Identyfikator (propozycja) | Rodzaj | Gdzie | Etap | Uwagi do oceny |
| --- | --- | --- | --- | --- |
| `di-definition-assist` | feature | aplikacja DI Definition | production | recenzent specyfikacji i przegląd adversarial, propozycje pytań refinementowych; dane z Jira, Confluence i Figmy po redakcji danych osobowych |
| `di-channels-assist` | feature | aplikacja DI Channels | production | sugestie i podsumowania wątków; dane z rozmów zespołu |
| `qa-assist` | feature | `qa scenario draft --assist` (DI Quality) | pilot | szkic scenariuszy z kryteriów akceptacji |
| `pdi-second-review` | feature | DI Decision, `second_review.py` w tf | pilot | drugi przegląd zmian przed bramką |
| `tf-phase-agents` | agent | fabryka tf, fazy `sdlc-phase.yml` | planned | wymaga `agent_id` agenta z DI Identity; ruszy po konfiguracji Sprintdecka (DO1) |

   Wszystkie to narzędzia pracy zespołu wytwórczego, bez decyzji o ludziach (poza załącznikiem III), więc
   najpewniej `minimal`, rola `deployer`, dane `internal`; DI Channels może mieć dane osobowe z rozmów.

### Karta do wpisania (sprawdzone w kodzie 2026-12-25)

Fakty z `main` repozytoriów tego dnia; pola, które są oceną admina (właściciel, klasa ryzyka, rola, uzasadnienie,
data oceny), są tylko propozycją. Pola formularza nazwane jak w konsoli (`/ai` → **Add AI system**). Dwie zmiany
względem hipotezy wyżej:
- `qa-assist` i `pdi-second-review` nie działają jeszcze na żywych danych, więc etap to `planned`, a nie `pilot`:
  - nikt nie uruchamia `qa scenario draft --assist`; CI Sprintdecka robi `qa` bez niego;
  - `sdlc-phase.yml`, w którym biegnie drugi przegląd, nie jest zainstalowany w żadnym repozytorium (DO1).
- DI Channels wysyła do modelu identyfikatory osób ze Slacka i tekst rozmów bez maskowania, a DI Definition maskuje
  tylko adresy e-mail, sekrety i numery kart (imiona w treści Jiry i Confluence przechodzą). Oba mają więc w
  **Data** także `personal data`.

Wspólne dla pięciu (propozycja): **Role** `provider` (organizacja `di` sama zbudowała te systemy; firma pilotażowa
wpisze u siebie `deployer`), **Risk class** `minimal` z uzasadnieniem „narzędzie pracy zespołu wytwórczego, bez
decyzji o osobach; poza załącznikiem III i art. 50”, **Assessed on** dzień wpisu, **Review by** za rok albo przy
pierwszej firmie pilotażowej. **Owner** i **Deputy**: osoby z listy (wybiera admin).

1. `di-definition-assist`
   - **Name** „DI Definition: AI review”; **Kind** `feature`; **Stage** `production`; **Version** `0.5.4`.
   - **Description** „Spec review, adversarial review and answers to open questions in one call; refinement
     questions in a second. Runs only on items someone asks for (AI review button).”
   - **Applications** `di-definition`; **Repositories** `dbqm45/ci_for_sdlc`.
   - **Models** domyślny i szybki model połączenia organizacji (w `di`: `claude-opus-5-5` przez gateway organizacji);
     bez połączenia `claude-opus-5-5` u własnego dostawcy przestrzeni (`packages/core/src/ai/providers.ts`).
   - **Data** `internal`, `personal data`; **Note** „Jira items, Confluence pages, Figma text layers, code docs and
     human decisions, cut to 6000 characters per source; e-mail addresses, secrets and card numbers masked
     (`redactPersonalData`), names in the text are not.”
2. `di-channels-assist`
   - **Name** „DI Channels: suggestions and thread summaries”; **Kind** `feature`; **Stage** `production`;
     **Version** `0.1.25`.
   - **Description** „Suggests a problem or a decision for messages in watched channels (none by default) and
     summarizes a thread on the Summarize thread shortcut.”
   - **Applications** `di-channels`; **Repositories** `dbqm45/di-channels`.
   - **Models** szybki model połączenia organizacji, a bez niego domyślny; bez połączenia `claude-haiku-5-5`
     (`src/config.ts`).
   - **Data** `internal`, `personal data`; **Note** „Slack message text, and for a thread its root and newest
     messages with the sender's Slack user ID; not masked.”
3. `qa-assist`
   - **Name** „DI Quality: scenario draft assist”; **Kind** `feature`; **Stage** `planned`; **Version** `0.3.0` (qa).
   - **Description** „qa scenario draft --assist drafts test scenarios from a story's acceptance criteria. Opt-in:
     the --assist flag and the assist extra.”
   - **Applications** `di-quality`; **Repositories** `dbqm45/qa-platform`.
   - **Models** domyślny model gatewaya organizacji (DI Quality, `GET /api/v1/model`); bez niego `claude-opus-5-5`
     albo `QA_ASSIST_MODEL`.
   - **Data** `internal`; **Note** „Story key, title and acceptance criteria from DI Definition, qa's step dictionary
     and an optional page map; not masked. Runs on a developer's machine or in CI.”
4. `pdi-second-review`
   - **Name** „DI Decision: second review”; **Kind** `feature`; **Stage** `planned`.
   - **Description** „A second model reviews the requirements or architecture artifact before the gate, and checks
     PR reviewer comments against the PR. Runs in sdlc-phase.yml, which no repository has yet.”
   - **Applications** `di-decision`; **Repositories** `dbqm45/tf`, `dbqm45/pdi`.
   - **Models** model gatewaya organizacji przez `GET /model` odbiornika pdi; potem `PDI_SECOND_MODEL`; na końcu
     `claude-sonnet-5-5` (`second_review.py`).
   - **Data** `internal`; **Note** „The phase artifact with intent.md and requirements.md, the change's decisions,
     PR comments and content; not masked.”
5. `tf-phase-agents`
   - **Name** „DI Agent Factory: phase agents”; **Kind** `agent`; **Stage** `planned`.
   - **Description** „Claude Code agents (maja, ewa, tomasz, natalia, tf-task) run a change's phases in
     sdlc-phase.yml; a human approves each gate in DI Decision.”
   - **Repositories** `dbqm45/tf` (i repozytorium produktu, w którym zostanie zainstalowany, DO1: Sprintdeck).
   - **Models** `sonnet` (poziom `std` person, `core/factory/config.yaml`) z kluczem repozytorium, bez gatewaya
     organizacji.
   - **Data** `internal`, `confidential`; **Note** „The product repository checkout, the change log, decisions and
     the problem report from DI Decision.”
   - Formularz wymaga dla `agent` w polu **Agent id** identyfikatora agenta z DI Identity. Agenci person powstają dopiero
     przy konfiguracji Sprintdecka (DO1); do tego czasu ten wpis czeka albo idzie jako `feature` z notatką.

## Czego nie robi

- Nie zmienia kontraktu (wpis `ai-system` 0.40.1 wystarcza) ani dziennika agentów.
- Nie przenosi inwentarza do DI Identity ani DI AI Registry (R1 planu programu go przejmie, gdy powstanie).
- Nie wprowadza uprawnień agentów do systemów (to AN16, po AN8, decyzja DO5).
