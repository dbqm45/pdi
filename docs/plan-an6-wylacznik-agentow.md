# AN6: wyłącznik agentów organizacji — plan

Stan: 2026-11-30, zrobione w pdi (ten PR) i w tf (`dbqm45/tf#476`, scalony). Źródło: wiersz AN6 w
[`plan-budowy-suity.md`](plan-budowy-suity.md) §3c — „stan organizacji »agenci wstrzymani« w DI Decision, honorowany
przez tf przy starcie i w trakcie fazy”. Część w Keycloak (`di-identity agent disable-all`) zrobiona 2026-11-23.

## Po co

Jeden przycisk na wypadek złego modelu, wycieku albo kosztu: wszystkie przebiegi agentów organizacji stają, bez
szukania, która faza gdzie biegnie. Wyłączenie kont agentów w Keycloak blokuje tylko nowe tokeny; fabryka tf dziś ich
nie używa, więc sam Keycloak nie zatrzymałby trwającej fazy.

## Decyzje (przyjęte w tym kroku; do zmiany przez właściciela)

1. **Stan w rejestrze pdi**, plik `agents.yaml`: wstrzymani tak/nie, kto, od kiedy, powód, historia; każda zmiana to
   commit rejestru. Jedna organizacja na rejestr, jak w reszcie pdi.
2. **Ustawia człowiek:** konsola (sekcja „Agenci” na stronie skrzynki; rola editor albo admin, te same zabezpieczenia
   co przy decyzji) i `pdi-records agents pause --by … --reason …` / `resume --by …` / `status`. Agent nie ma do tego
   narzędzia MCP. Powód jest obowiązkowy.
3. **Odczyt dla tf:** `GET /agents/status[?change=CHG-n]` w odbiorniku, podpisany sekretem tf
   (`x-pdi-signature: v1=HMAC(sekret, "<timestamp>.<ścieżka z zapytaniem>")`, `x-pdi-event: agents.status`). Odpowiedź:
   `{paused, since, by, reason, change_paused}` — także wstrzymanie samej zmiany (OM1 §5, N3), żeby tf sprawdzało oba
   jednym zapytaniem. Odpowiedź nie niesie sekretów; podpis chroni przed odpytywaniem przez kogokolwiek.
4. **Orkiestrator:** przy wstrzymanych agentach decyzja na bramce zapisuje się, ale następna faza nie startuje
   (`dispatch: skipped` z powodem), jak dziś przy zmianie „wstrzymanej”.
5. **tf** (osobny PR): `phase_run.py run` sprawdza stan przed startem fazy; hook `PreToolUse` `agents_pause.py` w trakcie
   fazy pyta pdi najwyżej raz na 60 s i przy wstrzymaniu blokuje narzędzia z powodem. Niedostępne pdi nie zatrzymuje
   pracy (zapis w `.tf/logs/hook-errors.jsonl`): wyłącznik zależny od sieci nie może stać się przyczyną awarii.

## Czego nie robi

- Nie przerywa wywołania modelu w toku: agent staje przy następnym narzędziu.
- Nie łączy się z Keycloak: `di-identity agent disable-all` i ten przycisk to dziś dwa ruchy (połączenie — z usługą pdi, DA4).
- Bez zdarzenia w kontrakcie: to odczyt stanu, nie wymiana zdarzeń.
