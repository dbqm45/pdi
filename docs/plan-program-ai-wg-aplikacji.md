# Plan programu AI — luki z oceny pokrycia rozpisane na aplikacje

Data: 2026-11-10 · Status: **propozycja** (do decyzji właściciela: D-P1…D-P8 w §5) · Źródło: ocena pokrycia siedmiu
obszarów (01 Repository Standards … 07 Metrics) z 2026-11-08, sprawdzona z kodem repozytoriów 2026-11-10.

Dwie decyzje kierunkowe właściciela z 2026-11-10, które ten plan przyjmuje za dane:

1. **Suita jest generyczna i budowana jako SaaS.** Żadna aplikacja suity nie zawiera wiedzy branżowej; domena
   wchodzi do niej jako konfiguracja (pack, słownik, serwer MCP) z osobnej linii.
2. **EV jest wydzielone do osobnej linii „EV Intelligence”** (§3.5): jedno źródło wiedzy, z którego generowane są
   pack dla fabryki, słownik claims dla Definition Intelligence i serwer MCP dla asystenta i agentów.

## 0. Skrót

Ocena wskazała ~40 zadań „do zrobienia”. Po sprawdzeniu z repozytoriami:

- **~30 zadań mieści się w aplikacjach, które już są** (tf, pdi, ci_for_sdlc, ShipScope, ShipScope Flags, ev-testing,
  ev-intelligence, ev-domain-intelligence, aiux, sprintdeck) — §2.
- **Dwa obszary nie mieszczą się nigdzie** i rozciąganie istniejących aplikacji byłoby błędem: punkt wejścia dla
  wywołań modeli (bramka) oraz rejestr systemów AI z księgą wartości. Do tego kanał dla ludzi spoza IT. Proponuję
  trzy nowe aplikacje: **ai-gateway**, **ai-registry**, **assistant** (generyczny; EV to jego pierwsza
  konfiguracja) — §3.
- **Wiedza EV jest dziś w trzech kopiach** (tf `pack-ev`, ev-intelligence, ci_for_sdlc `claim-pack-ev`), które
  już się rozjeżdżają. Wydzielamy ją do linii **EV Intelligence** z jednym źródłem prawdy; suita zostaje bez
  domeny — §3.5.
- **Pięć rzeczy to decyzje, nie kod** (operating model, RACI, polityka danych, podział kontraktu, instalacja tf w pdi).
  Bez nich reszta nie ma kto zatwierdzać — §5. Do tego nazwy produktów (§9).
- Plan w czterech falach (26 tygodni), z tym, co da się zrobić już w pierwszych sześciu — §4.

Co się zmieniło względem oceny z 8 XI (stan repo z 10 XI): tf jest w wersji **9.15.0** (ocena mówi o 5.74);
przegląd AI w CI już istnieje w tf (`REVIEW.md` produktu, `pr_loop.py review` w trybie pdi), więc zadanie z obszaru 02
to „uczynić go wymaganym”, nie „zbudować”; ShipScope ma `GET /metrics` (Prometheus) i audyt ustawień, a ShipScope
Flags ma dziennik zmian z autorem z sesji i dostęp awaryjny — oba są gotowymi wzorcami dla dziennika agentów.

## 1. Mapa aplikacji (co jest, do czego służy)

| Aplikacja | Repo | Rola w programie | Stan (sprawdzony 2026-11-10) |
|---|---|---|---|
| **tf** | `dbqm45/tf` | fabryka agentów instalowana w repo produktu: skille, persony, hooki, tryby `pdi`/`team`, `tf doctor` | 9.15.0; packs: it, ev, ux, docs, editorial-pl; hooki: tdd_guard, quality_gate, scan_secrets, guard_bash, cleanroom, context_guard, jev_guard, log_usage |
| **pdi** | `dbqm45/pdi` | warstwa decyzji: zgłoszenia, triaż, rejestr decyzji (MADR), bramki B1–B5, autonomia 0–3, graf śladu, ocena skutku, `sdlc up`, **kontrakt** `contract/` 0.14 | F0–F5 planu jednego flow zrobione; tf **nie** jest zainstalowany (TODO.md, odłożone 2026-10-28) |
| **ci_for_sdlc** | `dbqm45/ci_for_sdlc` | spójność definicji: Jira + Confluence + Figma (+ rekonstrukcja z tf), gotowość, pytania, drift; recenzent AI z telemetrią kosztu i zestawem ewaluacyjnym | ~100 skilli lokalnie w `.claude/skills`; AI przez Bedrock UE z limitem $50/przestrzeń (T4) |
| **ShipScope** | `dbqm45/evdt-service-shipscope` | status wydań: wdrożenia × flagi × Jira/zmiany z repo; API usług (`/metrics`, `/flow`), zdarzenia do pdi, MCP read-only | ADR-003 (źródła flag), audyt ustawień i sekretów, Insights, połączenie z pdi |
| **ShipScope Flags** | `dbqm45/evdt-shipscope-flags` | zarządzanie flagami per serwis × środowisko: kolejność test→qa→prod, zależności, właściciel, `review by`, audyt z autorem z sesji, break-glass, OIDC | FR-001…017 zrobione; 0.7.x |
| **ev-testing (evtest)** | `dbqm45/ev-testing` | cyfrowy bliźniak floty OCPP 1.6J/2.0.1, 38 scenariuszy, chaos, GitHub Action z komentarzem w PR i porównaniem z bazą | V1 w repo, V2–V5 częściowo; Action `dbqm45/ev-testing@v0.1.1` |
| **ev-intelligence** | `dbqm45/ev-intelligence` | baza wiedzy EV dla agentów: 13 skilli, źródła klas A–D z SHA-256 i licencją, źródła poufne osobno, MCP (`ev_route/ev_search/ev_cite/ev_check`), evale skilli z `skill-gate.json` | taksonomia 1.1.0; luki tematyczne spisane w `docs/DO-ZROBIENIA.md` (NIS2, RODO historii ładowań…) |
| **ev-domain-intelligence** | `dbqm45/ev-domain-intelligence` | raporty AI z manifestem uruchomienia (wersje źródeł, reguł, modelu), ustalenie bez dowodu = hipoteza, ocena trafności przez człowieka | MVP (PR #3) |
| **aiux** | `dbqm45/aiux` | metodyka oceny: ślepa ocena ludzka, α Krippendorffa, A/B z bootstrapem; wirtualny panel UX | eksperyment |
| **sprintdeck** | `dbqm45/sprintdeck` | konsensus co do zrozumienia i ryzyka (D-E1), pierwszy „obcy” produkt dla przebiegu | MVP |
| **sdlc-proba** | `dbqm45/sdlc-proba` | repo próbne całego przebiegu (`sdlc sandbox`), workflow `sdlc-phase.yml` | używane w A6 |
| ev-team-factory, claude-team-factory | prywatne | poprzednicy tf / pack-ev | do archiwizacji (§2.10) [niezweryfikowane dla claude-team-factory: nie sprawdzałem zawartości] |

Poza zakresem (nie dotyczą programu): trip-resolver, mail_vault.

Granice, które plan szanuje (z decyzji już podjętych):

- tf jest **zawsze osobno** (instalowane w repo klienta, uruchamiane w jego CI) — `15-jedna-platforma.md` §1.
- Kontrakt między aplikacjami żyje w `pdi/contract/` do czasu czwartego konsumenta (D1). Nowe aplikacje z §3 to
  właśnie czwarty i piąty konsument, więc D1 się wyzwala (§5, D-P3).
- Decyzje o zmianie w repo zmiany, decyzje luźne w pdi (D2/R1). Rejestr systemów AI to nowy, trzeci rodzaj
  rejestru — nie decyzji, lecz **obiektów** (model, prompt, agent) z cyklem życia; stąd osobna aplikacja (§3.2).
- **Suita bez domeny** (decyzja z 2026-11-10): tf, pdi, ci_for_sdlc, ShipScope, Flags, ai-gateway, ai-registry
  i assistant nie zawierają wiedzy branżowej. ev-testing, ev-intelligence i ev-domain-intelligence tworzą osobną
  linię (§3.5), która dostarcza suicie pack, słownik claims i serwer MCP w jednym wydaniu. Retail, gdy wejdzie,
  będzie drugą linią na tym samym wzorcu.

## 2. Zadania z oceny rozpisane na istniejące aplikacje

Oznaczenia: obszar **01–07** z oceny; fala **F1–F4** z §4; „zależy od” wskazuje decyzję z §5 albo inne zadanie.

### 2.1 tf (fabryka)

| # | Zadanie | Obszar | Fala | Uwagi / zależy od |
|---|---|---|---|---|
| T1 | **`pack-data`**: role data engineer, ML engineer; skille: model card, data contract, eval dataset, prompt regression, metryki modelu w produkcji (drift, precision, % korekt). Metodykę oceny ludzkiej (ślepa ocena, α Krippendorffa, A/B z bootstrapem) przenieść z aiux jako skill `data-ai-evaluation` | 01, 02, 07 | F2 | generator `tf-new-pack`; skille zofia-* już są w `pack-it` (data-analysis, data-engineering) — pack-data je rozszerza, nie dubluje |
| T2 | **`repo-standard-check`** w `tf doctor` i jako krok `team-factory.yml`: czy repo ma CLAUDE.md z fabryki, `docs/project/` (TL;DR, przekazanie, lessons.md), ADR, PRD, GLOSSARY; wynik jako lista braków z poziomem (`error`/`warn`); jedna wersja standardu w `core/factory/PUBLIC_API.md` | 01 | F2 | sprintdeck jako pierwszy test (AGENTS.md tylko z regułami Next.js [niezweryfikowane: z oceny]) |
| T3 | **Jeden język instrukcji**: decyzja (pl albo en) i migracja szablonów `core/CLAUDE.md`; wyjątek dla repo z własnym AGENTS.md po angielsku (ShipScope, Flags) tylko gdy generowany z tej samej fabryki | 01 | F2 | D-P6 |
| T4 | **`eval-gate`**: skrypt `eval_gate.py` wzorowany na `skill_gate.py` + szablon workflow `eval-gate.yml` (zestaw, próg, budżet USD); czyta `targets` zmiany z kontraktu (DZ7: progi ewaluacji obowiązkowe dla produktów AI) i zgłasza wynik do pdi jako warunek bramki B5 | 02 | F2 | pdi P4; jeden format wyniku wspólny z `skill-gate.json` ev-intelligence i `spec-review.cases.json` ci_for_sdlc (§2.3, §2.7) |
| T5 | **Przegląd AI jako required check**: `pr_loop.py review` (REVIEW.md) + `security-reviewer` + `qa-change-review` uruchamiane w `sdlc-phase.yml` / `team-factory.yml` na każdym PR, wynik jako status check; dziś tylko w pętli PR trybu pdi | 02 | F2 | blokada: płatność GitHub Actions na koncie (sesja „Projekty SDLC”, 2026-10-30) |
| T6 | **`approved-models.yaml`** w `core/factory/`: lista zatwierdzonych modeli i dostawców z kryteriami (dane, region, koszt, umowa); `config.yaml` tiers i `profile.py` wybierają tylko z listy; ten sam plik czyta ai-gateway | 05 | F1 | D-P1; dziś tiers `fast/std/deep` wybierają po koszcie |
| T7 | **Eksport dziennika agentów**: `log_usage.py` i `delegation.jsonl` → zdarzenie `agent.audit_event` kontraktu (agent, model, narzędzie, pliki, kto zatwierdził) wysyłane do ai-registry; lokalne `.tf/logs/` zostają | 03 | F2 | kontrakt (D-P3), ai-registry R3 |
| T8 | **Macierz uprawnień agent → system → operacja** (`read` / `propose` / `execute`) jako plik `.tf/config/permissions.yaml` konsumowany przez `guard_bash`, `guard_paths` i `jev_guard`; źródłem prawdy jest ai-registry, tf pobiera kopię przy `tf update` | 03 | F3 | ai-registry R4 |
| T9 | **Cykl życia modelu w `core-delivery-lifecycle`**: shadow → asystent → ograniczona autonomia → wycofanie, z bramką i metryką na każdym przejściu; mapowanie na poziomy autonomii pdi 3→0 (DA1/DA2) | 06 | F3 | pdi P3; Flags S1 (§2.5) jako mechanizm przełączenia |
| T10 | **Role ludzi ↔ persony**: AI Champion, Data Owner, Product Owner AI w `proc-team-topologies` i `core-delivery-lifecycle`; RACI jako tabela w dokumencie operating model | 06 | F1 | D-P4 |
| T11 | **`pack-retail`** (handel: sklep, kierownik, asortyment, płatności) — powstaje w **linii retail**, nie w repo tf (zasada z §3.5); dopiero gdy pierwszy asystent retail wejdzie do fali | 05 | F4 | brak dziś użytkownika; [założenie] że retail wchodzi w falę 2; T13 |
| T12 | **Sandbox dla agentów operacyjnych**: `sandbox.settings.json` + `cleanroom.json` z profilem `operational` (tylko odczyt danych produkcyjnych przez MCP, bez Bash, wyjście tylko przez ai-gateway) | 03 | F3 | pdi `phase_sandbox.py` (L5, Z8a) jako baza |
| T13 | **Packi spoza repo fabryki**: `tf install`/`tf update` instalują pack z innego repo po tagu (`<repo>@pack-v<wersja>`), z `skill_audit.py` i podpisem wydania; `pack-ev` **wychodzi z tf** do linii EV (§3.5, K6), w tf zostają tylko packi generyczne (it, ux, docs, editorial-pl, data) | 05 | F2 (mechanizm), F3 (przeniesienie pack-ev) | D-P7; `tf-new-pack` już generuje strukturę, brakuje instalacji spoza repo fabryki; `config.yaml` `requires.core` zostaje kontraktem zgodności |
| T14 | **Wersje technologii per aplikacja** (do przemyślenia, §10): profil stacku per aplikacja w monorepo (`.tf/stack.json`), skille technologiczne z wariantami per wersja (`references/v17.md`, `v21.md`…) i instalacja tylko pasującego wariantu, automatyczne dopisanie brakującego wariantu z release notes ze źródeł `skill.meta.json` z weryfikacją kompilatorem i bramką skilla, ograniczenia między technologiami sprawdzane per profil | 01, 05 | do ustalenia | fundament już jest: `detect_stack.py`, `technologies.json`, `skill.meta.json` (`based_on`, `min_supported`, `constraints`), `core-stack-sync`; brakuje profilu per aplikacja, wariantów i automatu aktualizacji |

#### Stan zadań fabryki po porównaniu z tf 9.17 (2026-11-11)

Tabela wyżej powstała wobec tf 9.15 i oceny z 8 XI. Przy rozpoczęciu wdrożenia (decyzja właściciela 2026-11-11:
„zacznij od fabryki”) każde zadanie zostało porównane z kodem tf 9.17.0. Wynik: większość już istnieje w innej
formie, realne luki to cztery. Szczegóły i plan kroków: tf `docs/plans/2026-11-11-program-ai-luki-w-fabryce.md`.

| # | Stan w tf 9.17 | Co zostaje |
|---|---|---|
| T1 | treść jest w `pack-it`: `ai-evals` (zbiory, graderzy, sędzia kalibrowany na ocenach ludzi, bramka w CI), `ai-mlops` (rejestr, karta modelu, drift, prompty jako artefakt), `data-engineering` (kontrakty), `data-analysis`, persona danych | osobna nakładka to pakowanie, nie luka; do porównania tylko metodyka z aiux wobec `ai-evals` |
| T2 | istniały `readiness_check.py`, `instructions_lint.py`, `project_record.py check`, `build.py check` — osobno | **zrobione 2026-11-11:** `tf standard` zbiera je w jeden wynik z kodem wyjścia dla CI (gałąź `claude/funny-hopper-8zsl07` w tf) |
| T3 | mechanizm języka jest (`tf language`, `tf commit-language`) | decyzja D-P6 zapadła (angielski, DO6); została migracja szablonów |
| T4 | wiedza w `ai-evals`, bramki `skill_gate.py` i `flow-evals` dla samej fabryki | **luka:** gotowe narzędzie `eval_gate.py` dla produktu i szablon workflow (krok 3) |
| T5 | `ai_review.py install` → `ai-review.yml` ze statusem `ai-review/verdict`, drugi przegląd, panel recenzentów specyfikacji, moduły `tf analyze` z bramką (bezpieczeństwo, dostępność, uprawnienia) | zrobione; „required” ustawia się w ochronie gałęzi repo produktu |
| T6 | brak | **zrobione 2026-11-11:** `approved_models` z kontrolą w `build.py check`, odmową w `profile.py`, hookiem `model_guard` i `models_policy.py --json` dla bramki modeli (ta sama gałąź) |
| T7 | lokalne logi `.tf/logs/*.jsonl`, eksport przebiegów do pdi | czeka na schemat `agent-audit-event` w kontrakcie (P5) |
| T8 | polityka autonomii per repo (`autonomy.operations`: confirm / deny, projekt może tylko zaostrzać), `tf risk` | poziom organizacji czeka na DI AI Registry |
| T9 | `ai-mlops` (shadow, canary, A/B, wycofanie), `ai-evals` (offline → online) | powiązanie etapów z poziomami autonomii i bramką operacyjną, po P1/P2 |
| T10 | jeden człowiek jako właściciel i zatwierdzający w `core-delivery-lifecycle` | role i RACI po operating modelu (P1) |
| T12 | szablon `sandbox.settings.json`, kontener fazy w pdi | profil operacyjny po bramce modeli |
| T13 | `tf --repo <url>#ref` dla całej fabryki; nakładki tylko z `packs/` źródła | **luka:** nakładka z innego repozytorium (krok 4), warunek linii EV |
| T14 | `detect_stack.py`, `skill.meta.json`, `core-stack-sync` | do przemyślenia (§10) |

Wniosek dla fal: z fabryki w fali 1 zostało zrobione T6, w fali 2 T2; do zrobienia są T4 i T13. T1 i T5 wypadają
z listy prac, a w karcie DI Agent Factory trzeba je traktować jako istniejące.

#### Aktualizacja 2026-11-19: przeniesienie na tf 20.1.0

Kroki z 11 XI powstały na tf 9.17 i nie weszły na `main`; w osiem dni fabryka doszła do 20.1.0 (treść po angielsku,
`model_check.py`, warstwy firmy i zespołu, zadania ze stanem), więc tamtych commitów nie dało się scalić. Decyzja
właściciela 2026-11-19: przenieść tylko to, co **rozszerza obecną fabrykę i niczego w niej nie psuje**. Plan w tf:
`docs/plans/2026-11-19-bramka-ewaluacji-i-zatwierdzone-modele.md`.

| # | Stan na gałęzi `claude/funny-hopper-8zsl07` w tf (baza 20.1.0) |
|---|---|
| T4 | **przeniesione:** `eval_gate.py` w skillu `ai-evals` (pack-it), po angielsku, werdykty release / investigate / hold |
| T6 | **przerobione:** klucz `models_approved` jako rozszerzenie `model_check.py` (zamiast osobnego silnika z 9.17): firma → zespół → projekt tylko zawężają listę, `profile.py` odmawia profilu spoza listy, hook `model_guard` blokuje delegację z takim modelem. Bez listy fabryka działa jak dotąd |
| T2 | **odłożone:** `tf standard` z 9.17 nie wchodzi, dopóki nie zostanie porównany z nowymi `tf status`, `tf task check` i standardami firmowymi (`tf analyze`) |
| T13 | **zrobione na `main` fabryki** niezależnie od tej gałęzi: `install.py --pack-dir <katalog albo repozytorium git>` (dbqm45/tf#264), źródło nakładki zapamiętane w manifeście i locku; `pack-ev` wycofany z fabryki, wiedza EV przeniesiona do ev-intelligence (dbqm45/tf#266) — warunek linii EV z §3.5 jest spełniony |

T4 i T6 czekają na gałęzi na pull request właściciela; na `main` fabryki jeszcze ich nie ma. Z zadań fabryki
w falach 1–2 zostaje więc tylko decyzja o T2.

### 2.2 pdi (decyzje, kontrakt, orkiestracja)

| # | Zadanie | Obszar | Fala | Uwagi / zależy od |
|---|---|---|---|---|
| P1 | **Dokument operating model** `docs/16-operating-model.md`: kto zatwierdza B1–B5 i w jakim SLA, co gdy nie zatwierdzi (eskalacja, decyzja domyślna), Business Owner pilotażu, RACI CoE ↔ zespoły; przyjęty jako decyzja w `decyzje.md` | 06 | F1 | D-P4 — **to blokuje wszystko, co ma bramkę** |
| P2 | **Operating model dla AI w operacjach**: kto odpowiada za decyzję asystenta, za model predykcyjny, za jego wycofanie; rozszerzenie `autonomy.schema.json` o `owner_role` i `withdrawal_trigger` | 06 | F3 | P1, T9 |
| P3 | **Nowy typ bramki `operational-ai`** w skrzynce (decyzja operacyjna AI: zmiana ceny, zlecenie serwisu, profil mocy) z SLA zatwierdzenia i typem chronionym (nigdy poniżej poziomu 3 do czasu decyzji właściciela); zdarzenie `gate.requested` od asystenta | 04 | F3 | kontrakt; assistant A3 |
| P4 | **`targets` z progami ewaluacji jako warunek B5**: `gate.requested` z tf niesie wynik `eval-gate`; skrzynka pokazuje próg vs wynik; `not_met` → pętla DZ6 | 02 | F2 | T4 |
| P5 | **Kontrakt**: schematy `agent-audit-event`, `ai-system` (wpis inwentarza), `eval-result`, `llm-call` (sumaryczny rekord bramki); wersja 0.15 | 03, 04 | F1 | D-P3 rozstrzyga, czy to jeszcze `pdi/contract/`, czy nowe repo `contract` |
| P6 | **DPIA jako artefakt fazy** `requirements` dla zmian z danymi osobowymi: szablon w trybie pdi, sprawdzany przez `decision_record.py check`; skill `arch-privacy-compliance` daje treść | 04 | F3 | pierwsza DPIA: łączenie profilu EV + retail (gdy pojawi się taka zmiana) |
| P7 | **Instalacja tf w pdi** (TODO.md, odłożone 2026-10-28) — bez tego repo autora nie stosuje własnego standardu; T2 wykryje to jako pierwsze | 06 | F1 | D-P5 |
| P8 | **Konsola pdi / jedna platforma** (G6, P1 z `15-jedna-platforma.md`): to jest interfejs dla ludzi w SDLC (PO, dev); nie rozciągać jej na dyspozytora i sklep — to assistant (§3.3) | 05 | wg planu Z3/A7 | decyzja G6/P1 (otwarta) |

### 2.3 ci_for_sdlc (spójność definicji)

| # | Zadanie | Obszar | Fala | Uwagi / zależy od |
|---|---|---|---|---|
| C1 | **Wywołania modelu przez ai-gateway**: `ai/providers.ts` dostaje dostawcę `gateway` (OpenAI-zgodny endpoint, nagłówek z identyfikatorem przestrzeni i celu); limit $50/przestrzeń (T4) zostaje jako limit aplikacji, bramka liczy limit organizacji | 03, 05, 07 | F1 | ai-gateway G1; zmiana zmiennych, nie kodu (`AI-PLATFORM.md` §1) |
| C2 | **Zestaw ewaluacyjny recenzenta jako eval-gate**: `spec-review.cases.json` + raport z `AI-QUALITY-PLAN.md` krok 2 uruchamiany w CI z progiem (czułość, zmyślone cytaty) — ten sam format wyniku co T4 | 02 | F2 | T4 |
| C3 | **Skille z tf zamiast kopii** (~100 w `.claude/skills`): instalacja `tf` z `pack-it` + `pack-docs`, własne skille produktu w `.tf/config/`; nocna „parity z tf” zostaje jako test regresji migracji | 05 | F4 | D-P5 (ta sama decyzja co P7); `tf doctor` po migracji |
| C4 | **Wpis w inwentarzu AI**: recenzent specyfikacji (prompt `SYSTEM_PROMPT`, model, region, klasa ryzyka) rejestrowany w ai-registry przy wdrożeniu; `GET /ai/usage` zasila księgę wartości | 04, 07 | F2 | ai-registry R1 |
| C5 | **Reguły gotowości dla zmian AI**: nowy wymiar `ai` (czy zmiana z modelem ma: wpis w inwentarzu, klasę AI Act, zestaw ewaluacyjny z progiem, politykę danych) — ustalenie `GAP` zamiast gotowości | 04 | F3 | R1, R2; analogicznie do wymiaru `delivery` (DG5) |
| C6 | **Słownik claims z linii domenowej zamiast kopii w kodzie**: `claim-pack-ev.ts` (dziś ręczna kopia `dom-ev-glossary`, już rozjechana w definicjach uptime) zastąpiony plikiem danych pobieranym z wydania linii EV (K6) i przypiętym jak kontrakt pdi; `ClaimPack` z `analysis/claims.ts` zostaje jako format; pakiet `general` bez zmian | 05 | F3 | K6; `docs/CLAIM-PACKS-PLAN.md` opisuje model pakietu, więc zmiana dotyczy źródła danych, nie kodu analizy |

### 2.4 ShipScope (status wydań, metryki)

| # | Zadanie | Obszar | Fala | Uwagi / zależy od |
|---|---|---|---|---|
| S1 | **Incydenty (G8)**: źródło incydentów (PagerDuty/Opsgenie/webhook ogólny) powiązane z wdrożeniem i zmianą → **change failure rate** i **MTTR** w `/api/service/v1/metrics` (dziś 3 z 4 DORA) | 07 | F2 | decyzja G8 (narzędzie incydentów, otwarta od 2026-10-27) |
| S2 | **Eksport do księgi wartości**: `metrics` i `flow` per zmiana (CHG) z kosztem zmiany z pdi (`cost_usd` z `sdlc-phase.yml`) jako jeden rekord `value-ledger-row` do ai-registry | 07 | F3 | ai-registry R5; kontrakt P5 |
| S3 | **Metryki modeli w produkcji na dashboardzie?** — **nie**: ShipScope mierzy wdrożenia i flagi, nie jakość predykcji. Drift i trafność idą do ai-registry (R6); ShipScope pokazuje tylko, *która wersja modelu* jest gdzie wdrożona (przez istniejące `version` i flagi) | 07 | — | świadome „nie rozciągać” |
| S4 | Wzorce bezpieczeństwa (RLS, sealed-box, safeFetch, OIDC, audyt ustawień) jako **lista kontrolna** dla ai-gateway i ai-registry — skill w tf `arch-service-security-baseline` z linkami do `server/lib/` | 03 | F1 | nic do zmiany w ShipScope; wzorzec do skopiowania |

### 2.5 ShipScope Flags

| # | Zadanie | Obszar | Fala | Uwagi / zależy od |
|---|---|---|---|---|
| FL1 | **Typ flagi `ai-feature`** z etapami cyklu życia modelu zamiast on/off: `shadow` → `assist` → `limited-autonomy` → `off` (wycofanie); kolejność test→qa→prod i zależności jak dziś; `review by` obowiązkowe; link do wpisu w ai-registry (`aiSystemId`); każda zmiana etapu na PROD = pozycja `operational-ai` w skrzynce pdi (P3) | 06, 03 | F3 | T9; to realizuje wymóg nadzoru człowieka i „kill switch” bez nowego systemu |
| FL2 | Dziennik zmian Flags jako **wzorzec** dziennika agentów (autor z sesji, nigdy z body; retencja 730 dni; webhook) — do skopiowania w ai-registry R3 | 03 | F1 | nic do zmiany w Flags |

### 2.6 ev-testing (evtest) — linia EV

Sekcje 2.6–2.8 to repozytoria **linii EV Intelligence** (§3.5), nie suity. Zadania zostają, bo dotyczą
integracji z suitą przez kontrakt i bramkę; zmienia się to, że `pack-ev` i słownik claims będą generowane z tej
linii (K5, K6), a nie utrzymywane w tf i ci_for_sdlc.

| # | Zadanie | Obszar | Fala | Uwagi / zależy od |
|---|---|---|---|---|
| E1 | **evtest jako required check w repo CPMS**: Action `v1` (dziś `v0.1.1`), przykład `examples/ci/github-actions.yml` jako szablon skilla `ev-cpms-ci-gate` w pack-ev linii EV, pilot na stagingu CPMS (sesja „Platforma CI/CD dla EV”: potrzebne endpoint OCPP i logowanie) | 02 | F2 | CPMS poza repo [założenie: dostęp do stagingu CPMS zależy od organizacji] |
| E2 | **Wynik evtest do pdi**: `result.json` → `gate.requested` B5 z `targets` (reconnect p95, error rate) — ta sama droga co eval-gate T4, tylko domena zamiast modelu | 02 | F3 | P4 |
| E3 | V7 „AI: analiza przyczyn awarii” z roadmapy — wpis w inwentarzu AI od pierwszego prototypu (klasa ryzyka, dane: logi OCPP z ID tokenów → polityka danych R2) | 04 | F4 | R1, R2; nie wcześniej |

### 2.7 ev-intelligence (wiedza EV)

| # | Zadanie | Obszar | Fala | Uwagi / zależy od |
|---|---|---|---|---|
| K1 | **MCP przez ai-gateway** z tokenem per konsument (assistant, tf, ci_for_sdlc); `ev_confidential_check` tylko dla tokenów wewnętrznych do czasu opinii prawnej (eMIP/Gireve, `DO-ZROBIENIA.md`) | 03, 05 | F2 | G1; polityka danych R2 |
| K2 | **Wspólny format eval-gate**: `evals/skill-gate.json` i `tools/skill_check.py` → format wyniku z T4; evale płatne dalej tylko za zgodą | 02 | F2 | T4 |
| K3 | **Luki tematyczne potrzebne governance**: NIS2 i EN 18031, RODO historii ładowań (źródła A, potem skill) — wejście do klasyfikacji AI Act i DPIA | 04 | F2 | `DO-ZROBIENIA.md` już to listuje |
| K4 | **Rejestr źródeł jako wzorzec „data lineage” dla modeli**: klasy A–D, SHA-256, licencja → pole `sources[]` wpisu `ai-system` w kontrakcie | 04 | F1 | P5 |
| K5 | **Scalenie wiedzy EV w jedno źródło**: 36 skilli `dom-ev-*` z tf `pack-ev` 1.1.0 i 13 skilli `ev-*-expert` z ev-intelligence (te same tematy: OCPP 1.6/2.x, OCPI, ISO 15118, taryfy, diagnostyka, regulacje) → jedna lista tematów z taksonomii 1.1.0, jeden plik na temat, źródła z `sources/*.yaml`, scenariusze ewaluacji z obu zestawów; role i persony z `pack-ev` zostają jako warstwa fabryki nad wiedzą | 05, 01 | F2 | D-P7; największa praca w wydzieleniu, rząd kilku tygodni [założenie: bez porównania treści plik po pliku]; ev-team-factory nie jest źródłem (X1) |
| K6 | **Jedno wydanie linii dla suity**: z repo ev-intelligence generowane i tagowane razem (`ev-v<wersja>`): `pack-ev` dla tf (T13), `claim-pack-ev` dla ci_for_sdlc (C6), obraz/konfiguracja serwera MCP dla asystenta; test parity między trzema artefaktami i przypięte kopie u konsumentów, jak kontrakt pdi (`contract-v<wersja>`) | 05 | F3 | K5, T13, C6 |

### 2.8 ev-domain-intelligence

| # | Zadanie | Obszar | Fala |
|---|---|---|---|
| D1 | **Manifest uruchomienia → ai-registry**: każdy raport zgłasza `run-manifest` (wersje źródeł, reguł, modelu, trafność oceniona przez człowieka) — to gotowa definicja pola `reproducibility` wpisu inwentarza i pierwsze dane do „% korekt przez człowieka” | 04, 07 | F2 |

### 2.9 aiux, sprintdeck, sdlc-proba

| Repo | Zadanie | Obszar | Fala |
|---|---|---|---|
| aiux | metodyka oceny → skill w `pack-data` (T1); sam eksperyment zostaje repo badawczym; wpis w inwentarzu (wirtualny panel = system AI klasy niskiego ryzyka [założenie]) | 02, 04 | F2 |
| sprintdeck | pierwszy cel `repo-standard-check` (T2); poza tym bez zmian | 01 | F2 |
| sdlc-proba | poligon dla T5 (required checks) i eval-gate T4 zanim wejdą do produktów | 02 | F2 |

### 2.10 Konsolidacja (05)

| # | Zadanie | Fala |
|---|---|---|
| X1 | Archiwizacja `ev-team-factory` (dubluje `pack-ev`); `claude-team-factory` — sprawdzić, czy to nie poprzednik tf, i zarchiwizować [niezweryfikowane] | F4 |
| X2 | ci_for_sdlc na packach z tf (C3) | F4 |
| X3 | Kontrakt do osobnego repo (D1 wyzwolone) z wydaniami `contract-v<wersja>`; tf, ci_for_sdlc, ShipScope, ai-gateway, ai-registry generują przypięte kopie | F1 |

## 3. Nowe aplikacje (to, co nie pasuje do żadnej istniejącej)

Kryterium: zadanie dotyczy innego **użytkownika**, innych **danych** lub innej **granicy zaufania** niż aplikacja,
do której kusiłoby je dokleić.

### 3.1 `ai-gateway` — bramka wywołań modeli

> **Stan 2026-12-15: usługa nie powstaje** (decyzja DS5 w [`decyzje.md`](decyzje.md), AN14 w
> [planie budowy suity](plan-budowy-suity.md)). Model dla aplikacji suity wskazuje organizacja: własny gateway albo API
> dostawcy. Z czterech zadań poniżej (a) lista modeli pochodzi z gatewaya organizacji, (b) polityka danych to R2 / G2,
> (c) koszt liczy gateway organizacji, (d) log wywołań to dziennik AN15. Opis niżej zostaje jako historia.

**Po co.** Dziś każde repo woła dostawcę modeli wprost (`@anthropic-ai/sdk` w aiux, `ai/providers.ts` w ci_for_sdlc,
Claude Code w tf, Bedrock w ci_for_sdlc T4). Nie ma jednego miejsca, w którym: (a) obowiązuje lista zatwierdzonych
modeli i regionów, (b) obowiązuje polityka danych (co wolno wysłać: dane klientów? logi OCPP z ID tokenów RFID?),
(c) liczony jest koszt per organizacja / projekt / agent, (d) powstaje log wywołań. Bez tego nie ma adopcji (07),
ROI (07), audytu (03) ani egzekwowania listy modeli (05). Odblokowuje trzy obszary naraz.

**Dlaczego nie w istniejącej aplikacji.** ci_for_sdlc ma już dostawców i limit, ale jest aplikacją jednej domeny
(spójność definicji) z własnymi przestrzeniami; tf jest instalowane w repo klienta i nie może być usługą; pdi
jest warstwą decyzji, nie ruchu sieciowego. Bramka to usługa infrastrukturalna o innej granicy zaufania (widzi
treść promptów każdej aplikacji).

**Buy/Build.** Kupić silnik (klasa LiteLLM / Portkey: routing, klucze wirtualne, logi, limity), zbudować cienką
warstwę polityki: `approved-models.yaml` (T6, wspólny z tf), reguły danych (klasyfikacja wejścia: `public` /
`internal` / `personal` / `confidential`, redakcja ID tokenów RFID i danych osobowych przed wysyłką do modelu
zewnętrznego), eksport zdarzeń `llm-call` do ai-registry. Wzorce bezpieczeństwa z ShipScope (S4): tokeny per
aplikacja z datą ważności, `safeFetch`, audyt zmian polityki.

**Zakres G1 (fala 1):** uruchomienie, klucze wirtualne per aplikacja (ci_for_sdlc, ev-intelligence, aiux, tf w CI),
lista modeli, limit kosztu per klucz, log `llm-call` (bez treści promptu; z hashem, tokenami, kosztem, modelem,
celem). **G2 (fala 2):** polityka danych z redakcją; alert przy modelu spoza listy. **G3 (fala 3):** adopcja
(aktywni użytkownicy/agenci dziennie per zespół) jako widok w ai-registry.

### 3.2 `ai-registry` — rejestr systemów AI i księga wartości

**Po co.** Pierwsze pytanie audytora i pierwszy wymóg Aktu o AI: *jakie modele, prompty i agenty działają, gdzie, od
kiedy, w jakiej klasie ryzyka, na jakich danych, kto za nie odpowiada*. Dziś nie ma tego nigdzie; wiedza o AI Act
jest w skillach tf (`dom-ev-regulations-eu`), ale bez procedury i bez wyniku. Do tego samego rejestru naturalnie
dochodzą: dziennik działań agentów (03), macierz uprawnień (03), księga wartości koszt × efekt (07) i metryki modeli
w produkcji (07) — wszystkie są **atrybutami albo zdarzeniami systemu AI**, więc jeden obiekt główny.

**Dlaczego nie w pdi.** pdi rejestruje **decyzje** (zdarzenia w czasie, z bramkami) i zmiany; inwentarz AI to
rejestr **obiektów z cyklem życia** (jak rejestr flag w Flags), dla innego odbiorcy (compliance, kontroling,
audytor, nie PO) i z innym poziomem dostępu. Ocena z 8 XI dopuszczała „pdi lub nowy moduł”; po sprawdzeniu
`contract/` i `decyzje.md` rekomenduję nowy — a pdi dostaje tylko typ bramki `operational-ai` (P3) i link
`ai_system` w decyzjach, bo decyzje o AI dalej są decyzjami.

**Moduły (jedno repo, jedna usługa):**

| Moduł | Co trzyma | Skąd dane | Fala |
|---|---|---|---|
| R1 inwentarz | wpis `ai-system`: typ (model/prompt/agent/skill), wersja, właściciel (rola z RACI), gdzie działa, klasa ryzyka AI Act, dane wejściowe (klasa), źródła (K4), manifest odtwarzalności (D1), status cyklu życia (T9) | ręcznie na start (ci_for_sdlc, tf persony, ev-intelligence, ev-domain-intelligence, aiux, pdi triaż), potem z CI | F1 (yaml), F2 (usługa) |
| R2 klasyfikacja i polityka danych | procedura klasyfikacji wg AI Act jako skill tf + szablon decyzji (wynik zapisany w R1); polityka danych per system (co wolno wysłać) → reguła w ai-gateway | skill `arch-ai-act-classification` (nowy w pack-it) | F1 (procedura), F2 (egzekwowanie) |
| R3 dziennik agentów | `agent-audit-event` z hooków tf (T7) i `llm-call` z bramki: który agent, model, narzędzie, co zmienił, kto zatwierdził; wzorzec z Flags (FL2) | tf, ai-gateway | F2 |
| R4 macierz uprawnień | agent (klasa) → system → operacja `read/propose/execute`; eksport do tf (T8) i bramki | ręcznie, zatwierdzane jako decyzja w pdi | F3 |
| R5 księga wartości | inicjatywa × miesiąc × koszt × korzyść × źródło; właściciel: kontroling; koszt z bramki i `sdlc-phase.yml`, efekt z ShipScope (S2) i ocen skutku pdi; adopcja z bramki | ai-gateway, ShipScope, pdi | F3 |
| R6 metryki modeli | drift, trafność, koszt per decyzja, % korekt przez człowieka (z D1 i asystenta) | aplikacje przez kontrakt | F4 |
| R7 DPIA | artefakt per system/zmiana (P6) z datą przeglądu | tf (szablon), pdi (bramka) | F3 |

Stack: ten sam co pdi (Python, serwer MCP, pliki YAML w repo na start, baza dopiero przy R3, bo dziennik rośnie)
[założenie; do decyzji jak DA4 dla pdi].

### 3.3 `assistant` — kanał dla ludzi spoza IT (generyczny; EV jako pierwsza konfiguracja)

**Po co.** Dyspozytor, analityk roamingu, kierownik sklepu nie dostaną nic z Claude Code i terminala (05). Asystenci
fali 1 potrzebują kanału (czat w Teams/Slack, formularz, panel) nad **tymi samymi** serwerami MCP, które już są
(ev-intelligence, ShipScope read-only, pdi, w przyszłości odczyt CPMS). Do tego sandbox dla agentów operacyjnych
(03): czytają dane produkcyjne, więc inna granica niż sandbox wytwarzania z pdi (L5/Z8a).

**Dlaczego nie konsola pdi.** Konsola pdi (`15-jedna-platforma.md`) jest dla ludzi **w procesie wytwarzania**
(PO, dev, QA): zmiany, bramki, wydania. Dyspozytor nie ma tam nic do roboty; mieszanie odbiorców rozmyłoby oba
produkty.

**Dlaczego generyczny, nie `ev-assistant`.** Wszystko, co w asystencie jest trudne, nie wie, czym jest ładowarka:
kanał, podłączenie do MCP przez bramkę z tokenem per konsument, sandbox operacyjny, pętla oceny (👍/👎 i korekta
→ R6), propozycja działania jako `gate.requested` `operational-ai` (P3), etap sterowany flagą `ai-feature` (FL1).
To samo, co fabryka: tf jest generyczne, a wiedza EV siedzi w packu. Konfiguracja asystenta to trójka: **pack z
linii domenowej** (persona dyspozytora z pack-ev), **lista serwerów MCP** (ev-intelligence, CPMS), **poziom
autonomii**. Kierownik sklepu dostanie ten sam produkt z pack-retail i innym MCP. Dzięki temu assistant jest
aplikacją suity i może być SaaS; EV jest jego pierwszym wdrożeniem, nie nazwą.

**Zakres A1 (fala 3):** bot Teams/Slack + cienki panel; konfiguracja „dyspozytor EV” (persona z pack-ev linii EV,
MCP ev-intelligence); wszystkie wywołania modeli przez ai-gateway; każda odpowiedź z cytatem (`ev_cite`) albo
oznaczona [hipoteza] (wzorzec ev-domain-intelligence); poziom autonomii 3 (tylko propozycje). **A2:** ocena
trafności przez człowieka (👍/👎 + korekta) → R6. **A3:** propozycja działania (zlecenie serwisu, profil mocy) →
`gate.requested` `operational-ai` do pdi (P3); wykonanie dopiero po zatwierdzeniu; etap `assist`/`limited-autonomy`
sterowany flagą `ai-feature` (FL1). **A4 (fala 4):** druga konfiguracja (retail albo drugi profil EV) jako dowód,
że produkt jest generyczny.

### 3.4 Czego **nie** proponuję jako nowej aplikacji

- **Eval-gate dla modeli** — to narzędzie w tf (T4) z wynikiem w pdi (P4), nie usługa.
- **Dashboard adopcji / ROI** — widok w ai-registry (R5), nie osobna aplikacja.
- **Repo kontraktu** — to wydzielenie istniejącego `pdi/contract/` (X3), nie nowy produkt.

### 3.5 Linia **EV Intelligence** — poza suitą, jedno źródło wiedzy

**Stan dziś (sprawdzony 2026-11-10).** Wiedza EV jest w trzech kopiach, które już się rozjeżdżają:

| Gdzie | Co | Słabość |
|---|---|---|
| tf `packs/pack-ev` 1.1.0 | 36 skilli `dom-ev-*`, 11 ról, 11 person, terminy odświeżania (regulacje co 3 mies.) | treść bez rejestru źródeł; żyje w repo fabryki, więc fabryka nie jest generyczna |
| ev-intelligence | 13 skilli `ev-*-expert` o tych samych tematach, źródła klas A–D z SHA-256 i licencją, taksonomia 1.1.0, evale, MCP | osobny zestaw plików niż `pack-ev`; dwa opisy OCPP |
| ci_for_sdlc `analysis/claim-pack-ev.ts` | słownik claims skopiowany ręcznie z `dom-ev-glossary` | plan jednego flow F2 odnotował już rozjazd (tf ma trzy definicje uptime, ci_for_sdlc dwie) |

Do tego ev-testing (cyfrowy bliźniak), ev-domain-intelligence (raporty z manifestem) i archiwalny ev-team-factory.

**Model docelowy.** Suita jest bez domeny; każda domena to osobna linia, która dostarcza suicie **trzy artefakty
w jednym wydaniu** (K6): pack dla fabryki, słownik claims dla Definition Intelligence, serwer MCP dla asystenta
i agentów. Ten sam wzorzec co Adobe Substance obok Creative Cloud albo rozszerzenia branżowe obok rdzenia ERP.

| Warstwa | Repo | Co |
|---|---|---|
| **Wiedza** (jedno źródło prawdy) | ev-intelligence | źródła z klasami i licencją, taksonomia, jeden plik na temat (po K5), scenariusze ewaluacji |
| **Dystrybucja do suity** | generowane z ev-intelligence, tag `ev-v<wersja>` | `pack-ev` (skille, role, persony) → tf przez T13; `claim-pack-ev` → ci_for_sdlc przez C6; serwer MCP → assistant i agenci przez bramkę (K1) |
| **Narzędzia domenowe** | ev-testing, ev-domain-intelligence | bramka jakości CPMS (E1, E2), raporty z manifestem (D1); obie konsumują wiedzę przez MCP, nie przez kopię |

**Zasady.**
- Suita nie importuje niczego z linii poza trzema artefaktami z wydania; linia nie importuje kodu suity poza
  kontraktem i klientem MCP.
- Wersja linii jest niezależna od wersji suity; zgodność deklaruje `requires` w packu (jak dziś `requires.core`
  w `pack.yaml`) i w słowniku claims.
- Źródła poufne (klasa z `sources/poufne`, eMIP) nigdy nie trafiają do artefaktów dystrybucji; są dostępne tylko
  przez MCP z tokenem wewnętrznym (K1).
- Retail, gdy wejdzie, powstaje jako druga linia na tym samym szablonie (`tf-new-pack` + rejestr źródeł + MCP),
  a nie jako pack w tf (T11).

**Kolejność.** K5 scalenie (fala 2) → T13 instalacja packów spoza fabryki (fala 2) → K6 jedno wydanie i C6
przełączenie ci_for_sdlc (fala 3) → usunięcie `pack-ev` z repo tf (fala 4). Do czasu K6 tf i ci_for_sdlc używają
dzisiejszych kopii; nocny test parity (już istniejący w ci_for_sdlc) pilnuje, żeby rozjazd nie rósł.

**Ryzyko.** Wydzielenie opłaca się, jeśli EV nie jest jedyną domeną na zawsze. Scalenie (K5) jest potrzebne w obu
wariantach, więc od niego zaczynamy; decyzja o osobnej marce linii może poczekać do K6.

### 3.6 `team` — DI Team: tablica „Now” i „Ask team” (dopisane 2026-11-19)

Pomysł właściciela z 2026-11-19: wspólny widok dla zespołu na to, co dzieje się teraz. Tablica „Now” z kolumnami
In progress, Awaiting decision, In review, Done; każda karta to zadanie i pokazuje, kto uruchomił AI, który agent
nad nim pracuje i co robi, jakie pytania, decyzje i niezgodności są otwarte. Przy decyzji: zdecydować samemu albo
„Ask team” — odpowiedzi online ukryte do zamknięcia albo agenda refinementu („Discuss with team”); decydent zostaje
ten sam, a konsultacja jest zapisana przy decyzji.

To widok na zdarzenia suity, nie komunikator i nie nowe źródło prawdy. Zaczyna jako ekran w istniejącej konsoli
pdi; decyzja, czy to osobny produkt czy powłoka całej suity (G6/P1), po pierwszym zespole. Brakujące dane: pole
„kto uruchomił przebieg” i zdarzenia startu oraz postępu w kontrakcie, hook w fabryce dla sesji ręcznych, wspólna
tożsamość. Ustalenia, braki, kroki T1–T6 i makieta: [`TODO.md`](../TODO.md), sekcja „DI Team”.

### 3.7 `channels` — jedna aplikacja Slack/Teams dla całej suity (usługa wspólna, dopisane 2026-11-21)

Ustalenie z rozmowy z właścicielem 2026-11-21 przy koncepcji „Refinement Intelligence”: Slack i Teams to brakujące
ogniwo suity, nie cecha jednego produktu. Nazwa robocza **DI Channels**; nazwa do decyzji właściciela (D-P10).

**Po co.** Obietnica suity to „człowiek klika tylko na bramkach”. Dziś, żeby kliknąć, trzeba otworzyć osobną
aplikację albo Claude'a. Kanał, w którym ludzie już pracują, jest zaplanowany w pięciu miejscach, każde osobno,
i w żadnym nie jest zbudowany:

| Gdzie | Co zaplanowane | Stan na 2026-11-21 |
|---|---|---|
| DI Definition | zgłaszanie pytań z rozmowy (ci_for_sdlc `docs/REFINEMENT-PLAN.md`, R8); Slack/Teams jako źródło wiedzy (`docs/ROADMAP.md`, faza 2–3) | plan |
| DI Team | dzienny skrót i „czeka na Ciebie” (T6 w `TODO.md`) | plan |
| DI Assistant | bot Teams/Slack dla ludzi spoza IT (§3.3, A1, fala 3) | plan |
| DI Decision | szkice decyzji z wątków Slacka (A5) i powiadomienia do zewnętrznego odbiorcy (webhook) | działa bez aplikacji Slack/Teams |
| koncepcja Refinement Intelligence | przypomnienia, agenda i zaproszenia na spotkanie w Teams | poza planem |

Pięć osobnych botów oznacza pięć instalacji, pięć przeglądów uprawnień u administratora klienta i pięć źródeł
powiadomień, które zespół wyciszy. Dlatego jedna aplikacja, tak jak jedna bramka modeli.

**Co robi.**
- **Jedna instalacja** na przestrzeń Slacka albo dzierżawę Teams, z jednym zestawem uprawnień (najmniejszym możliwym).
- **Jedno powiązanie tożsamości:** osoba w komunikatorze = osoba w suicie. To ten sam brak co wspólna tożsamość
  (G6/P1, Z7); kanały nie rozwiążą go same, ale są pierwszym miejscem, w którym boli.
- **Jedna polityka powiadomień:** skrót zbiorczy zamiast pojedynczych wiadomości, godziny ciszy, limit na osobę,
  wybór kanał albo wiadomość prywatna. Produkty zgłaszają „co i dla kogo”, a nie wysyłają same.
- **Mały zestaw akcji**, które trafiają do produktu-właściciela przez kontrakt, tak jak dziś podpisane zdarzenia:
  dodaj pytanie do historyjki (DI Definition), moja kolej / zdecyduj / zapytaj zespół (DI Decision, DI Team), dołącz
  do pokoju (sprintdeck), zapytaj asystenta (DI Assistant). Aplikacja niczego nie rozstrzyga i niczego nie przechowuje
  poza powiązaniem tożsamości i ustawieniami powiadomień.
- **Każda akcja ma zapas:** gdy komunikator odmówi, wiadomość prowadzi linkiem do ekranu produktu.

**Czego nie robi.** Nie jest komunikatorem ani kolejnym miejscem pracy; nie czyta kanałów bez jawnej zgody
(Slack/Teams jako *źródło wiedzy* to osobna, późniejsza decyzja z roadmapy DI Definition); nie nagrywa i nie
transkrybuje spotkań.

**Stosunek do DI Assistant.** Bot z zakresu A1 to ta sama aplikacja. Zamiast budować go w fali 3 jako część
asystenta, szkielet kanału powstaje wcześniej, a rozmowa z asystentem staje się jedną z jego akcji.

**Kroki (propozycja, kolejność do potwierdzenia):**
- **CH1** — decyzja o pierwszej platformie (D-P9) i szkielet: instalacja, powiązanie tożsamości, jedna akcja
  „dodaj pytanie” do DI Definition. To wchodzi do pierwszego testu refinementu (ci_for_sdlc, R1c), bo test samym
  formularzem w aplikacji nie rozstrzyga, czy ludzie zgłaszają pytania przed spotkaniem.
- **CH2** — powiadomienia „czeka na Ciebie” z bramek DI Decision i skrót dzienny (zastępuje T6 w DI Team).
- **CH3** — decyzja z komunikatora: zatwierdź albo odrzuć bramkę, „Ask team” z odpowiedziami ukrytymi do zamknięcia.
- **CH4** — rozmowa z DI Assistant (dotychczasowe A1).
- **CH5** — druga platforma.

**Miejsce w falach.** CH1 w fali 2 zamiast czekania na falę 3; reszta jak produkty, którym służy. Fal nie
przeliczałem — to propozycja do decyzji razem z D-P9.

### 3.8 Koncepcja „Refinement Intelligence” — gdzie trafia (dopisane 2026-11-21)

Koncepcja właściciela (dwa dokumenty z 2026-11-21) nie wchodzi jako osobny produkt, bo pokrywa się z trzema
istniejącymi. Rozkład:

| Część koncepcji | Gdzie | Stan |
|---|---|---|
| analiza historyjki, luki, kontekst z Jiry i Figmy | DI Definition | działa |
| pytania zespołu przed spotkaniem: zgłoszenie, przeredagowanie, łączenie, ważność | DI Definition, ci_for_sdlc `docs/REFINEMENT-PLAN.md` R1–R4 | plan |
| zgłaszanie pytań z komunikatora, przypomnienia | wspólna aplikacja kanałów (§3.7) | plan |
| o czym rozmawiać i w jakiej kolejności; wynik per historyjka; zapis do Jiry | DI Definition, R5–R7 | plan |
| głosowanie i rozbieżności na spotkaniu | sprintdeck (pokój z rundami działa; bez kont i importu z Jiry) | działa częściowo |
| „Discuss with team” jako agenda spraw do decyzji | DI Team (T5) | plan |

**Bez miejsca w żadnym planie** (do decyzji, rekomendacja: sprintdeck jako „pokój refinementu”, bo ma już pokój,
prowadzącego, listę zadań, rundy, zatwierdzenie z notatką i eksport): sesja refinementu jako obiekt (data, uczestnicy,
zaproszenie), agenda z czasem na punkt i listą „omówione”, notatki przy punkcie, parking lot, podpowiedzi AI dla
prowadzącego, action points jako śledzone zadania, publikacja wyniku do Confluence, rola prowadzącego.

**Świadomie pominięte:** transkrypcja i nagrywanie, Miro, automatyczna estymacja, analityka między zespołami.

Sprintdeck (sprawdzone w repo 2026-11-21): planning poker z silnikiem rozbieżności; po D-E1 ma talię „Risk” obok
Fibonacciego, który zostaje pełnoprawnym trybem estymacji. Wiersz sprintdecka w §2.9 („poza tym bez zmian”) przestaje
być aktualny, jeśli zapadnie decyzja o pokoju refinementu.

## 4. Plan wdrożeniowy

Założenia: jeden właściciel decyzji, praca w sesjach Claude Code na repo (jak dotąd), każdy punkt = osobny PR
w swoim repo (zasada z planu jednego flow), tygodnie liczone od przyjęcia decyzji D-P1…D-P6. Czas podany jako
przedział, bo blokada płatności GitHub Actions (T5) i dostęp do stagingu CPMS (E1) są poza repo.

### Fala 1 — Odblokowanie (tygodnie 1–6)

Cel: trzy rzeczy, które blokują resztę: bramka, inwentarz, operating model.

| Tydz. | Krok | Repo | Wynik |
|---|---|---|---|
| 1 | Decyzje D-P1…D-P8 zapisane w `pdi/docs/decyzje.md` (D-P7 linia EV i D-P8 nazwy przyjęte 2026-11-10) | pdi | ADR per decyzja |
| 1–2 | P1 operating model (RACI, SLA bramek, eskalacja) | pdi | `16-operating-model.md` przyjęty |
| 1–2 | R1 inwentarz v0: `ai-systems.yaml` wypełniony ręcznie dla 7 istniejących systemów AI; R2 procedura klasyfikacji jako skill | ai-registry (nowe repo), tf | pierwszy wynik klasyfikacji AI Act |
| 2–3 | X3 repo `contract` z wersją 0.15: schematy P5 | contract (nowe repo z `pdi/contract/`) | `contract-v0.15.0` |
| 2–5 | G1 ai-gateway: silnik + klucze per aplikacja + `approved-models.yaml` (T6) + log `llm-call` | ai-gateway (nowe repo), tf | ci_for_sdlc (C1) i ev-intelligence (K1) wołają model przez bramkę |
| 3–4 | P7 instalacja tf w pdi; T10 role ludzi w skillach | pdi, tf | `tf doctor` czysty w pdi |
| 4–6 | S4 lista kontrolna bezpieczeństwa usług; K4 pole `sources[]`; FL2 wzorzec dziennika | tf, contract | — |

**Kryterium wyjścia:** każde wywołanie modelu w ci_for_sdlc i ev-intelligence przechodzi przez bramkę z kosztem
w logu; każda bramka B1–B5 ma nazwanego zatwierdzającego i SLA; każdy działający system AI ma wpis z klasą ryzyka.

### Fala 2 — Egzekwowanie (tygodnie 7–12)

| Krok | Repo | Zależy od |
|---|---|---|
| T2 `repo-standard-check` w `tf doctor` + CI; pierwszy przebieg na sprintdeck, pdi, ci_for_sdlc | tf | fala 1 |
| T4 `eval-gate` + P4 próg w B5 + C2/K2 wspólny format; poligon na sdlc-proba | tf, pdi, ci_for_sdlc, ev-intelligence | T6 |
| T5 przegląd AI jako required check | tf, sdlc-proba | płatność GitHub Actions |
| T1 `pack-data` (model card, data contract, eval dataset, `data-ai-evaluation` z aiux) | tf | — |
| T7 + R3 dziennik agentów (tf hooki → ai-registry); R1 jako usługa z MCP; C4, D1 wpisy automatyczne | tf, ai-registry, ci_for_sdlc, ev-domain-intelligence | contract 0.15 |
| G2 polityka danych z redakcją w bramce | ai-gateway, ai-registry | R2 |
| S1 incydenty → CFR i MTTR | ShipScope | decyzja G8 |
| E1 evtest `v1` + szablon w `pack-ev` + pilot na stagingu CPMS | ev-testing, tf | dostęp do CPMS |
| K3 źródła NIS2 / RODO historii ładowań; T3 jeden język instrukcji | ev-intelligence, tf | D-P6 |
| K5 scalenie wiedzy EV (`dom-ev-*` + `ev-*-expert` → jedno źródło); T13 instalacja packów spoza repo fabryki | ev-intelligence, tf | D-P7 |

**Kryterium wyjścia:** PR bez przeglądu AI i bez zielonego eval-gate (gdy zmiana ma `targets`) nie wchodzi na `main`
w sdlc-proba i w jednym produkcie; dziennik agentów ma wpisy z co najmniej dwóch repo; 4 z 4 metryk DORA w ShipScope.

### Fala 3 — Operacje i biznes (tygodnie 13–20)

| Krok | Repo | Zależy od |
|---|---|---|
| P2 operating model dla AI w operacjach; T9 cykl życia modelu; FL1 flaga `ai-feature` | pdi, tf, Flags | P1 |
| P3 bramka `operational-ai`; T12 sandbox operacyjny | pdi, tf | P2 |
| A1–A3 assistant z konfiguracją „dyspozytor EV” | assistant (nowe repo) | G1, K1, P3, FL1 |
| K6 jedno wydanie linii EV (`ev-v<wersja>`: pack-ev, claim-pack-ev, MCP); C6 ci_for_sdlc na słowniku z wydania; tf instaluje pack-ev z linii (T13) | ev-intelligence, ci_for_sdlc, tf | K5, T13 |
| R4 macierz uprawnień + T8 egzekwowanie w hookach | ai-registry, tf | R3 |
| R5 księga wartości + S2 eksport z ShipScope + G3 adopcja z bramki | ai-registry, ShipScope, ai-gateway | R1, S1 |
| P6/R7 DPIA jako artefakt fazy; C5 wymiar gotowości `ai` | pdi, tf, ai-registry, ci_for_sdlc | R2 |
| E2 wynik evtest do B5 | ev-testing, pdi | P4 |

**Kryterium wyjścia:** pierwszy asystent dla biznesu działa na żywych danych w poziomie 3 z oceną trafności;
kontroling widzi koszt i efekt jednej inicjatywy w jednym miejscu; żaden agent operacyjny nie ma `execute` bez
wpisu w macierzy.

### Fala 4 — Konsolidacja (tygodnie 21–26)

X1 archiwizacja ev-team-factory (i claude-team-factory po sprawdzeniu), X2/C3 ci_for_sdlc na packach tf, usunięcie
`pack-ev` z repo tf (po K6 instalowany z linii EV), R6 metryki modeli (drift, % korekt), A4 druga konfiguracja
asystenta, T11 `pack-retail` jako druga linia (jeśli retail wchodzi), E3 wpis dla V7 evtest.

**Kryterium wyjścia:** żadne repo suity nie zawiera treści EV poza przypiętymi kopiami z wydania linii; nocny test
parity ma zero różnic między `pack-ev`, `claim-pack-ev` i MCP tej samej wersji.

### Co w pierwszych 6 tygodniach i dlaczego

Zgodnie z oceną: **bramka** (odblokowuje 03, 05, 07), **inwentarz + klasyfikacja** (04, warunek pilotaży na żywych
danych) i **operating model z RACI** (06, bez niego bramki pdi nie mają kto zatwierdzać). Z przeglądu repo dochodzi
czwarta, tania: **instalacja tf w pdi** (P7) — bez niej `repo-standard-check` z fali 2 jako pierwsze oflaguje repo
autora, co podważy wiarygodność standardu.

## 5. Decyzje do podjęcia przed startem

| ID | Decyzja | Rekomendacja | Powód |
|---|---|---|---|
| D-P1 | ai-gateway: buy (LiteLLM/Portkey-class) + build polityki, czy build od zera | **buy + build** | routing, klucze i logi są towarem; wartość jest w polityce danych i w integracji z inwentarzem |
| D-P2 | Rejestr systemów AI jako nowa aplikacja `ai-registry` czy moduł pdi | **nowa aplikacja** | inny odbiorca (compliance, kontroling), inny obiekt (system z cyklem życia, nie decyzja), inny poziom dostępu; pdi dostaje tylko typ bramki i link |
| D-P3 | Kontrakt do osobnego repo (D1: „przy czwartym konsumencie”) | **tak, w fali 1** | ai-gateway i ai-registry to konsumenci 4 i 5; przypięte kopie już działają (tf #93, ci_for_sdlc #85) |
| D-P4 | Operating model: kto zatwierdza B1–B5, SLA, eskalacja, Business Owner pilotażu, RACI CoE ↔ zespoły | **spisać w fali 1, tydzień 1–2** | to decyzja organizacyjna, nie kod; blokuje fale 2–3 |
| D-P5 | Instalacja tf w pdi i migracja ci_for_sdlc na packi (odłożone 2026-10-28) | **pdi w fali 1, ci_for_sdlc w fali 4** | pdi: tanie, rekomendacja z TODO.md gotowa; ci_for_sdlc: 100 skilli, zrobić po parity i po `repo-standard-check` |
| D-P6 | Jeden język instrukcji dla agentów — **rozstrzygnięte 2026-12-19: angielski** ([DO6](decyzje.md)) | **polski w fabryce, angielski tylko w repo publikowanych na zewnątrz (ShipScope, Flags)** — albo odwrotnie, ale jedna reguła; przy suicie SaaS raczej **angielski w suicie, polski dopuszczalny w liniach domenowych** | dziś trzy style; `repo-standard-check` musi wiedzieć, czego pilnować |
| D-P7 | Suita generyczna jako SaaS; EV wydzielone do linii EV Intelligence z jednym źródłem wiedzy (§3.5) | **przyjęte kierunkowo 2026-11-10**; do zapisania w `decyzje.md` z zakresem K5/K6/T13/C6 | trzy kopie wiedzy EV już się rozjeżdżają; fabryka i Definition Intelligence muszą być bez domeny, żeby dało się je sprzedać |
| D-P8 | Nazwy produktów (§9) | **przyjęte 2026-11-10**: Delivery Intelligence Suite; produkty „Delivery Intelligence + funkcja” ze skrótem DI (DI Decision, DI Definition, DI Release, DI Release Control, DI Agent Factory, DI Model Gateway, DI AI Registry, DI Assistant); ShipScope i Quorum tylko jako nazwy kodowe repo | nazwa mówi, za co klient płaci; jeden kształt nazwy w suicie i w linii EV |
| D-P9 | Pierwsza platforma wspólnej aplikacji kanałów (§3.7): Slack czy Teams | **ta, której używają zespoły pilotażu** | jedna platforma na start; druga dopiero po potwierdzeniu, że kanał jest używany |
| D-P10 | Nazwa i status aplikacji kanałów: osobna usługa wspólna („DI Channels”, nazwa robocza) czy część DI Assistant | **osobna usługa wspólna, budowana przed asystentem** | służy pięciu produktom, nie tylko asystentowi; bot asystenta to ta sama aplikacja |
| D-P11 | Gdzie mieszka warstwa spotkania z koncepcji Refinement Intelligence (§3.8) | **sprintdeck jako pokój refinementu** | pokój, rundy i podsumowanie już są; inaczej to samo powstanie w trzech miejscach |

Poza tym otwarte od wcześniej i potrzebne tu: **G8** (narzędzie incydentów → S1), **G6/P1** (jedna platforma →
P8), **DA4** (stack usługi pdi → ten sam dla ai-registry), płatność **GitHub Actions** (→ T5, E1).

## 6. Ryzyka

| Ryzyko | Skutek | Zabezpieczenie |
|---|---|---|
| Trzy nowe repo naraz przy jednoosobowym zespole | rozproszenie, nic nie dochodzi do „działa samo” | fala 1 tylko G1 i R1 w formie plików; assistant dopiero w fali 3 |
| Scalenie wiedzy EV (K5) rozciąga się i blokuje K6 | tf i ci_for_sdlc dalej na kopiach, suita „prawie” generyczna | K5 temat po tematu wg taksonomii, każdy temat osobny PR; do K6 kopie zostają z testem parity; żadna faza suity nie czeka na K5 |
| Bramka jako pojedynczy punkt awarii dla wszystkich aplikacji | przestój AI we wszystkich produktach | tryb awaryjny per aplikacja (ci_for_sdlc już działa bez AI po limicie, T4); SLO i status jak w ShipScope (`SLO.pl.md`) |
| Polityka danych zbyt ostra | asystent bez dostępu do danych, które są mu potrzebne | klasy danych per system (R2), nie globalnie; decyzja właściciela danych (Data Owner z RACI) |
| Operating model spisany, ale nieprzyjęty przez organizację | bramki dalej bez zatwierdzających | P1 jako decyzja z datą przeglądu i miarą: % bramek zatwierdzonych w SLA (z pdi `stats.py`) |
| Brak dostępu do CPMS i stagingu | E1/E2 nie wchodzą | ev-testing działa na mock CPMS i SteVe; required check najpierw na nich |
| Koszt evali w CI | zestawy płatne na każdym PR | eval-gate z budżetem i progiem (jak `skill_gate.py`); pełny zestaw tylko na `main` i co noc |

## 7. Czego ocena nie uwzględniła, a repo pokazują

- **Jev** (prompt-injection, cytaty z `sdlc-proba`) jest już w tf jako hooki `jev_guard.py`/`jev_client.py` — zadanie
  z 03 „osłona przed injection” jest zrobione tam, gdzie powinno; brak tylko eksportu zdarzeń do dziennika (T7).
- **Poziomy autonomii i licznik akceptacji** w pdi (DA1/DA2: obniżenie poziomu po 95% szkiców bez zmian w 30
  decyzjach) to gotowa mechanika dla cyklu życia modelu (T9) i dla „% korekt przez człowieka” (R6) — nie trzeba
  wymyślać nowej.
- **ev-domain-intelligence** ma manifest uruchomienia, czyli odtwarzalność raportu AI — ocena wymienia to w 04,
  ale to także gotowe pole inwentarza (D1), nie osobne zadanie.
- **ci_for_sdlc** ma już limit kosztu AI per przestrzeń i panel operatora (T4) — bramka nie zastępuje tego,
  tylko dodaje poziom organizacji.

## 8. Poza zakresem tego planu

Ten plan to **platforma i governance dla AI w wytwarzaniu oprogramowania** plus pierwszy pilot asystenta
operacyjnego. Ocena siedmiu obszarów, z której wyszedł, była oceną inżynierską, więc plan **nie jest** pełnym
programem wdrożenia AI w organizacji. Brakuje w nim ośmiu rzeczy; żadna nie powinna trafić do repozytoriów jako kod,
ale każda musi mieć właściciela i dokument, zanim platforma zacznie być używana poza zespołem autora.

| # | Obszar | Czego nie ma | Co w planie tego dotyka | Gdzie to powinno żyć |
|---|---|---|---|---|
| Z1 | **Portfel przypadków użycia** | lista procesów biznesowych, które dostaną AI, kolejność, oczekiwany efekt, ocena (RICE/WSJF) | bez niego ai-registry (R1) i księga wartości (R5) są puste; assistant (A1) ma tylko jedną konfigurację | dokument sponsora biznesowego; narzędzia są (triaż pdi, `proc-product-discovery`, `proc-lean`) |
| Z2 | **Ludzie i zmiana** | szkolenia, ścieżki kompetencji, zasady dopuszczalnego użycia AI przez pracowników, komunikacja, adopcja mierzona u ludzi, nie tylko w logach bramki | AI Champion i Data Owner to role w RACI (T10, P1), nie program | HR i CoE; polityka użycia AI jako krótki dokument w fali 1, obok operating modelu |
| Z3 | **Fundament danych i MLOps** | platforma danych, jakość i pochodzenie danych, cechy, trening i serwowanie modeli predykcyjnych | `pack-data` (T1) daje metodę i standard, eval-gate (T4) bramkę; infrastruktury nie ma | osobny plan; obszar 01 szacuje, że to 30–50% kodu programu |
| Z4 | **AI zwrócone do klienta** | czat dla kierowców, reklamacje, personalizacja: zgody, RODO wobec klientów, obowiązki informacyjne z Aktu o AI, ryzyko reputacyjne | assistant jest dla pracowników; DPIA (P6) i klasyfikacja (R2) obejmą też te systemy, gdy powstaną | portfel (Z1) decyduje, czy i kiedy; wtedy osobny plan z prawnikiem |
| Z5 | **Zgodność formalna** | ocena zgodności i rejestracja systemów wysokiego ryzyka, umowy z dostawcami modeli (DPA, region, retencja), licencje danych, ubezpieczenie, audyt zewnętrzny | inwentarz (R1) i polityka danych (R2) są wejściem do tego, nie wynikiem; licencja eMIP/Gireve już jest otwarta w ev-intelligence | compliance i dział prawny |
| Z6 | **Bezpieczeństwo operacyjne AI** | procedura incydentu AI (prompt injection na produkcji, wyciek przez model, halucynacja ze skutkiem), red teaming, monitoring nadużyć | plan ma prewencję (hooki, sandbox T12, bramka G2), nie reakcję; skill `ops-security-operations` jest, procedury nie | SOC/bezpieczeństwo; procedura incydentu AI jako krótki dokument w fali 1 |
| Z7 | **Organizacja, budżet, dostęp** | skład i etaty CoE, budżet na modele i infrastrukturę, zakupy (silnik bramki, narzędzie incydentów G8), SSO i role dla trzech nowych aplikacji | operating model (P1) nazywa role, nie etaty; S4 daje listę kontrolną bezpieczeństwa, nie tożsamość | sponsor i IT; decyzja o tożsamości wspólnej (jak G6/P1 dla jednej platformy) |
| Z8 | **Infrastruktura modeli** | buy czy host, GPU, regiony, koszt jednostkowy | skill `ops-ai-inference` jest; bramka (G1) ukrywa wybór przed aplikacjami, ale go nie podejmuje | decyzja architektoniczna po portfelu (Z1), bo zależy od wolumenu i klas danych |

Do tego jedno założenie planu, które w organizacji przestaje być prawdą: **zdolność wykonawcza**. Plan zakłada
jednoosobowy zespół pracujący w sesjach Claude Code. Wdrożenie poza tym zespołem wymaga ludzi po stronie zespołów
produktowych i biznesu (właściciele danych, zatwierdzający bramki, użytkownicy pilotażu), których plan nie nazywa
i nie szacuje.

**Jak to domknąć.** Nadrzędny dokument „program AI w organizacji” z ośmioma obszarami powyżej, w którym ten plan
jest jedną z części. Właścicielem jest sponsor biznesowy, nie CoE. Pierwszy krok to portfel (Z1), bo wyznacza,
co wchodzi do inwentarza, do księgi wartości i do asystenta. Dwa krótkie dokumenty (polityka użycia AI z Z2,
procedura incydentu AI z Z6) można napisać już w fali 1, obok operating modelu, bo nie zależą od portfela.

## 9. Nazwy produktów (D-P8, przyjęte 2026-11-10)

Zestaw jest sprzedawany jako SaaS, więc nazwy mówią, za co klient płaci. Wzorzec: **nazwa zestawu + funkcja**
(jak Dynamics 365 Sales, Adobe Experience Manager). Pełna forma w ofercie, umowach i marketingu; skrót **DI** w
produkcie (nawigacja, nazwy repo, rozmowa). Klient widzi tylko „Delivery Intelligence + funkcja”; dotychczasowe
nazwy ShipScope i Quorum stają się nazwami kodowymi repozytoriów, nie nazwami dla klienta.

| Repo (nazwa kodowa) | Pełna nazwa | Skrót | Jedno zdanie |
|---|---|---|---|
| cały zestaw | **Delivery Intelligence Suite** | DIS | od zgłoszenia do skutku u użytkownika, z decyzjami ludzi i pracą agentów w jednym procesie |
| pdi | **Delivery Intelligence Decision** | DI Decision | rejestr decyzji, bramki, poziomy autonomii, ocena skutku |
| ci_for_sdlc (Quorum) | **Delivery Intelligence Definition** | DI Definition | czy wiemy, co budujemy: gotowość, konflikty źródeł, drift |
| evdt-service-shipscope (ShipScope) | **Delivery Intelligence Release** | DI Release | co naprawdę jest u użytkowników, metryki przepływu |
| evdt-shipscope-flags | **Delivery Intelligence Release Control** | DI Release Control | przełączniki per serwis i środowisko, kolejność, audyt |
| tf | **Delivery Intelligence Agent Factory** | DI Agent Factory | standard, skille i zabezpieczenia agentów w każdym repo |
| ai-gateway | **Delivery Intelligence Model Gateway** | DI Model Gateway | jeden punkt wywołań modeli: polityka danych, koszt, log (nie powstaje: DS5, 2026-12-15) |
| ai-registry | **Delivery Intelligence AI Registry** | DI AI Registry | inwentarz systemów AI, klasa ryzyka, dziennik agentów, księga wartości |
| assistant | **Delivery Intelligence Assistant** | DI Assistant | kanał dla biznesu nad tymi samymi danymi, z nadzorem człowieka |
| channels (dopisane 2026-11-21; nazwa robocza, D-P10) | **Delivery Intelligence Channels** | DI Channels | jedna aplikacja Slack/Teams dla całej suity: powiadomienia, pytania i decyzje tam, gdzie ludzie pracują |
| team (dopisane 2026-11-19; na start ekran w konsoli pdi) | **Delivery Intelligence Team** | DI Team | tablica „Now”: co dzieje się teraz, kto uruchomił AI, co czeka na decyzję; „Ask team” dla decyzji |

Dwie funkcje mają dwuczłonową nazwę celowo: „Factory” bez „Agent” nie mówi, co fabryka produkuje, a „Registry” bez
„AI” brzmi jak rejestr dostaw.

Linia domenowa ma ten sam kształt nazwy: **EV Intelligence** + funkcja — **EV Intelligence Knowledge**
(ev-intelligence: wiedza, pack, słownik, MCP), **EV Intelligence Reliability** (ev-testing), **EV Intelligence
Domain Reports** (ev-domain-intelligence); skróty EVI Knowledge, EVI Reliability, EVI Domain Reports [nazwy robocze].

**Konsekwencje.** (1) Redesign (sesja z 2026-11-10) i plansza marki ci_for_sdlc używają nazwy Quorum; po tej
decyzji logo i `<title>` idą na „DI Definition”, a Quorum zostaje w nazwach plików i historii. (2) Nazwy repo
nie zmieniają się teraz; zmiana nazw repozytoriów to osobna decyzja przy wydzielaniu kontraktu (D-P3), bo
przypięte kopie i workflowy odwołują się do nich. (3) Dostępność znaków i domen nie była sprawdzana
[niezweryfikowane]; „Delivery Intelligence” jest frazą opisową, więc jako znak słowny może być trudna do ochrony.
(4) Odrzucone warianty (rodzina morska; „Quorum + funkcja”; funkcja bez prefiksu) są w historii rozmowy
z 2026-11-10.

## 10. Do przemyślenia: wersje technologii w DI Agent Factory (T14)

**Pytanie właściciela (2026-11-10, zredagowane).** Fabryka powinna kontrolować wersje technologii. Po pierwsze,
po instalacji w projekcie musi sama rozpoznać, na jakiej wersji stoi oprogramowanie (np. Java 17 czy 21, Angular 19
czy 22), sięgnąć po dokumentację tej wersji i ustawić skille w `pack-it` pod nią. Po drugie, musi radzić sobie
z kilkoma wersjami naraz: gdy firma ma dwie aplikacje w różnych wersjach Javy, każda powinna dostać skille
dopasowane do swojej wersji, a nie jeden wspólny opis. Czy to jest możliwe?

**Odpowiedź (stan tf 9.15.0, sprawdzony w repo).** Tak; połowa już działa, półautomatycznie.

| Co | Dziś | Luka |
|---|---|---|
| Rozpoznanie wersji | hook `detect_stack.py` na starcie sesji: `node_modules` → lockfile → `package.json`; Java z `pom.xml` (`maven.compiler.release`, `java.version`), `build.gradle(.kts)`, `.java-version`; Python z `pyproject.toml`; rejestr `pack-it/technologies.json` mapuje pakiet → skill | czyta jeden katalog; monorepo i „dwie aplikacje” to dwa ręczne uruchomienia |
| Wersja w skillu | `skill.meta.json`: `based_on`, `min_supported`, `verified_with`, `sources`, `constraints` (np. Angular 22 ↔ TypeScript 6.0.x); sekcja „Zależne od wersji” w `SKILL.md` (Java 17 i 21; Angular 17–22) | jeden skill opisuje wszystkie wersje naraz: agent w aplikacji na Javie 17 widzi też wiersze o 21 i sam musi ich nie użyć; koszt tokenów i źródło pomyłek |
| Reakcja na niezgodność | statusy `OK` / `SKILL_OUTDATED` / `PROJECT_OLDER` / `MISSING_SKILL`; skill `core-stack-sync`: agent sięga po release notes ze źródeł `skill.meta.json` i aktualizuje skill | aktualizacja ręczna, na polecenie, w projekcie; wraca do fabryki PR-em; brak automatu przy `tf install` |
| Aktualność | `freshness.py`: terminy przeglądu treści per skill i prefiks | — |

**Propozycja do przemyślenia.**
1. **Profil stacku per aplikacja**, nie per repo: `detect_stack.py` zapisuje `.tf/stack.json` z listą aplikacji
   (katalog z własnym `pom.xml` / `package.json` / `pyproject.toml`, technologie, wersje); hook ścieżkowy ustala,
   w której aplikacji agent pracuje, i podaje mu właściwy profil.
2. **Skill z wariantami wersji**: zamiast jednej tabeli „Zależne od wersji” pliki `references/v17.md`, `v21.md`,
   `v25.md` i reguła w `SKILL.md` „czytaj tylko plik swojej wersji z profilu”; `build.py` przy instalacji włącza
   tylko pasujący wariant, więc dwie aplikacje na różnych Javach to dwie instalacje tego samego skilla.
3. **Automatyczne dopisanie brakującego wariantu**: gdy wykryta wersja nie ma pliku (np. Java 25), `tf install`
   uruchamia procedurę z `core-stack-sync` jako zadanie agenta z budżetem: źródła z `skill.meta.json`, release notes
   między `based_on` a wersją projektu, nowy `references/v25.md`, weryfikacja przykładów kompilatorem tej wersji
   (jak dziś `verified_with`), `skill_gate.py`; wynik wraca do fabryki jako PR, żeby następna instalacja już go miała.
4. **Ograniczenia między technologiami per profil**: `constraints` sprawdzane w profilu aplikacji, nie globalnie.

**Ryzyka.** Generowany wariant jest płatny i bez weryfikacji kompilatorem „wie” rzeczy zmyślone; w monorepo trzeba
rozstrzygnąć, co jest aplikacją (najprościej: katalog z własnym manifestem). Szacunek: punkty 1–2 rząd tygodnia
w fabryce, punkt 3 drugi tydzień, bo wymaga ewaluacji na modelu [założenie].

**Otwarte.** Czy wariant per wersja ma być częścią packa generycznego `pack-it`, czy osobnym artefaktem
instalowanym z rejestru wersji (jak packi domenowe w T13)? Czy profil aplikacji ma trafiać do DI AI Registry jako
atrybut wpisu systemu (gdzie działa, na jakiej wersji)?
