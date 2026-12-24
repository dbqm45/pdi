# DI Decision dla wielu firm (wielodostępność): plan

Stan: 2026-12-24, plan przyjęty: decyzje 1–9 właściciel potwierdził zgodnie z rekomendacjami tego dnia. Źródło:
[`plan-pilot-uzytkownikow.md`](plan-pilot-uzytkownikow.md), decyzja 5 i etap 1, punkt 5. Ta sama praca w innych
aplikacjach: dbqm45/evdt-shipscope-flags i dbqm45/di-channels, w obu `docs/plan-wielodostepnosc.md`.

## Po co

Kilka firm ma używać suity w jednej instalacji. Każda firma to organizacja w DI Identity i dostaje własny rejestr
decyzji. Osoba z organizacji A nie może wylistować, odczytać po numerze, zmienić, wyszukać ani wyeksportować niczego
z organizacji B, ani dostać o tym zdarzenia. Te same numery (`DEC-1`, `PRB-1`, `CHG-1`) istnieją w obu rejestrach.

## Co jest dziś (sprawdzone 2026-12-24 na `73c97da`, kontrakt przypięty 0.42.0)

- **Rejestr.** Konsola, odbiornik i MCP otwierają jeden `PDI_REGISTRY_PATH`. Wszystkie dane są plikami pod jego
  korzeniem: decyzje, skrzynka, zmiany, problemy, incydenty, konsultacje, agenda, osoby, wyniki testów, podpowiedzi,
  dziennik agentów i `.console/`. Osobny katalog na organizację oddziela je więc wszystkie naraz.
- **Logowanie.** `suite_login.access()` i `mcp_auth.caller()` wpuszczają tylko członka `PDI_SUITE_ORGANIZATION` i
  czytają role tylko z jej wpisu. Konsola i MCP już proszą o `organization:*`, więc token ma role ze wszystkich
  organizacji osoby. `Session` nie zapisuje organizacji.
- **Połączenia.** ShipScope, DI Definition, GitHub, powiadomienia i DI Channels są w zmiennych środowiska. Moduły
  czytają je przez `from_env()` w wielu miejscach, także w trakcie żądania (`console.py`, `mcp_server.py`).
- **Zdarzenia.** Jeden sekret na nadawcę. `event.schema.json` nie ma pola organizacji i ma
  `additionalProperties: false`. Organizację wpisu sprawdza tylko dziennik agentów (`POST /audit/tf`).
- **Pamięć procesu.** Lista aplikacji (`suite_apps`) jest pamiętana po osobie, połączenie z modelem (`suite_model`) jest
  jedno, a pierwsze pokazanie formularza (`reading.FirstShown`) jest pamiętane po numerze pozycji. Przy dwóch rejestrach
  każde z nich musi mieć w kluczu organizację.
- **Pliki spoza rejestru.** `PDI_OPERATING_MODEL`, `PDI_SERVICE_CATALOG` i `PDI_AI_INVENTORY` wskazują jeden plik dla
  całej instalacji.
- **CI.** Testu izolacji nie ma. Testy bazowe: 2194 przeszły, 1 pominięty.

### Nadawcy i odbiorcy (2026-12-24)

Z commitem: sprawdzone w kodzie aplikacji. DI Quality, monitoring i Sprintdeck: tylko od strony pdi i jego dokumentów.

| Aplikacja | Jak dziś łączy się z pdi | Wielu firm |
|---|---|---|
| ShipScope `be9342d` | każda przestrzeń ma własny sekret podpisu i własny token usługi (`pdi_connections`) | gotowy: sekret mówi, która to organizacja |
| DI Definition `1fa70d5` | jeden `PDI_SIGNING_SECRET`; kopia decyzji kontem usługowym z `/api/v1/decisions/changes`, jedna na instalację | nie: brak organizacji w zdarzeniu i w tokenie |
| tf `5db2ba1` | sekret w repozytorium produktu firmy: `/events/tf`, `/audit/tf`, `/model`, `/agents/status` | po osobnym sekrecie na firmę, bez zmian w kodzie zdarzeń |
| DI Channels `10941c9` | jeden sekret aplikacji; `linked()` przepuszcza akcje tylko z `SUITE_ORGANIZATION` | nie: brak organizacji w zdarzeniu |
| DI Quality, monitoring | sekret w CI albo w monitoringu firmy | po osobnym sekrecie na firmę |
| Sprintdeck | link i wyniki z podpisanym `org` | gotowy |
| DI Identity `24c44c9` | podpisane `GET`/`PUT` z `?organization=` | gotowy; konto usługowe DI Definition nie należy do organizacji |

## Sprawdzone zachowania zewnętrzne (2026-12-24)

Lokalnie: Keycloak 26.7.5 (`keycloak/keycloak:26.7`), realm z `configure` di-identity, osoba z rolą `admin` w `acme`
i `viewer` w `globex`, dwa przebiegi z tym samym wynikiem; konto usługowe w obu organizacjach, jeden przebieg.

| Zakres w żądaniu | Claim `organization` |
|---|---|
| `openid` | brak |
| `openid organization` | `{}` (osoba w dwóch organizacjach) |
| `openid organization:*` | obie organizacje, każda ze swoimi rolami |
| `openid organization:acme` | tylko `acme`, z jej rolami |
| `openid organization:<cudza>` | token bez claimu |
| `organization:acme` razem z `organization:*` | `400 invalid_scope` |
| konto usługowe bez członkostwa | brak |
| konto usługowe w `acme` i `globex`, `organization:acme` | tylko `acme` |

- **Keycloak** ([Managing organizations][kc]): dokumentacja opisuje te same formaty zakresu i zakaz ich mieszania. Mówi
  też, że prośba o cudzą organizację jest odrzucana; w teście token powstał, ale bez claimu. pdi musi więc odmówić przy
  braku claimu, a nie liczyć na odmowę Keycloak.
- **MCP 2026-07-28** ([Authorization][mcp], [Security best practices][mcpsec]): serwer musi sprawdzać odbiorcę każdego
  tokenu. Połączenie nie jest sesją, a stan między żądaniami klient podaje jawnym identyfikatorem
  ([podstawy protokołu][mcpbase]). Wybór organizacji zapamiętany „dla połączenia” odpada.
- **Claude Code** ([MCP][cc]): `oauth.scopes` przypina zakresy, o które prosi klient, i ma pierwszeństwo przed
  ogłoszonymi przez serwer. Osoba może więc dostać token na jedną organizację.
- **GitHub** ([tokeny instalacji][gh1], [widoczność aplikacji][gh2]): token instalacji żyje godzinę i da się go zawęzić
  do repozytoriów i uprawnień. Prywatną aplikację można zainstalować tylko na koncie jej właściciela.
- **Docker** ([Volumes][dk]): nowy wolumen dostaje zawartość katalogu z obrazu. W teście przejął też jego właściciela;
  wolumen pod ścieżką, której obraz nie ma, należał do roota i był tylko do odczytu dla użytkownika aplikacji.
- **Python** ([os][py1], [threading][py2], [asyncio][py3]): `os.replace` jest atomowe w jednym systemie plików.
  `asyncio.to_thread` przenosi `contextvars`, a w zwykłym wątku zależy to od flagi. Organizację przekazujemy więc
  argumentem, a nie zmienną kontekstu.

[kc]: https://www.keycloak.org/docs/latest/server_admin/#_managing_organizations
[mcp]: https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization
[mcpsec]: https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/security_best_practices
[mcpbase]: https://modelcontextprotocol.io/specification/2026-07-28/basic
[cc]: https://code.claude.com/docs/en/mcp
[gh1]: https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app
[gh2]: https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/making-a-github-app-public-or-private
[dk]: https://docs.docker.com/engine/storage/volumes/
[py1]: https://docs.python.org/3/library/os.html#os.replace
[py2]: https://docs.python.org/3/library/threading.html
[py3]: https://docs.python.org/3/library/asyncio-task.html#asyncio.to_thread

## Decyzje (przyjęte 2026-12-24)

1. **Rejestr to katalog na organizację; dzisiejszego nie przenosimy.**
   - Organizacja domyślna (`PDI_SUITE_ORGANIZATION`) ma rejestr pod `PDI_REGISTRY_PATH`, w tym samym miejscu co dziś.
   - Pozostałe mają `<PDI_REGISTRIES_PATH>/<alias>/`, na serwerze `/data/registries` w osobnym wolumenie. Bez tej
     zmiennej pdi obsługuje tylko organizację domyślną.
   - Alias musi pasować do `[a-z0-9][a-z0-9-]{0,62}`, a katalog nie może być dowiązaniem. Katalog o aliasie organizacji
     domyślnej w `PDI_REGISTRIES_PATH` zatrzymuje start.
   - Katalog może być repozytorium git, tak jak dziś.
   - Odrzucone: przeniesienie dzisiejszego rejestru do wspólnego katalogu. Nic nie daje, a utrudnia wycofanie.
2. **Rejestr powstaje przy pierwszym logowaniu** osoby z rolą w DI Decision w tej organizacji (podpisany token).
   Odbiornik nigdy nie zakłada rejestru. Wariant: polecenie operatora dla każdej firmy, czyli dodatkowy ręczny krok.
3. **Konsola: jedna organizacja naraz, przełącznik obok menu suity.**
   - Sesja zapamiętuje z ID tokenu organizacje osoby z rolą w każdej oraz organizację bieżącą. Na start domyślną, jeśli
     osoba ma w niej rolę, inaczej pierwszą według aliasu.
   - `POST /organization` przyjmuje tylko organizację z sesji, inaczej 403. Przełącznik jest tylko przy kilku.
   - Każdy formularz niesie organizację strony, z której powstał. Inna niż bieżąca daje 409 bez zapisu. Bez tego
     formularz z drugiej karty zapisałby decyzję przy `DEC-1` innej firmy. Pole tylko porównujemy, niczego nie wybiera.
   - Linki w wiadomościach dostają `?org=<alias>`, bo sam numer jest niejednoznaczny. Parametr też niczego nie wybiera:
     inna organizacja z sesji daje stronę z przyciskiem przełączenia, a obca zwykłe 404.
4. **MCP i `/api/v1`: organizacja z tokenu, bez zgadywania.**
   - Token z rolą w jednej organizacji działa w niej jak dziś.
   - Token z rolami w kilku dostaje odmowę z instrukcją: zaloguj klienta z zakresem `openid organization:<alias>`.
     Strona Connect pokazuje gotową konfigurację dla organizacji bieżącej.
   - Token osobisty należy do organizacji, w której go wydano, i leży w jej rejestrze.
   - Warianty: organizacja domyślna przy kilku (ryzyko zapisu nie w tej firmie) albo narzędzie wyboru (stan po stronie
     serwera, wbrew modelowi MCP).
5. **Dwa rodzaje nadawców zdarzeń.**
   - **Sekret trzyma firma** (ShipScope, tf, DI Quality, monitoring): osobny sekret na organizację. Organizację wskazuje
     sekret, którym zgadza się podpis. Pole w zdarzeniu, jeśli jest, musi być zgodne.
   - **Sekret trzyma aplikacja suity** (DI Definition, DI Channels): jeden sekret, a organizację podaje podpisane pole
     `organization`. Brak pola oznacza organizację domyślną.
   - Wspólny sekret dla pierwszej grupy odpada: firma A podpisałaby nim zdarzenie jako firma B.
   - Niezgodna, nieznana i nieobsługiwana organizacja dają tę samą odpowiedź 403, bez aliasów i bez zapisu.
6. **Połączenia i sekrety w pliku organizacji, zaszyfrowane.**
   - `<rejestr>/.console/connections.json` (0600, poza gitem), sekrety AES-GCM z kluczem `PDI_CONNECTIONS_KEY`, a alias
     i nazwa pola w danych uwierzytelnianych. Zapisu jednej firmy nie da się otworzyć jako innej.
   - Ustawia je operator poleceniem `pdi-records connections`; sekret idzie przez stdin albo jest losowany. Firma nie
     podaje adresów sama, więc nie powstaje nowe ryzyko żądań do sieci wewnętrznej.
   - Organizacja domyślna dalej bierze połączenia ze zmiennych, a inna **nigdy** ich nie dziedziczy.
   - Ekran dla administratora firmy to osobna praca (etap 1, punkt 7 planu pilota).
7. **Fazy tf przez GitHub App suity.** Organizacja ma własne repozytorium uruchomień, a token instalacji jest zawężony
   do niego. `PDI_GITHUB_TOKEN` działa tylko w organizacji domyślnej.
8. **Dwa miejsca z parametrem w adresie.**
   - Admin Console podaje `?organization=` w ścieżce objętej podpisem HMAC. To podpisane żądanie, więc zostaje.
   - Formularz `/problems/new?t=…` ma token w adresie, więc działa tylko w organizacji domyślnej.
9. **Pliki spoza rejestru** (`PDI_OPERATING_MODEL`, `PDI_SERVICE_CATALOG`, `PDI_AI_INVENTORY`) dotyczą tylko organizacji
   domyślnej. Inne mają je w swoim rejestrze.

## Zmiana kontraktu

Opcjonalne pole `organization` (alias) w `event.schema.json`: kontrakt 0.44.0 (dbqm45/di-contract#186, 2026-12-24).
Zmianę w dbqm45/di-contract zrobiła sesja DI Release Control. Przypięcie w pdi przejdzie z 0.42.0 od razu na nową wersję, więc
obejmie też 0.43.0 (`channels-settings`).

Kolejność ma znaczenie. Starszy odbiornik odrzuca nieznane pole, a odbiornik z nowym schematem bez sprawdzania
organizacji zapisałby zdarzenie firmy B w rejestrze domyślnym. Dlatego przypięcie i sprawdzanie wchodzą **jednym PR-em**
(krok 6), a nadawcy zaczynają wysyłać pole dopiero po wdrożeniu pdi. pdi wysyła je do DI Definition, gdy ta zgłosi
gotowość.

## Kroki

Każdy krok to osobny PR po sygnale właściciela, zaczynany od testów, które najpierw nie przechodzą. Po każdym kroku
instalację można wdrożyć: czego jeszcze nie ma, to jest odmową, a nie danymi organizacji domyślnej.

1. **Plan** (ten dokument). Zrobione: [#369](https://github.com/dbqm45/pdi/pull/369).
2. **Organizacja w jednym miejscu, bez zmiany zachowania.** Zrobione (2026-12-24).
   - Nowy `src/pdi/tenancy.py`: organizacja, jej rejestr i połączenia; `default()`, `of(alias)`, `existing()`.
     `Registry` zna swoją organizację i to, czy jest domyślna.
   - Wywołania `from_env()` z `console.py`, `receiver.py`, `mcp_server.py`, `incidents.py`, `waiting.py`,
     `sprintdeck.py`, `agent_audit.py`, `operating_model.py`, `service_catalog.py` i `ai_inventory.py` przechodzą tam.
     Organizacja inna niż domyślna dostaje puste połączenia.
   - `PDI_DECIDED_BY` też dotyczy tylko organizacji domyślnej: bez tego decyzja innej firmy bez podpisu dostałaby nazwę
     osoby z organizacji domyślnej.
   - Połączenia czytane są dopiero przy użyciu, jak dotąd, więc zły adres jednego nie psuje pozostałych.
   - `Dockerfile`: katalog `/data/registries` z właścicielem `pdi`.
   - Testy: `tests/test_tenancy.py` (aliasy, dowiązania, wyjście poza katalog, konflikt z domyślną, brak dziedziczenia
     połączeń); test, że poza `tenancy.py` i startem procesów nikt nie czyta połączeń ze środowiska;
     `tests/test_isolation.py` dla dwóch rejestrów z tymi samymi numerami.
3. **Konsola** (decyzje 2 i 3). Zrobione (2026-12-24).
   - `suite_login.py`, `console.py`, `suite_apps.py`, `reading.py`, `hints.py`, arkusz w `console_assets/`.
   - Sesje w nowym pliku `sessions-v2.json`. Stary obraz czytałby sesję osoby z firmy B jako dostęp do rejestru
     domyślnego, więc po wycofaniu nie może jej zobaczyć. Skutek: jedno ponowne logowanie po wdrożeniu.
   - Testy: różne role w dwóch organizacjach, przełączenie na obcą = 403, formularz ze starej karty = 409, link
     z `?org=`, izolacja każdej trasy konsoli z eksportem i strumieniem zdarzeń, przełącznik w przeglądarce (axe-core).
   - Jak zrobione: `console.Organizations` daje `Deps` organizacji bieżącej sesji na każde żądanie; rejestr zakłada
     `tenancy.Tenants.create` przy logowaniu. Ukryte pole `org` dokleja konsola do każdego formularza `POST` strony.
     Linki do konsoli w wiadomościach (`waiting`, `team_notify`, `hints`) biorą `?org=` z `tenancy.console_query`.
     Lista aplikacji suity jest pamiętana po organizacji i osobie. `tests/test_isolation.py` ma tabelę stron konsoli,
     a strona bez wpisu w niej nie przechodzi testu.
4. **MCP, `/api/v1` i tokeny osobiste** (decyzja 4). Zrobione (2026-12-24).
   - `mcp_auth.py`, `mcp_server.py`, `read_api.py`, `personal_tokens.py`, `connect.py`.
   - Konto usługowe aplikacji czyta tylko organizację z claimu. Bez claimu: organizację domyślną, jak dziś.
   - Testy: izolacja każdego narzędzia i każdej trasy; nowe narzędzie bez wpisu w tabeli testu izolacji nie przechodzi
     CI; token osobisty A nie działa w B; odmowa przy kilku organizacjach nie zdradza danych.
   - Jak zrobione: `mcp_auth.Caller` niesie organizację. Liczą się organizacje z rolą w DI Decision, które mają tu
     rejestr (domyślna zawsze); rejestru nie zakłada MCP, tylko pierwsze logowanie w konsoli. Narzędzia i `/api/v1`
     biorą rejestr organizacji wołającego. Token osobisty sprawdzany jest w pliku każdej organizacji i należy do tej,
     w której leży; `PDI_PERSONAL_TOKENS_FILE` dotyczy tylko organizacji domyślnej (bez tego tokeny wszystkich firm
     trafiłyby do jednego pliku). `tests/test_isolation.py` ma tabelę wszystkich narzędzi MCP i tras `/api/v1`.
5. **Połączenia i sekrety per organizacja** (decyzje 6 i 7). Zrobione (2026-12-24).
   - `tenancy.py`, nowy `connections.py`, `records.py`, `impact.py`, `notify.py`, `dispatch.py`, `change_files.py`,
     `suite_model.py`, `waiting.py`, `team_notify.py`, `forecast.py`, `stats.py`.
   - Polecenia (`pdi-records`, `pdi-deadlines`, `pdi-digest`, `pdi-impact-review`, `pdi-forecast`, `pdi-stats`) dostają
     `--organization`; bez niego działają na organizacji domyślnej.
   - Testy: plik jednej firmy skopiowany do drugiej się nie otwiera; sekret nie trafia do logu, na stronę ani do gita;
     ten sam sekret w dwóch organizacjach jest odrzucany przy zapisie i przy starcie.
   - Jak zrobione: `pdi.connections` (plik, szyfr, `pdi-records connections show|set|unset|check`); `tenancy.Connections`
     czyta go dla organizacji innej niż domyślna, a `Tenants.check` przy starcie konsoli, odbiornika i MCP. Fazy:
     `DispatchConfig` z repozytorium organizacji i aplikacją GitHub suity, bez `PDI_GITHUB_TOKEN`; pliki zmiany
     (`tenancy.Connections.files`) tak samo. Pamięć połączenia z modelem (`suite_model`) per organizacja przechodzi
     do kroku 6 razem z trasą `/model` odbiornika, jedynym miejscem, które go używa.
6. **Odbiornik i kontrakt** (decyzje 5 i 8; kontrakt 0.44.0, dbqm45/di-contract#186). Zrobione (2026-12-24).
   - `receiver.py`, `inbox.py`, `agent_audit.py`, `agents_pause.py`, `suite_connections.py`, `suite_operating_model.py`,
     `suite_model.py`, `contract/`, `tools/contract-pin.json`.
   - Zdarzenia, `/audit/tf`, `/model`, `/agents/status`, ping i trasy Admin Console działają w ustalonej organizacji.
   - Testy: każdy nadawca z dobrą, obcą, nieznaną i brakującą organizacją; to samo `id` zdarzenia w dwóch firmach to dwa
     zdarzenia; odpowiedź i log bez aliasu innej organizacji.
   - Jak zrobione: `receiver.Organizations` zna sekrety nadawców każdej organizacji (domyślna ze zmiennych, inna
     z połączenia `senders` w swoim pliku połączeń) i jej skrzynkę. Nadawca, którego sekret trzyma firma, dostaje
     organizację z sekretu, którym zgadza się podpis; nadawca z sekretem aplikacji suity (`APP_HELD`: `ci_for_sdlc`,
     `di-channels`) z pola `organization`. To samo dotyczy `/audit/tf`, `/agents/status`, `/model` (pamięć połączenia
     z modelem per organizacja) i pingu. Trasy Admin Console odpowiadają o każdej organizacji z rejestrem, inna dostaje
     to co dotąd. Formularz `/problems/new` zostaje przy organizacji domyślnej (decyzja 8). Kontrakt przypięty na
     0.44.0 w tym samym PR-ze (obejmuje 0.43.0, `channels-settings`, bez zmian w pdi).
7. **Próba, wycofanie i dokumentacja.** Zrobione (2026-12-24) na danych przykładowych; próbę na kopii z produkcji
   robi właściciel według instrukcji niżej.
   - Próba z następnej sekcji, zapisana w tym planie z wynikami.
   - README, `instrukcja-uzytkownika.md`, `deploy/compose.env.example`, `compose.yaml`, wpis w `decyzje.md`.
   - Dopiero po tym kroku i wdrożeniu włącza się drugą firmę.

## Test izolacji w CI

`tests/test_isolation.py` ma w `ci.yml` osobny, nazwany krok. Tworzy organizacje `acme` i `globex` z tymi samymi
numerami decyzji, pozycji, problemów, zmian i incydentów. Każdy tekst w `globex` zawiera znacznik, którego nie ma
nigdzie indziej.

| Co | Konsola | Odbiornik | MCP i `/api/v1` |
|---|---|---|---|
| lista i wyszukiwanie | krok 3 | — | krok 4 |
| odczyt po numerze | krok 3 | krok 6 (`/model`, `/agents/status`) | krok 4 |
| zmiana | krok 3 | krok 6 (zdarzenia, dziennik) | krok 4 |
| zdarzenia | krok 3 (strumień) | krok 6 | krok 4 |
| eksport | krok 3 | — | krok 4 |

Po każdym działaniu osoby z `acme` test sprawdza, że znacznika nie ma w odpowiedzi, w logu ani w wiadomościach
wychodzących, a pliki `globex` mają te same sumy SHA-256. To samo sprawdza w drugą stronę.

**Jedna organizacja.** Obecny zestaw testów przechodzi bez zmian w oczekiwaniach. Wyjątki to plik sesji (krok 3) i
`?org=` w linkach; ten parametr pojawia się tylko wtedy, gdy ustawiono `PDI_REGISTRIES_PATH`.

## Dane obecnej organizacji: próba i wycofanie

Dane zostają w miejscu, więc migracja to samo przypisanie. Mimo to przed prod:

1. Właściciel sam uruchamia próbę na kopii z produkcji według instrukcji niżej (decyzja 2026-12-24: kopia nie trafia
   ani do repozytorium, ani do sesji agenta). Agent robi ją na danych przykładowych.
2. Sumy SHA-256 wszystkich plików, potem start trzech procesów na nowym obrazie z kopią.
3. Porównanie ze starym obrazem: liczba decyzji, otwarte pozycje, problemy, incydenty, eksport. Sumy się nie zmieniają,
   poza nowymi plikami w `.console/`.
4. Druga organizacja: logowanie, zapis, zdarzenie. Sumy w rejestrze domyślnym dalej te same.
5. Powrót do starego obrazu na tej samej kopii i ponowne porównanie.
6. Raport dla właściciela przed wdrożeniem.

### Wynik próby na danych przykładowych (2026-12-24)

Skrypt [`tools/tenancy_rehearsal.py`](../tools/tenancy_rehearsal.py) robi kroki 2–5 na kopii w katalogu tymczasowym;
wejście zostaje nietknięte, a `tests/test_tenancy_rehearsal.py` pilnuje tego w CI. Dane: rejestr z testów przeglądarki
(27 plików, repozytorium git): 2 decyzje, 3 otwarte pozycje, 2 problemy, 2 incydenty. Nowy kod: `d99f459` z tym
krokiem. Stary kod: `73c97da`, ostatni commit przed tym planem.

| Sprawdzenie | Wynik |
|---|---|
| liczby nowym kodem przed próbą | 2 decyzje, 3 otwarte pozycje, 2 problemy, 2 incydenty, eksport `13ce8416…` |
| start `pdi-receiver`, `pdi-mcp --http`, `pdi-console` z `PDI_REGISTRIES_PATH` i kluczem | wszystkie trzy odpowiadają |
| druga organizacja: rejestr, decyzja, sekret tf w pliku połączeń, zdarzenie z `organization` | 202, zdarzenie w jej rejestrze |
| jej sekret podpisuje zdarzenie jako organizacja domyślna | 403, bez aliasów w odpowiedzi |
| pliki rejestru domyślnego po próbie | żaden się nie zmienił (zmienić mogłyby się tylko pliki w `.console/`) |
| liczby nowym kodem po próbie | te same, eksport ten sam |
| liczby starym kodem (`73c97da`) na tej samej kopii po próbie | te same, eksport ten sam |

### Próba na kopii z produkcji (instrukcja dla właściciela)

Na komputerze właściciela albo na serwerze, nigdy w repozytorium ani w sesji agenta. Potrzebne: klon pdi z `uv`,
`pdi-registry.tar` i `pdi-registries.tar` z `scripts/backup.sh` w di-deploy i `env/pdi.env` z tej samej maszyny.

```sh
cd pdi && git fetch origin && git checkout <commit nowego obrazu>        # np. sha z PDI_TAG wdrożenia
git worktree add ../pdi-old <commit obrazu, który dziś działa na prod>    # do porównania i wycofania
mkdir -p ~/proba/registry ~/proba/registries
tar -xf pdi-registry.tar -C ~/proba/registry          # katalog z decisions/, inbox/, changes/ …
tar -xf pdi-registries.tar -C ~/proba/registries      # dziś pusty
set -a; . env/pdi.env; set +a                         # PDI_CONNECTIONS_KEY i PDI_SUITE_ORGANIZATION z prod
uv run python tools/tenancy_rehearsal.py --registry ~/proba/registry --registries ~/proba/registries \
  --organization "$PDI_SUITE_ORGANIZATION" --old-src ../pdi-old/src
```

Jeśli archiwum ma katalog nadrzędny (np. `registry/`), wskaż w `--registry` katalog, w którym leży `decisions/`.
Skrypt kopiuje oba katalogi do katalogu tymczasowego, pracuje na kopii i na końcu ją usuwa (`--keep` ją zostawia).
Wypisuje JSON bez treści decyzji, sekretów i klucza. Kod 0 i `"problems": []` oznaczają, że wszystkie punkty z tabeli
wyżej się zgadzają. Właściciel wkleja ten JSON do zgody na wdrożenie (koordynatorowi), bez katalogów i plików z kopii.
Na koniec `rm -rf ~/proba` i `git worktree remove ../pdi-old`.

**Wycofanie na prod:** poprzedni `PDI_TAG`. Rejestr domyślny działa od razu, bo jego format się nie zmienia. Rejestry
innych firm zostają nietknięte w swoim wolumenie, a ich osoby dostają odmowę do ponownego wdrożenia. Zdarzenia z polem
`organization` stary obraz odrzuca, więc nie trafią do złego rejestru; nadawca musi je potem ponowić. Kopię zapasową
trzeba mieć sprzed wdrożenia.

## Czego potrzebują inne sesje

**DI Release Control: dbqm45/di-contract**
- `contract/event.schema.json`: opcjonalne `organization`; nowa wersja po podaniu numeru przez właściciela.

**DI Release Control: dbqm45/di-deploy**
- Po kroku 2: wolumen `pdi-registries` pod `/data/registries` i `PDI_REGISTRIES_PATH=/data/registries` w `pdi-receiver`,
  `pdi-mcp` i `pdi-console`.
- Ten wolumen w `scripts/backup.sh` i `scripts/restore-check.sh`, zanim powstanie rejestr drugiej firmy.
- Po kroku 5: `PDI_CONNECTIONS_KEY` w `env.example/pdi.env`, losowany raz przez `scripts/init.sh`. Bez kopii klucza
  zapisanych połączeń nie da się odczytać.

**DI Identity: dbqm45/di-identity**
- Konto usługowe `service-account-di-definition` jako członek każdej organizacji z włączonym DI Definition, żeby zakres
  `organization:<alias>` dał w tokenie jedną organizację. Rola `di-decision:decisions-reader` zostaje.

**DI Definition: dbqm45/ci_for_sdlc** (etap 1, punkt 4)
- `organization` w zdarzeniach do `/events/ci_for_sdlc` i przyjmowanie go w zdarzeniach od pdi.
- `CI_PDI_URL`: token z `scope=organization:<alias>` i osobna kopia decyzji dla każdej organizacji.

**DI Channels: dbqm45/di-channels**, po wdrożeniu kroku 6
- `organization` przestrzeni w kopercie zdarzeń `problem.reported` i `decision.recorded` (`src/report.ts`,
  `src/decision.ts`), z nową wersją kontraktu.
- `linked()` w `src/app.ts` osobno dla DI Decision i DI Definition: akcje do DI Decision dla każdej organizacji, do DI
  Definition dalej tylko dla `SUITE_ORGANIZATION`.
- Odpowiedź 403 z pdi pokazana jako „This is not set up for your organization yet.”

**tf: dbqm45/tf**
- `tf login` z wyborem organizacji (`organization:<alias>`) dla osoby w kilku. Zdarzenia bez zmian: każda firma dostaje
  własny `PDI_TF_SIGNING_SECRET`.

**Właściciel**
- GitHub App DI Decision musi być publiczna, żeby firma mogła ją zainstalować u siebie.

## Otwarte

- Odbiornik obsługuje jedno żądanie naraz, więc powolny nadawca jednej firmy zatrzymuje pozostałych. Ocena w kroku 6:
  wątków nie dodajemy, bo zapisy skrzynki nie są chronione przed równoległym pisarzem w tym samym rejestrze. Zamiast
  tego połączenie ma limit 10 sekund (`receiver.TIMEOUT_SECONDS`): powolny albo zawieszony nadawca trzyma odbiornik
  najwyżej tyle. Do powrotu, gdy liczba firm albo zdarzeń urośnie.
- Alias usuniętej organizacji można nadać ponownie. Nowa firma zobaczyłaby wtedy stary rejestr, dlatego usunięcie
  organizacji (etap 2, punkt 3 planu pilota) musi objąć rejestr, zanim ktokolwiek dostanie ten alias.
- Odebrana rola działa w konsoli do końca sesji (12 godzin), a w tokenie osobistym do jego terminu, jak dziś.

## Czego plan nie robi

- Nie wprowadza bazy danych: rejestr zostaje plikami.
- Nie zmienia ról ani reguł decyzji, tylko to, w której organizacji obowiązują.
- Nie daje operatorowi widoku wszystkich firm ani nie łączy decyzji między nimi.
- Nie usuwa danych organizacji (etap 2, punkt 3 planu pilota).
