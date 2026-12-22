# Pilot z firmami z zewnątrz: dostęp, landing page, dokumentacja, Sprintdeck: plan

Stan: 2026-12-22, plan do przyjęcia. Decyzje 1–4 podjął właściciel 2026-12-22; decyzja 5 to rekomendacja do
potwierdzenia. Źródło: rozmowa po zamknięciu AN9 („Suite możliwe do testów dla wybranych użytkowników, landing page,
dokumentacja API, żeby użytkownicy mogli łatwo to podłączyć i skonfigurować, Sprintdeck w pełni w suicie”) i punkty
otwarte z [`plan-budowy-suity.md`](plan-budowy-suity.md) (§8.1b środowiska, §8.2 sprintdeck).

## Po co

Suita działa na produkcji od 2026-12-08, ale korzysta z niej jedna organizacja. Kilka firm ma móc ją przetestować na
własnych danych: znaleźć ją na stronie, poprosić o dostęp, dostać organizację i zacząć bez rozmowy z autorem przy
każdym kroku. Do tego potrzeba czterech rzeczy, których dziś nie ma: obsługi wielu firm naraz, strony startowej,
dokumentacji podłączenia i konfiguracji po angielsku oraz Sprintdecka wydawanego jak pozostałe aplikacje.

## Co jest dziś (sprawdzone 2026-12-22 na `main`)

- **DI Identity** obsługuje wiele organizacji: zaproszenia, role per organizacja (`organization.<alias>.
  resource_access.<klient>.roles`), aplikacje włączone per organizacja, połączenie z modelem per organizacja (AN14).
  Adres każdej aplikacji w menu suity pochodzi z jednej zmiennej `APP_URL_…` (`src/applications-api.ts`), wspólnej
  dla wszystkich organizacji.
- **DI Release** (ShipScope) jest wielodostępny: przestrzenie robocze, RLS, przestrzeń łączona z organizacją suity
  (`tenants.suite_organization`).
- **Jedna organizacja na instalację**: DI Decision (`PDI_SUITE_ORGANIZATION`, jeden rejestr decyzji), DI Definition
  (`CI_SUITE_ORGANIZATION`, „instalacja przypięta do jednej organizacji”), DI Release Control (`OIDC_ORGANIZATION`),
  Sprintdeck (`SUITE_ORGANIZATION`), DI Channels (`SUITE_ORGANIZATION`). di-deploy ma jedno `SUITE_ORGANIZATION`.
  DI Quality nie zna organizacji w kodzie (projekty i tokeny wgrywania); do sprawdzenia w kroku 2.1.
- **Serwer**: jedna maszyna Hetzner, 8 GB RAM, 25 usług w `compose.yaml` di-deploy. Środowiska test nie ma; `deploy.yml`
  wdraża tylko prod, po akceptacji właściciela (§8.1b, kroki b i c otwarte).
- **Logowanie Google**: klient w trybie Testing, wchodzą tylko osoby z listy Test users.
- **Strona startowa**: brak. `ROOT_DOMAIN` przekierowuje na Admin Console (Caddyfile: „until the suite has a landing
  page of its own”).
- **Dokumentacja**: po polsku (`instrukcja-uzytkownika.md`, README), rozproszona po repozytoriach. Opisy API: DI Release
  `ONBOARDING.md` i schemat ingestu, DI Release Control `docs/sdk-api.openapi.json`, DI Decision `/api/v1` w README,
  di-identity przewodnik dla bramek modeli. Liczby narzędzi MCP są wpisane ręcznie.
- **Sprintdeck**: logowanie przez DI Identity (rola `sprintdeck:member`), menu suity, wygląd suity, obraz i usługa w
  di-deploy, scenariusze qa w CI z wynikami w DI Quality. Bez wydań (wersja 0.1.0, obraz z `main`, w `suite.yaml` sha),
  pokój z agendy DI Decision podpisany prywatnym sekretem (`PDI_SPRINTDECK_SECRET`, poza kontraktem), dane w Supabase
  Cloud (Frankfurt) poza kopiami di-deploy.

## Decyzje

1. **Testerzy to kilka firm, nie jeden zespół** (właściciel, 2026-12-22). Po landing page firmy piszą z prośbą o dostęp
   do testów. Każda firma to osobna organizacja w DI Identity; dane jednej nie mogą być widoczne dla drugiej.
2. **Google: Test users na czas pilota** (właściciel, zgodnie z rekomendacją). Do 100 osób na liście; publikacja
   klienta dopiero, gdy pilot się rozrośnie.
3. **Landing page i dokumentacja w nowym repozytorium** (właściciel, zgodnie z rekomendacją), np. `dbqm45/di-site`, z
   obrazem i usługą w di-deploy. di-deploy z założenia trzyma konfigurację, nie treść.
4. **Język** (właściciel): landing page, dokumentacja, instrukcja użytkownika, referencja API i przewodnik pierwszych
   kroków po angielsku. Docelowo wszystko także po polsku, ale to wymaga tłumaczenia całej suity (interfejsów też),
   więc to osobna, późniejsza praca. Polska `instrukcja-uzytkownika.md` zostaje do czasu angielskiej wersji, potem
   angielska jest źródłem, a polska tłumaczeniem.
5. **Wiele firm: komórka na organizację teraz, wielodostępność w aplikacjach później** (rekomendacja, do potwierdzenia).
   Trzy możliwości:

   | | Na czym polega | Za | Przeciw |
   | --- | --- | --- | --- |
   | A. Wielodostępność w każdej aplikacji | organizacja z tokenu, dane każdej tabeli i rejestru per organizacja | jedna instalacja, najtańsza w utrzymaniu przy wielu firmach | tygodnie pracy w pięciu aplikacjach; DI Decision trzyma rejestr w repozytorium git, więc to przebudowa; każdy błąd to wyciek między firmami |
   | B. Komórka na organizację | wspólne DI Identity, DI Release i Caddy; dla każdej firmy osobny zestaw usług jednej organizacji (DI Decision, DI Definition, DI Release Control, Sprintdeck, DI Channels) jako osobny projekt compose z własnymi bazami, rejestrem i adresami | aplikacje bez zmian; mocna izolacja (osobne bazy i rejestry); gotowe w dniach | pamięć rośnie z liczbą firm; wdrożenie i sekrety per komórka; menu suity potrzebuje adresów per organizacja |
   | C. B teraz, A później | komórki na pilot (3–5 firm), wielodostępność aplikacja po aplikacji, gdy pilot pokaże, które zostają | szybki start bez ryzyka wycieku; praca nad A tylko tam, gdzie się opłaci | dwa modele przez jakiś czas |

   Rekomendacja: **C**. Na pilot kilku firm komórki są najszybsze i najbezpieczniejsze; pamięć sprawdza się przed
   drugą komórką (krok 1.2) i w razie potrzeby rośnie maszyna albo komórka idzie na drugą. Wielodostępność w aplikacji
   zaczyna się od najtańszych (Sprintdeck, DI Release Control), DI Decision na końcu.

## Etapy

Każdy krok to osobny PR po sygnale właściciela; kroki **[właściciel]** robi właściciel w panelach albo na serwerze,
z instrukcją krok po kroku.

### Etap 1. Wiele firm: komórki (decyzja 5)

1. **Adresy aplikacji per organizacja w DI Identity**: organizacja może mieć własny adres aplikacji, a bez niego zostaje
   `APP_URL_…`. Menu suity (`/api/suite/applications`) daje adres komórki tej organizacji. Kontrakt `applications`
   bez zmian, bo pole `url` już jest. Migracja i strona w Admin Console.
2. **Pomiar pamięci** obecnego zestawu usług jednej organizacji (`docker stats` na serwerze) **[właściciel]**; z niego
   liczba komórek na 8 GB i decyzja o większej maszynie.
3. **Komórka w di-deploy**: szablon projektu compose dla usług jednej organizacji (`cells/<alias>/`, własne `env/`,
   bazy i wolumeny, adresy `<aplikacja>.<alias>.<domena>`), Caddy z regułami komórek, skrypt `scripts/cell-add.sh`
   (POSIX `sh`, nie nadpisuje ustawionych wartości), `deploy.sh` i `smoke.sh` przechodzą po wszystkich komórkach.
   Klienci Keycloak wspólni dla aplikacji, z adresami powrotu wszystkich komórek (`configure`).
4. **Obecna organizacja jako pierwsza komórka**: przeniesienie bez utraty danych, z próbą na lokalnym Dockerze
   i kopią przed zmianą.
5. **Sprawdzenie izolacji**: test w CI di-deploy (konfiguracja komórki nie widzi baz, wolumenów ani sekretów innej)
   i próba na serwerze: osoba z organizacji A nie wchodzi do komórki B.

### Etap 2. Dostęp dla firm

1. **Przyjęcie firmy**: lista kroków dla właściciela od maila do pierwszego logowania (organizacja w DI Identity,
   komórka, aplikacje włączone, zaproszenie pierwszego administratora, Test users w Google). DI Quality: sprawdzić, czy
   projekty trzeba wiązać z organizacją; jeśli tak, krok w DI Quality.
2. **Polityka prywatności i zasady pilota** (angielski): kto przetwarza jakie dane, gdzie (Hetzner, Supabase Frankfurt,
   UE), jak długo, jak usunąć organizację; umowa powierzenia, gdy firma jej zażąda **[właściciel: treść prawna]**.
3. **Usunięcie organizacji**: komórka i jej dane usuwane skryptem, z potwierdzeniem; organizacja w DI Identity i
   przestrzeń w DI Release też.
4. **Uwagi testerów**: zgłoszenia PRB do DI Decision w komórce właściciela (formularz albo DI Channels), więc suita
   zbiera uwagi o sobie samej.
5. **Baseline AN3** zamrożony przed pierwszą firmą (DW5); sprawdzenia wymagane w ochronie gałęzi (AN17) i kwartalny
   `restore-check.sh` w kalendarzu **[właściciel]**.

### Etap 3. Środowisko test (§8.1b b i c)

1. Opis środowiska w `HETZNER.md`: mała maszyna, rekordy DNS `*.test`, osobna GitHub App, aplikacja Slack i klient
   Google **[właściciel: maszyna, DNS, panele]**.
2. `deploy.yml`: merge do `main` wdraża na test, a prod (wszystkie komórki) po akceptacji właściciela; GitHub
   Deployments dla obu środowisk.

Firmy pracują na prod; zmiany compose, Caddyfile i komórek najpierw przechodzą przez test.

### Etap 4. Landing page (`ROOT_DOMAIN`, decyzje 3 i 4)

1. Repozytorium `dbqm45/di-site` **[właściciel: utworzenie repozytorium]**: statyczne strony, wygląd z przypiętej kopii
   `design/` di-contract, ścisły CSP (bez skryptów inline), axe-core w CI, obraz `ghcr.io/dbqm45/di-site`, wydania jak
   w pozostałych aplikacjach.
2. Treść po angielsku: czym jest suita i dla kogo, aplikacje i przepływ od problemu do oceny skutku, jak działa pilot,
   „Request access” jako link mailowy (bez formularza, więc bez zbierania danych), logowanie, dokumentacja, status,
   polityka prywatności.
3. Usługa w di-deploy pod `ROOT_DOMAIN` zamiast przekierowania; wpis w `suite.yaml`.

### Etap 5. Dokumentacja podłączenia i konfiguracji (`docs.<domena>`, decyzja 4)

1. **Getting started** dla administratora organizacji, w kolejności: logowanie i zaproszenia, GitHub App, Jira, Slack,
   połączenie z modelem, flagi, DI Quality w CI.
2. **User guide**: angielska wersja `instrukcja-uzytkownika.md`, rozdział po rozdziale.
3. **API reference**: OpenAPI każdej aplikacji z publicznym API (DI Release service API i ingest, DI Release Control
   SDK, DI Decision `/api/v1` i odbiornik zdarzeń, DI Definition, DI Quality upload, DI Identity dla kont usługowych),
   zdarzenia i pliki kontraktu ze schematów di-contract, serwery MCP z listą narzędzi, CLI (`sdlc`, `qa`, `tf login`).
4. Wszystko, co da się wygenerować (schematy, OpenAPI, lista narzędzi MCP), generowane z repozytoriów z przypięciem
   wersji i sprawdzane w CI, jak kopia wyglądu; ręczne liczby znikają z dokumentów.

### Etap 6. Sprintdeck w pełni w suicie

1. Wydania jak w pozostałych aplikacjach: workflow Release, CHANGELOG, tag `vX.Y.Z`, obraz z wersją; w `suite.yaml` i
   di-deploy wersja zamiast sha.
2. Pokój z agendy DI Decision przez schemat w kontrakcie (nowa wersja di-contract) zamiast prywatnego podpisu.
3. Sprintdeck w komórce (etap 1): projekt Supabase per komórka albo pokoje oznaczone organizacją; wybór w tym kroku,
   po pomiarze kosztu Supabase **[decyzja]**.
4. Rozdział w dokumentacji i na landing page.
5. Opcjonalnie: pokój refinementu z historyjki DI Definition (D-P11, po R1–R4).

### Etap 7. Pilot

Pierwsza firma po etapach 1, 2 i 4; kryteria sukcesu z miar AN3 i Run review po pierwszym miesiącu; kolejne firmy po
przeglądzie pierwszego miesiąca.

Kolejność: etap 1 (bez niego nie ma drugiej firmy), etap 4 (z niego przychodzą prośby), etap 2, etap 5 (przynajmniej
Getting started przed pierwszą firmą), etap 3, etap 6.

## Czego nie robi

- Nie tłumaczy suity na polski (decyzja 4; osobna praca później).
- Nie robi wielodostępności w aplikacjach w tym planie (decyzja 5, wariant C: później, aplikacja po aplikacji).
- Nie dodaje płatności, rejestracji samoobsługowej ani formularza zbierającego dane na landing page.
- Nie zmienia sposobu wdrożenia: dalej di-deploy, akceptacja właściciela w środowisku `prod`.

## Otwarte

- Domena i adresy komórek (`<aplikacja>.<alias>.<domena>` czy `<alias>-<aplikacja>.<domena>`): przy kroku 1.3.
- Ile firm naraz w pilocie: po pomiarze z kroku 1.2.
- Treść polityki prywatności i zasad pilota: właściciel (krok 2.2).
- Czy DI Channels (Slack) ma osobną aplikację Slack per firma: przy przyjęciu pierwszej firmy, która chce Slacka.
