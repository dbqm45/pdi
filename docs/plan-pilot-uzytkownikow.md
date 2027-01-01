# Pilot z firmami z zewnątrz: dostęp, landing page, dokumentacja, Sprintdeck: plan

Stan: 2026-12-22, plan do przyjęcia. Decyzje 1–5 podjął właściciel 2026-12-22. Źródło: rozmowa po zamknięciu AN9 („Suite
możliwe do testów dla wybranych użytkowników, landing page, dokumentacja API, żeby użytkownicy mogli łatwo to podłączyć
i skonfigurować, Sprintdeck w pełni w suicie”) i punkty otwarte z [`plan-budowy-suity.md`](plan-budowy-suity.md) (§8.1b
środowiska, §8.2 sprintdeck).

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
5. **Wiele firm jak w zwykłym SaaS: wielodostępność w każdej aplikacji** (właściciel, 2026-12-22: „każda firma ma
   własną przestrzeń, sama tworzy użytkowników, którzy działają w całej suicie, i żadna nie widzi danych innej”).
   Jedna instalacja suity; każda aplikacja bierze organizację z tokenu logowania (`organization` w ID tokenie DI
   Identity) i czyta oraz zapisuje tylko jej dane. Odrzucone:
   - komórka na organizację (osobny zestaw usług jednej organizacji na firmę): szybszy start, ale ręczna praca przy
     każdej firmie, bez samoobsługi, i późniejsze przenoszenie danych każdej firmy do wspólnej instalacji;
   - komórki teraz, wielodostępność później: ta sama podwójna praca.

   Aplikacje przechodzą na wielodostępność po kolei; firmie włącza się tylko te gotowe (aplikacje włączane per
   organizacja już są w DI Identity), więc pierwsza firma nie czeka na wszystkie. Każda aplikacja dostaje w CI test
   izolacji: osoba z organizacji A nie widzi, nie zmienia i nie wylicza niczego z organizacji B (lista, odczyt po
   identyfikatorze, zapis, wyszukiwanie, zdarzenia, eksport).

## Etapy

Każdy krok to osobny PR po sygnale właściciela; kroki **[właściciel]** robi właściciel w panelach albo na serwerze,
z instrukcją krok po kroku.

### Etap 1. Wiele firm w każdej aplikacji (decyzja 5)

Wspólne zasady, w każdej aplikacji: organizacja tylko z podpisanego tokenu, nigdy z treści żądania ani z adresu; osoba
z rolą w kilku organizacjach wybiera organizację w aplikacji (przełącznik obok menu suity), a aplikacja sprawdza rolę
w wybranej; konta usługowe i tokeny API (np. `shps_…`, tokeny wgrywania DI Quality) należą do jednej organizacji;
zdarzenia kontraktu niosą organizację tam, gdzie kontrakt ją ma, a odbiorca odrzuca zdarzenie spoza swojej; logi bez
danych innej organizacji. Zmienna `SUITE_ORGANIZATION` (i jej odpowiedniki) przestaje ograniczać logowanie; zostaje
jako organizacja domyślna dla istniejących danych, które migracja przypisuje obecnej organizacji.

Kolejność, od najmniejszej pracy:
1. **Sprintdeck**: pokoje i głosy oznaczone organizacją, polityki RLS w Supabase po organizacji z tokenu, pokój
   z agendy DI Decision tylko w organizacji tej agendy. Zrobione 2026-12-23 (plan wielu organizacji w
   dbqm45/sprintdeck, na serwerze).
2. **DI Channels**: ustawienia, powiązania kanałów i połączenie z modelem (AN14) per organizacja; aplikacja Slack per
   przestrzeń Slacka przypisana do jednej organizacji. Zrobione 2026-12-23 (dbqm45/di-channels
   `docs/plan-wielodostepnosc.md`, kroki 1–8, na serwerze od DI Channels 0.1.23 i di-identity 0.1.51): jedna aplikacja
   Slack suity z dystrybucją publiczną, administrator organizacji podłącza przestrzeń firmy z Admin Console (*Channels*
   → **Connect Slack**); akcje do DI Definition i DI Decision działają tylko w `SUITE_ORGANIZATION`, dopóki te
   aplikacje nie przejdą etapu 1.
3. **DI Release Control**: kolumna organizacji w 9 tabelach (Prisma, migracja), filtr w każdym zapytaniu w jednym
   miejscu serwisu, poświadczenia usług i webhooki per organizacja, trasa SDK po poświadczeniu usługi.
4. **DI Definition**: dokończenie przestrzeni roboczych per organizacja (tryb kont już przypisuje przestrzeń
   organizacji, `docs/WORKSPACES-F5-PLAN.md`): instalacja nie jest już przypięta do `CI_SUITE_ORGANIZATION`, połączenia
   (Jira, GitHub, pdi) per organizacja.
5. **DI Decision**: osobny rejestr decyzji dla każdej organizacji (katalog albo repozytorium rejestru wybierane
   z organizacji tokenu) w konsoli, odbiorniku i MCP; skrzynka, operating model, katalog usług, incydenty i Run review
   per rejestr; połączenia z ShipScope, DI Definition i tf per organizacja. Największa praca, ale dane firm leżą wtedy
   w osobnych rejestrach.
   Plan krok po kroku: [`plan-wielodostepnosc.md`](plan-wielodostepnosc.md) (przyjęty 2026-12-24).
6. **DI Quality**: projekty przypisane do organizacji (sprawdzić w pierwszym kroku, czy już nie są).
7. **DI Identity**: przegląd, czego potrzebuje administrator firmy bez właściciela suity (zaproszenia, role, aplikacje
   włączone, połączenie z modelem); brakujące samoobsługowe kroki do Admin Console.

Każdy punkt to osobny plan krok po kroku w repozytorium aplikacji (migracja z danymi obecnej organizacji, test
izolacji, wdrożenie przez di-deploy), po sygnale właściciela.

### Etap 2. Dostęp dla firm

1. **Przyjęcie firmy**: lista kroków dla właściciela od maila do pierwszego logowania (organizacja w DI Identity,
   aplikacje włączone (tylko gotowe z etapu 1), przestrzeń w DI Release, zaproszenie pierwszego administratora, Test
   users w Google). Docelowo administrator firmy robi resztę sam.
2. **Polityka prywatności i zasady pilota** (angielski): kto przetwarza jakie dane, gdzie (Hetzner, Supabase Frankfurt,
   UE), jak długo, jak usunąć organizację; umowa powierzenia, gdy firma jej zażąda **[właściciel: treść prawna]**.
3. **Usunięcie organizacji**: dane organizacji usuwane w każdej aplikacji (trasa administracyjna albo skrypt),
   z potwierdzeniem; organizacja w DI Identity i przestrzeń w DI Release też. Plan krok po kroku:
   [`plan-usuwanie-organizacji.md`](plan-usuwanie-organizacji.md) (decyzje przyjęte 2027-01-01).
4. **Uwagi testerów**: zgłoszenia PRB do DI Decision w organizacji właściciela (formularz albo DI Channels), więc suita
   zbiera uwagi o sobie samej.
5. **Baseline AN3** zamrożony przed pierwszą firmą (DW5); sprawdzenia wymagane w ochronie gałęzi (AN17) i kwartalny
   `restore-check.sh` w kalendarzu **[właściciel]**.

### Etap 3. Środowisko test (§8.1b b i c)

1. Opis środowiska w `HETZNER.md`: mała maszyna, rekordy DNS `*.test`, osobna GitHub App, aplikacja Slack i klient
   Google **[właściciel: maszyna, DNS, panele]**.
2. `deploy.yml`: merge do `main` wdraża na test, a prod po akceptacji właściciela; GitHub
   Deployments dla obu środowisk.

Firmy pracują na prod; zmiany compose, Caddyfile i migracje wielodostępności najpierw przechodzą przez test.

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
3. Wielodostępność: etap 1, punkt 1.
4. Rozdział w dokumentacji i na landing page.
5. Opcjonalnie: pokój refinementu z historyjki DI Definition (D-P11, po R1–R4).

### Etap 7. Pilot

Pierwsza firma po etapach 2 i 4 i pierwszych aplikacjach z etapu 1 (dostaje tylko gotowe, reszta dochodzi); kryteria
sukcesu z miar AN3 i Run review po pierwszym miesiącu; kolejne firmy po przeglądzie pierwszego miesiąca.

Kolejność: etap 1 od Sprintdecka (bez niego nie ma drugiej firmy w żadnej aplikacji jednej organizacji), równolegle
etap 4 (z niego przychodzą prośby), potem etap 2, etap 5 (przynajmniej Getting started przed pierwszą firmą), etap 3
(przed migracjami DI Release Control, DI Definition i DI Decision na prod), etap 6.

## Czego nie robi

- Nie tłumaczy suity na polski (decyzja 4; osobna praca później).
- Nie stawia osobnej instalacji ani zestawu usług dla firmy (decyzja 5).
- Nie dodaje płatności, rejestracji samoobsługowej ani formularza zbierającego dane na landing page.
- Nie zmienia sposobu wdrożenia: dalej di-deploy, akceptacja właściciela w środowisku `prod`.

## Otwarte

- Wybór organizacji przez osobę z rolą w kilku: jeden wzór dla wszystkich aplikacji (przełącznik w menu suity czy
  w każdej aplikacji); przy pierwszej aplikacji z etapu 1.
- Ile firm naraz w pilocie i czy serwer 8 GB wystarczy: po pierwszych firmach (`docker stats`).
- Treść polityki prywatności i zasad pilota: właściciel (krok 2.2).
- ~~Czy DI Channels (Slack) ma osobną aplikację Slack per firma~~: rozstrzygnięte w planie DI Channels (decyzja 1:
  jedna aplikacja suity z dystrybucją publiczną, przestrzeń firmy podłączana z konsoli).
