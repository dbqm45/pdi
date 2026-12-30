# AN16: uprawnienia agentów na poziomie organizacji: plan

Stan: decyzje 1–8 przyjęte 2026-12-30 z rekomendacjami; kroki 1–3 zrobione (di-contract 0.45.0, DI Identity
0.1.62, tf 25.50.0) i krok 4 (DI Decision: dziennik agentów, `pdi-stats`); krok 5 do zrobienia. Źródło: wiersz AN16 w
[`plan-budowy-suity.md`](plan-budowy-suity.md) §3c („macierz agent → system → operacja (`read` / `propose` / `execute`)
w DI Identity przy podmiocie agenta, kopiowana do fabryki przy `tf update` (T8 planu programu), zamiast w DI AI Registry
(R4)”), decyzja DO5 w [`decyzje.md`](decyzje.md) („po AN8, przed pilotażem w kilku repozytoriach”) i T8 / R4 w
[`plan-program-ai-wg-aplikacji.md`](plan-program-ai-wg-aplikacji.md).

## Po co

Dziś to, co agent może zrobić, ustawia każde repozytorium osobno (`autonomy.operations` fabryki: `confirm` albo `deny`
dla rodzajów poleceń w Bashu). Organizacja nie ma jednego miejsca, w którym widać i zmienia, że na przykład agent
backendu może zmieniać kod tylko przez pull request, a do Jiry tylko czytać. Gdy agentów i repozytoriów będzie więcej
(pilotaż w kilku repozytoriach), polityka per repo się rozjedzie, a nikt nie odpowie na pytanie „co agent X może
zrobić w systemie Y”. Agent jest już podmiotem w DI Identity (DI4), więc jest gdzie te uprawnienia przypiąć.

## Co jest dziś (sprawdzone 2026-12-30 na `main`)

- **DI Identity** (`dbqm45/di-identity`): agent to klient Keycloaka `agent-<persona>-<org>` z kontem usługowym,
  podpisem `private_key_jwt` i tokenem na 10 minut (`src/keycloak/agents.ts`). Przy agencie: `kind=agent`, `owner`,
  `purpose`, `review_by`, `organization` (atrybuty w Keycloaku, nic w bazie usługi); role produktów przez grupy ról
  organizacji, nigdy `admin`. CLI `agent create|list|disable|enable|disable-all` i strona **Agents** w Admin Console
  (Turn on/off, zmiany w `admin_events`). Zakresu na systemy nie ma.
- **tf** (`dbqm45/tf`): `autonomy.operations` w `core/factory/config.yaml` (9 rodzajów: `git_push`, `publish`,
  `prod_command`, `infra_change`, `dependency_add`…; poziomy `confirm` / `deny`). Warstwy tylko zaostrzają: silnik →
  pakiet firmy → pakiet zespołu → projekt → osoba (`core/factory/packs.py`). Pilnuje tego hook `guard_bash` tylko dla
  Basha; pliki pilnuje `guard_paths`, a mode-pdi ma `agents_pause` (wyłącznik z pdi, AN6) na każdym narzędziu.
  `tf update` bierze nową wersję fabryki z katalogu, zipa albo gita i nic nie pobiera z suity. Agent fabryki nie ma
  tożsamości w DI Identity: `tf login` to logowanie osoby (klient `di-agent-factory-cli`, token dla pdi).
- **Dziennik agentów** (AN15, kontrakt 0.39.0+): hook `audit_report.py` trybu mode-pdi już klasyfikuje działania tak,
  jak chce AN16 — `action.kind` `read` / `propose` / `execute` i `action.target.system` (`repo`, nazwa serwera MCP);
  Edit/Write to `propose`, Bash i niezapisujące się jako odczyt wywołania MCP to `execute`. Agent ma w rekordzie nazwę
  (typ subagenta albo `TF_AGENT_NAME`) i właściciela; pdi zapisuje rekordy i pokazuje je na stronie **AI inventory**.
- **Kontrakt** (`dbqm45/di-contract` 0.44.2): opis `action.kind` w `agent-audit-event.schema.json` już mówi „jak w
  macierzy uprawnień agentów (AN16)”. Schematu macierzy nie ma.

## Decyzje (przyjęte 2026-12-30)

Przyjęte zalecane warianty. Przy każdej rekomendacja pierwsza; w nawiasie, jak trudno ją cofnąć (`local`, `broad`,
`one_way`).

1. **Gdzie leży macierz.**
   - **Zalecane:** w bazie DI Identity (nowa migracja, tabela przy organizacji), zmieniana na stronie **Agents**
     Admin Console, każda zmiana w `admin_events`. Tak mówi wiersz AN16, a DI Identity już zna agentów, właścicieli
     i organizacje (`broad`).
   - Inaczej: atrybut JSON w Keycloaku przy kliencie agenta (bez historii i bez wierszy dla agentów, którzy nie mają
     klienta); albo plik w rejestrze pdi obok `ai-inventory.yaml` (pdi nie zna podmiotów agentów).
2. **Kto jest „agentem” w wierszu macierzy.**
   - **Zalecane:** nazwa agenta w organizacji, ta sama, którą fabryka wpisuje do dziennika (`agent.name`: persona albo
     typ subagenta, np. `kuba-backend`), plus wiersz `*` dla każdego innego agenta. Klient `agent-<persona>-<org>`
     w DI Identity pasuje do wiersza po personie, ale wiersz nie wymaga klienta: agenci fabryki dziś go nie mają
     (`broad`).
   - Inaczej: tylko agenci z klientem w DI Identity (macierz nie obejmie fabryki, dopóki agenci nie dostaną tokenów).
3. **Słownik systemów.**
   - **Zalecane:** te same nazwy co `action.target.system` w dzienniku: `repo` (kod w repozytorium), `github`, `jira`,
     `di-decision`, `di-release`, `di-definition`, `slack`, nazwa serwera MCP i `prod` (polecenia przeciw środowisku
     produkcyjnemu: dzisiejsze `prod_command`, `infra_change`, `destructive_sql`). Wzór nazwy w kontrakcie
     (`^[a-z0-9][a-z0-9._-]{0,63}$`), lista znanych nazw w opisie, a nie zamknięty enum (`local`).
4. **Znaczenie poziomów i brak wpisu.**
   - Poziomy rosną: `none` < `read` < `propose` (szkic, gałąź, pull request; działa dopiero po zgodzie człowieka) <
     `execute` (działa bez dalszej zgody).
   - **Zalecane:** organizacja bez macierzy — wszystko jak dziś. Z macierzą — system, którego wiersz agenta nie
     wymienia, bierze poziom z wiersza `*`, a gdy i tam go nie ma: `read` (`broad`).
   - Inaczej: brak wpisu = `propose` (łagodniej, ale nowe systemy dostają zapis bez decyzji).
5. **Jak fabryka to egzekwuje.**
   - **Zalecane:** nowy hook PreToolUse w trybie mode-pdi (obok `agents_pause`), który z tej samej funkcji co
     `audit_report.py` ustala system i rodzaj działania, i blokuje (exit 2, z komunikatem, który wiersz macierzy na to
     nie pozwala) działanie powyżej poziomu. Macierz tylko zaostrza: nigdy nie zdejmuje `confirm`
     z `autonomy.operations` ani blokad rdzenia, a `execute` w macierzy nie wyłącza pytań `guard_bash` (`broad`).
   - Inaczej: przełożyć macierz na `autonomy.operations` przy `tf update` (prościej, ale tylko Bash i tylko rodzaje
     poleceń, bez systemów MCP i bez plików).
6. **Jak kopia trafia do fabryki.**
   - **Zalecane:** `tf update` (i osobno `tf permissions pull`) pobiera macierz organizacji z API DI Identity tokenem
     osoby z `tf login` (klient `di-agent-factory-cli` dostaje odbiorcę DI Identity) i zapisuje
     `.tf/config/permissions.yaml` z organizacją, chwilą pobrania i skrótem. Bez logowania albo sieci zostaje poprzednia
     kopia, a bez kopii — jak dziś. Czytać może każdy członek organizacji; zmieniać tylko człowiek z rolą admin
     (`broad`).
   - Inaczej: pdi pośredniczy (DI Identity → pdi → podpisane `GET` dla fabryki, jak `/agents/status`); jeden kanał
     mniej po stronie fabryki, ale dwie usługi na drodze i macierz w pdi, które jej nie zmienia.
7. **Kontrakt.**
   - **Zalecane:** nowy schemat `agent-permissions.schema.json` w di-contract 0.45.0 (zmiana zgodna wstecz): plik
     macierzy organizacji (`contract_version`, `organization`, `updated_at`, `updated_by`, `agents[]` z `agent`,
     opcjonalnym `owner`, `systems` jako mapa system → poziom, `note`) i przykład. DI Identity zwraca go z API, fabryka
     zapisuje go bez zmian (`broad`).
8. **Czy zmiana macierzy to decyzja w pdi.**
   - **Zalecane:** nie na start. Zmienia ją admin w Admin Console, a historia jest w `admin_events` DI Identity; nadanie
     `execute` pokazuje ostrzeżenie. R4 mówił o zatwierdzaniu jako decyzja w pdi; wraca to, gdy macierz będzie zmieniana
     częściej niż kilka razy w kwartale (`local`).
   - Inaczej: każda zmiana poziomu na `execute` tworzy szkic decyzji w skrzynce pdi i działa dopiero po zgodzie.

## Kroki (każdy to jeden PR i wdrożenie, gdy zmienia serwer)

1. **di-contract:** `agent-permissions.schema.json`, przykład, wersja 0.45.0, historia w `contract/README.md`;
   `suite.yaml` bez zmian pinów.
2. **di-identity:** pin 0.45.0, migracja macierzy, `GET /api/organizations/:alias/agent-permissions` (członek
   organizacji, osoba albo konto usługowe z rolą czytającą) i `PUT` (`requireHuman`, rola admin), sekcja **Permissions**
   na stronie **Agents** Admin Console (wiersz na agenta, kolumny systemów, ostrzeżenie przy `execute`), odbiorca DI
   Identity dla `di-agent-factory-cli` w `configure`; wdrożenie przez di-deploy.
3. **tf:** `tf permissions pull` i krok w `tf update`, plik `.tf/config/permissions.yaml`, wspólna funkcja „narzędzie →
   system i rodzaj działania” dla `audit_report.py` i nowego hooka `permissions_guard.py` w mode-pdi; testy, że bez
   pliku wszystko działa jak dziś, i że macierz nigdy nie łagodzi `autonomy.operations`.
4. **pdi:** pin 0.45.0; pdi czyta macierz organizacji (konto usługowe z rolą czytającą) i na stronie **AI inventory**
   oznacza rekordy dziennika, w których agent działał powyżej swojego poziomu (np. bez hooka albo przed pobraniem
   kopii), z liczbą w `pdi-stats`; wdrożenie.
5. **Dokumentacja:** README pdi, instrukcja użytkownika (rozdział o agentach w administracji organizacji), wiersz AN16
   w planie suity; w tf opis pliku i hooka.

## Czego nie robi

- Nie daje agentom fabryki tokenów DI Identity (osobny krok, gdy fabryka będzie działać bez człowieka przy
  komputerze); macierz działa po nazwie agenta.
- Nie zmienia poziomów autonomii decyzji (DA1/DA2, AN10) ani bramek: bramkę zawsze decyduje człowiek.
- Nie ocenia ryzyka zmiany (DV2) i nie zastępuje `autonomy.operations` w repozytorium; macierz dokłada się nad nią.
- Nie egzekwuje uprawnień w samych usługach (np. DI Release nie sprawdza macierzy przy wywołaniu API); pilnuje ich
  fabryka, a pdi pokazuje przekroczenia z dziennika.

## Otwarte

- Agenci spoza fabryki (DI Channels, triaż pdi, `--assist` qa) też mają tożsamość w dzienniku; wiersze dla nich są
  możliwe od kroku 2, egzekwowanie w każdej z tych aplikacji to osobna sprawa.
- Wspólna funkcja klasyfikacji w tf to zgadywanie po narzędziu i poleceniu; jej błędy widać w kroku 4 jako przekroczenia
  bez działania powyżej poziomu.
