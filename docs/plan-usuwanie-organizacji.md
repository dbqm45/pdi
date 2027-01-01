# Usunięcie organizacji z suity: plan

Stan: 2027-01-01, decyzje 1–6 przyjęte tego dnia z rekomendacjami (decyzja 2 z odblokowaniem aliasu); krok 0
(ten dokument) w PR, kroki 1–10 do zrobienia. Źródło: etap 2, punkt 3 planu pilota
([`plan-pilot-uzytkownikow.md`](plan-pilot-uzytkownikow.md)): „dane organizacji usuwane w każdej aplikacji (trasa
administracyjna albo skrypt), z potwierdzeniem; organizacja w DI Identity i przestrzeń w DI Release też”.

## Po co

Firma w pilocie musi usłyszeć, że po jego końcu jej dane znikną z suity, i musi to być prawda w każdej aplikacji,
nie tylko w tej, w której pracowała najwięcej. Bez tego nie da się uczciwie napisać polityki prywatności (etap 2,
punkt 2) ani przyjąć pierwszej firmy. Dziś pełne usunięcie organizacji ma tylko DI Definition; reszta usuwa co
najwyżej pojedynczą przestrzeń albo projekt, a dwie aplikacje zakładają organizację od nowa przy logowaniu.

## Co jest dziś (sprawdzone 2027-01-01 na `main`)

Wersje: pdi `164df07`, di-identity `0102b49`, ci_for_sdlc `bc55a49`, evdt-service-shipscope `4d0cabd`,
evdt-shipscope-flags `54e77ac`, di-quality `ecde3a4`, di-channels `bb0c1f8`, sprintdeck `2f01239`.

| Aplikacja | Gdzie są dane organizacji | Co już usuwa |
|---|---|---|
| DI Identity | organizacja w Keycloak (grupy ról, domeny, dostawca `org-<alias>`, zakres `model-gateway-<alias>`, klienci agentów `agent-<persona>-<alias>`); siedem tabel z kolumną `organization`, bez kluczy obcych i kaskady; sesje konsoli z organizacją w tablicach | członka, rolę, domenę i dostawcę firmy pojedynczo; agentów tylko wyłącza; nikt nie usuwa konta w Keycloak |
| DI Decision | katalog rejestru `<PDI_REGISTRIES_PATH>/<alias>/` (same pliki: decyzje, skrzynka, zmiany, zgłoszenia, incydenty, połączenia zaszyfrowane `PDI_CONNECTIONS_KEY`, tokeny osobiste); wpisy w jednym pliku sesji konsoli; pamięć `Organizations` w procesie | nic |
| DI Definition | dwie tabele (`ci_documents`, `ci_log_entries`) z organizacją i przestrzenią, dane platformy (`_platform`: organizacje, osoby, członkostwa, zaproszenia, sesje, tokeny API, użycie) | **całą organizację**: `POST /api/orgs/:id/erase` operatora, z nazwą wpisaną drugi raz, test DEL-04, `docs/DATA-DELETION.md`; wpis z samymi liczbami w `erasures` |
| DI Release | przestrzeń (`tenants`, co najwyżej jedna na organizację przez `tenants.suite_organization`) i około 30 tabel kaskadą od niej; osoby z suity w `users` poza przestrzenią | przestrzeń: `DELETE /tenants/:tenantId` (admin przestrzeni, nazwa wpisana drugi raz), test kaskady każdej tabeli z `RLS_TABLES`; webhook Jiry zdejmowany po stronie Atlassiana; osoby zostają |
| DI Release Control | kolumna `organization` w `Service`, `Flag`, `FlagServiceBinding`, `AuditLogEntry`, ustawienia powiadomień (adres webhooka firmy) i reguł; sesje | nic (tylko pojedyncza flaga i stare wpisy dziennika) |
| DI Quality | `projects.organization` i kaskada (tokeny wgrywania, przebiegi, pliki, wyniki, zaufanie do testów); token DI Definition `definition_tokens`; sesje | projekt (admin, nazwa wpisana drugi raz, test kaskady) i token DI Definition |
| DI Channels | `settings/<alias>.json` i wpis w `installations.json` z zaszyfrowanym tokenem bota Slacka | odłączenie Slacka (`DELETE /api/suite/slack-install`, podpisane, z `auth.revoke`); plik ustawień zostaje |
| Sprintdeck | `rooms.organization` i kaskada (uczestnicy, pozycje, rundy, głosy, notatki); `private.user_organizations`; konta `auth.users` z dostawcą `keycloak` | tylko codzienne sprzątanie pokoi nieaktywnych od 90 dni |

Ryzyko, które układa kolejność: **DI Decision i DI Definition zakładają organizację przy logowaniu**
(DI Decision: rejestr przy pierwszym logowaniu osoby z rolą, `Organizations.usable` → `Tenants.create`;
DI Definition: `setUpSuiteOrg` dla osoby z rolą `admin`). Dopóki ktoś ma w DI Identity rolę w tej organizacji,
usunięcie danych w aplikacji kończy się pustą organizacją pod tą samą nazwą przy jego następnym logowaniu.

Poza suitą: kopie zapasowe di-deploy (`scripts/backup.sh`: bazy i tar rejestru pdi, `BACKUP_KEEP_DAYS` 14, kopia
poza maszyną przy `BACKUP_REMOTE`), kopie DI Definition w B2 z Object Lock (35 i 100 dni), GitHub App suity
zainstalowana u firmy, zgoda Atlassiana (Jira), aplikacja Slack w przestrzeni firmy, tokeny w CI firmy (`shps_…`,
`dqu_…`, poświadczenia SDK Release Control).

## Decyzje (przyjęte 2027-01-01 z rekomendacjami)

1. **Uruchamia tylko operator suity**, jednym skryptem na serwerze: `scripts/delete-organization.sh <alias>`
   w di-deploy, który woła polecenie każdej aplikacji (`docker compose exec`). Żadna trasa HTTP nie usuwa
   organizacji; administrator firmy sam jej nie usuwa (może wrócić jako osobna decyzja po pilocie).
2. **Najpierw blokada w DI Identity, potem aplikacje, na końcu DI Identity.** Kolejność:
   - *zamrożenie* (`org freeze`): DI Identity zdejmuje wszystkich członków i ich role w tej organizacji, wyłącza jej
     agentów i zapisuje alias jako zablokowany (własna tabela); `org create` tego aliasu odmawia. Od tej chwili
     żaden nowy token nie niesie tej organizacji, więc żadna aplikacja jej nie założy. Aplikacje nie prowadzą
     własnych list zablokowanych aliasów;
   - *usunięcie w aplikacjach*: każda usuwa dane i sesje organizacji (sesje żyją do 12 godzin niezależnie od tokenu);
   - *usunięcie w DI Identity* (`org delete`): organizacja w Keycloak z grupami, domenami, dostawcą firmy, zakresem
     modelu i klientami agentów, wiersze we własnych tabelach.

   Alias usuniętej organizacji zostaje zablokowany, dopóki operator świadomie go nie odblokuje
   (`org unblock <alias> --confirm <alias>`, dopisane 2027-01-01 na prośbę właściciela: firma z pilota może wrócić
   w abonamencie pod tą samą nazwą). Odblokować można tylko alias organizacji usuniętej do końca (`org delete`
   zakończone), nigdy zamrożonej w trakcie usuwania; każde odblokowanie trafia do śladu z datą i operatorem. Po
   odblokowaniu `org create` zakłada organizację od zera: żadne dane, sesje ani tokeny z poprzedniego okresu nie
   wracają, bo zostały usunięte. Firma może też wrócić pod nowym aliasem bez odblokowania.
3. **Osoby**: konto w Keycloak i konta w aplikacjach (DI Release `users`, DI Definition, Sprintdeck `auth.users`)
   usuwane tylko wtedy, gdy osoba nie należy do żadnej innej organizacji; pozostałe tracą tylko członkostwo.
4. **Organizacji domyślnej nie da się usunąć** (`SUITE_ORGANIZATION` i jej odpowiedniki, organizacja domowa
   DI Definition, rejestr `PDI_REGISTRY_PATH`): każde polecenie odmawia.
5. **Dwa tryby każdego polecenia**: `--dry-run` tylko liczy, co zostałoby usunięte; usunięcie wymaga
   `--confirm <alias>` z tym samym aliasem. Ponowne uruchomienie po częściowym błędzie jest bezpieczne (usuwa to, co
   zostało). Ślad: w DI Identity wpis z datą, aliasem i liczbami z każdej aplikacji, bez danych firmy.
6. **Poza suitą**: kopie zapasowe nie są przepisywane; dane znikają z nich, gdy kopie wygasną, a polityka prywatności
   (etap 2, punkt 2) podaje te terminy. Skrypt na końcu wypisuje, co robi firma: odinstalowanie GitHub App suity,
   cofnięcie zgody w Atlassianie (Connected apps), usunięcie aplikacji Slack, gdy Slack nie potwierdził unieważnienia
   tokenu; tokeny w jej CI przestają działać razem z danymi.

## Kroki (każdy to osobny PR po sygnale właściciela)

0. **Plan** (ten dokument).
1. **DI Identity**: tabela zablokowanych aliasów (migracja), `org freeze <alias>`, `org delete <alias>` i
   `org unblock <alias>` w CLI obok `org create`, odmowa `org create` dla zablokowanego aliasu i dla organizacji
   domyślnej, odmowa `org unblock` dla organizacji nieusuniętej do końca; usuwanie własnych wierszy
   (zdarzenia, zaproszenia, wyłączone aplikacje, połączenie z modelem, domeny, uprawnienia agentów, sesje) i kont
   osób bez innej organizacji; testy na Keycloaku. Wydanie i wdrożenie.
2. **DI Release**: `server/scripts/delete-organization.js`: przestrzeń po `suite_organization`, zdjęcie webhooków
   Jiry, ta sama kaskada co `deleteTenant()` bez sprawdzania admina, potem osoby z suity bez członkostw; test jak
   `tenant-delete.test.js`. Wydanie i wdrożenie.
3. **DI Release Control**: usunięcie organizacji w jednym miejscu (`src/organization.ts`, przez `scoped()`): flagi
   (powiązania idą kaskadą), usługi, ustawienia, dziennik, sesje; skrypt w `scripts/`; test e2e na dwóch
   organizacjach. Wydanie i wdrożenie.
4. **DI Quality**: `deleteOrganization(org)` w `QualityStore` (pamięć i Postgres): projekty z kaskadą, token
   DI Definition, sesje; polecenie jak `migrate-cli`; test izolacji. Wydanie i wdrożenie.
5. **DI Definition**: polecenie operatora wołające istniejące wymazanie organizacji (dziś tylko trasa i strona
   operatora), z tymi samymi krokami co trasa i z `--dry-run`. Wydanie i wdrożenie.
6. **DI Decision**: `pdi-records organization delete --organization <alias>`: katalog rejestru, wpisy organizacji
   w pliku sesji konsoli; konsola i odbiornik przestają znać organizację bez restartu. Wydanie (obraz) i wdrożenie.
7. **DI Channels**: polecenie: odłączenie Slacka (istniejące, z `auth.revoke`) i usunięcie `settings/<alias>.json`.
   Wydanie i wdrożenie.
8. **Sprintdeck**: migracja z `private.delete_organization(alias)`, niedostępną przez API (jak
   `assign_suite_rooms`): pokoje organizacji z kaskadą, `user_organizations`, konta `keycloak` bez pokoi i organizacji;
   test pgTAP. Uruchamia ją właściciel w edytorze SQL Supabase, bo serwer nie ma `service_role`.
9. **di-deploy**: `scripts/delete-organization.sh <alias> [--dry-run | --confirm <alias>]` w kolejności z decyzji 2
   (zamrożenie, kroki 2–7, przypomnienie o kroku 8, `org delete`), z podsumowaniem liczb i listą kroków firmy;
   opis w README (także powrót firmy: `org unblock`, potem `org create` i nowe zaproszenie; tokeny z CI firmy
   z poprzedniego okresu nie działają) i próba na lokalnym Dockerze z organizacją testową, razem z odblokowaniem.
10. **Zamknięcie**: wpis w `suite.yaml`, etap 2, punkt 3 planu pilota oznaczony jako zrobiony, terminy kopii
    zapasowych przekazane do polityki prywatności.

Kolejność kroków 2–8 jest dowolna; krok 1 idzie pierwszy, bo bez blokady aliasu usunięcie w DI Decision i
DI Definition nie jest trwałe, a krok 9 ostatni.

## Czego nie robi

- Nie usuwa danych poza suitą: kopii zapasowych, zdarzeń już wysłanych do systemów firmy, instalacji GitHub App
  i zgód u dostawców (robi to firma albo czas).
- Nie daje administratorowi firmy przycisku „usuń organizację” (decyzja 1).
- Nie zmienia zasad pojedynczych usunięć (przestrzeń w DI Release, projekt w DI Quality, przestrzeń w DI Definition).

## Otwarte

- Czy administrator firmy może kiedyś sam usunąć swoją organizację (z opóźnieniem i potwierdzeniem mailowym): po
  pierwszym pilocie.
- Czy DI Release i DI Quality mają zawiadamiać właścicieli adresów zdarzeń (subskrypcje, webhook Release Control)
  o usunięciu: dziś tylko przestają wysyłać.
