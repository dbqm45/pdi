# Procedura incydentu AI w suicie

Stan: 2026-12-06 · Źródło: AN5 w [`plan-budowy-suity.md`](plan-budowy-suity.md) §3c (z Z6 w
[`plan-program-ai-wg-aplikacji.md`](plan-program-ai-wg-aplikacji.md)) · Dyżur: jedna osoba, właściciel suity; zastępca
pojawi się razem z drugim decydentem (N1).

Suita ma prewencję: hooki i sandbox fabryki tf, listę dozwolonych modeli, bramki z decyzją człowieka i limit wydatku
na AI w DI Definition. Ten dokument opisuje reakcję, gdy mimo to AI wyrządzi szkodę. Jest krótki celowo: w trakcie
incydentu czyta się go od góry i robi kolejne kroki.

## 1. Co jest incydentem AI

Incydent AI to zdarzenie, w którym model albo agent suity zrobił coś szkodliwego albo mógł to zrobić. Przykłady z suity:

| Rodzaj | Jak może wyglądać w suicie |
|---|---|
| Prompt injection ze skutkiem | Wiadomość w obserwowanym kanale Slacka, opis zadania w Jirze albo strona Confluence każe modelowi coś pominąć lub dopisać; DI Channels podpowiada fałszywą decyzję lub zgłoszenie, recenzent DI Definition przepuszcza złą historyjkę, agent tf robi coś spoza zadania. |
| Wyciek danych | Treść, która nie powinna opuścić organizacji, trafia do modelu albo do odpowiedzi w złym miejscu (np. podsumowanie wątku z kanału prywatnego, sekret w prompcie, dane osobowe w PR). |
| Halucynacja ze skutkiem | Zapisana decyzja, zatwierdzona bramka albo scalony PR opiera się na zmyślonym fakcie, cytacie albo wyniku testów. |
| Agent poza uprawnieniami | Agent tf wykonuje działanie, którego hook powinien był zabronić, albo działa po wstrzymaniu agentów. |
| Koszt poza kontrolą | Pętla agenta albo zalew wywołań modelu; nagły skok kosztu w panelu dostawcy, w limicie DI Definition albo w `cost_usd` przebiegów. |
| Przejęty klucz lub konto | Wywołania z kluczem suity, których suita nie robiła; nieznane logowanie do konta dostawcy modelu. |

Nie jest incydentem AI zwykły błąd modelu, który człowiek wyłapał przed skutkiem (np. odrzucona propozycja „Report
it?”, poprawiony szkic decyzji). Taki przypadek warto zgłosić jako PRB, jeśli się powtarza.

## 2. Waga i czas reakcji

| Waga | Kiedy | Reakcja |
|---|---|---|
| **P1** | wyciek poza organizację, przejęty klucz, agent działa mimo wstrzymania, szkoda na produkcji | zatrzymać od razu (krok 3), w ciągu godziny od zauważenia |
| **P2** | skutek w repozytorium lub rejestrze (scalony PR, zapisana decyzja, zatwierdzona bramka) bez szkody na produkcji; koszt powyżej limitu | zatrzymać źródło tego samego dnia roboczego |
| **P3** | próba injection albo halucynacja bez skutku, wyłapana przypadkiem | PRB i test regresji (krok 7), bez zatrzymywania |

Przy wątpliwości wybierz wyższą wagę. Obniżyć można po ustaleniu zakresu.

## 3. Zatrzymać

Najpierw zatrzymać, potem badać. Każdy ruch poniżej da się cofnąć.

| Co zatrzymać | Jak |
|---|---|
| Wszystkich agentów organizacji (AN6) | Konsola pdi → skrzynka → „Agenci” → wstrzymaj z powodem, albo `pdi-records agents pause --by <osoba> --reason "<powód>"`. tf nie startuje nowej fazy, a w trwającej blokuje narzędzia przy następnym wywołaniu (pyta pdi najwyżej co 60 s). Do tego konta agentów w Keycloak: `docker compose run --rm admin agent disable-all --org <alias>` w di-identity. To dwa osobne ruchy; zrób oba. |
| Jednego agenta | `docker compose run --rm admin agent disable <agent>` w di-identity; jego przebieg w tf przerwać ręcznie. |
| Propozycje i podsumowania DI Channels | Usunąć `ANTHROPIC_API_KEY` i `DI_CHANNELS_WATCH` z `env/di-channels.env` (muszą zniknąć razem) i zrestartować usługę. Skróty „Report a problem” i „Save a decision” działają dalej bez AI. |
| AI w DI Definition | Operator na `#/operator` → *AI limits* → limit 0 dla przestrzeni (działa od następnego wywołania), albo usunąć klucz dostawcy z konfiguracji i zrestartować. Analiza działa dalej bez AI. |
| Zdalny connector MCP pdi | Wylogować sesje osoby w Keycloak (konsola Keycloak przez tunel SSH) albo wyłączyć klienta `di-decision-mcp`. Narzędzia MCP nie zapisują decyzji bez kliknięcia człowieka w karcie, więc zwykle wystarcza wstrzymanie agentów. |
| Przejęty klucz modelu | Unieważnić klucz w panelu dostawcy (Anthropic, Bedrock), wydać nowy i wpisać go tylko tam, gdzie jest potrzebny. Sprawdzić w panelu dostawcy wywołania z okresu, kiedy klucz mógł być w obcych rękach. |
| Sekrety połączeń między aplikacjami | Wygenerować nowe wg `di-deploy` (`env.example/` i skrypty, które nigdy nie nadpisują ustawionej wartości: starą trzeba najpierw usunąć) i zrestartować obie strony połączenia. |

ShipScope (DI Release) i DI Release Control nie wołają dziś modelu; zatrzymywać w nich nie trzeba.

## 4. Zabezpieczyć ślady

Suita z założenia **nie loguje treści promptów, pytań ani wiadomości**. Procedura nie obiecuje więc odtworzenia promptu.
Przed naprawą zachowaj to, co jest:

- rejestr pdi (repozytorium git): decyzje, `agents.yaml`, historia commitów — kto, co i kiedy zapisał;
- przebiegi tf: `.tf/logs/` (w tym `hook-errors.jsonl`) i zdarzenia przebiegu wysłane do pdi (`run.*`, `cost_usd`);
- DI Channels: link do wiadomości lub wątku w Slacku, który wywołał propozycję (zgłoszenie i decyzja niosą link);
- DI Definition: audyt przestrzeni i wynik analizy z informacją, czy działało AI;
- GitHub: PR, komentarze, przebiegi Actions; dziennik zmian konsoli DI Identity;
- panel dostawcy modelu: wywołania i koszty z okresu incydentu.

Zrób kopię (zrzut, eksport albo tag w git) przed cofaniem skutków: cofnięcie nie może zatrzeć dowodu.

## 5. Ustalić zakres

Odpowiedz na cztery pytania, zanim zaczniesz naprawiać:

1. Które wejście AI zawiodło (tabela w punkcie 8) i jaka treść do niego trafiła?
2. Co powstało z udziałem tego wejścia od pierwszego podejrzanego zdarzenia: decyzje, zgłoszenia, bramki, PR, wdrożenia?
3. Czy coś wyszło poza organizację (do modelu spoza listy, do kanału publicznego, do repozytorium publicznego)?
4. Czy przyczyna mogła działać wcześniej niepostrzeżenie? Jeśli tak, cofnij się do ostatniego pewnego stanu.

Wyciek danych osobowych poza organizację to także sprawa RODO: ocena w ciągu 72 godzin, czy trzeba zgłosić naruszenie.

## 6. Cofnąć skutki

- **Decyzja zapisana na złych podstawach:** nowa decyzja, która ją zastępuje, z powodem (`decision-record.md` §7 w
  kontrakcie). Decyzji się nie usuwa.
- **Zgłoszenie PRB z fałszywej treści:** odrzucić w triażu z powodem.
- **Bramka zatwierdzona na zmyślonym dowodzie:** agenci zostają wstrzymani (krok 3), a decyzja zastępująca zapisuje,
  że zgoda była błędna. Poprawiony artefakt ma inny skrót, więc wymaga nowej zgody na bramce.
- **Scalony PR:** PR cofający; przy wdrożeniu na produkcji wycofanie flagą w DI Release Control albo rollback
  wdrożenia.
- **Wyciek:** usunąć treść tam, gdzie się da (wiadomość, komentarz, plik w repozytorium wraz z historią, jeśli to
  sekret), i potraktować każdy ujawniony sekret jako spalony (krok 3).

Wznowienie (agenci, klucze, propozycje) dopiero po usunięciu przyczyny albo po świadomej decyzji, że ryzyko jest
akceptowalne. Wznowienie agentów: `pdi-records agents resume --by <osoba>` i włączenie kont w di-identity.

## 7. Po incydencie

W ciągu tygodnia (P1, P2) albo przy najbliższym przeglądzie (P3):

- **Postmortem bez szukania winnych**, krótko: co się stało, oś czasu, skutek, przyczyna, co zadziałało, co nie,
  działania. Zapis jako PRB w pdi, z odnośnikami do śladów z punktu 4.
- **Test regresji:** przypadek, który zawiódł, trafia do zestawu ewaluacyjnego danego wejścia (dla recenzenta DI
  Definition: zestaw C2; dla DI Channels i agentów tf: ich testy), żeby ten sam atak nie przeszedł drugi raz.
- **Decyzja**, jeśli incydent zmienia zasady (np. węższa lista kanałów, inny model, obowiązkowa bramka): zapisana w
  rejestrze, z incydentem jako uzasadnieniem.
- **Ta procedura:** poprawić krok, który w praktyce nie zadziałał.

## 8. Wejścia AI w suicie

Gdzie model czyta treść, której nie napisał zespół suity, i czym to zatrzymać:

| Aplikacja | Wejście AI | Treść z zewnątrz | Zatrzymanie |
|---|---|---|---|
| DI Channels | propozycje „Report it?” i „Save decision”, „Summarize thread” (`claude-haiku-5-5`) | wiadomości z obserwowanych kanałów, cały wątek przy podsumowaniu | bez `ANTHROPIC_API_KEY` i `DI_CHANNELS_WATCH` |
| DI Definition | recenzent historyjek i analiza AI | Jira, Confluence, OpenAPI | limit 0 na `#/operator` albo bez klucza |
| DI Agent Factory (tf) | agenci w fazach zmiany | repozytorium, zgłoszenie, wyniki narzędzi, strony z sieci | wstrzymanie agentów (AN6), konta agentów w di-identity |
| DI Decision (pdi) | connector MCP (szkice decyzji, zapis problemu z rozmowy), triaż przez tf | rozmowa w kliencie MCP, treść zgłoszeń | sesje w Keycloak, klient `di-decision-mcp`; zapis zawsze po kliknięciu człowieka |
| DI Release, DI Release Control, DI Identity, DI Quality | brak wywołań modelu (DI Quality: celowo, test pilnuje) | — | — |

Dopisz wiersz, gdy aplikacja zacznie wołać model. Oznaczanie treści z zewnątrz jako danych w promptach i test z
wstrzyknięciem w zestawie C2 to dalsze części AN5, w osobnych krokach.
