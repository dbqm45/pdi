# Ocena pokrycia siedmiu obszarów gotowości na AI z punktu widzenia suity (2026-12-15)

Data: 2026-12-15 · Status: **ocena** (nie decyzja) · Wejście: sekcja „Szczegóły techniczne: które aplikacje co
pokrywają i co dorobić (dla CTO)” artefaktu „Strategia AI 2027–2029” (wersja 0.2, listopad 2026), oparta na przeglądzie
repozytoriów z 2026-11-08 · Braki trafiły do [`plan-budowy-suity.md`](plan-budowy-suity.md) §8.4.

**Jak sprawdzone.** Gałęzie `main` repozytoriów suity z 2026-12-15: kod, schematy kontraktu, dokumenty i plany
([`plan-program-ai-wg-aplikacji.md`](plan-program-ai-wg-aplikacji.md), [`plan-budowy-suity.md`](plan-budowy-suity.md),
[`16-operating-model.md`](16-operating-model.md), plany w tf). Nic nie było uruchamiane; ustawienia repozytoriów
(ochrona gałęzi, wymagane checki) nie były sprawdzane. Procenty to ocena wstępna, nie pomiar. Linia EV i CPMS są
poza zakresem (§3).

Nazwy: DI Agent Factory (tf), DI Decision (pdi), DI Definition (ci_for_sdlc), DI Release (evdt-service-shipscope),
DI Release Control (evdt-shipscope-flags), DI Quality (qa-platform i di-quality), DI Identity, DI Channels,
kontrakt suity (di-contract).

## 1. Siedem obszarów

### 01 · Repository standards · ~75%

**Pokrywają**
- DI Agent Factory: generowane instrukcje dla agentów, `docs/project/` z dziennikiem i lekcjami, `readiness_check`,
  `instructions_lint`, wzorce karty modelu i kontraktu danych (`ai-mlops`, `data-engineering`).
- Każda aplikacja suity ma CLAUDE.md z regułami (commity, wersje, bezpieczeństwo, testy).
- di-service-template: szablon usługi z regułami, które usługi dziedziczą.
- Kontrakt suity: każda zmiana schematu z wersją i wpisem w historii, skrypty sprawdzające w CI.

**Brakuje**
- Jednego polecenia „standard repo”: sprawdziany fabryki działają osobno, wspólne `tf standard` odłożone 2026-11-19.
- Fabryki w samej suicie: DI Decision jej nie ma, DI Definition ma 99 skilli skopiowanych lokalnie.
- Jednego języka instrukcji: CLAUDE.md DI Definition, DI Channels, DI Identity i szablonu usługi są po polsku,
  pozostałych aplikacji po angielsku.

**Dorobić:** jedno polecenie standardu jako check w CI aplikacji suity; fabryka w DI Decision; DI Definition na
pakietach fabryki; decyzja o języku instrukcji (D-P6).

### 02 · Engineering quality · ~80% kod · ~40% modele

**Pokrywają**
- DI Agent Factory: `tdd_guard`, `quality_gate`, `eval_gate.py` (bramka ewaluacji modelu), przegląd AI w PR (status
  `ai-review/verdict`).
- DI Quality: scenariusze z kryteriów akceptacji, pokrycie kryteriów w usłudze, zestaw wzorcowy dla funkcji AI
  (`evals/assist/` w qa-platform: 24 historyjki, progi, wyrocznia i pusta odpowiedź w CI).
- DI Definition: zestaw ewaluacyjny recenzenta specyfikacji, w tym przypadek z wstrzykniętym fałszywym źródłem.
- DI Decision: `targets` z progami jako warunek bramki B5 (P4).
- CI aplikacji suity: testy jednostkowe i e2e, axe-core i CSP w przeglądarce, automatyczne wydania, akcje przypięte
  do SHA; DI Release: kwartalny test odtworzenia bazy.

**Brakuje**
- Wspólnego formatu wyniku ewaluacji: kontrakt nie ma `eval-result`; DI Quality, DI Definition i fabryka zapisują
  wyniki każda po swojemu.
- Pierwszego płatnego przebiegu zestawu `--assist` (do tego czasu funkcja nie jest włączana domyślnie).
- Potwierdzenia, że przegląd AI i bramka ewaluacji są wymaganymi checkami w produktach (ustawienie repozytoriów,
  niesprawdzone).

**Dorobić:** `eval-result` w kontrakcie i DI Quality jako miejsce wyników ewaluacji obok wyników testów; wymagane
checki w ochronie gałęzi.

### 03 · AI security & guardrails · ~60%

**Pokrywają**
- DI Agent Factory: hooki (sekrety, polecenia, izolacja kontekstu), `model_guard` blokujący model spoza listy.
- DI Decision: kontener fazy z kontrolowanym wyjściem do sieci (DZ9), osobna aplikacja GitHub dla agentów (DZ10),
  wyłącznik wszystkich agentów organizacji honorowany przez fabrykę przy starcie i w trakcie fazy (AN6),
  [procedura incydentu AI](procedura-incydentu-ai.md) (AN5).
- DI Identity: agent jako podmiot z właścicielem-człowiekiem, nigdy z rolą `admin` (ADR 17, DI4); wyłączenie
  wszystkich agentów w Keycloak.
- DI Release i DI Release Control: RLS per najemca, sealed-box, `safeFetch` (SSRF), audyt ustawień z autorem z sesji,
  break-glass, OIDC.
- DI Definition i DI Channels: tekst z Jiry, Confluence i Slacka oznaczony jako dane w promptach.

**Brakuje**
- Centralnego dziennika działań agentów: kontrakt nie ma `agent-audit-event`, dzienniki fabryki są lokalne.
- Ustalonej roli DI Model Gateway po decyzji z 2026-12-01 (suita nie daje dostępu do modeli i za nie nie płaci;
  brama byłaby polityką i logiem).
- Uprawnień agentów na poziomie organizacji (read / propose / execute); są tylko per repozytorium.
- Sandboxu dla agentów operacyjnych na danych produkcyjnych.

**Dorobić:** `agent-audit-event` w kontrakcie i eksport z fabryki do DI Decision przed DI AI Registry; decyzja o
DI Model Gateway; macierz uprawnień agentów w DI Identity.

### 04 · AI governance · ~50%

**Pokrywają**
- DI Decision: rejestr decyzji, bramki B1–B5, poziomy autonomii, typy chronione, pas governance blokujący B5 (DZ8),
  graf śladu zgłoszenie → PROD, ocena skutku.
- DI Release Control: dziennik zmian flag z autorem i retencją.
- DI Agent Factory: skille o źródłach, prywatności i przepisach.
- Kontrakt suity: wersjonowane schematy wymiany danych.

**Brakuje**
- Inwentarza systemów AI z klasą ryzyka wg Aktu o AI: nie ma DI AI Registry ani schematu `ai-system`.
- Polityki danych dla modeli (co wolno wysłać).
- DPIA jako artefaktu fazy.
- Bramki `operational-ai` (operating model ją wyłącza).

**Dorobić:** `ai-system` w kontrakcie i inwentarz jako plik w DI Decision (usługa DI AI Registry później); szablon
klasyfikacji wg Aktu o AI w fabryce; DPIA jako artefakt fazy wymagań.

### 05 · AI tooling · ~70%

**Pokrywają**
- DI Agent Factory: `models_approved`, pakiety instalowane także z innych repozytoriów, router modeli w granicach
  listy.
- MCP: DI Release (tylko odczyt), DI Decision, DI Definition.
- DI Channels: Slack z pytaniami, „czeka na Ciebie” i właścicielami z katalogu usług.
- Przełącznik aplikacji suity przez DI Identity i wspólny wygląd z kontraktu suity we wszystkich aplikacjach.
- DI Quality: CLI `qa` z draftem scenariuszy i `--assist`.

**Brakuje**
- Kanału dla ludzi spoza wytwarzania: DI Assistant bez repozytorium; DI Channels tylko Slack, bez Teams.
- Podglądu pracy fabryki w suicie: etap 1 z 2026-12-01 (`tf login`, przebiegi w suicie) jest planem.

**Dorobić:** etap 1 fabryki w suicie; DI Assistant jako akcja w DI Channels (CH4), nie osobny bot; druga platforma
kanałów (CH5).

### 06 · Operating model · ~65%

**Pokrywają**
- DI Decision: operating model przyjęty (OM1–OM3: role, terminy bramek, stan „wstrzymana”, eskalacja), mapowanie
  autonomii L0–L5 na poziomy decyzji, tablica „Now”.
- DI Agent Factory: cykl wytwarzania i retrospektywy agentów.
- Sprintdeck: głosowanie ryzyka zamiast szacowania wysiłku.
- DI Release: linie wydań R1…Rn i „czy funkcja jest u użytkowników”.

**Brakuje**
- Wariantu dla wielu osób (dziś jeden zatwierdzający, bez zastępcy).
- Polityki „jaka zmiana, jakie bramki” (DV2 część 2).
- Właściciela decyzji AI w operacjach i cyklu życia modelu (shadow → asystent → autonomia → wycofanie) powiązanego
  z poziomami autonomii.
- Flagi `ai-feature` z etapami w DI Release Control.

**Dorobić:** operating model dla zespołu (N1); flaga `ai-feature` z przejściem na PROD jako pozycją w skrzynce
DI Decision; cykl życia modelu w fabryce.

### 07 · Metrics & continuous improvement · ~55%

**Pokrywają**
- DI Release: 3 z 4 metryk DORA, czas przepływu, Insights, CSV dla `control_band.py`.
- DI Decision: licznik akceptacji szkiców (DA2/A3), bramki zatwierdzane bez uwag (DV1), koszt fazy (`cost_usd`).
- DI Definition: koszt wywołań AI z limitem na przestrzeń.
- DI Quality: historia przebiegów testów i pokrycie kryteriów.

**Brakuje**
- Change failure rate i MTTR (AN2; czeka na G8 od 2026-10-27).
- Jednego widoku koszt i efekt z punktem odniesienia przed pilotażem (AN3).
- Adopcji agentów.
- AN8–AN10: zatwierdzanie bez czytania, przegląd przebiegów, które poszły źle, pytania, których agent nie zadał.
- Metryk modeli w produkcji.

**Dorobić:** zdarzenie incydentu w kontrakcie i źródło przez webhook; widok AN3 w DI Decision; AN8 z czasów bramek,
które DI Decision już zapisuje.

### Trzy rzeczy na najbliższe 6 tygodni

1. Inwentarz systemów AI z klasą wg Aktu o AI jako schemat w kontrakcie (04): warunek pilotaży na żywych danych.
2. Dziennik działań agentów (`agent-audit-event`) z eksportem z fabryki (03, 07) i decyzja o roli DI Model Gateway.
3. Punkt odniesienia AN3 przed pierwszym zespołem pilotażu i decyzja G8 o narzędziu incydentów (07).

Operating model, który był w trójce z 8 XI, jest przyjęty.

## 2. Co zamknięto po 2026-11-08 (w artefakcie wciąż jako brak)

- Lista zatwierdzonych modeli: `models_approved` w fabryce i hook `model_guard`.
- Bramka ewaluacji: `eval_gate.py` w fabryce; w DI Quality pierwszy zestaw wzorcowy dla funkcji AI.
- Przegląd AI w PR: status `ai-review/verdict` (wymagany ustawia się w ochronie gałęzi).
- Operating model: OM1–OM3 z eskalacją i schematem w kontrakcie (wariant z jednym zatwierdzającym).
- Tożsamość agenta w DI Identity (AN1), wyłącznik wszystkich agentów (AN6), procedura incydentu AI i oznaczanie tekstu
  z zewnątrz w promptach (AN5).
- Kontrakt w osobnym repozytorium: di-contract, dziś 0.38.0.
- Wiedza EV wyniesiona z fabryki do linii EV.
- Katalog usług z właścicielami (AN4).

## 3. Poza suitą

- Repozytoria danych i modeli dla CPMS, platforma danych i MLOps dla modeli predykcyjnych.
- Pakiet retail i wiedza EV: linie domenowe, nie suita.
- Linia EV (ev-testing) jako wymagany check w repozytoriach CPMS.
- Decyzje organizacji: klasyfikacja konkretnego systemu wg Aktu o AI, treść DPIA profilu EV + retail, role AI Champion
  i Data Owner, RACI dla wielu osób. Suita daje na to procedurę i miejsce zapisu, nie decyzję.

## 4. Czego sekcja dla CTO w artefakcie nie mówi

- Nie wymienia połowy suity: DI Quality (wyniki testów, pokrycie kryteriów, ewaluacje), DI Identity (logowanie,
  tożsamość i wyłącznik agentów), DI Channels, kontraktu suity i di-deploy (wdrożenie na produkcję).
- Używa nazw repozytoriów zamiast nazw produktów DI i starych wersji (tf 5.74; dziś DI Agent Factory 25.42.0).
- Pomija decyzję z 2026-12-01 (suita nie płaci za modele) i DS2 (każda aplikacja działa także sama); obie zmieniają
  zalecenia dla bramy modeli i rejestru AI.
- W metrykach (07) brakuje AN8–AN10.
