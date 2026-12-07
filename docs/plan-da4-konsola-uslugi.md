# Konsola pdi jako usługa (DA4) — plan

Stan: 2026-12-07. Decyzja właściciela: DA4b w [`decyzje.md`](decyzje.md). Krok 1 zrobiony (`dbqm45/pdi#283`),
krok 2 zrobiony w tym PR, kroki 3–4 czekają.

## Po co

Dziś konsola DI Decision działa na jednym komputerze (`sdlc up`, `127.0.0.1:8788`). To blokuje:

- DI Team poza jednym komputerem;
- decyzję z komunikatora i wyszukiwanie po znaczeniu;
- tf S4–S7 (`tf login`, ustawienia firmy, dashboard w suicie);
- kopie decyzji w tf i DI Definition, które wołają polecenie lokalne zamiast API;
- edycję modelu operacyjnego w Admin Console (AC3).

Na serwerze pdi ma już dwa kontenery na wspólnym wolumenie rejestru (di-deploy: `pdi-receiver` pod `PDI_DOMAIN`,
`pdi-mcp` z OAuth pod `MCP_DOMAIN`). Brakuje konsoli.

## Decyzja (DA4b, 2026-12-07)

Konsola zostaje w Pythonie i dochodzi jako trzeci kontener z tego samego obrazu, na tym samym wolumenie. Nie
przepisujemy jej teraz na TypeScript + Fastify + Postgres (DA4).

- **Dlaczego:** konsola ma 2,8 tys. linii, a pod nią skrzynka, rejestr i reguły bramek; odbiornik i MCP czytają ten
  sam rejestr plików. Przepisanie to tygodnie pracy i migracja rejestru, zanim ktokolwiek zobaczy konsolę na
  serwerze.
- **Kiedy wrócić do TS + Postgres:** gdy plikowy rejestr przestanie wystarczać, czyli przy wielu organizacjach albo
  zapisach równoległych, które blokady plików źle znoszą. Wtedy cała usługa pdi przechodzi razem z odbiornikiem.

## Kroki (każdy to jeden PR)

1. **Tryb usługi w konsoli (pdi, zrobione, `#283`):**
   - `PDI_CONSOLE_PUBLIC_URL`: sam adres https za proxy;
   - `PDI_CONSOLE_LISTEN`: nasłuch poza `127.0.0.1` tylko z publicznym adresem; publiczny adres tylko z logowaniem
     przez suitę (`PDI_SUITE_*`), więc token w adresie działa wyłącznie lokalnie;
   - adres powrotu logowania, `Origin`/`Referer` i `Host` = publiczny adres (inny `Host` → 421, ochrona przed DNS
     rebinding);
   - ciasteczka z `Secure`;
   - sesje w pliku `PDI_CONSOLE_SESSIONS_FILE` (domyślnie `<rejestr>/.console/sessions.json`, 0600, tylko skróty
     SHA-256 identyfikatorów), więc restart kontenera nie wylogowuje;
   - usługa `console` w `compose.yaml`, port 8788 w obrazie, dym-test w CI (gość bez sesji → `/login`).
2. **Bez lokalnego klonu (pdi, zrobione, `#284`):**
   - za proxy fazy uruchamia tylko workflow GitHub (`PDI_DISPATCH_REPO`): `PDI_DISPATCH=local` albo
     `PDI_DISPATCH_CHECKOUT` zatrzymują start konsoli z wyjaśnieniem;
   - pliki zmiany (`plan.md` i reszta białej listy) i diff cięcia z API GitHuba (`pdi.change_files.GitHubFiles`:
     Contents API na gałęziach faz od najnowszej do `main`, Git Blobs, Compare) tokenem `PDI_GITHUB_READ_TOKEN`
     (pusty = `PDI_GITHUB_TOKEN`); te same limity co z klonu (biała lista, 256 KiB, symlink odrzucony, binarne
     odrzucone); bez repo i tokenu ślad zmiany bez plików. Działa na tym także ostrzeżenie o „Choice” (`#282`) i o
     artefakcie zmienionym po prośbie o bramkę.
3. **API do odczytu (pdi, zrobione):** w procesie `pdi-mcp --http` (ten sam adres, ten sam token suity, te same
   role co MCP: członek organizacji z dowolną rolą albo agent z właścicielem), tylko GET (`pdi.read_api`):
   - `GET /api/v1/inbox?since=&change=&limit=` — jak `pdi-records inbox`;
   - `GET /api/v1/decisions/changes?since=&project=&app=&scope=&limit=` — jak `pdi-records changes`;
   - `GET /api/v1/context?change=&path=&component=` — jak narzędzie MCP `change_context`;
   - bez tokenu albo ze złym 401 z adresem metadanych zasobu, bez dostępu 403 z powodem, złe parametry 400, nieznana
     zmiana 404, odpowiedzi `cache-control: no-store`.

   Osobne PR-y: tf (`inbox_sync.py`, kopia decyzji D8; zrobione, `tf#495`, token z `TF_PDI_TOKEN_CMD`) i DI
   Definition przechodzą z polecenia lokalnego na API, gdy mają adres; bez adresu zostaje polecenie lokalne. DI
   Definition czyta kontem usługowym (ADR 17 §2.4): rola `di-decision:decisions-reader` w di-identity (`#36`), pdi
   przyjmuje konta usługowe z `PDI_SERVICE_CLIENTS` tylko w `/api/v1/decisions/changes`. Osoba w tf zamiast skryptu w
   `TF_PDI_TOKEN_CMD` loguje się `tf login` (S4): klient `di-agent-factory-cli` w di-identity (kod urządzenia, `#37`),
   a pdi przyjmuje jego tokeny osoby jak tokeny `di-decision-mcp` (`PERSON_CLIENTS`).
4. **di-deploy i di-identity:**
   - kontener `pdi-console` z `PDI_CONSOLE_PUBLIC_URL=https://<DECIDE_DOMAIN>`;
   - reguła `handle` w Caddyfile i nowy rekord DNS;
   - adres powrotu `https://<DECIDE_DOMAIN>/callback` w kliencie `di-decision` (`configure`);
   - `PDI_CONSOLE_URL` w linkach wiadomości;
   - próba lokalna jak w części 7 README di-deploy.

## Czego ten plan nie robi

- Nie zmienia logowania, ról ani zapisu decyzji: przechodzą 1:1 z [planu konsoli na tożsamości suity](plan-konsola-tozsamosc.md).
- Nie dodaje wielu organizacji: konsola obsługuje jedną (`PDI_SUITE_ORGANIZATION`), jak odbiornik i MCP.
- Nie przenosi rejestru do bazy.

## Ryzyka

- **Zapisy równoległe:** trzy procesy piszą do jednego rejestru. Konsola i MCP piszą już dziś obok odbiornika
  lokalnie; skrzynka odmawia decyzji o pozycji zmienionej pod ręką (409). Gdyby w dogfoodingu pojawiły się konflikty,
  to sygnał do powrotu do TS + Postgres.
- **Kopia zapasowa:** plik sesji jest na wolumenie rejestru i trafia do kopii; są w nim tylko skróty identyfikatorów
  i nazwy osób, ważne 12 godzin.
