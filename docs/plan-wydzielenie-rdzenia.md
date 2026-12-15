# Plan: rdzeń pdi jako samodzielny produkt (rejestr decyzji „podłącz gdziekolwiek”)

**Data:** 2026-12-15 · **Status:** propozycja do decyzji właściciela, nic nie jest zrobione

> **⚠ Praca odbywa się w osobnym repozytorium — na kopii pdi, nie w tym repo.**
>
> - Krok K1 zakłada **nowe repozytorium** i kopiuje do niego pdi z `main` na dzień startu. Cała dalsza praca
>   z tego planu (wycinanie, przeróbki, nowe funkcje) idzie **wyłącznie w kopii**.
> - **Tego repo (`dbqm45/pdi`) nie zmieniamy** z powodu tego planu: ani kodu, ani kontraktu, ani konfiguracji.
>   pdi dalej działa jako warstwa decyzji suity, z tf, ci_for_sdlc, ShipScope i DI Identity.
> - Ten dokument jest jedyną zmianą w pdi związaną z wydzieleniem; w kopii stanie się jej planem startowym.
> - Poprawki odkryte w kopii, które przydałyby się też w pdi, trafiają tu osobno, każda za zgodą właściciela —
>   nie przez synchronizację repozytoriów.

## 1. Cel

Produkt, który można podłączyć w dowolnym miejscu pracy (narzędzie agentowe z MCP, Slack, spotkanie), żeby
decyzje były **zapisywane** w chwili, gdy zapadają, a potem **porządkowane** w sposób zrozumiały dla człowieka:
według obszaru, w czasie, z widocznymi zmianami kursu, duplikatami i sprzecznościami. Bez SDLC, bram, faz tf
i aplikacji suity.

To powrót do kierunku z [dokumentu 14](14-pdi-standalone.md) („pdi standalone”, 2026-10-23), od którego pdi
odeszło, rosnąc w warstwę decyzji całego SDLC.

## 2. Stan wyjściowy (pdi, 2026-12-15)

- `src/pdi/`: 19 272 linie w 60 modułach plus `stack/` (1 828 linii, `sdlc`).
- Zapis działa bez suity: tryb lokalny potrzebuje tylko `PDI_REGISTRY_PATH` i `PDI_DECIDED_BY`.
- Rejestr to pliki Markdown z nagłówkiem YAML (`decisions/DEC-nnnn.md`), sprawdzane przez `pdi-validate`.
- Schemat decyzji to przypięta kopia z `dbqm45/di-contract` (0.38.0); zdalny serwer loguje tokenem suity.
- **Walidacja z dokumentu 14 §6 (W1–W4) nie została zrobiona**: `eval/dogfood/podsumowanie.md` jest pustym
  szablonem. Nie wiemy jeszcze, czy rejestr jest czytany, a nie tylko pisany (W3).

## 3. Podział modułów

### 3.1 Rdzeń — przenoszony bez zmian (≈1 730 linii)

| Moduł | Linie | Rola |
|---|---|---|
| `registry` | 567 | rejestr: zapis, odczyt, `supersedes`, render pliku decyzji |
| `drafts` | 187 | szkic → zatwierdzenie przez człowieka → zapis |
| `capture` | 112 | szkice decyzji z wątków Slacka i transkrypcji spotkań |
| `validate` | 141 | `pdi-validate` |
| `madr` | 186 | eksport decyzji technicznych do ADR (MADR) |
| `mcp_app` | 203 | karta zatwierdzenia szkicu w rozmowie (MCP Apps) |
| `autonomy` | 198 | odsetek szkiców zatwierdzonych bez zmian |
| `applies_to` | 50 | czego (jakich ścieżek) dotyczy decyzja |
| `contract` | 85 | ładowanie schematów |

### 3.2 Rdzeń — przenoszony z przycięciem (≈6 060 linii przed przycięciem)

| Moduł | Linie | Co zostaje | Co odpada |
|---|---|---|---|
| `mcp_server` | 1 054 | ok. 10 z 45 narzędzi: `present_decision_draft`, `record_decision`, `find_decisions`, `get_decision`, `list_decision_changes`, `propose_decisions_from_conversation`, `approve/reject_decision_draft` (tylko karta), `guardian_*`, `autonomy_report` | skrzynka, zgłoszenia (PRB), zmiany (CHG), ślad, prognozy, ShipScope, terminy, uruchamianie faz |
| `console` | 3 675 | widoki `/decisions`, `/drafts`, `/autonomy`, logowanie | `/board`, `/inbox`, `/problems`, `/flow`, `/trace`, `/discuss`, `/operating-model`, `/now`, SSE postępu |
| `guardian` | 705 | parowanie sygnałów z założeniami, miary, kryterium zatrzymania | zależność od `inbox` (pozycje `basis_invalidated`) i `service_catalog` → własna kolejka przeglądu w rdzeniu |
| `records` | 179 | polecenia na rejestrze, eksport, strażnik | skrzynka sesji, wyłącznik agentów, katalog usług |
| `stats` | 151 | liczby rejestru i szkiców | zmiany, eskalacje, prognozy |
| `mcp_auth` | 295 | — | logowanie tokenem suity → zastąpić prostym (§5.2) |

### 3.3 Warstwa SDLC i suity — nie przenosimy (≈11 480 linii + `stack/`)

Skrzynka bramek i orkiestracja (`inbox`, `flow`, `changes`, `dispatch`, `dispatch_local`, `phase_*`, `pr_loop`,
`pr_state`, `plan_choice`), zgłoszenia (`problems`, `problem_capture`, `channel_problems`, `stale`, `form`),
skutek i prognozy (`impact`, `forecast`, `trace`, `delays`, `process`, `quality`, `di_quality`), zespół i kanały
(`consult`, `agenda`, `escalate`, `team_notify`, `waiting`, `notify`, `sprintdeck`, `session_inbox`), operating
model i suita (`operating_model`, `service_catalog`, `runs`, `agents_pause`, `suite_*`, `github_app`,
`change_files`, `receiver`, `read_api`, `context`, `design`, `phase_decisions`), `stack/`.

Gdyby ta warstwa kiedyś miała korzystać z kopii, podpina się do rdzenia przez jego API — to decyzja na później,
nie część tego planu.

### 3.4 Testy

Do kopii idą: `test_registry`, `test_drafts`, `test_capture`, `test_validate`, `test_madr`, `test_mcp_app`,
`test_autonomy`, `test_applies_to`, `test_contract`, `test_guardian*` (po przeróbce kolejki), `test_records`,
`test_stats`, `test_mcp_server` i `test_console` (przycięte do przenoszonych narzędzi i widoków), `drafting.py`.

## 4. Narzędzia i punkty zapisu w produkcie

| Gdzie | Jak | Stan w pdi |
|---|---|---|
| Claude Code | MCP + `/record-decision`, `/decisions-from` | działa |
| claude.ai, Claude Desktop | zdalny serwer MCP | działa (logowanie suity → do wymiany) |
| Cursor, Copilot CLI, inne z MCP | `source: {kind: agent, tool}` + `integrations/agent-tools/` | działa |
| Slack | wątek przez `/decisions-from`; skrót przy wiadomości | wątek działa, skrót do zbudowania |
| Spotkanie | transkrypcja przez `/decisions-from` | działa |
| Confluence, Jira | rozszerzenie albo aplikacja | do zbudowania (dokument 14, etap 4) |

## 5. Co trzeba zbudować w kopii

### 5.1 Własny schemat

Schemat decyzji przenosimy do kopii jako jej własny (punkt startu: `decision.schema.json` z kontraktu 0.38.0,
bez pól suity: `decided_as`, eskalacja, bramki). Wersjonowanie w kopii, niezależne od `di-contract`.
Zgodność z kontraktem suity — tylko jeśli właściciel zdecyduje (§7).

### 5.2 Proste logowanie

Tryb lokalny bez logowania (jak dziś). Tryb zdalny: token API albo OAuth dowolnego dostawcy zamiast tokenów
DI Identity. Role: czyta / zapisuje / administruje.

### 5.3 Porządkowanie dla człowieka — najsłabsza część dziś

Dziś rejestr dobrze się przeszukuje (agent przez `find_decisions`), ale słabo przegląda. Do zbudowania:

1. **Widok według obszaru i osi czasu** — projekt → obszar (`applies_to`, typ decyzji) → decyzje w czasie,
   z łańcuchem zastąpień widocznym jako historia zmiany kursu.
2. **Duplikaty i sprzeczności** — przy zapisie szkicu: podobne decyzje w tym samym obszarze; „ta decyzja
   przeczy DEC-n” jako pytanie do człowieka, nie automat.
3. **Tematy** — grupowanie decyzji w tematy (propozycja modelu, zatwierdza człowiek), żeby rejestr czytało się
   jak spis treści, a nie listę ID.
4. **Przegląd okresowy** — co się zestarzało: decyzje z założeniami bez sygnału od dawna, obszary bez decyzji
   mimo zmian, decyzje do potwierdzenia albo zastąpienia.
5. **Eksport** — ADR (jest), Markdown do wiki, jedna strona „stan decyzji projektu”.

### 5.4 Wtyczki

Skrót w Slacku przy wiadomości („Record decision”), potem Confluence i Jira — po walidacji (§6, K0).

## 6. Kroki

| Krok | Co | Gdzie | Warunek wejścia |
|---|---|---|---|
| **K0** | Walidacja W1–W4 z dokumentu 14 §6 przez 10 dni roboczych na dzisiejszym pdi w trybie lokalnym (tylko używanie, bez zmian w kodzie pdi); wynik zapisany w kopii po K1 | używanie pdi | — |
| **K1** | Nowe repozytorium, kopia pdi z `main` (§7: z historią czy bez) | **nowe repo** | W1–W4 spełnione albo decyzja właściciela, że idziemy mimo to |
| **K2** | Wycięcie warstwy SDLC (§3.3); testy rdzenia zielone | kopia | K1 |
| **K3** | Przycięcie modułów z §3.2; strażnik z własną kolejką przeglądu | kopia | K2 |
| **K4** | Własny schemat (§5.1) i proste logowanie (§5.2) | kopia | K3 |
| **K5** | Porządkowanie: widok obszar/czas i duplikaty/sprzeczności (§5.3 p. 1–2) | kopia | K4 |
| **K6** | Tematy, przegląd okresowy, eksport (§5.3 p. 3–5) | kopia | K5 + odczyt W3 z K0 |
| **K7** | Wtyczki: Slack, potem Confluence i Jira (§5.4) | kopia | K5 |

Każdy krok po K1: test przed kodem, pełne sprawdzenia kopii zielone, merge za zgodą właściciela.

## 7. Decyzje właściciela przed K1

| # | Pytanie | Opcje |
|---|---|---|
| W-1 | Nazwa produktu i repozytorium | — |
| W-2 | Kopia z historią git czy od czystego commita | historia: widać, skąd kod; czysto: mniejsze repo, brak śladów suity |
| W-3 | Licencja kopii | MIT jak dziś / zastrzeżona / inna |
| W-4 | Czy kopia zachowuje zgodność z kontraktem suity (import/eksport decyzji między pdi a kopią) | tak / nie / tylko eksport |
| W-5 | Gdzie działa tryb zdalny | własny serwer / chmura / tylko lokalnie na start |
| W-6 | Czy K0 jest warunkiem K1 | tak (zalecane) / nie |

## 8. Ryzyka

| Ryzyko | Co z nim robimy |
|---|---|
| Rejestr pisany, nie czytany (W3) — produkt bez wartości | K0 przed K1; K6 dopiero z wynikiem W3 |
| Dwie kopie kodu rozjeżdżają się | świadomie: pdi i kopia to osobne produkty; poprawki przenoszone pojedynczo, za zgodą |
| Przycięcie `mcp_server` i `console` łamie rzeczy niejawnie zależne od SDLC | wycinanie po kroku, z testami przenoszonych narzędzi i widoków przed cięciem |
| Strażnik bez skrzynki traci miejsce na decyzję człowieka | własna kolejka przeglądu w K3, z tymi samymi zasadami (DM8–DM11) |
