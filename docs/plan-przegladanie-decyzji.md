# Przeglądanie i porządkowanie decyzji w DI Suite — plan

**Data:** 2026-12-15 · **Status:** propozycja; decyzje DP1–DP6 do podjęcia przez właściciela, kroki nie zaczęte

## Cel

Decyzje zapisane w pdi (DI Decision) mają być **czytelne dla człowieka w UI suity** i **zapisywalne z dowolnego
miejsca pracy**, które łączy się z suitą:

1. przeglądanie w konsoli DI Decision według obszaru i czasu, z historią zmian kursu;
2. porządkowanie: duplikaty i sprzeczności przy zapisie, tematy, okresowy przegląd przestarzałych decyzji, eksport;
3. podłączenie pdi w dowolnym narzędziu (MCP) oraz w Slacku, potem w Confluence i Jirze.

Praca idzie w tym repo (pdi jako warstwa decyzji suity). Niezależnie od
[planu wydzielenia rdzenia](plan-wydzielenie-rdzenia.md): to, co powstanie tutaj, kopia przejmie przy jej kroku K1.

## Co jest dziś

| Obszar | Stan |
|---|---|
| Konsola `/decisions` („Decision log”) | tabela ostatnich 100 decyzji: ID, typ, treść, CHG, dzień; bez filtrów, strony decyzji, historii zastąpień |
| Wyszukiwanie | `Registry.find`: słowa, `tags`, `since`, `status`, `kind`, `project`, `app`, `applies_to` — tylko dla agenta (MCP `find_decisions`) i `read_api` |
| Dane do porządkowania | w kontrakcie już są: `project`, `kind`, `decision_type`, `tags`, `applies_to`, `supersedes`/`superseded_by`, `assumptions`, `consequences`, `confirmation` |
| Zapis z narzędzi | zdalny serwer MCP z logowaniem suity (claude.ai, Claude Desktop), lokalny (Claude Code), dowolne narzędzie MCP (`integrations/agent-tools/`, `source.kind: agent`) |
| Slack, spotkania | `/decisions-from` w sesji modelu: szkice z cytatami do skrzynki (A5); w samym Slacku nic |
| Eksport | MADR dla `kind: technical` (`pdi-records export-madr`) |
| Confluence, Jira | nic |

## Kroki

Kolejność: najpierw to, co człowiek zobaczy w suicie (P1), potem podłączenie (P2), potem jakość rejestru (P3–P6),
na końcu nowe kanały (P7–P8). Każdy krok: test przed kodem, pełne sprawdzenia zielone, merge za zgodą.

| Krok | Co | Gdzie | Zależy od |
|---|---|---|---|
| **P1** | **Rejestr w konsoli:** filtry (projekt, rodzaj, typ, status, okres, tekst), grupowanie po obszarze (projekt → typ decyzji / komponent z `applies_to`), oś czasu po miesiącach; **strona decyzji** `/decisions/DEC-n` z pełną treścią, założeniami, opcjami, źródłem i łańcuchem zastąpień (co zastąpiła, czym zastąpiona); odczyt dla innych aplikacji suity: `GET /api/v1/decisions` i `/api/v1/decisions/{id}` | pdi | — |
| **P2** | **Podłącz gdziekolwiek:** widok „Connect” w konsoli — adres zdalnego MCP, kroki dla Claude (claude.ai, Desktop, Code), Cursor, Copilot CLI i innych klientów MCP, fragment instrukcji do `AGENTS.md` z nazwą narzędzia; dla klientów bez OAuth — token osobisty (DP6) | pdi | P1 |
| **P3** | **Duplikaty i sprzeczności przy zapisie:** `present_decision_draft` zwraca podobne obowiązujące decyzje (ten sam projekt/obszar, wspólne słowa, `applies_to`); karta i strona szkicu je pokazują; człowiek wybiera: zastąp DEC-n (`supersedes`), zapisz obok, anuluj. Sprzeczność ocenia model z cytatem z obu decyzji, pdi sprawdza cytaty (wzorzec A5/strażnika), decyduje człowiek (DP3) | pdi | P1 |
| **P4** | **Przegląd okresowy:** lista „do przeglądu” w konsoli i `pdi-records review`: decyzje starsze niż próg dla rodzaju bez potwierdzenia, z założeniami bez sygnału, z obszarem zmienionym po decyzji; przyciski „nadal obowiązuje” (data przeglądu), „zastąp” (szkic z `supersedes`), „wycofaj” (DR5) (DP4) | pdi | P1 |
| **P5** | **Tematy:** grupowanie decyzji w tematy przez `tags` (bez zmiany kontraktu, DP2); model proponuje tematy dla decyzji bez tagów, człowiek zatwierdza w konsoli; widok rejestru według tematów | pdi | P1, P3 |
| **P6** | **Eksport:** strona „stan decyzji projektu” (Markdown/HTML, obowiązujące według obszaru, z historią zmian) z konsoli i `pdi-records export`; MADR jak dziś | pdi | P1 |
| **P7** | **Slack:** skrót przy wiadomości „Record decision” w aplikacji DI Channels → wątek trafia do pdi jako prośba o szkic → szkic z cytatami (A5) czeka na zatwierdzenie w konsoli; link do zapisanej decyzji wraca do wątku (DP5) | di-channels + di-contract + pdi | P3 |
| **P8** | **Confluence i Jira:** aplikacja Atlassian (Forge): w Jirze panel decyzji powiązanych z zadaniem i „Record decision” z komentarza; w Confluence makro listy decyzji (filtry jak P1) i „Record decision” z zaznaczonego tekstu (DP6) | nowe repo + pdi (`read_api`) | P1, P7 |

## Do decyzji

| # | Pytanie | Rekomendacja |
|---|---|---|
| **DP1** | Gdzie jest UI przeglądania | konsola DI Decision (aplikacja suity z przełącznikiem aplikacji); inne aplikacje suity czytają przez `read_api` |
| **DP2** | Tematy: istniejące `tags` czy nowe pole kontraktu | `tags` — bez zmiany kontraktu; nowe pole dopiero, gdy tagi nie wystarczą |
| **DP3** | Sprzeczność: kto ją stwierdza | model proponuje z cytatami z obu decyzji, pdi sprawdza cytaty, decyduje człowiek; nigdy automat |
| **DP4** | Progi przeglądu i zapis wyniku | progi w operating modelu (domyślnie: `technical` 6 mies., `product`/`intent` 3 mies., reszta 12 mies.); wynik „nadal obowiązuje” jako wpis w historii decyzji, bez zmiany jej treści |
| **DP5** | Slack: przez DI Channels czy osobna aplikacja Slack w pdi | przez DI Channels (jedna aplikacja Slack w suicie); nowe zdarzenie w di-contract dla prośby o szkic |
| **DP6** | Confluence/Jira i klienci MCP bez OAuth | jedna aplikacja Forge w nowym repo; token osobisty o ograniczonym zakresie (tylko szkic i odczyt), wydawany w konsoli |

## Ryzyka

| Ryzyko | Co z nim robimy |
|---|---|
| Wykrywanie duplikatów i sprzeczności daje szum (jak strażnik bez kalibracji) | podobieństwo tylko jako podpowiedź; sprzeczność wymaga cytatów; miary trafności jak u strażnika |
| Przegląd okresowy zamienia się w spam | lista w konsoli, nie powiadomienia; powiadomienie tylko w dziennym skrócie |
| P7–P8 wymagają zmian w innych repo | osobna zgoda na dołączenie repo i zmianę kontraktu przed krokiem |
| Konsola `console.py` (3 675 linii) rośnie dalej | widoki rejestru w osobnym module (`pdi/decision_views.py`), konsola tylko je podpina |
