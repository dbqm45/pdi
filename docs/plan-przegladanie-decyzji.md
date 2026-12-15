# Przeglądanie i porządkowanie decyzji w DI Suite — plan

**Data:** 2026-12-15 · **Status:** w realizacji — P1 i P2 zrobione (pdi i tf), P2b(a) zrobione; P3 (Connect i tokeny osobiste), P4 (duplikaty i sprzeczności), P5 (przegląd okresowy), P6 (tematy), P7 (eksport) i P8 (Slack) zrobione; DP1–DP9 przyjęte

## Cel

Decyzje zapisane w pdi (DI Decision) mają być **czytelne dla człowieka w UI suity** i **zapisywalne z dowolnego
miejsca pracy**, które łączy się z suitą:

1. przeglądanie w konsoli DI Decision według obszaru i czasu, z historią zmian kursu;
2. **podpowiedzi w trakcie pracy z modelem AI**, gdziekolwiek: gdy prośba człowieka dotyka obszaru, w którym decyzja
   już zapadła albo właśnie zapada, pdi mówi to od razu i proponuje: przejrzyj, dodaj, zastąp;
3. porządkowanie: duplikaty i sprzeczności przy zapisie, tematy, okresowy przegląd przestarzałych decyzji, eksport;
4. podłączenie pdi w dowolnym narzędziu (MCP) oraz w Slacku, potem w Confluence i Jirze.

Praca idzie w tym repo (pdi jako warstwa decyzji suity). Niezależnie od
[planu wydzielenia rdzenia](plan-wydzielenie-rdzenia.md): to, co powstanie tutaj, kopia przejmie przy jej kroku K1.

## Co jest dziś

| Obszar | Stan |
|---|---|
| Konsola `/decisions` („Decision log”) | tabela ostatnich 100 decyzji: ID, typ, treść, CHG, dzień; bez filtrów, strony decyzji, historii zastąpień |
| Podpowiedzi | tylko instrukcja serwera MCP i fragment `CLAUDE.md`: „zanim zaproponujesz rozwiązanie, sprawdź `find_decisions`” — zależy od tego, czy model sam o tym pomyśli; decyzji „w trakcie” (szkice, skrzynka) nie widać wcale; w tf `decision_cache.py search` tylko ręcznie |
| Wyszukiwanie | `Registry.find`: słowa, `tags`, `since`, `status`, `kind`, `project`, `app`, `applies_to` — tylko dla agenta (MCP `find_decisions`) i `read_api` |
| Dane do porządkowania | w kontrakcie już są: `project`, `kind`, `decision_type`, `tags`, `applies_to`, `supersedes`/`superseded_by`, `assumptions`, `consequences`, `confirmation` |
| Zapis z narzędzi | zdalny serwer MCP z logowaniem suity (claude.ai, Claude Desktop), lokalny (Claude Code), dowolne narzędzie MCP (`integrations/agent-tools/`, `source.kind: agent`) |
| Slack, spotkania | `/decisions-from` w sesji modelu: szkice z cytatami do skrzynki (A5); w samym Slacku nic |
| Eksport | MADR dla `kind: technical` (`pdi-records export-madr`) |
| Confluence, Jira | nic |

## Kroki

Kolejność: najpierw to, co człowiek zobaczy w suicie (P1), potem podpowiedzi (P2) i podłączenie (P3), potem jakość
rejestru (P4–P7), na końcu nowe kanały (P8–P9). Każdy krok: test przed kodem, pełne sprawdzenia zielone, merge za zgodą.

| Krok | Co | Gdzie | Zależy od |
|---|---|---|---|
| **P1** ✅ | **Rejestr w konsoli:** filtry (projekt, rodzaj, typ, status, okres, tekst), grupowanie po obszarze (projekt → typ decyzji / komponent z `applies_to`), oś czasu po miesiącach; **strona decyzji** `/decisions/DEC-n` z pełną treścią, założeniami, opcjami, źródłem i łańcuchem zastąpień (co zastąpiła, czym zastąpiona); odczyt dla innych aplikacji suity: `GET /api/v1/decisions` i `/api/v1/decisions/{id}`. **Zrobione (2026-12-15):** moduł `pdi/decision_views.py`; Decision log z filtrami (słowa, projekt, rodzaj, typ, status, okres od–do), widokami lista / obszar / czas i liczbą wyników; strona decyzji z opcjami, założeniami, dowodami, skutkami, `applies_to`, potwierdzeniem, terminem przeglądu, linkami, tagami, źródłem i łańcuchem „Replaces / Replaced by”; API z wartościami filtrów (`facets`) i limitem | pdi | — |
| **P2** ✅ | **Podpowiedzi w trakcie pracy:** jedna funkcja pdi `decision_hints(tekst, projekt?, ścieżki?)` — dla tekstu prośby zwraca najwyżej 3 trafne pozycje albo nic: **zapadła** (obowiązujące decyzje z obszaru, także zastąpione z linkiem do następczyni), **w trakcie** (szkic czekający na zatwierdzenie, otwarta pozycja skrzynki: bramka, szkic z rozmowy, konsultacja, eskalacja, alert strażnika, przegląd), z proponowanym ruchem: przejrzyj / dodaj do trwającej / zastąp. Dostępna jako narzędzie MCP `decision_hints` (każdy klient MCP; instrukcja serwera: wołaj na początku prośby o rozwiązanie), `POST /api/v1/hints` (tekst w treści, nie w adresie) i `pdi-records hints` (tekst ze stdin). W Claude Code — hook `UserPromptSubmit` w tf mode-pdi dokleja 1–3 linie do kontekstu bez czekania na model; w Cursorze i innych — reguła z `integrations/agent-tools/`; w konsoli suity — pole „Zanim zdecydujesz” z tymi samymi podpowiedziami (DP7, DP8). **Zrobione (pdi, 2026-12-15):** `pdi.hints`, MCP `decision_hints`, `POST /api/v1/hints`, `pdi-records hints`, pole „Before you decide” w Decision log (każda rola) i strona `/decisions/DEC-n`, reguły w `integrations/`; tf: hook `UserPromptSubmit` `decision_hint.py` w mode-pdi (tf #575, `TF_DECISION_HINTS=0` wyłącza) | pdi + tf (hook) | P1 |
| **P2b** | **Dopasowanie po znaczeniu (embeddingi):** słowa nie łapią parafraz („zadania w tle do bazy” ↔ „kolejka w Postgresie”) ani innego języka. (a) ✅ 2026-12-15: w MCP model rozmowy dopisuje do `text` sedno prośby z synonimami po polsku i angielsku (instrukcja serwera, fragmenty `integrations/`). (b) Mały wielojęzyczny model wektorowy (bez generowania tekstu, ~100 ms): wektor liczony przy zapisie decyzji, szkicu i pozycji skrzynki, indeks w rejestrze; przy prośbie — podobieństwo jako drugi sygnał obok słów, ten sam limit 3 i próg. Najpierw przycisk „nietrafne” w konsoli i miara „pokazane / kliknięte / nietrafne” (DP7), żeby porównać słowa z wektorami na tych samych prośbach. (c) Ocena kandydatów modelem językowym tylko w konsoli („Before you decide”), nie w hooku (DP9) | pdi (+ suita, jeśli model wektorowy jako usługa) | P2 |
| **P3** ✅ | **Podłącz gdziekolwiek:** widok „Connect” w konsoli — adres zdalnego MCP, kroki dla Claude (claude.ai, Desktop, Code), Cursor, Copilot CLI i innych klientów MCP, fragment instrukcji do `AGENTS.md` z nazwą narzędzia; dla klientów bez OAuth — token osobisty (DP6). **(a) Zrobione (2026-12-15):** strona `/connect` w menu konsoli (każda rola): adres z `PDI_MCP_PUBLIC_URL`, kroki dla claude.ai i Claude Desktop, Claude Code, Cursora, VS Code (Copilot) i innych klientów MCP, fragment reguł z nazwą narzędzia (`?tool=`), uruchomienie lokalne; moduł `pdi/connect.py`. **(b) Zrobione (2026-12-15):** tokeny osobiste `pdi_pat_…` (`pdi/personal_tokens.py`) wydawane i odwoływane na stronie Connect przez osobę zalogowaną w suicie; zakres z roli przy wydaniu: odczyt i szkic (editor, admin) albo odczyt (viewer), nigdy zapis decyzji; ważność 7/30/90 dni, najwyżej 10 aktywnych, w pliku tylko skrót SHA-256; przyjmuje je zdalny MCP i `read_api` | pdi | P1 |
| **P4** ✅ | **Duplikaty i sprzeczności przy zapisie:** `present_decision_draft` zwraca podobne obowiązujące decyzje (ten sam projekt/obszar, wspólne słowa, `applies_to`); karta i strona szkicu je pokazują; człowiek wybiera: zastąp DEC-n (`supersedes`), zapisz obok, anuluj. Sprzeczność ocenia model z cytatem z obu decyzji, pdi sprawdza cytaty (wzorzec A5/strażnika), decyduje człowiek (DP3). **Zrobione (2026-12-15):** moduł `pdi/overlap.py` — `similar` (najwyżej 3: co najmniej 3 wspólne rdzenie słów albo ten sam kod z `applies_to`, ten sam projekt albo ogólne, zastąpione prowadzą do obowiązującej) i `flag_contradiction` (oba cytaty sprawdzone, najwyżej 5 na szkic, treść i skrót szkicu bez zmian); `similar` w wyniku `present_decision_draft` i na karcie MCP App; narzędzie MCP `flag_contradiction` (także dla tokenu osobistego „draft”); strona szkicu w konsoli: „Similar decisions in force” z przyciskiem „Approve as replacing DEC-n” (nowy szkic z `supersedes`, od razu zatwierdzony; stary odrzucony z powodem, który mówi agentowi, co zapisać) i „Possible contradictions” z oboma cytatami; reguły w `integrations/` | pdi | P1, P2 |
| **P5** ✅ | **Przegląd okresowy:** lista „do przeglądu” w konsoli i `pdi-records review`: decyzje starsze niż próg dla rodzaju bez potwierdzenia, z założeniami bez sygnału, z obszarem zmienionym po decyzji; przyciski „nadal obowiązuje” (data przeglądu), „zastąp” (szkic z `supersedes`), „wycofaj” (DR5) (DP4). **Zrobione (2026-12-15):** moduł `pdi/review.py` — powody `age` (próg dla rodzaju od decyzji albo ostatniego przeglądu, `review_by` ma pierwszeństwo), `silent_assumptions` (założenia nośne bez sygnału strażnika od połowy progu), `area_changed` (późniejsza decyzja o tym samym kodzie); progi domyślne z DP4, zmiana w `review.yaml`; strona „Review” w menu konsoli (lista dla każdej roli, przyciski dla editor i admin): „Still in force” (wpis w `decision-reviews/log.jsonl` z commitem, treść bez zmian; historia „Reviews” na stronie decyzji), „Replace” i „Withdraw” (nowa decyzja człowieka z `supersedes`; wycofanie jako „Wycofujemy DEC-n…”, DR5); `pdi-records review [--project]` (JSON) | pdi | P1 |
| **P6** ✅ | **Tematy:** grupowanie decyzji w tematy przez `tags` (bez zmiany kontraktu, DP2); model proponuje tematy dla decyzji bez tagów, człowiek zatwierdza w konsoli; widok rejestru według tematów. **Zrobione (2026-12-15):** moduł `pdi/topics.py` (temat = tag małymi literami; propozycje i zatwierdzone przypisania w `decision-topics.json` z commitem, treść decyzji bez zmian); MCP `decisions_without_topics` (decyzje bez tematu i tematy w użyciu) i `propose_topics` (1–3 tematy, także dla tokenu osobistego „draft”); konsola: strona `/decisions/topics` z propozycjami (zatwierdź z poprawką albo odrzuć — editor, admin), link z Decision log, filtr „Topic” i widok „topic” w rejestrze, tematy na stronie decyzji; `GET /api/v1/decisions` zwraca `topics` przy każdej decyzji i w `facets` | pdi | P1, P4 |
| **P7** ✅ | **Eksport:** strona „stan decyzji projektu” (Markdown/HTML, obowiązujące według obszaru, z historią zmian) z konsoli i `pdi-records export`; MADR jak dziś. **Zrobione (2026-12-15):** moduł `pdi/export.py` — obowiązujące decyzje projektu i ogólne (bez projektu — wszystkie) według obszaru jak widok „area”, każda z uzasadnieniem, kto i kiedy, tematami i historią zastąpień; konsola: `/decisions/export` (link „State of decisions” z Decision log, każda rola) i Markdown tym samym adresem z `format=md`; `pdi-records export [--project] [--format md\|json]`; MADR bez zmian (`export-madr`) | pdi | P1 |
| **P8** ✅ | **Slack:** skrót przy wiadomości „Record decision” w aplikacji DI Channels → wątek trafia do pdi jako prośba o szkic → szkic z cytatami (A5) czeka na zatwierdzenie w konsoli; link do zapisanej decyzji wraca do wątku (DP5). **Zrobione (2026-12-15, wariant właściciela z DP5):** zapis ze Slacka zostaje bezpośredni (`decision.recorded` z „Save a decision” i propozycji, był już w DI Channels); pdi oddaje w odpowiedzi `decision_url` (strona decyzji w konsoli, gdy jest `PDI_CONSOLE_URL`), a DI Channels po nowym zapisie odpowiada w wątku: kto zapisał, DEC-n z linkiem, treść; kontrakt bez zmian | di-channels + di-contract + pdi | P2, P4 |
| **P9** | **Confluence i Jira:** aplikacja Atlassian (Forge): w Jirze panel decyzji powiązanych z zadaniem i „Record decision” z komentarza; w Confluence makro listy decyzji (filtry jak P1) i „Record decision” z zaznaczonego tekstu (DP6) | nowe repo + pdi (`read_api`) | P1, P2, P8 |

## Do decyzji

| # | Pytanie | Rekomendacja |
|---|---|---|
| **DP1** | Gdzie jest UI przeglądania | konsola DI Decision (aplikacja suity z przełącznikiem aplikacji); inne aplikacje suity czytają przez `read_api` |
| **DP2** | Tematy: istniejące `tags` czy nowe pole kontraktu | `tags` — bez zmiany kontraktu; nowe pole dopiero, gdy tagi nie wystarczą |
| **DP3** | Sprzeczność: kto ją stwierdza | model proponuje z cytatami z obu decyzji, pdi sprawdza cytaty, decyduje człowiek; nigdy automat |
| **DP4** | Progi przeglądu i zapis wyniku | progi w operating modelu (domyślnie: `technical` 6 mies., `product`/`intent` 3 mies., reszta 12 mies.); wynik „nadal obowiązuje” jako wpis w historii decyzji, bez zmiany jej treści |
| **DP5** | Slack: przez DI Channels czy osobna aplikacja Slack w pdi | przez DI Channels (jedna aplikacja Slack w suicie); nowe zdarzenie w di-contract dla prośby o szkic. **Przyjęte inaczej:** bez prośby o szkic — zapis ze Slacka zostaje bezpośredni, dochodzi link w wątku ([decyzje](decyzje.md)) |
| **DP6** | Confluence/Jira i klienci MCP bez OAuth | jedna aplikacja Forge w nowym repo; token osobisty o ograniczonym zakresie (tylko szkic i odczyt), wydawany w konsoli |
| **DP7** | Kiedy podpowiedź się pokazuje | tylko powyżej progu trafności, najwyżej 3 pozycje, cisza, gdy nic nie pasuje; dopasowanie deterministyczne (słowa, projekt, `applies_to`, tagi), bez wywołania modelu; miary: pokazane / kliknięte / „nietrafne” w konsoli, próg do kalibracji jak u strażnika |
| **DP8** | Prywatność tekstu prośby | tekst prośby służy tylko do dopasowania i nie jest zapisywany; w logu tylko liczby (ile pozycji, które ID); hook w tf wysyła go tylko do pdi suity, z którą jest połączony, i można go wyłączyć (`TF_DECISION_HINTS=0`) |
| **DP9** | Gdzie liczyć wektory prośby (P2b) i czy wolno wysłać ją do modelu | lokalnie w pdi albo w usłudze suity, w tej samej strefie co pdi — nigdy do zewnętrznego dostawcy bez zgody organizacji; wektor prośby nie jest zapisywany (jak tekst, DP8); model w pakiecie opcjonalnym (`pdi[semantic]`), bez niego zostają słowa; model językowy (c) tylko na jawne kliknięcie w konsoli |

## Ryzyka

| Ryzyko | Co z nim robimy |
|---|---|
| Podpowiedzi oparte na słowach gubią parafrazy i inny język, więc ludzie im nie ufają | P2b: (a) model rozmowy dopisuje synonimy; (b) wektory jako drugi sygnał po pomiarze trafności |
| Podpowiedzi przy każdej prośbie stają się szumem i ludzie je ignorują | DP7: próg, limit 3, cisza domyślnie, miary trafności od pierwszego dnia |
| Wykrywanie duplikatów i sprzeczności daje szum (jak strażnik bez kalibracji) | podobieństwo tylko jako podpowiedź; sprzeczność wymaga cytatów; miary trafności jak u strażnika |
| Przegląd okresowy zamienia się w spam | lista w konsoli, nie powiadomienia; powiadomienie tylko w dziennym skrócie |
| P7–P8 wymagają zmian w innych repo | osobna zgoda na dołączenie repo i zmianę kontraktu przed krokiem |
| Konsola `console.py` (3 675 linii) rośnie dalej | widoki rejestru w osobnym module (`pdi/decision_views.py`), konsola tylko je podpina |
