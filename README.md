# pdi — Product Decision Intelligence

Warstwa decyzji w procesie AI-native SDLC: zgłoszenia problemów, triaż, rejestr decyzji, skrzynka bramek,
orkiestracja etapów, graf śladu od zgłoszenia do wydania na PROD i ocena skutku decyzji. Współpracuje z tf
(fabryka agentów), ci_for_sdlc (kontrola spójności definicji) i ShipScope (status wydań).

Stan (2026-10-28): **rejestr decyzji z serwerem MCP i komendami `/record-decision`, `/decisions-from` oraz `/problems-from`**
(decyzje z wątków Slacka i transkrypcji spotkań jako szkice z cytatami w skrzynce, A5; zgłoszenia problemów z tych
źródeł z cytatem sprawdzonym w tekście przy każdym polu, [plan](docs/plan-problemy-z-rozmow.md);
[instalacja w Claude Code](integrations/claude-code/README.md)); każda decyzja to plik
[Decision Record](contract/decision-record.md), sprawdzany przez `pdi-validate`, **skrzynka bramek z orkiestracją zmian, intake
i triaż zgłoszeń, ocena skutku, graf śladu i prognoza zmiany** (niżej). Fazy F0–F5
[planu jednego flow](docs/plan-jeden-flow-sdlc.md) są zrobione we wszystkich czterech aplikacjach; stan faz i luk
G1–G8: tamże, §8.

Praca z kodem: `uv sync`, potem `uv run pytest`, `uv run ruff check src tests`, `uv run ruff format --check src tests`,
`uv run mypy src` (te same kroki w CI: `.github/workflows/ci.yml`). Walidacja na sobie: [`eval/dogfood/`](eval/dogfood/README.md). Kod: `src/pdi/`, kontrakt 0.17.0 — od 2026-11-22 przypięta kopia z [dbqm45/di-contract](https://github.com/dbqm45/di-contract) (`tools/contract-pin.json`, aktualizacja: `python3 tools/sync_contract.py sync`; nie edytować `contract/` tutaj) (decyzja, zgłoszenie, zmiana, cięcie, plan wydania z opcjonalnymi celami zmiany `targets`, zdarzenia z opcjonalnym `targets_status`, autonomia, eksport rekonstrukcji, ramki `design.md`): [`contract/`](contract/README.md), plan kroku: [`docs/plan-krok-1.md`](docs/plan-krok-1.md).

## Skrzynka bramek i orkiestracja (G1.5, F4)

ShipScope wysyła podpisane zdarzenia kontraktu: `release.stage_changed` (flaga z planu wydania przeszła na PROD do
innego etapu) i `feature.released` (linia wydania u ludzi; `release: R1` = MVP). `pdi-receiver` je odbiera,
sprawdza podpis i schemat, a w katalogu rejestru zapisuje pozycje `inbox/<ID zdarzenia>.yaml` (z commitem, gdy to
repo git): bramkę dla zmiany etapu. W Claude `list_inbox` pokazuje, co czeka,
a decyzję podejmuje człowiek przyciskiem w konsoli (Skrzynka): pdi zapisuje ją (`kind: gate` z wynikiem albo
`kind: product`, zawsze z `links.chg`) i zamyka pozycję. Wydanie MVP planuje ocenę skutku (niżej). Plan i zakres: [`docs/plan-g15-pdi.md`](docs/plan-g15-pdi.md).

Od F4 ([plan](docs/plan-f4-pdi.md)) skrzynka przyjmuje też `gate.requested` z tf i ci_for_sdlc (B1, B2, B3,
`design-review`, `approve-for-implementation`, B4, B5) oraz `readiness.changed` z ci_for_sdlc (`ready` = prośba o
„Approve for implementation”). Stan każdej zmiany jest w `changes/<CHG>.yaml`: zatwierdzone bramki, na co czeka,
gotowość, wydane linie, historia. Decyzja na bramce zostawia `gate.decided` w `outbox/` i uruchamia następną fazę
tf przez `workflow_dispatch` (po `changes_requested` — poprawki tej samej fazy). `list_changes`, `get_change` i
`retry_dispatch` w Claude pokazują i ponawiają.

```bash
# PDI_SHIPSCOPE_*: trzy zmienne z ShipScope, Settings → Integrations → pdi
PDI_REGISTRY_PATH=~/pdi-decisions \
PDI_SHIPSCOPE_URL=<ShipScope> PDI_SHIPSCOPE_TOKEN=<shps_…> PDI_SHIPSCOPE_SIGNING_SECRET=<sekret> \
PDI_TF_SIGNING_SECRET=<sekret wspólny z tf> PDI_CI_FOR_SDLC_SIGNING_SECRET=<sekret wspólny z ci_for_sdlc> \
PDI_DI_QUALITY_SIGNING_SECRET=<sekret wspólny z DI Quality> PDI_DI_CHANNELS_SIGNING_SECRET=<sekret wspólny z DI Channels> \
PDI_MONITOR_SIGNING_SECRET=<sekret wspólny z monitoringiem> \
PDI_DISPATCH_REPO=<właściciel/repo produktu> PDI_GITHUB_APP_ID=<App ID> PDI_GITHUB_APP_PRIVATE_KEY="$(cat app.pem)" \
uv run pdi-receiver        # http://127.0.0.1:8787/events/<shipscope|tf|ci_for_sdlc|di-quality|di-channels|monitor>
```

Wystarczy jeden sekret; ścieżka nadawcy bez sekretu odpowiada 404. tf, ci_for_sdlc i DI Quality podpisują tak samo jak ShipScope,
w nagłówkach `X-PDI-Timestamp`, `X-PDI-Event`, `X-PDI-Signature`. Szablon fazy (`PDI_DISPATCH_WORKFLOW`, domyślnie
`sdlc-phase.yml` na `PDI_DISPATCH_REF`, domyślnie `main`) dostaje wejścia `change`, `phase`, `gate`, `outcome`,
`decision`, `rework` i `budget_usd` (`PDI_PHASE_BUDGET_USD`). Bez `PDI_DISPATCH_REPO` decyzje się zapisują, a faza
jest oznaczona `skipped`. Ten sam `PDI_DISPATCH_*` musi być ustawiony dla serwera MCP, który zapisuje decyzje.

**Aplikacja GitHub DI Decision** ([plan](docs/plan-github-app-suity.md), krok 1; `pdi.github_app`). pdi łączy się
z GitHubem własną aplikacją GitHub zamiast tokenu osobistego: `PDI_GITHUB_APP_ID` (App ID albo Client ID)
i `PDI_GITHUB_APP_PRIVATE_KEY` (PEM; w pliku `.env` w jednej linii z `\n`). Aplikację zakłada się raz z uprawnieniami
z [`deploy/github-app-manifest.json`](deploy/github-app-manifest.json) (Actions: read and write, Contents i Pull
requests: read, bez webhooka; w GitHubie: Settings → Developer settings → GitHub Apps → New GitHub App) i instaluje
tylko w `PDI_DISPATCH_REPO`. Każde wywołanie dostaje token instalacji na godzinę, tylko dla jednego repozytorium
i tylko z potrzebnymi uprawnieniami: uruchomienie fazy `actions: write`, pliki zmiany i stan PR-a `contents: read`
i `pull_requests: read`. pdi trzyma token w pamięci do 5 minut przed wygaśnięciem, po odmowie (401) wydaje nowy raz;
błąd to stałe zdanie bez klucza, tokenu i treści odpowiedzi GitHuba. Z aplikacją `PDI_GITHUB_TOKEN`
i `PDI_GITHUB_READ_TOKEN` nie są potrzebne (bez niej działają jak dotąd); zły klucz albo brak jednej z dwóch zmiennych
zatrzymuje uruchamianie faz z komunikatem, a Admin Console widzi stan `error`. Klucz nie trafia do przebiegu
lokalnego (`PDI_*_KEY` jest odfiltrowywany jak tokeny).

**Zgłoszenia z komunikatora (kontrakt 0.31.0).** `POST /events/di-channels` (sekret `PDI_DI_CHANNELS_SIGNING_SECRET`)
przyjmuje `problem.reported` i `decision.recorded` (decyzje z wątków Slacka: `origin.app` = `di-channels`, ślad w rejestrze jak u innych nadawców; opis poniżej dotyczy zgłoszeń): człowiek opisał problem w oknie „Report a problem” w Slacku (kto / czego nie może /
skutek, link do wiadomości, zgłaszający). pdi zapisuje PRB w statusie `new` z kanałem `slack` i odpowiada numerem
(`202`, w polu `problem`); powtórka tego samego `id` zdarzenia to `200` z tym samym numerem, bez drugiego PRB (ślad
w `problem-reports/<id>.yaml`). Dalej zgłoszenie idzie zwykłą drogą: podobne, doprecyzowanie, triaż, powiadomienia.

**Incydenty z monitoringu (kontrakt 0.41.0, AN2).** `POST /events/monitor` (sekret `PDI_MONITOR_SIGNING_SECRET`,
nagłówki `X-PDI-*`, podpis jak u innych nadawców) przyjmuje tylko `incident.opened` i `incident.resolved`. pdi zapisuje
incydent w `incidents/INC-n.json` rejestru (commit) i odpowiada numerem w polu `incident` (`202` przy nowym); ten sam
`source_id` drugi raz to `200` z tym samym numerem, a `incident.resolved` bez otwarcia zapisuje incydent od razu jako
rozwiązany. Monitoring nie przysyła numeru, reakcji ani raportu (ustala je człowiek w pdi). Gdy jest katalog usług,
usługi incydentu muszą w nim być. Ręcznie: `pdi-records incident open|resolve|list`. Narzędzie, które samo nie
podpisuje, wysyła zdarzenie skryptem z `curl` i `openssl`; przepis jest w
[`docs/instrukcja-uzytkownika.md`](docs/instrukcja-uzytkownika.md) („Jak obsłużyć incydent”).

**Strona „Incidents” i decyzja o reakcji (kontrakt 0.42.0, AN2 krok 3).** W konsoli (grupa Team) są otwarte
i rozwiązane incydenty z medianą czasu przywrócenia oraz formularz zgłoszenia, który wysyła każda rola (także
`viewer`). Rozwiązuje incydent i łączy go z usługami, wdrożeniem i zmianą `editor` albo `admin`
(`/incidents/INC-n`). Incydent sev1 i sev2 otwiera w skrzynce pozycję „Rollback czy naprawa do przodu? (INC-n)”
z wyborem `rollback` / `fix_forward` / `flag_off` / `none` i typem `incident.response` (chroniony, poziom 3, termin
1 dzień roboczy). Decyduje osoba z operating modelu dla tego typu, a bez reguły właściciel usługi z katalogu
(zastępca, gdy właściciel jest nieobecny); ona dostaje powiadomienie przez DI Channels. Strona bramki pokazuje
incydent, właścicieli i stan flag z ShipScope w chwili otwarcia. Decyzja zapisuje się w rejestrze i w rekordzie
incydentu (`response`, `decision`); pdi niczego nie wycofuje samo.

**Raport po incydencie, MTTR i narzędzia MCP (AN2 krok 4).** Na stronie incydentu `editor` albo `admin` pisze raport
`incidents/INC-n.md` (szablon: przebieg, skutek, przyczyna, co zadziałało, `## Actions`; do 32 KB, commit w rejestrze).
Incydent sev1 i sev2 rozwiązany bez raportu ma znacznik „Report needed”. Każde działanie z listy `## Actions` można
jednym przyciskiem zgłosić jako problem (PRB, kanał `postmortem`; drugi klik niczego nie dubluje). Incydent zmiany
widać na jej śladzie (`/trace/CHG-n`: krok „Incident” i tabela z odnośnikiem do raportu). MTTR (M10, mediana godzin
od otwarcia do rozwiązania) i liczba incydentów są w `/value` i `value_report`, kolumny incydentów (wszystkich i po
wdrożeniu na PROD) w „Queue and quality” i `flow_quality`, a `pdi-stats` drukuje sekcję „Incydenty (AN2)” z listą
sev1–sev2 bez raportu. MCP: `incidents` (odczyt: lista, jeden incydent z raportem i działaniami) i `open_incident`,
który wolno każdej roli i agentowi (`detected_by: agent`); agent nie rozwiązuje incydentu i nie decyduje o reakcji.
Plan: [`docs/plan-an2-incydenty.md`](docs/plan-an2-incydenty.md).

**Wyniki testów z DI Quality (kontrakt 0.28.0).** `POST /events/di-quality` (sekret `PDI_DI_QUALITY_SIGNING_SECRET`)
przyjmuje tylko `tests.completed`. Wynik nie tworzy pozycji w skrzynce: trafia do `test-results/<execution_id>.yaml`
(ten sam `execution_id` albo `id` zdarzenia drugi raz to duplikat; historia zostaje) i wiąże się ze zmianą po
`change` albo po `items` (zadania wydanych linii). Konsola pokazuje przy bramce zmiany (Skrzynka) i na stronie śladu
zmiany najnowszy wynik dla każdego commita: wynik, liczby, commit (zgodny albo nie z `artifact_commit` bramki),
środowisko, zakres, zależności z atrapą (wynik nic o nich nie mówi), czas zakończenia, kto uruchomił (`started_by`,
kontrakt 0.35.0: osoba zalogowana w `qa login`; z CI pola nie ma), raport i odcisk
(`fingerprint`); `change_context` w MCP podaje to samo jako dane. Na start tylko do wglądu — wynik nie zmienia stanu
bramki, gotowości ani uruchamiania faz (decyzja właściciela 2026-12-01; blokowanie później, po danych).

**Zaufanie do testów (DV8, kontrakt 0.47.0).** Porażka z `failures[].flaky: true` (DI Quality znała ten test jako
niestabilny: te same kroki padały i przechodziły na jednym commicie w jednym środowisku) ma przy wyniku na bramce i na
śladzie zmiany znacznik „Known flaky” z odnośnikiem do strony przypadku w DI Quality (gdy `report_url` jest stroną
przebiegu DI Quality), a liczby mówią „2 failed, 1 of them known flaky”. Bramka się nie zmienia; brak pola znaczy „nie
wiadomo”, nigdy „stabilny”. Test regresji po incydencie ma w scenariuszu qa tag `@INC-n` (albo `--item INC-n`), a qa
wpisuje klucz do `items`: incydent jest pokryty, gdy przyszedł wynik `passed` z `INC-n` w `items` (nieudany niczego
nie dowodzi, bo nie wiadomo, który przypadek padł). Test jest wymagany po rozwiązaniu incydentu sev1–sev2, chyba że
reakcja to `none`. Bez niego strona incydentu, jego raport i tabela rozwiązanych mówią „No regression test yet”, po 7
dniach incydent stoi pod „Queue and quality” na `/flow`, `pdi-stats` drukuje „Testy regresji po incydentach (DV8)” z
odsetkiem i numerami, a MCP `incidents` podaje `regression_test` (`covered`/`missing`/`pending`/`not_needed`,
`overdue`). Strażnik dopisuje „(znany jako niestabilny)” do linii takiej porażki. Plan:
[`docs/plan-dv8-zaufanie-do-testow.md`](docs/plan-dv8-zaufanie-do-testow.md).

**„Choice” planu wobec decyzji zmiany.** Z klonem produktu (`PDI_DISPATCH_CHECKOUT`) konsola czyta `plan.md` zmiany z
gałęzi fazy (jak panel „Change files”) i porównuje opcję z wiersza `**Choice:** Option X` w `## Options considered` (nazwa z
nagłówka `### Option X — <nazwa>`) z odrzuconymi opcjami decyzji zmiany w mocy (`options[].chosen: false`,
`links.chg`). Gdy plan wybiera odrzuconą opcję, karta bramki i strona śladu zmiany pokazują ostrzeżenie z decyzją
(`pdi.plan_choice`). Dziennik decyzji w repo tf nie trzyma odrzuconych opcji, więc tf tego nie sprawdzi
(`dbqm45/tf#493`). Nazwy porównywane w przybliżeniu (bez wielkości liter, interpunkcji i przedrostka „Option X —”;
równe albo zawarte jako całe słowa), więc to tylko ostrzeżenie — bramka i decyzje bez zmian.

**Katalog usług i właścicieli (AN4, kontrakt 0.33.0).** Organizacja trzyma listę usług w `service-catalog.yaml` w
katalogu rejestru (albo w pliku z `PDI_SERVICE_CATALOG`; YAML albo JSON) w kształcie
`contract/service-catalog.schema.json`: usługa → właściciel i zastępca (nazwa i `sub` z usługi tożsamości, bez
e-maila) → zależności → repozytoria. `pdi-records catalog check` sprawdza plik schematem i regułami odwołań (nazwy
unikalne, zależność tylko do usługi z katalogu i nie do siebie; te same co w di-contract), `catalog show [--change
CHG]` pokazuje katalog albo właścicieli zmiany. Usługi zmiany to usługi repozytoriów z jej przebiegów tf
(`run.started` niesie `repo`); `path` usługi nie zawęża wyniku, bo pdi nie zna zmienionych plików. Właściciel jest
informacją, nie uprawnieniem: konsola pokazuje go przy bramce i na stronie śladu zmiany (bez katalogu nic, przy
nieznanym właścicielu — powód), `change_context` w MCP podaje `owners`, a skrót dla zatwierdzającego dostaje
`owners` w wierszu zmiany (DI Channels pokaże je przy N5). Zatwierdzać może tylko tam, gdzie pozwala mu operating
model (N1, niżej).

**Inwentarz AI i dziennik agentów (AN15, kontrakt 0.39.0).** Organizacja trzyma listę swoich systemów AI
(funkcje, agenci, skille, prompty, modele) w `ai-inventory.yaml` w katalogu rejestru (albo w pliku z
`PDI_AI_INVENTORY`; YAML albo JSON) w kształcie `contract/ai-inventory.schema.json`: rodzaj, wersja, właściciel
(bez e-maila), gdzie działa, klasa ryzyka wg Aktu o AI z podstawą i datą przeglądu, klasa danych, źródła wiedzy.
Schemat nie wpuszcza systemu w pilotażu ani w produkcji bez klasy ryzyka ani z klasą zakazaną. `pdi-records
inventory check` sprawdza plik schematem i odwołaniami (identyfikatory unikalne; przy katalogu usług ta sama
organizacja i tylko usługi z katalogu), `inventory show` go wypisuje. Dziennik działań agentów to rekordy
`contract/agent-audit-event.schema.json` (agent i jego właściciel-człowiek, model, narzędzie, cel, kto zatwierdził,
wynik; bez treści promptu i odpowiedzi) w `agent-audit/RRRR-MM.jsonl` w katalogu rejestru. Przyjmuje je
`POST /audit/tf` odbiornika (nagłówki `X-PDI-Event: agent.audit`, `X-PDI-Timestamp`, `X-PDI-Signature` z sekretem
`PDI_TF_SIGNING_SECRET`, ciało `{"records": [...]}`, najwyżej 200 rekordów i 512 KB) albo `pdi-records audit import
<plik.jsonl|->`. Rekord o znanym już `id` jest pomijany (eksport można wysłać ponownie), rekord niezgodny ze schematem
albo innej organizacji niż `PDI_SUITE_ORGANIZATION` jest odrzucany z numerem i powodem (bez wartości z rekordu),
a system spoza inwentarza jest zapisywany i liczony w `unknown_ai_system`. `audit show [--agent --change --month
--limit]` pokazuje rekordy od najnowszych. DI AI Registry przejmie oba, gdy powstanie. W konsoli oba pokazuje strona „AI inventory”
(`/ai`, menu „Team”; `pdi.ai_views`), tylko do odczytu i dla każdej roli organizacji: zakładka „Inventory” z liczbami
(systemy według etapu, bez klasy, po terminie przeglądu klasyfikacji, z danymi osobowymi), tabelą systemów (etap,
klasa ryzyka z decyzją, dane, właściciel, gdzie działa, modele, liczba wpisów w dzienniku) i listą systemów, które są
w dzienniku, a nie w inwentarzu; zakładka „Agent log” (`/ai/log`) z filtrami (agent, system, zmiana, miesiąc, wynik)
i najnowszymi 200 wpisami (model, działanie, cel, wynik, kto zatwierdził albo poziom autonomii, link do śladu zmiany)
oraz liczbą działań `execute` bez zatwierdzenia. Inwentarz zmienia w konsoli tylko admin organizacji (decyzja DO4,
plan [`docs/plan-an15-edycja-inwentarza.md`](docs/plan-an15-edycja-inwentarza.md)): **Add AI system**
(`/ai/systems/new`) i **Edit** przy systemie (`/ai/systems/<id>`) otwierają formularz (system, odpowiedzialność, gdzie
działa, klasa ryzyka z podstawą, dane); właściciel i zastępca to osoby organizacji, identyfikator nie zmienia się po
utworzeniu, a źródła wiedzy zostają, jak są w pliku. Zapis (`ai_inventory.save()`) sprawdza schemat i katalog usług,
odrzuca zmianę na nieaktualnej wersji pliku (409, „reload it”), zmianę klasy ryzyka przyjmuje tylko z podstawą
i ustawia datę oceny, zapisuje plik, dopisuje wiersz do `ai-inventory-history.jsonl` i robi commit w rejestrze; gdy
commit się nie uda, konsola mówi to wprost, a zmiana zostaje w pliku. Zakładka „Changes” (`/ai/changes`, każda rola)
pokazuje ostatnie 20 zmian: kto, kiedy, co (dodany system, zmienione pola, etap i klasa ryzyka przed i po). Inwentarz
z `PDI_AI_INVENTORY` jest tylko do odczytu, tak jak zły plik (409). Pozostałe role czytają.

**Uprawnienia agentów organizacji (AN16, kontrakt 0.45.0).** Co agent może robić w każdym systemie organizacji
(agent → system → `none` < `read` < `propose` < `execute`, wiersz `*` dla pozostałych agentów) ustawia admin
organizacji w Admin Console DI Identity (Agents → Permissions); plan
[`docs/plan-an16-uprawnienia-agentow.md`](docs/plan-an16-uprawnienia-agentow.md). Fabryka tf pobiera kopię
(`tf permissions pull`, krok w `tf update`) i blokuje hookiem `permissions_guard.py` działanie powyżej poziomu.
DI Decision tylko czyta macierz (`pdi.agent_permissions`): z logowaniem przez suitę pyta
`GET <usługa tożsamości>/api/suite/agent-permissions?organization=<alias>` tokenem konta usługowego `di-decision`
(rola `di-identity:agent-permissions-reader`, nadaje ją `configure` w di-identity), sprawdza odpowiedź schematem
`contract/agent-permissions.schema.json` i organizacją, pamięta ją 5 minut (porażkę minutę). Poziom liczy jak tf
i DI Identity: wpis w wierszu agenta (nazwa bez wielkości liter), bez niego w wierszu `*`, bez niego `read`.
Zakładka „Agent log” oznacza wtedy wpisy powyżej poziomu (**Above level** z rodzajem działania, systemem, dozwolonym
poziomem i wierszem, który go dał), liczy je w nagłówku i ma filtr „Permissions: above the agent's level”. Wpisy są
oceniane według macierzy w obecnym kształcie, nie z chwili działania (DI Identity nie oddaje historii), a wpis bez
`action.target.system` nie jest oceniany. `pdi-stats` ma wiersz „Uprawnienia agentów (AN16)” z liczbą wpisów
powyżej poziomu według agenta i systemu (z ustawieniami `PDI_SUITE_*` w środowisku polecenia). Organizacja bez
macierzy (404) i konsola bez suity działają jak przed AN16.

**Ustalenia z komentarzy zgłoszenia (AN12, kontrakt 0.46.0).** Rozstrzygnięcia zapisane w komentarzach Jiry
(„odrzuciliśmy wariant X”, „tego w tej historyjce nie robimy”) trafiają do fabryki ze źródłem; plan
[`docs/plan-an12-ustalenia-z-komentarzy.md`](docs/plan-an12-ustalenia-z-komentarzy.md). DI Definition czyta
komentarze historyjek przy synchronizacji z Jirą (przełącznik admina w Settings → Jira), odsiewa szum regułami
(boty, „+1”, zmiany statusu, cytaty, podpisy; ten sam zestaw `contract/fixtures/comment-noise/` sprawdza tf),
a model proponuje pozycje `rejected`, `non_goal` i `decision`, każdą z dosłownym cytatem komentarza. Na ekranie
historyjki (sekcja **From comments**) człowiek je przyjmuje albo skreśla. Fabryka pobiera tylko przyjęte
(`intake.py definition <KLUCZ>`, token z `tf login`, trasa `GET /api/suite/stories/<KLUCZ>` DI Definition) i wpisuje
je do `spec.md` ze znacznikiem `[DI Definition, comment #N, <autor>, <data>: "<cytat>"]`, który `tf spec check`
porównuje z pobraną historyjką. Komentarz nigdy nie staje się kryterium akceptacji bez człowieka, a jego treść
zostaje danymi (AN5). DI Decision w tym nie uczestniczy: przyjęcie pozycji to edycja historyjki w DI Definition,
nie decyzja w rejestrze pdi. Bez DI Definition fabryka czyta komentarze sama, jak przed AN12 (`--comments`).

**Model organizacji dla drugiego przeglądu (AN14, kontrakt 0.40.1, decyzja DS5).** Drugi przegląd wymagań
i architektury (N1, `second_review.py` fabryki) biegnie w przebiegu fazy, który nie ma sekretu suity. Pyta więc
odbiornik: `GET /model` z nagłówkami `X-PDI-Event: model.connection`, `X-PDI-Timestamp` i `X-PDI-Signature` (sekret
`PDI_TF_SIGNING_SECRET` nad `<timestamp>.<ścieżka>`; `pdi.suite_model`). Odbiornik czyta połączenie organizacji
`PDI_SUITE_ORGANIZATION` z usługi tożsamości (`/api/suite/model-connection`, token konta usługowego `di-decision`
z rolą `di-identity:model-connection-reader`) i odpowiada: 200 z adresem gatewaya, sposobem uwierzytelnienia,
protokołem i modelami (bez listy modeli, sprawdzeń i osoby, która je zmieniała), a przy `suite_token` także
z tokenem klienta modelu `di-decision-model` (sekret `PDI_SUITE_MODEL_CLIENT_SECRET`, ważny 5 minut, bez żadnej roli
w suicie), wydanym dla organizacji przebiegu z zakresem `model-gateway-<alias>`, czyli z odbiorcą
`di-model-gateway:<alias>` (krok 8d planu `docs/plan-model-wielu-firm.md` w dbqm45/di-identity; organizacja bez tego
zakresu dostaje 503 `no_gateway_scope`); 404, gdy organizacja połączenia nie ustawiła albo nie wybrała modelu, i gdy
odbiornik nie ma logowania przez suitę (przebieg bierze wtedy `PDI_SECOND_MODEL` i swoje klucze); 503 z powodem, gdy
połączenia nie da się odczytać (drugi przegląd jest wtedy `unavailable`). Przy `app_key` klucz gatewaya ma tylko
przebieg (`PDI_AI_GATEWAY_KEY`), odbiornik żadnego. Połączenie jest pamiętane 5 minut, porażka minutę; tokeny nie
trafiają do logu.

**Operating model w konfiguracji (N1, OM3, kontrakt 0.34.0).** `operating-model.yaml` w katalogu rejestru (albo plik
z `PDI_OPERATING_MODEL`) mówi, kto decyduje przy każdym typie decyzji (`gate.b3`, `triage`, `flag.stage_advance`…),
kto go zastępuje, jaki termin ma typ i czy właściciel usługi z katalogu może zatwierdzać (`service_owner: may`).
Z plikiem decyduje tylko decydent typu, zastępca (w czasie zapisanej nieobecności decydenta i od terminu; przy typie
chronionym tylko z `deputy_protected`), adresat eskalacji albo właściciel usługi przy `may` (nigdy przy typie
chronionym); inni dostają odmowę z informacją, kto decyduje, a decyzja zapisuje `authority`. Admin zmienia model w konsoli
(strona Operating model, tylko w trybie suity; historia zmian w `operating-model-history.jsonl`), tam też zapisuje się
nieobecności (`absences.json`). „Decydujesz” niesie adresatów (`to`) do DI Channels.
`pdi-records operating-model check|show`. Bez pliku pdi działa jak dotąd. Szczegóły:
[`docs/16-operating-model.md`](docs/16-operating-model.md) §12.

**Skrzynka dla sesji tf (L3 + L10).** `pdi-records inbox [--since ZNACZNIK] [--change CHG …]` wypisuje jako JSON
pozycje czekające na człowieka (etap terminu, termin, kto decyduje według operating modelu) i pozycje zamknięte
decyzją od znacznika, z decyzją w kształcie `decision_record.py decision import` w tf; `next` to znacznik na następny
raz. tf czyta to przy starcie sesji (hook `inbox_sync.py` w mode-pdi), dopóki pdi nie działa jako usługa (DA4).

**Trzy poziomy powiadomień (N5, operating model §6).** Powiadomienie wynika z roli w sprawie
(`team_notify.NOTIFICATION_POLICY`):

| Poziom | Kto | Od razu | W dziennym skrócie |
|---|---|---|---|
| decydujesz | zatwierdzający (albo osoba, do której eskalowano) | „czeka na Ciebie” z etapami terminu, eskalacja | co czeka, z właścicielami usług (`owners`) |
| jesteś pytany | wskazani w „Ask team” | pytanie z terminem zamknięcia | „Asked of you” |
| informowany | właściciel i zastępca usługi zmiany (katalog usług, z `id`) | nic | „In your services” (`in_your_services`) |

W „Ask team” właściciele i zastępcy usług zmiany z identyfikatorem suity są zaznaczeni z dopiskiem „owner:
<usługa>”, także gdy nie logowali się jeszcze do konsoli; pytanie wysyła dopiero decydent. Informowani dostają w
skrócie zmiany swoich usług, które czekają na bramce albo dostały decyzję w ostatniej dobie — nigdy osobnej
wiadomości. Czystość kanału „decydujesz” liczy `pdi-stats`: ze spraw wysłanych do zatwierdzającego w ostatnich 30
dniach i zamkniętych — odsetek zamkniętych bez jego decyzji (eskalowane, zastąpione przez nadawcę, „to nie była
decyzja”, doszłe do „do przeglądu”); powyżej 20% (wartość wyjściowa) routing jest do sprawdzenia.

**Tryb lokalny (tylko do rozwoju i prób, krok L2, decyzja DL1).** Przy `PDI_DISPATCH=local` pdi nie wysyła
`workflow_dispatch`, tylko sam wykonuje kroki szablonu `sdlc-phase.yml` w lokalnym klonie repo produktu: czysty klon
i świeży `main`, gałąź `pdi/<CHG>-<faza>` (istniejąca zdalna zostaje, więc poprawki trafiają do tego samego PR),
dziennik zmiany ze zgłoszenia (faza `intent`), `phase_run.py prompt`, `decision_record.py decision gate`,
`phase_run.py run`, a poza `delivery` commit, push, PR przez `gh` i `phase_run.py gate request`. Przebieg idzie w tle
(wywołanie MCP odpowiada od razu), jeden naraz na zmianę; log w `$PDI_REGISTRY_PATH/runs/<CHG>-<faza>-<czas>.log`,
wynik obok. Stan zmiany ma `dispatch: {mode: local, status: running | done | failed, log, pr?, step?, error?}`;
`get_change` i `list_changes` go pokazują, `retry_dispatch` ponawia nieudany przebieg. Plan:
[docs/plan-l2-dispatch-lokalny.md](docs/plan-l2-dispatch-lokalny.md).

| Zmienna | Znaczenie |
|---|---|
| `PDI_DISPATCH=local` | fazy w lokalnym klonie; bez tej zmiennej — `workflow_dispatch` jak wyżej |
| `PDI_DISPATCH_CHECKOUT` | bezwzględna ścieżka klonu repo produktu (repo git z `.claude/skills/pdi-decisions/scripts`, bez niezatwierdzonych zmian) |
| `PDI_DISPATCH_REF` | gałąź bazowa, domyślnie `main` |
| `PDI_PHASE_BUDGET_USD` | limit kosztu fazy (`--budget-usd`) |
| `PDI_EVENTS_URL`, `PDI_TF_SIGNING_SECRET` | dla `gate request` z przebiegu, np. `http://127.0.0.1:8787` i sekret odbiornika |
| `PDI_DISPATCH_ENV_PASS` | opcjonalnie: nazwy zmiennych (po przecinku), które każdy krok ma dostać mimo zawężenia, np. adres testowej bazy produktu |
| `PDI_DISPATCH_SANDBOX` | `docker` (domyślnie) — krok `run` w kontenerze; `none` — jawnie bez izolacji, z ostrzeżeniem w logu każdego przebiegu |
| `CLAUDE_CODE_OAUTH_TOKEN` albo `ANTHROPIC_API_KEY` | logowanie Claude w kontenerze (`claude setup-token` daje token na rok); tylko jedna z nich |
| `PDI_DISPATCH_ALLOW_HOSTS` | opcjonalnie: dodatkowe hosty sieci kontenera (po przecinku, `*.domena` dozwolone) |
| `PDI_DISPATCH_CPUS`, `PDI_DISPATCH_MEMORY` | limity kontenera, domyślnie `4` i `6g` |
| `PDI_EGRESS_UPSTREAM` | opcjonalnie: proxy firmowe (`http://host:port`, osiągalne z sieci Dockera) za proxy wyjścia |

pdi wymaga repozytorium produktu na tf 10.0.0 lub nowszym: pętla dostarczania jest tam w rdzeniu fabryki (agent
i polecenie `tf`), a skaner bezpieczeństwa pętli pdi rozpoznaje po ścieżce `.claude/skills/tf/`.

**Izolacja persony (Z8a, decyzja DZ9).** Krok `run` (persona fazy, w `delivery` agent tf) działa w kontenerze Docker
`pdi-phase`, który widzi tylko klon repo produktu, zamontowany pod tą samą ścieżką (przy worktree także wspólny
katalog `.git`). Nie ma w nim katalogu domowego, `~/.sdlc/env`, `~/.ssh`, `~/.claude` ani innych repo. System plików
jest tylko do odczytu (poza klonem i tmpfs `/tmp` oraz `/home/pdi`), kontener nie ma uprawnień jądra
(`--cap-drop ALL`, `no-new-privileges`, własny profil seccomp) i ma limity CPU, pamięci, procesów i czasu. Sieć to
wewnętrzna sieć Dockera z jednym wyjściem: proxy `pdi-egress` z listą hostów — `api.anthropic.com`, rejestry pakietów
według plików w klonie, `semgrep.dev` i `PDI_DISPATCH_ALLOW_HOSTS`. Każda odmowa jest w logu przebiegu jako
`# sieć: krok run — zablokowany host <host:port>`. Drugą warstwą jest sandbox Claude Code: ustawienia zarządzane w
kontenerze (`/etc/claude-code/managed-settings.json`, tylko do odczytu, ustawienia z repo produktu ich nie poluzują)
i te same w `--settings` (`PDI_CLAUDE_SETTINGS`). Polecenia Bash persony nie widzą tokenów. Kontener dostaje tylko
środowisko dzisiejszego kroku `run`, a wartości (token Claude, treść zgłoszenia) idą przez środowisko procesu
`docker`, nie przez argv, więc nie ma ich w logu. Kroki z poświadczeniami (`git fetch`/`push`, `gh`, cięcia agenta tf,
`gate request`) zostają na komputerze. Obraz buduje `sdlc up` albo `uv run sdlc image [--force]`. Bez Dockera pdi
odmawia startu fazy, zamiast po cichu działać bez izolacji. Plan: [docs/plan-z8a-izolacja-faz.md](docs/plan-z8a-izolacja-faz.md).

`PDI_DISPATCH_REPO` i `PDI_GITHUB_TOKEN` nie są w tym trybie potrzebne: `git` i `gh` korzystają z logowania na
komputerze, a persona w kontenerze — z `CLAUDE_CODE_OAUTH_TOKEN` (albo `ANTHROPIC_API_KEY`) w `~/.sdlc/env`. Przebieg nie dostaje tokenów ani sekretów pdi poza
`PDI_TF_SIGNING_SECRET`. Ten sekret, razem z `PDI_EVENTS_URL`, widzi tylko krok `gate request`, a nie persona fazy.
Pozostałe zmienne z powłoki pdi też są zawężone do tego, czego potrzebuje narzędzie danego kroku:
- każdy krok: zmienne systemowe (`PATH`, `HOME`, język i `LC_*`, proxy i certyfikaty, `SSH_AUTH_SOCK`, `GIT_*`);
- `git fetch`, `pull`, `ls-remote`, `push` i `gh`: logowanie GitHuba (`GH_TOKEN`, `GITHUB_TOKEN`, `GH_HOST`, …);
- `phase_run.py run` (persona): `ANTHROPIC_*`, `CLAUDE_*` i `PDI_CLAUDE_BIN`; dane AWS albo Google tylko przy
  `CLAUDE_CODE_USE_BEDROCK` albo `CLAUDE_CODE_USE_VERTEX`. W kontenerze bez ścieżek i gniazd hosta (`PATH`, `HOME`,
  `TMPDIR`, `SSH_AUTH_SOCK`, `XDG_*`, proxy hosta, `PDI_CLAUDE_BIN`), za to z tożsamością git z klonu
  (`GIT_AUTHOR_*`, `GIT_COMMITTER_*`) dla commitów agenta tf.

**Pętla PR agenta tf (N2).** Po `delivery` pdi prowadzi każdy PR cięcia przez rundy: przegląd AI według `REVIEW.md`
produktu (`pr_loop.py review` w kontenerze fazy) → walidacja uwag drugim modelem (`second_review.py comments`, N1, na
komputerze z kluczem drugiego modelu) → agent tf poprawia tylko potwierdzone uwagi `critical`/`important` i czerwone
checki (`pr_loop.py fix` w kontenerze; log CI z `gh run view --log-failed` idzie jako dane cytowane) → push i ponowny
przegląd; najwyżej 2 rundy poprawek (DZ6). Uwagi niepotwierdzone, przy niedostępnym drugim modelu (np. `no_api_key`)
i sprzeczne z decyzją zmiany idą do Ciebie jako pytania, drobne — jako lista w PR. **Zielone** = co najmniej jeden
check CI na głowie PR i wszystkie `pass`/`skipping` (`change-check.yml` z tf uruchamia `./verify.sh`, N3); PR bez
checków nigdy nie jest zielony (lokalna weryfikacja N3 w kontenerze daje tylko log do poprawki). Opis PR dostaje
sekcję „Przewodnik dokończenia”, którą pdi podmienia po każdej rundzie (`gh pr edit --body-file`), a stan zmiany
`pr_loop` (per PR: `round`, `status` `reviewing | fixing | green | needs_human`, `reason`, `rounds`, `cost_usd`).
Koszt pętli liczy się do `PDI_PHASE_BUDGET_USD`. Skrzynka pokazuje „PR gotowy do Twojego przeglądu” dopiero przy
`green` albo `needs_human`. Plan: [docs/plan-n2-petla-pr.md](docs/plan-n2-petla-pr.md).

| Zmienna | Znaczenie |
|---|---|
| `PDI_PR_LOOP` | `off` wyłącza pętlę PR (domyślnie włączona) |
| `PDI_PR_LOOP_ROUNDS` | limit rund poprawek, domyślnie `2` (najwyżej 5) |
| `PDI_PR_LOOP_CHECKS_WAIT`, `PDI_PR_LOOP_CHECKS_GRACE`, `PDI_PR_LOOP_CHECKS_INTERVAL` | sekundy: oczekiwanie na koniec checków (1200), na pojawienie się pierwszego checku (120), odstęp odczytów (30) |
| `PDI_SECOND_MODEL`, `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | drugi model do walidacji uwag (N1); tylko krok walidacji na komputerze, nigdy kontener |
| `PDI_AI_GATEWAY_KEY` | klucz gatewaya modelu organizacji, gdy organizacja ustawiła uwierzytelnienie `app_key` (AN14); krok przeglądu dostaje też `PDI_EVENTS_URL` i `PDI_TF_SIGNING_SECRET`, żeby zapytać odbiornik o `GET /model` |

Inne klucze (chmura, bazy danych, API) do kroków nie trafiają; potrzebne przepuszczasz przez `PDI_DISPATCH_ENV_PASS`.
pdi nie zapisuje w logu ani w stanie tokenów i treści zgłoszenia. Na produkcji fazy
dalej idą przez GitHub Actions (R4) — `PDI_DISPATCH` zostaje nieustawione.

Decyzja na bramce `approve-for-implementation` trafia też do ci_for_sdlc: podpisane `gate.decided` na
`PDI_CI_FOR_SDLC_URL/api/webhooks/pdi` (sekret `PDI_CI_FOR_SDLC_SIGNING_SECRET`, ten sam, którym ci_for_sdlc podpisuje
`readiness.changed`; tam `PDI_SIGNING_SECRET`). ci_for_sdlc zatwierdza wtedy historyjki zmiany (etykieta `change:CHG-n`)
z numerem decyzji. Nieudana wysyłka zostaje w stanie zmiany (`ci_for_sdlc.status: failed`); `retry_dispatch` ją ponawia.

Od A2b ([plan](docs/plan-a2b-pdi.md), decyzja D-A2) ci_for_sdlc wysyła też `decision.recorded`: decyzję podjętą już
u siebie (zamknięcie pytania z cytatem, `finding.auto_close`). Nie tworzy pozycji w skrzynce, tylko wpis w rejestrze
(`source.kind: ci_for_sdlc`, znaczniki `ref:<pytanie>` i `event:<id>`); odpowiedź niesie numer `DEC`. Licznik
akceptacji (`autonomy_report`, `pdi-stats`) liczy te decyzje; decyzja automatu poniżej poziomu z `autonomy.yaml`
dostaje znacznik `autonomy:outside-policy`.

Od D2 ([plan budowy suity §3a](docs/plan-budowy-suity.md), kontrakt 0.17.0) pdi jest indeksem decyzji całej suity:
`decision.recorded` przyjmuje od ci_for_sdlc, tf i ShipScope, każdego typu (typ chroniony nadal tylko jako decyzja
człowieka). Nowi nadawcy podają pochodzenie `origin` (`app` = nadawca, `scope`, `local_id`); ponowne wysłanie tej
samej decyzji zwraca ten sam `DEC`, a zmieniona treść tworzy nową wersję, która zastępuje poprzednią (zmiana samego
`path`, `commit` albo `url` nie). Reguła: `contract/decision-record.md` §8.

ShipScope wysyła tylko na publiczny adres `https://`, więc przed odbiornikiem stoi proxy TLS albo tunel (np.
Cloudflare Tunnel). Admin w ShipScope wpisuje ten adres w Settings → Integrations → pdi („Connect”). ShipScope zakłada
wtedy token usługi, subskrypcję zdarzeń na `<adres>/events/shipscope` z własnym sekretem i raz pokazuje trzy zmienne:
`PDI_SHIPSCOPE_URL`, `PDI_SHIPSCOPE_TOKEN`, `PDI_SHIPSCOPE_SIGNING_SECRET`. Połączenie jest potwierdzone, gdy obie
strony się zobaczą: odbiornik czyta przy starcie i raz dziennie `GET /api/service/v1/connection` i wypisuje stan
(`pdi-receiver: ShipScope: workspace Acme, połączenie z pdi: connected`), a ShipScope co godzinę i z przycisku „Test”
wysyła podpisany ping `GET /events/shipscope` (nagłówek `X-ShipScope-Event: ping`, podpis nad pustą treścią), na który
odbiornik odpowiada 200. W Claude stan pokazuje `get_shipscope_connection`. Odbiornik obsługuje jedno żądanie naraz
i przyjmuje najwyżej 64 KB; 2xx kończy ponowienia ShipScope.

### Ocena skutku (F5)

`feature.released` z `release: R1` planuje ocenę skutku MVP w stanie zmiany (`impact_review.due`): `review_by` decyzji
o intencji (najnowszej obowiązującej z `links.chg` i `success_metric`), albo dzień wydania + `success_metric.horizon`
(„30 dni”, „4 tygodnie”, `P30D`), albo + 30 dni. Raz dziennie `pdi-impact-review` (cron; w Claude
`open_due_impact_reviews`) otwiera pozycje `impact-<CHG>-R1`, których termin minął: czyta z API usług ShipScope status
zmiany i dzienny szereg PROD od wydania i szkicuje wniosek (`draft.verdict`). `met`/`not_met` tylko dla metryki z
ShipScope (`deployments`, `failed_deployments`, `rollbacks` — suma; `lead_time_days_median` — mediana) z celem typu
`<= 1`; inaczej `unknown` z powodem. Człowiek potwierdza wynik przyciskiem w konsoli: `met`, `not_met` albo
`unknown`; decyzja zależy od decyzji o intencji i dostaje odczyt jako dowód. Plan:
[`docs/plan-f5-ocena-skutku.md`](docs/plan-f5-ocena-skutku.md).

```bash
PDI_REGISTRY_PATH=~/pdi-decisions PDI_SHIPSCOPE_URL=https://<ShipScope> \
PDI_SHIPSCOPE_TOKEN=<token usługi shps_… z ShipScope: Settings → pdi> \
uv run pdi-impact-review   # {"opened": [{"id": "impact-CHG-12-R1", "change": "CHG-12", "verdict": "met"}]}
```

Bez `PDI_SHIPSCOPE_URL` pozycja otwiera się z `unknown` i błędem w `data.errors`. Te same `PDI_SHIPSCOPE_*` ustawia się
dla serwera MCP.

### Prognoza zmiany (G3)

Od decyzji D-E1 prognozę „kiedy to będzie” liczy automat. Przy zatwierdzeniu bramki `approve-for-implementation`
pdi czyta z API usług ShipScope liczbę cięć zmiany (`/changes`) i czas przepływu dostarczonych zmian z 180 dni
(`/flow`) i zapisuje w stanie zmiany `forecast`: cięcia × mediana dni na cięcie, przedział P25–P75 i `doubts`, czyli
powody, by zamiast liczby zapytać zespół (mniej niż 5 zmian w historii, plan większy niż cokolwiek w historii, sama
historia elementów, brak historii). Nieudany odczyt zostawia `status: failed` z powodem i nie blokuje decyzji. Po
każdym `feature.released` i raz dziennie z `pdi-forecast` dostarczona zmiana dostaje `actual` (rzeczywiste dni,
`ratio`, `within_range`); ten sam przebieg ponawia nieudane prognozy sprzed pierwszego wydania. W Claude
`forecast_change` liczy prognozę od nowa, a `forecast_report` i `pdi-stats` pokazują kalibrację. Bez
`PDI_SHIPSCOPE_URL` prognozy nie ma. Plan: [`docs/plan-g3-prognoza.md`](docs/plan-g3-prognoza.md).

### Kolejka a jakość (G7)

Strona „Flow” w konsoli i narzędzie MCP `flow_quality` (odczyt) zestawiają tydzień po tygodniu (8 tygodni ISO,
UTC) wskaźniki wyprzedzające z pdi z opóźnionymi:
- **z pdi:** prośby o bramkę, decyzje, mediana czekania i kolejka bramek na koniec tygodnia; nowe zgłoszenia (PRB);
- **z ShipScope** (`/metrics`): udane i nieudane wdrożenia na PROD, rollbacki i CFR = (nieudane + rollbacki) /
  (udane + nieudane);
- **incydenty (AN2):** otwarte w tygodniu i te z nich, które przyszły po wdrożeniu na PROD.

Gdy w ostatnim pełnym tygodniu kolejka i CFR rosną razem, strona podpowiada, że przegląd może nie nadążać. To
podpowiedź do rozmowy, nie alarm. Miary dotyczą systemu, nigdy osoby. Bez `PDI_SHIPSCOPE_URL` albo przy błędzie
kolumny ShipScope są puste, a strona podaje powód (bez tokenu). Plan:
[`docs/plan-g7-kolejka-i-jakosc.md`](docs/plan-g7-kolejka-i-jakosc.md).

```bash
PDI_REGISTRY_PATH=~/pdi-decisions PDI_SHIPSCOPE_URL=https://<ShipScope> PDI_SHIPSCOPE_TOKEN=<shps_…> \
uv run pdi-forecast        # {"settled": [{"change": "CHG-12", "forecast": "ok", "actual": {"actual_days": 7.5, …}}]}
```

### Pomiar wartości i baseline (AN3)

Narzędzie MCP `value_report` (odczyt) liczy tydzień po tygodniu (8 tygodni ISO, UTC) i dla całego okna: autonomię
(udział decyzji automatu), interwencję (decyzje automatu zastąpione przez człowieka), szkice AI bez poprawek, skutek
„not met”, PR oddane człowiekowi, koszt przebiegów na zmianę, z ShipScope dni przepływu i CFR, a z rejestru liczbę
incydentów i MTTR (M10, mediana godzin od otwarcia do rozwiązania), a ze stanów zmian M11: zatwierdzenia szybsze
niż czytanie (AN8, niżej; dla całej organizacji, także przy filtrze projektu); obok autonomię per typ
decyzji i porównanie zmian w kilku repo z tymi w jednym. Każda liczba ma podstawę; bez danych wartość jest pusta, nigdy
0%. Miary dotyczą systemu, nigdy osoby.

W konsoli to samo pokazuje strona **Value** (`/value`, grupa Team, każda rola): osiem tygodni, kolumna całego okna
i kolumna ostatniego baseline'u, przy każdej liczbie podstawa; przycisk „Propose baseline” mają tylko role, które
decydują. `pdi-stats` drukuje te miary w sekcji „Wartość (AN3)” razem z datą ostatniego baseline'u.

`propose_value_baseline` (MCP) albo „Propose baseline” (konsola) otwiera w skrzynce pozycję „Zamrozić baseline
wartości (2026-W43–2026-W50)?” z miarami ośmiu pełnych tygodni przed dzisiaj; strona bramki pokazuje je pod Evidence
jako tabelę. Dopiero decyzja człowieka (`value.baseline`, Approve w konsoli) zapisuje `value/baseline-<data>.yaml`
(z liczbami w dowodzie decyzji); plik się nie zmienia, kolejny baseline to nowy plik, najwyżej jeden na dzień dla
organizacji i dla każdego projektu. Automat nigdy nie zamraża baseline'u (DW2). Pierwszy baseline zamraża się przed
pierwszym zespołem pilotażu (DW5).

Czas przepływu (M7) i CFR (M8) pdi czyta z API usług ShipScope: `PDI_SHIPSCOPE_URL` i `PDI_SHIPSCOPE_TOKEN` (z
połączenia ShipScope z pdi; na serwerze w `env/pdi.env` di-deploy, który czyta też `pdi-console`). Bez nich strona
mówi „ShipScope not set”, a M7 i M8 zostają puste; błąd odczytu to „No data from ShipScope” z powodem. Sprawdzone na
żywo z odbiornikiem, zdarzeniami tf i atrapą ShipScope (krok 4). Plan:
[`docs/plan-an3-pomiar-wartosci.md`](docs/plan-an3-pomiar-wartosci.md).

### Czas decyzji i pieczątki (AN8)

Konsola mierzy, ile trwa decyzja na bramce. Gdy formularz decyzji pierwszy raz zobaczy ktoś, kto może decydować
(właściciel tokenu konsoli albo osoba z dostępem `decide`), na stronie bramki albo jako karta w skrzynce, konsola
zapamiętuje tę chwilę w pamięci i w podpisanym (HMAC) ukrytym polu formularza; liczy się wcześniejsza z dwóch. Przy
zapisie decyzji w pozycji skrzynki i we wpisie `gate.decided` historii zmiany staje `read`: sekundy od pokazania
(0–3600) i liczba słów artefaktu bramki, liczona z tego samego odczytu co sprawdzenie sha. Samo otwarcie strony
niczego nie zapisuje, a decyzje ze spotkania (agenda „Discuss”) nie są mierzone. Klucz podpisu pochodzi z sekretu
klienta suity (`PDI_SUITE_CLIENT_SECRET`), lokalnie z tokenu konsoli; nowych zmiennych nie ma.

Pieczątka to zatwierdzenie szybsze, niż da się przeczytać artefakt: krócej niż max(30 s, słowa / 10). Raport procesu
(DV1, `process_report` w MCP) liczy w oknie każdej bramki zmierzone zatwierdzenia, pieczątki, ich udział (dopiero od
10 zmierzonych zatwierdzeń) i medianę sekund. Rekomendacje:
- „uprościć?” (`challenge`) z pieczątkami w co najmniej połowie zatwierdzeń dostaje je w uzasadnieniu;
- bramka, która czasem zatrzymuje zmiany, a w co najmniej połowie zatwierdzeń jest pieczątką, dostaje `reduce`:
  pozycję w skrzynce „zmniejszyć liczbę pytań w tej bramce?” (`propose_process_changes`), nigdy „usunąć”;
- B5 (wydanie na PROD) nie dostaje propozycji, tylko ostrzeżenie.

Strona **Flow** ma w tabeli bramek kolumnę „Too fast to read”, a strona **Value** wiersz „M11 Approvals faster than
reading” tydzień po tygodniu (też w `value_report` i `pdi-stats`). Wszystko per bramka albo dla całej organizacji,
nigdy per osoba: konsola, MCP i `pdi-stats` nie pokazują czasów przy nazwiskach. Pieczątka to sygnał dla zespołu, nie
kara: konsola nie każe czekać przed zatwierdzeniem. Kontrakt bez zmian (0.42.0). Plan:
[`docs/plan-an8-zmeczenie-zatwierdzaniem.md`](docs/plan-an8-zmeczenie-zatwierdzaniem.md).

### Ryzyko a wynik bramki (DV2 część 2, krok 1)

`pdi.risk_outcomes` liczy z pozycji bramek w skrzynce, jak bramki rozstrzygają zmiany o danym poziomie ryzyka
(`risk.level` z `gate.requested`, ocena `tf risk`; pozycja bez oceny ma poziom „bez oceny”): na bramkę i poziom
decyzje, zatwierdzenia, prośby o zmiany, odrzucenia, pieczątki (AN8), otwarte pozycje, kategorie ocen i to, czy
ostatnie 30 decyzji spełnia progi obniżenia poziomu z kontraktu (`autonomy.lower_when`: ≥ 95% zatwierdzonych, żadna
odrzucona), a miesiąc po miesiącu rozkład poziomów. Widać to na stronie **Flow** („Risk and gate outcome”),
w `pdi-stats` i w narzędziu MCP `risk_outcomes_report`. Polityką mogą być objęte tylko B1, B2 i design-review;
reszta ma „always a person”. To dane do decyzji o polityce (niżej), nie reguła. Per bramka, poziom i miesiąc, nigdy
per osoba. Plan:
[`docs/plan-dv2-polityka-bramek.md`](docs/plan-dv2-polityka-bramek.md).

### Polityka bramek (DV2 część 2, kroki 3–5)

`pdi.gate_policy` czyta politykę bramek organizacji, `gate-policy.yaml` w rejestrze (kontrakt 0.48.0,
`contract/gate-policy.schema.json`). Reguła może przepuścić tylko B1, B2 albo design-review po oknie
weta. B3, approve-for-implementation, B4 i B5 zawsze czekają na człowieka.

- **Kto zmienia plik:** tylko człowiek, decyzją typu chronionego `policy.gates` w Skrzynce.
  - `pdi-records gate-policy propose PLIK` otwiera pozycję z nową wersją.
  - `pdi-records gate-policy check [PLIK]` sprawdza plik.
  - Każda wersja ma skrót SHA-256 pliku z LF, a historia leży w `gate-policy-history.jsonl`.
  - Propozycja przygotowana na starszej wersji nie przejdzie.
  - Włączyć reguły (`mode: active`) nie da się podmianą pliku; to osobna decyzja z pomiaru cienia.
- **Kiedy reguła przepuszcza (werdykt):** czysta funkcja nad bramką, oceną `tf risk` i repozytorium; te same wyniki
  daje 17 przypadków kontraktu (`contract/fixtures/gate-policy/cases.json`). Werdykt jest domyślnie zamknięty: do
  człowieka idzie każda prośba, która ma choć jedną z tych cech:
  - brak oceny albo ocena bez `base`;
  - poziom albo pozycja `high`;
  - kategoria z listy suity (auth, payments, schema, deploy, spec, tests-weakened) albo z `exclude_categories` reguły;
  - repozytorium spoza `repos`.
- **Sprawdzenie reguł:** każda reguła musi zostawić u człowieka swoje przykłady `must_stay_human` i stały zestaw suity
  (`SUITE_MUST_STAY_HUMAN`).
- **Cień:** przy każdym `gate.requested` skrzynka zapisuje werdykt każdej reguły w pozycji (`policy_shadow`), bez wpływu
  na bramkę. Werdykt widać na stronie bramki i karcie Skrzynki. Repozytorium zmiany pochodzi z jej przebiegów
  (`run.started`); gdy nie ma dokładnie jednego, reguła z `repos` nie przepuszcza.
- **Pomiar i włączenie:** strona **Flow** (sekcja „Gate policy”), `pdi-stats` i narzędzie MCP `gate_policy_report`
  pokazują, ile próśb reguła przepuściłaby i jak zdecydował człowiek. Gdy ostatnie 30 rozstrzygniętych takich bramek
  to co najmniej 95% zatwierdzeń bez żadnego odrzucenia (progi `autonomy.lower_when`), pdi proponuje włączenie reguły
  (`pdi-records gate-policy propose-activations`, narzędzie `propose_gate_policy_activations`).
- **Reguła włączona (krok 4, model „przejście po oknie weta”):** gdy pierwsza niezawieszona reguła `active` daje
  werdykt „przepuść”, a prośba nie ma pytań do człowieka, pozycja dostaje `policy_pass` (reguła, wersja, `veto_until`
  = chwila prośby + `veto_window`). Bramka zostaje otwarta:
  - decyzja człowieka w oknie wygrywa; „changes requested” albo „rejected” to weto (`policy_veto` w pozycji);
  - po końcu okna `Inbox.settle_policy_passes` sprawdza regułę jeszcze raz (ta sama wersja polityki, reguła dalej
    włączona, ten sam werdykt, brak zawieszenia i eskalacji) i zapisuje zatwierdzenie z `authority: policy`,
    `automation {level: 2, rule, policy_version, veto_until}` i `gate.decided` z `policy`; inaczej
    `policy_pass.dropped` z powodem i bramka zostaje u człowieka;
  - rozlicza odbiornik (`pdi-receiver`, wątek co minutę, wszystkie organizacje, zapisy po kolei z żądaniami) albo
    `pdi-records gate-policy settle` z crona.
- **Bezpieczniki (decyzja 4):** weto i notatka „agent powinien był zapytać” z przeglądu przebiegów (AN10) po włączeniu
  albo ostatnim wznowieniu reguły zawieszają ją dla tej bramki i repozytorium (nieznane repozytorium = zawieszona).
  Wznowienie to decyzja człowieka (`pdi-records gate-policy propose-resume REGUŁA`, narzędzie
  `propose_gate_policy_resume`): plik się nie zmienia, historia dostaje wpis `resume`, od którego bezpieczniki liczą
  się od nowa. Raport (Flow, `pdi-stats`, `gate_policy_report`) pokazuje przejścia, weta, bramki w oknie weta,
  odwołane przejścia i zawieszenia; decyzje reguły nie wchodzą do pomiaru cienia, a M1 na stronie Value liczy je jako
  decyzje automatu.
- **Do fabryki (krok 5):** uruchomienie następnej fazy po przejściu regułą niesie wejście `policy`
  (`{rule, version, veto_until}`, jak `gate.decided.policy`; także w trybie lokalnym jako `--policy` i przy
  ponowieniu), a skrzynka sesji (`pdi-records inbox`, `GET /api/v1/inbox`) podaje przy takiej decyzji `automation`.
  tf od 25.53.0 zapisuje to w `decisions.md` zmiany; szablon fazy sprzed 0.48.0 dostaje fazę bez reguły,
  z ostrzeżeniem.
- **Zasada:** bramki nie zatwierdza agent (DI4 bez zmian). Przepuszcza ją reguła przyjęta decyzją człowieka,
  z oknem weta, i tylko na B1, B2 albo design-review (dopisek do decyzji DV2 w `docs/decyzje.md`).

### Przegląd przebiegów (AN9)

Raz w miesiącu zespół czyta małą próbkę zmian, w których coś poszło źle, i zapisuje do każdej krótką notatkę.
Kategorie błędów nie są ustalone z góry (jak `Rework-Cause` w tf): wychodzą z notatek i liczą się przez rundy
i repozytoria, więc widać wzorzec, który powtarza się w kilku zespołach. Strona **Run review** (`/run-review`, grupa
Team, każda rola czyta) i `pdi.run_review`:

- **Próbka** (przycisk „Prepare sample”, `editor` albo `admin`, poprzedni albo bieżący miesiąc, raz na miesiąc):
  zmiany miesiąca z przebiegiem, decyzją na bramce albo incydentem; zatrzymane na bramce (najwyżej 3), z co najmniej
  dwiema ocenami `not_met` (2), z incydentem (2), z nieudanym przebiegiem albo PR oddanym człowiekowi (2), najdroższe
  (2), razem najwyżej 8, plus 2 losowe z ziarnem od miesiąca (ta sama próbka przy powtórzeniu). Runda to plik
  `run-review/RRRR-MM.yaml` w rejestrze (commit).
- **Notatka** do zmiany: co poszło źle, pierwszy zepsuty krok (`none`, gdy nic), kategoria i opcjonalna naprawa; bez
  autora i bez czasu przy osobie. Poprawki do zamknięcia rundy („Close the review of …”). Przy zmianie zatrzymanej
  na bramce bez pytań notatka może też zaznaczyć brakujące pytanie (AN10, niżej).
- **Kategorie** ze wszystkich rund: notatki, rundy, repozytoria, „Several teams” od dwóch repozytoriów, „Has a fix”.
  Kategoria z naprawą idzie przyciskiem „Report to the factory” do fabryki jako jedno zgłoszenie PRB w kanale
  `postmortem` (dowody: zmiany, notatki, linki do przebiegów; zgłaszającym jest osoba, która kliknęła), z którego
  fabryka robi scenariusz testu regresji. Drugie kliknięcie nie dubluje zgłoszenia.

MCP: `run_review` (odczyt: rundy z notatkami, kategorie z numerem PRB fabryki, opcjonalnie jeden miesiąc).
`pdi-stats` drukuje wiersz „Przegląd przebiegów (AN9)”. Miary dotyczą przebiegów i zespołów, nigdy osoby. Kontrakt
bez zmian (0.42.0). Plan: [`docs/plan-an9-analiza-bledow.md`](docs/plan-an9-analiza-bledow.md); instrukcja
użytkownika, rozdział 15.

### Pytania, których agent nie zadał (AN10)

Licznik akceptacji szkiców (A3) proponuje mniej pracy człowieka, gdy szkice przechodzą bez poprawek. AN10 dodaje
sygnał w drugą stronę, z dwóch źródeł (`pdi.autonomy`, `pdi.run_review`):

- **Decyzje automatu cofnięte przez człowieka**, per typ decyzji: decyzja z `automation`, którą człowiek zawetował
  (`automation.vetoed_by`) albo zastąpił decyzją bez `automation`. Nowa wersja od automatu się nie liczy. Przy co
  najmniej 2 cofniętych i ponad 10% z ostatnich 30 decyzji automatu typu agent proponuje w skrzynce poziom o jeden
  wyżej (1 → 2, 2 → 3), z numerami `DEC` w powodzie; cofnięcie w oknie blokuje propozycję obniżenia. Strona
  **Autonomy** (`/autonomy`) pokazuje raport: poziom, szkice bez poprawek, cofnięte decyzje automatu i rekomendację;
  MCP `autonomy_report` (`automated`, `withdrawn`, `withdrawn_ids`) i `pdi-stats` mają te same liczby.
- **Brakujące pytania na bramkach**, per bramka i repozytorium: notatka przeglądu przebiegów (AN9) może zaznaczyć
  „agent zdecydował sam, a powinien był zapytać” przy zmianie zatrzymanej na bramce, o którą prośba nie miała pytań,
  albo z co najmniej dwiema ocenami `not_met`. Fakty rundy mają `stopped_gates` (bramka i to, czy prośba miała
  pytania; rundy sprzed AN10 liczą zatrzymanie jako „unknown gate”). Tabela „Missed questions” na `/run-review`,
  `missed_questions` w MCP `run_review` i wiersz `pdi-stats`; zgłoszenie kategorii do fabryki proponuje dodanie
  pytania do prośby o tę bramkę. Poziomów autonomii to nie zmienia: bramki zawsze decyduje człowiek.

Liczby są o typach, bramkach i repozytoriach, nigdy o osobach. Kontrakt bez zmian (0.44.0). Plan:
[`docs/plan-an10-pytania-brakujace.md`](docs/plan-an10-pytania-brakujace.md).

### Jakość wyszukiwania decyzji (AN11)

Agent fabryki dostaje wcześniejsze decyzje z MCP `find_decisions` (`Registry.find`). Decyzja, której wyszukiwarka nie
znalazła, jest dla agenta decyzją zignorowaną, a taki błąd wygląda potem jak błąd agenta. Dlatego wyszukiwanie ma
pomiar i jest pilnowane testem:

- **Dopasowanie** (`pdi.search_text`): rdzeń słowa bez wielkości liter i polskich znaków (`progu` → `próg`,
  `wdrożonym` → `wdrożenie`), 85 grup odpowiedników polski ↔ angielski dla dostarczania oprogramowania (`threshold` ↔
  `próg`, `rollback` ↔ `wycofanie`); krótkie słowa (`UI`, `B3`) tylko jako całe słowo, słowa z łącznikiem
  (`di-deploy`) w całości; słowa bez treści (`the`, `jak`) się nie liczą. Kolejność: liczba trafionych słów, trafione
  dosłownie, waga pola (ustalenie, tagi i numer decyzji przed uzasadnieniem, a to przed resztą), obowiązująca przed
  zastąpioną, data. Decyzja zastąpiona przekazuje swoje trafienie następczyni, więc obowiązująca nie stoi za nią.
- **Pomiar** (`pdi.search_eval`, `eval/an11-wyszukiwanie/`): 40 decyzji wzorcowych i 70 pytań w sześciu rodzajach
  (te same słowa, inna forma, synonim, po angielsku, kod, zastąpiona), w tym 15 kontrolnych. Per pytanie pozycja
  oczekiwanej decyzji, Recall@5 i MRR; `uv run python -m pdi.search_eval` drukuje tabelę.
- **Blokada spadku**: `tests/test_search_eval.py` nie przepuszcza zmiany, po której któreś pytanie trafia niżej niż
  w `baseline.yaml`; po świadomej poprawie `--write-baseline`.

Wynik zmiany z 2026-12-30: Recall@5 0,782 → 1,0 i MRR 0,673 → 0,961 na zestawie głównym, 0,533 → 1,0 i 0,5 → 0,847
na kontrolnym; żadne pytanie nie spadło. Decyzje, pytania i słownik pisał ten sam autor, więc najcenniejsze następne
pytania to prawdziwe zapytania agentów, które nie znalazły decyzji (np. z przeglądu przebiegów, AN9): każde dopisane
do `pytania.yaml` zostaje pilnowane. Lista decyzji w konsoli i `decision_hints` dopasowują po staremu.

### Graf śladu (F5)

`get_trace(change)` w Claude składa graf jednej zmiany: PRB → CHG → bramki i decyzje → TSK → PR → wdrożenia
(TEST/QA/PROD, status z API usług ShipScope) → wydania → ocena skutku. Źródła to rejestr decyzji (`links.prb`,
`links.tsk`, `links.pr`), stan zmiany, skrzynka i zadania z `feature.released`. Wynik: `nodes`, `edges`, `gaps` (luki,
np. brak PRB, PR albo zamkniętej oceny skutku — do pokazania, nie do naprawiania) i `mermaid` (flowchart do
wklejenia). `live=false` nie pyta ShipScope; przy `live` najwyżej 20 odczytów na graf. Plan:
[`docs/plan-f5-graf-sladu.md`](docs/plan-f5-graf-sladu.md).

### Problemy z pasm kontrolnych tf (F5)

tf (`metric_watch.py check --send`, tryb `mode-pdi`) wysyła na `/events/tf` podpisane `metric.breached`, gdy metryka
PROD z ShipScope wyjdzie poza 3σ. Skrzynka otwiera wtedy pozycję `kind: problem` („nowy problem do triażu”), którą
człowiek zamyka przyciskiem `accepted` albo `rejected` jako decyzję `kind: triage` z odczytem pasma jako
dowodem. Plan: [`docs/plan-f5-metric-breached.md`](docs/plan-f5-metric-breached.md).

### Strażnik założeń (dokument 18, DM8–DM10)

Nowy sygnał — `metric.breached`, nieudany `tests.completed` albo nowe zgłoszenie (PRB) — trafia do kolejki
`guardian/pending/`, jeśli pdi znajdzie decyzje z założeniem nośnym, których może dotyczyć (ta sama zmiana, usługa
z katalogu, metryka, ścieżka, a dla zgłoszeń projekt; najwyżej 10 kandydatów). Ocenia model w sesji agenta: komenda
`/guardian` w Claude Code (`integrations/claude-code/guardian.md`) albo narzędzia MCP `guardian_pending`,
`propose_basis_invalidated` i `guardian_dismiss`. pdi sprawdza każdą propozycję (dosłowne założenie, dosłowny cytat
z sygnału, liczby z `deviation`), obniża poziom przy odchyleniu poniżej 20% i pilnuje budżetu 3 pozycji na
decydenta na tydzień (DM9). Poziom 2–3 otwiera w Skrzynce pozycję `basis_invalidated` i wysyła
`decision.basis_invalidated` do `outbox/`; poziom 1 idzie do skrótu, poziom 0 tylko do logu
`guardian/log.jsonl`. Człowiek zamyka pozycję przyciskiem **assumption holds** albo **reconsider** z obowiązkową
oceną trafności; `reconsider` zakłada zgłoszenie „ponownie rozważyć DEC-n” (DM10). Adresat: reguła
`decision.basis_review` z operating modelu, inaczej decydent typu przeglądanej decyzji; właściciele usług zmiany
widzą pozycję w skrócie „In your services” (N5).

Miary w `pdi-stats` i `pdi-records guardian measures`: trafność, szum, „już wiedziałem” (ostatnie 30 ocen),
obciążenie decydentów i odsetek sygnałów z kandydatami. Po 30 ocenach przy trafności < 40% albo szumie > 40%
strażnik sam przechodzi w tryb tylko-log; wznawia człowiek: `pdi-records guardian resume --reason "…"`. Kolejka
i log: `pdi-records guardian pending|log`. Plan: [`docs/plan-straznik-zalozen.md`](docs/plan-straznik-zalozen.md);
test na przypadku z testu v2: [`eval/v3-straznik-zalozen`](eval/v3-straznik-zalozen/wyniki/raport.md).

### Zgłoszenia i powiadomienia zgłaszającego (F5)

`record_problem` zapisuje zgłoszenie `problems/PRB-n.yaml` w kształcie `contract/problem.schema.json` (kto nie może
czego, z jakim skutkiem, od kogo i którędy); triaż przyciskiem w konsoli (`accepted` ze zmianą, `rejected`,
`parked`, `duplicate`) zapisuje decyzję `kind: triage` z `links.prb` i wynik w zgłoszeniu. Zgłaszający dostaje podpisane
`problem.notification` na `PDI_NOTIFY_URL` (sekret `PDI_NOTIFY_SIGNING_SECRET`, nagłówki `X-PDI-*`) po triażu, po
wydaniu zmiany z tego zgłoszenia (każda linia) i po ocenie jej skutku; odbiorca (workflow Slacka, przekaźnik e-mail,
automatyzacja Jiry) wybiera kanał po `reporter` i `channel`. Dziennik wysyłek: `notifications/<PRB>.yaml`;
`retry_problem_notifications` ponawia. Te same `PDI_NOTIFY_*` ustawia się dla serwera MCP i `pdi-receiver`. Pełny
intake zgłoszeń to F3. Plan: [`docs/plan-f5-powiadomienia.md`](docs/plan-f5-powiadomienia.md).

### „Czeka na Ciebie” w komunikatorze (krok 17, CH2)

Każda nowa pozycja skrzynki (bramka, PR do przeglądu, triaż, ocena skutku, propozycja autonomii) idzie do DI
Channels jako podpisane `gate.waiting` na `PDI_CHANNELS_URL/pdi/waiting` (sekret `PDI_CHANNELS_SIGNING_SECRET`,
nagłówki `X-PDI-*`), z terminem z operating modelu OM1 ([`docs/16-operating-model.md`](docs/16-operating-model.md)):
2 dni robocze, B3 5, B5 i etap flagi na PROD 1, ocena skutku i autonomia 5. DI Channels pisze do zatwierdzającego
w Slacku i trzyma godziny ciszy. Link do konsoli tylko z `PDI_CONSOLE_URL` i bez tokenu sesji; bez niego wiadomość
mówi „`sdlc open` → Skrzynka”. Wynik wysyłki zostaje w pozycji (`waiting_notice`); bez `PDI_CHANNELS_URL` nic nie
jest wysyłane. Zmienne ustawia się dla `pdi-receiver`, konsoli i serwera MCP. Z `PDI_SUITE_ORGANIZATION` ta i każda
inna wiadomość do DI Channels (pytanie do zespołu, eskalacja, dzienny skrót) ma w podpisanej treści `organization`:
DI Channels dostarcza ją przez przestrzeń Slacka tej organizacji i tylko jej osobom.

Terminy (N3, OM1 §4–§5): `pdi-deadlines` (cron co godzinę; też narzędzie MCP `check_deadlines` i przy otwarciu
skrzynki w konsoli) wysyła przypomnienie (bramka 2-dniowa po 1 dniu roboczym, B3 po 3, 1-dniowa w połowie), „termin
dziś”, „po terminie”, a po 2 × terminie **wstrzymuje zmianę** (`paused` w stanie zmiany: nowa faza się nie uruchomi,
dopóki zaległa pozycja nie dostanie decyzji; decyzja zdejmuje wstrzymanie) i po 4 × terminie stawia pozycję na liście
„do przeglądu” (`needs_review`). Bramka nigdy nie zatwierdza się sama. Po przerwie idzie tylko najświeższy etap.
Wstrzymanie działa w pdi; przebieg fazy już trwający w tf go nie widzi (do zrobienia po stronie tf).

**Cron (macOS i Linux).** `sdlc deadlines` uruchamia `pdi-deadlines` ze zmiennymi z `~/.sdlc/env` i ścieżką rejestru
z `sdlc up`, tak jak `sdlc impact-review`. Raz:

1. Do `~/.sdlc/env` dopisz zmienne DI Channels (te same, które zna `pdi-receiver`):
   ```
   PDI_CHANNELS_URL=http://localhost:3100
   PDI_CHANNELS_SIGNING_SECRET=<sekret wspólny z di-channels>
   ```
2. `crontab -e` i dodaj linie (ścieżkę do klonu pdi i do `uv` wpisz pełne: cron nie zna `PATH` z powłoki; `which uv`):
   ```
   # co godzinę: terminy skrzynki (N3)
   0 * * * * /opt/homebrew/bin/uv run --directory /Users/<ty>/<ścieżka>/pdi sdlc deadlines >> ~/.sdlc/deadlines.log 2>&1
   # raz dziennie o 7:05: oceny skutku i prognozy
   5 7 * * * /opt/homebrew/bin/uv run --directory /Users/<ty>/<ścieżka>/pdi sdlc impact-review >> ~/.sdlc/daily.log 2>&1
   10 7 * * * /opt/homebrew/bin/uv run --directory /Users/<ty>/<ścieżka>/pdi sdlc forecast >> ~/.sdlc/daily.log 2>&1
   ```
3. Sprawdzenie: `uv run sdlc deadlines` w terminalu wypisuje `{"stages": [...]}` (pusta lista, gdy nic nie minęło);
   po godzinie w `~/.sdlc/deadlines.log` są kolejne linie. Komputer musi być włączony: cron nie nadrabia uśpienia,
   ale następne uruchomienie wyśle najświeższy zaległy etap.

Bez crona terminy sprawdzają się tylko przy otwarciu skrzynki w konsoli (`sdlc open`).

### Intake, wzbogacenie i przyjęcie do budowy (F3)

- **Formularz**: z `PDI_FORM_TOKEN` odbiornik podaje `GET /problems/new?t=<token>` (strona bez skryptów) i przyjmuje
  `POST /problems`; zgłoszenie dostaje `channel: form`, a strona po zapisie pokazuje numer i podobne zgłoszenia. Link z
  tokenem rozsyła się zgłaszającym (np. w Slacku albo intranecie); bez tokenu ścieżki odpowiadają 404.
- **Claude**: `clarify_problem` (3–5 pytań, status `clarifying`, pytania idą do zgłaszającego powiadomieniem),
  `update_problem` (opis, `ready` → `ready_for_triage`), `find_similar_problems`.
- **Wzbogacenie**: triaż `duplicate` dopisuje oryginałowi liczbę zgłoszeń, dowód i powiązanie; odłożone z progiem „N
  nowe zgłoszenia” wraca do triażu po tylu duplikatach.
- **Przyjęcie**: triaż `accepted` bez `change` nadaje kolejny `CHG-n`, zakłada stan zmiany, zostawia
  `problem.accepted` w `outbox/` i uruchamia w tf fazę `intent` (wejścia `source` i `problem`); persona tf pisze
  `intent.md`, otwiera PR i prosi o B1. Plan: [`docs/plan-f3-pdi.md`](docs/plan-f3-pdi.md).

## Cały stos lokalnie: `sdlc` (L4)

Do rozwoju i prób: ShipScope, pdi-receiver i ci_for_sdlc na jednym komputerze, bez tunelu, płatności Actions i
przepisywania sekretów (decyzje DL2, DL3; plan: [`docs/plan-l4-sdlc.md`](docs/plan-l4-sdlc.md)).

**Wymagania:** Docker, `gh` (zalogowany: `gh auth login`), `claude`, Node z `npm`, `uv` oraz klony pdi, ShipScope
(`evdt-service-shipscope`) i ci_for_sdlc obok siebie. ShipScope musi mieć `server/scripts/local-pdi.js`.

```bash
uv run sdlc init        # raz, opcjonalnie: klon di-identity i klient Google (tożsamość suity, niżej)
uv run sdlc up          # startuje i łączy wszystko (plus konsolę pdi); kończy się linią „gotowe”
uv run sdlc status      # procesy, ShipScope ↔ pdi, ci_for_sdlc → pdi, sekrety (tylko ustawione/brak), skrzynka
uv run sdlc deploy prod # GitHub Deployment HEAD main repo próbnego (też: test; --repo właściciel/nazwa)
uv run sdlc open        # otwiera konsolę pdi (/board?t=…), ShipScope i formularz zgłoszeń w przeglądarce
uv run sdlc down        # zatrzymuje procesy (konsolę, odbiornik, ShipScope) i Postgresa; dane zostają
uv run sdlc check       # ponownie: gotowość zmian CHG z repo produktu do pdi (ci_for_sdlc --send-to-pdi)
uv run sdlc impact-review # oceny skutku, których termin minął (pdi-impact-review ze zmiennymi z ~/.sdlc/env)
uv run sdlc forecast    # wyniki prognoz i czas przepływu dostarczonych zmian (pdi-forecast, jak wyżej)
uv run sdlc deadlines   # terminy skrzynki wg OM1: przypomnienia, „wstrzymana”, „do przeglądu” (pdi-deadlines, jak wyżej)
uv run sdlc reset       # usuwa dane stosu po wpisaniu „usuń”
uv run sdlc sandbox sdlc-proba   # repo próbne z szablonu dbqm45/sdlc-sandbox (L5)
```

`sdlc sandbox <nazwa> [--owner <login>]` (L5, plan: [`docs/plan-l5-sandbox.md`](docs/plan-l5-sandbox.md)) zakłada z
szablonu `dbqm45/sdlc-sandbox` prywatne repo na Twoim koncie (albo używa istniejącego) i robi resztę:
- klonuje je obok pozostałych klonów;
- śledzi je w ShipScope razem ze źródłem flag `config/flags.{env}.json` (`local-pdi.js track`; za pierwszym razem prosi
  o instalację aplikacji GitHub ShipScope w przeglądarce);
- ustawia je jako repo faz tf (`checkout` i `[deploy] repo` w `config.toml`).

Cały przebieg na nim, krok po kroku z oczekiwanymi wynikami: [`docs/przebieg-lokalny.md`](docs/przebieg-lokalny.md).

### Tożsamość suity w `sdlc` (ADR 17)

Po `sdlc init` (klon `dbqm45/di-identity` i klient Google; sekret Google wpisujesz niewidoczny) `sdlc up` dodatkowo:
- startuje Keycloak w kontenerze `sdlc-keycloak` na `http://localhost:8180` (dane w wolumenie o tej nazwie) i bazę
  di-identity `sdlc-identity-pg` na 127.0.0.1:5434;
- uruchamia `configure` realmu `suite` (przy każdym `up`, idempotentne) i zapisuje sekrety klientów aplikacji do
  `~/.sdlc/env` jako `SUITE_CLIENT_SECRET_<KLIENT>` (`npm run identity -- secrets`): nikt nie kopiuje ich z konsoli;
- startuje di-identity na `http://127.0.0.1:3200`.

Hasło administratora Keycloak (`SUITE_KEYCLOAK_ADMIN_PASSWORD`, użytkownik `admin`), hasło bazy i wspólny sekret
zdarzeń są generowane raz w `~/.sdlc/env`; do kontenerów i procesów idą przez środowisko, nigdy w argv ani w wyjściu
`sdlc`. Ręcznie zostaje tylko klient Google (przekierowanie `http://localhost:8180/realms/suite/broker/google/endpoint`).
Keycloak uruchomiony wcześniej ręcznie na 8180 trzeba zatrzymać (`sdlc up` powie, który port jest zajęty); realm w
nowym kontenerze jest pusty, więc organizacje i role nadaje się na nowo (`npm run identity -- org …`, `role grant …`).
Porty suity: Flags 3000, di-channels 3100, di-identity 3200, DI Definition 4317, Keycloak 8180.

### Pokój sprintdecka z agendy (DI Team T5, D-P11)

Na stronie `/discuss` decydent (`editor`, `admin`) ma przycisk **Open a room in sprintdeck**, gdy ustawione są
`PDI_SPRINTDECK_URL` (https; http tylko dla localhost) i `PDI_SPRINTDECK_SECRET` (ten sam w sprintdecku)
([plan](docs/plan-pokoj-sprintdeck.md), `src/pdi/sprintdeck.py`). Link `<sprintdeck>/from-pdi#d=…&s=…` niesie sprawy
agendy w części `#` adresu, podpisane HMAC-SHA256 i ważne 50 minut: tytuł, a w opisie zmiana, bramka, powody miejsca,
opcje i odpowiedzi zespołu (do 30 spraw). Sprintdeck wymaga logowania przez suitę (klient `sprintdeck`, rola `member`)
i zakłada pokój z talią „Risk”, w którym prowadzącym jest osoba z linku. Decyzję zapisuje się dalej tutaj, na agendzie.
Z `PDI_SUITE_ORGANIZATION` link (`v: 2`) niesie też organizację (`org`): pokój powstaje w niej i tylko dla prowadzącego
z rolą `member` w tej organizacji (sprintdeck `docs/plan-wielodostepnosc.md`, krok 4).

**Wyniki z powrotem** ([plan](docs/plan-wyniki-sprintdecka.md)): każda sprawa w linku ma `ref` (identyfikator
pozycji), który pokój zapamiętuje przy zadaniu. Po sesji prowadzący klika w sprintdecku „Send results to DI Decision”.
Serwer sprintdecka podpisuje wyniki zadań z pdi tym samym sekretem i odsyła przeglądarkę na
`/discuss/results?d=…&s=…`. Wyniki to ocena końcowa, głosy ostatniej odkrytej rundy policzone po kartach (bez
nazwisk), stan zgody, liczba rund i notatki. Strona pokazuje podgląd. Dopiero **Attach to the agenda** (`editor`,
`admin`, formularz z tej samej strony) zapisuje je w `sprintdeck-results/<pozycja>.json`. Sprawy zamknięte albo
nieznane są pomijane i wymienione. Karta sprawy na `/discuss` pokazuje blok „From the sprintdeck room”, a
`discussion_agenda` (MCP) daje go w polu `room`. To materiał do decyzji: decyzję dalej wpisuje człowiek. Tylko z
logowaniem przez suitę; konsola loguje samą ścieżkę, bez zapytania. Z `PDI_SUITE_ORGANIZATION` konsola przyjmuje tylko
wyniki (`v: 2`) pokoju tej samej organizacji; wyniki innej organizacji, bez organizacji albo w starym formacie `v: 1`
odrzuca słowami („the room belongs to another organization than this DI Decision”).

### „Escalate” w konsoli (DI Team T7, OM2)

Trzecia opcja na karcie obok decyzji i „Ask team” ([plan](docs/plan-t7-escalate.md), `src/pdi/escalate.py`): decydent
przekazuje decyzję o tej jednej sprawie innej osobie (OM2 w [`docs/decyzje.md`](docs/decyzje.md)).
- **Do kogo:** osoba z suity z rolą `editor` albo `admin` w DI Decision, która logowała się do konsoli (`people.json`
  zapisuje teraz, czy osoba może decydować i czy jest adminem). Typy chronione (triaż, ocena skutku, B5): tylko `admin`.
- **Formularz:** adresat, powód (wymagany), pytanie do adresata (opcjonalne). Otwarte „Ask team” zamyka się z tym, co
  zebrano.
- **Kto decyduje:** od eskalacji tylko adresat — konsola odmawia innym (403); agent nie decyduje o pozycjach. Adresat może
  **oddać sprawę** z notatką („Give it back”); wtedy decyduje znów eskalujący.
- **Termin** z OM1 się nie zmienia. Karta pokazuje „Escalated to X · since …”.
- **Zapis:** `escalations/<pozycja>.json`; decyzja dostaje `escalation` (kontrakt 0.27.0): kto, do kogo, dlaczego,
  kiedy, a po oddaniu `returned_at` i `return_note`.
- **Slack:** adresat dostaje `team.escalated` (DI Channels `/pdi/escalated`), a w dziennym skrócie „Escalated to you”.
- **Agent:** `list_inbox` pokazuje `escalation`; agent sam nie eskaluje.

### „Ask team” i dzienny skrót w Slacku (DI Team T6)

Przez DI Channels, tym samym podpisem i z tymi samymi zmiennymi co „czeka na Ciebie” (`PDI_CHANNELS_URL`,
`PDI_CHANNELS_SIGNING_SECRET`, `PDI_CONSOLE_URL` do linków) ([plan](docs/plan-t6-skroty-slack.md),
`src/pdi/team_notify.py`):
- **„Ask team”:** po zadaniu pytania w konsoli każda zapytana osoba dostaje wiadomość prywatną (`team.asked` na
  `/pdi/asked`): kto pyta, o co, opcje, do kiedy, link „Answer in DI Decision”. pdi wysyła tylko `sub` osób z suity;
  DI Channels znajduje je w Slacku przez di-identity (`GET /api/people/<sub>`), więc e-mail nie przechodzi przez pdi.
  Kogo nie znaleziono, konsola pokazuje przy pytaniu („Not reachable in Slack: …”). Błąd wysyłki nie cofa pytania.
- **Dzienny skrót** (`team.digest` na `/pdi/digest`): `pdi-digest` / `uv run sdlc digest`, cron w dni robocze tuż
  przed 8:00. Zatwierdzający dostaje: co czeka na decyzję (do 10 najpilniejszych według etapu terminu OM1, z
  liczbą wszystkich), pytania u zespołu (ile odpowiedzi, kiedy zamknięcie), liczbę spraw na agendzie „Discuss” i kogo
  nie znaleziono w Slacku. Osoba, na której odpowiedź czeka pytanie, dostaje swoje „Asked of you”. Pusty skrót nie
  idzie; ten sam dzień drugi raz to powtórka.
- **Agent:** narzędzie MCP `daily_digest` (odczyt) daje ten sam skrót bez wysyłania.

```
55 7 * * 1-5 /opt/homebrew/bin/uv run --directory /Users/<ty>/<ścieżka>/pdi sdlc digest >> ~/.sdlc/digest.log 2>&1
```

### „Ask team” w konsoli (DI Team T4)

Z logowaniem przez suitę decydent (`editor` albo `admin`) może przy pozycji skrzynki zapytać zespół o zdanie
([plan](docs/plan-t4-ask-team.md)).
- **Kogo:** osoby, które logowały się już do tej konsoli (`people.json`: `sub` i nazwa, bez e-maila).
- **Jak:** każda wybiera opcję pozycji albo „talk live” i dopisuje jedno zdanie.
- **Ukrycie:** odpowiedzi są ukryte dla wszystkich, także dla decydenta, do zamknięcia. Pytanie zamyka termin
  (4 h, 24 h albo 3 dni), komplet odpowiedzi albo decydent.
- **Wynik:** przy zgodności szkic decyzji jest wypełniony; przy rozbieżności pozycja ma znacznik „To discuss”.
- **Zapis:** decyzja zapisuje `consulted` (kto, co i dlaczego; kontrakt 0.26.0).
- **Agent:** dopisuje skutki opcji (`add_option_effects`), ale nie głosuje.

Tablica „Now” pokazuje „With team · N/M”. Lokalnie to kilka kont w jednej konsoli; zespół z różnych komputerów
zacznie korzystać z tego razem z konsolą jako usługą.

### „Discuss with team” (DI Team T5)

Cała ścieżka użytkownika, od pytania do decyzji na spotkaniu: [`docs/instrukcja-uzytkownika.md`](docs/instrukcja-uzytkownika.md).

Strona `/discuss` ([plan](docs/plan-t5-discuss-with-team.md)) to agenda spraw, których „Ask team” skończyło się
rozbieżnością albo prośbą o rozmowę na żywo. Kolejność wyznacza to, co sprawa blokuje:
1. wstrzymany przebieg;
2. termin minął;
3. bramka trzyma zmianę;
4. liczba chętnych do rozmowy;
5. czas czekania.

Karta podaje powód słowami. Decydent może przesunąć sprawę (`agenda.json`). Decyzja z karty zapisuje się jako
decyzja ze spotkania (`source.kind: meeting`, z `consulted`). Pod listą jest Markdown dla zaproszenia albo notatki.
Agent czyta agendę narzędziem MCP `discussion_agenda`. Sprawy z historyjek DI Definition i pokój sprintdecka dojdą
osobno.

### Zapis decyzji tylko po zatwierdzeniu w konsoli

Agent nie zapisze decyzji bez człowieka, także lokalnie przez stdio. Zapis przez MCP ma dwa kroki:
1. `present_decision_draft` sprawdza szkic z kontraktem i odkłada go w `decision-drafts/DRF-n.yaml` z SHA-256
   kanonicznej treści. Zwraca numer, skrót i link do konsoli (`PDI_CONSOLE_URL`, bez tokenu).
2. Człowiek otwiera w konsoli **Drafts** → `DRF-n`, czyta surową treść (nie opis modelu) i klika **Approve** albo
   **Reject** z powodem. Może to zrobić rola `editor`/`admin` w DI Decision albo, w trybie z tokenem, właściciel
   konsoli.
3. `record_decision(draft_id, sha256)` zapisuje dokładnie zatwierdzoną treść: przy zgodnym skrócie, najwyżej
   godzinę po zatwierdzeniu i tylko raz.

Zastąpienie decyzji to szkic z `supersedes` (`supersede_decision` zniknęło). Odrzucenie wraca do agenta z powodem.
Bez `decided_by` w szkicu decyzję podpisuje osoba, która ją zatwierdziła. Przyciski w konsoli, `decision.recorded`
z ci_for_sdlc i `tf decision add` działają jak dotąd. Plan:
[`docs/plan-zapis-decyzji-po-zatwierdzeniu.md`](docs/plan-zapis-decyzji-po-zatwierdzeniu.md).

### Decyzje o skrzynce i triaż tylko przyciskiem

Agent nie zamyka pozycji skrzynki i nie triażuje zgłoszeń. Narzędzia `decide_inbox_item`, `triage_problem` i
`review_stale_problem` zniknęły z MCP (34 narzędzia). Agent czyta skrzynkę i zgłoszenia, wystawia propozycje i szkice
oraz podaje człowiekowi link do konsoli. Bramki, oceny skutku, problemy z pasm, propozycje autonomii i procesu,
szkice z rozmów, PR do przeglądu, triaż (także **park** z warunkiem powrotu i **duplicate** z oryginałem) oraz
zgłoszenia porzucone rozstrzyga się przyciskami. Plan:
[`docs/plan-decyzje-tylko-przyciskiem.md`](docs/plan-decyzje-tylko-przyciskiem.md).

### Zdalny serwer MCP z tokenami suity

`pdi-mcp --http` ([plan](docs/plan-mcp-zdalny.md)) to ten sam serwer co w stdio, przez Streamable HTTP pod
`http://127.0.0.1:8790/mcp` (port `PDI_MCP_PORT`). pdi tylko sprawdza tokeny (RS256 z JWKS wystawcy, `iss`, `aud`
`di-decision`, `azp`, `exp`). Wydaje je Keycloak suity, a nie własny serwer autoryzacji. Token osoby przyjmuje od
dwóch klientów publicznych di-identity: `di-decision-mcp` (Claude Code) i `di-agent-factory-cli` (`tf login` fabryki,
kod urządzenia). Metadane zasobu
(`/.well-known/oauth-protected-resource/mcp`) wskazują wystawcę i jedyny zakres `openid`. Dostęp:
- członek organizacji `PDI_SUITE_ORGANIZATION` z rolą `viewer` widzi i woła tylko narzędzia do odczytu;
- z rolą `editor` albo `admin` może też zapisywać;
- agent (DI4) tylko czyta;
- bez roli albo spoza organizacji nie widzi żadnego narzędzia, a wywołanie dostaje odmowę z powodem.

Ten sam proces i token służą też do odczytu przez zwykłe HTTP (tf, DI Definition; `pdi.read_api`, tylko GET, każda
rola i agent z właścicielem): `GET /api/v1/inbox` (jak `pdi-records inbox`), `GET /api/v1/decisions/changes` (jak
`pdi-records changes`), `GET /api/v1/context` (jak `change_context`) i `GET /api/v1/guardian/pending` (jak
`pdi-records guardian pending`), parametry jak w poleceniach. Inna aplikacja suity
czyta tylko `/api/v1/decisions/changes`, tokenem swojego konta usługowego (`client_credentials`), gdy jest w
`PDI_SERVICE_CLIENTS` i ma rolę `di-decision:decisions-reader` (`serviceRoles` w di-identity; dziś DI Definition).
Narzędzia MCP takiego tokenu nie przyjmują.

Przez HTTP `decided_by_id` zawsze pochodzi z tokenu, a `decided_by`, gdy go nie podano, to nazwa z tokenu. `sdlc up`
startuje serwer, gdy suita działa i jest ustawione `PDI_SUITE_ORGANIZATION`, i wypisuje polecenie dla Claude Code:

```bash
claude mcp add --transport http --client-id di-decision-mcp --callback-port 33418 pdi-remote http://127.0.0.1:8790/mcp
```

Klient `di-decision-mcp` (publiczny, PKCE, bez e-maila) jest w `keycloak/suite.json` w `dbqm45/di-identity`. Lokalne
stdio (`pdi`) zostaje bez logowania, dla jednej osoby na własnym komputerze.

### Pytania ze Slacka w `sdlc` (DI Channels)

`sdlc init` pyta też o klon `dbqm45/di-channels` i klucze aplikacji Slack (wpisywane niewidoczne): Signing Secret,
Bot User OAuth Token i, opcjonalnie, refresh token konfiguracji z App ID (api.slack.com/apps → **Your App Configuration
Tokens → Generate Token**). `sdlc up` wtedy:
- startuje DI Definition (klon ci_for_sdlc, port 4317) i di-channels (3100) z jednym wygenerowanym sekretem podpisu
  (`SUITE_CHANNELS_SIGNING_SECRET`); di-channels dostaje tożsamość suity, więc autorem pytania jest osoba z suity;
- startuje tunel `cloudflared` (HTTP/2) do di-channels i odczytuje jego adres;
- z refresh tokenem sam wpisuje adres tunelu w Request URL komendy i interaktywności aplikacji (`apps.manifest.update`;
  token konfiguracyjny żyje 12 godzin, więc przy każdym `up` jest odnawiany, a nowy refresh token zapisany). Bez niego
  `sdlc up` wypisuje oba adresy do wpisania ręcznie.

DI Definition, di-channels i tunel uruchomione wcześniej ręcznie trzeba zatrzymać (porty 4317 i 3100).

Pierwsze `sdlc up`:
- pyta raz o ścieżki klonów, rejestru decyzji i (opcjonalnie) repo produktu dla faz tf;
- prosi o jedno kliknięcie, które zakłada aplikację GitHub ShipScope;
- prosi o zalogowanie się w ShipScope i utworzenie przestrzeni.

Resztę robi sam:
- generuje sekrety (w tym `PDI_CONSOLE_TOKEN` sesji konsoli);
- startuje ShipScope (`npm run dev`: Postgres w Dockerze, web i worker), `pdi-receiver` i `pdi-console` w tle;
  z tożsamością suity (`sdlc init` z klonem di-identity) i `PDI_SUITE_ORGANIZATION=<alias>` w `~/.sdlc/env` konsola
  loguje przez suitę zamiast tokenu w adresie: `viewer` czyta, `editor`/`admin` decyduje, `decided_by` = osoba z
  tokenu ([plan](docs/plan-konsola-tozsamosc.md); adres przekierowania `REDIRECT_DI_DECISION` ustawia `sdlc up`);
- łączy ShipScope z pdi bez przeglądarki (`local-pdi.js connect` i `test` w trybie lokalnym ShipScope);
- wysyła gotowość zmian z ci_for_sdlc;
- sprawdza Dockera i buduje obraz kontenera faz `pdi-phase` (Z8a; pierwszy raz kilka minut), a gdy w `~/.sdlc/env`
  nie ma tokenu Claude, mówi, jak go dodać (`claude setup-token`);
- rejestruje serwery MCP `pdi` i `shipscope` w Claude Code.

Konsola pdi w przeglądarce (Z3-lokalnie, DZ14) żyje na `http://127.0.0.1:8788/` (port z `PDI_CONSOLE_PORT`); otwiera się
jednym `sdlc open` razem z tokenem sesji w URL. Trzy pasy („Design and build”, „Review and release”, „Deploy, observe,
improve”), ślad zmiany z panelem „Change files” i bocznym postępem na żywo z `run.progress` (DZ18), skrzynka z
przyciskami decyzji. Decyzje o pozycjach skrzynki i triaż są tylko w konsoli (agent ich nie podejmuje przez MCP).
Interfejs konsoli jest po angielsku (`lang="en"`, zasada suity); po polsku zostają komunikaty CLI, komunikaty modułów
domeny, które konsola tylko pokazuje, i dane z rejestru.
Wygląd jest wspólny dla suity: tokeny, klasy `dis-*`, czcionka Inter i znak aplikacji to przypięta kopia `design/` z
[dbqm45/di-contract](https://github.com/dbqm45/di-contract) w `src/pdi/console_assets/design/`
(`tools/design-pin.json`, aktualizacja: `python3 tools/sync_design.py sync`; nie edytować kopii tutaj), własny układ
konsoli w `src/pdi/console_assets/console.css` (klasy `dd-*`, wartości tylko z tokenów). Menu: Gate inbox, Problem
reports (`/problems`: triaż i zgłoszenia porzucone), Decision log, Change trace, Autonomy oraz grupa Team.
Jedna sprawa do decyzji ma własną stronę bramki (`/gate/<id>`: wybór decyzji jako karty i jeden główny przycisk;
zapis tą samą drogą co z karty w skrzynce, `POST /inbox/<id>/decide`); adres `/inbox/<id>` z powiadomień na nią
przekierowuje.
Strony sprawdza Chromium (`tests/browser/`, zadanie `browser` w CI): reguły WCAG 2.2 A i AA z axe-core, brak
przewijania w bok na komputerze i telefonie, brak błędu w konsoli przeglądarki (także odmowy CSP), zrzuty w
`tests/browser/screenshots/`. Lokalnie: `uv sync --group browser`, `uv run playwright install chromium` (albo
`CHROMIUM_PATH` z własną przeglądarką), `uv run pytest tests/browser`; bez tej grupy `uv run pytest` pomija katalog.
Bezpieczeństwo: nasłuch na `127.0.0.1` z hardcode, token w URL i w POST (bez tokenu odpowiada 404), CSP bez
`unsafe-inline` i bez skryptu (arkusz, czcionka i znak tylko spod `/assets/` konsoli), same-origin, bez wrzucania
treści, która wygląda na sekret. Rozmowa, wywiad, powiadomienia i usługa
na produkcji zostają w Z3 (po DA4).

Kolejne `sdlc up` startuje tylko to, co nie działa.

Pliki w `~/.sdlc` (katalog 700):

| Plik | Co zawiera |
|---|---|
| `config.toml` | ścieżki klonów i opcjonalnie `[deploy] repo` |
| `env` (600) | `PDI_TF_SIGNING_SECRET`, `PDI_CI_FOR_SDLC_SIGNING_SECRET`, `PDI_FORM_TOKEN`, `PDI_CONSOLE_TOKEN`, `PDI_EVENTS_URL`, `PDI_CONSOLE_PORT=8788`, `PDI_DISPATCH=local`, `PDI_PHASE_BUDGET_USD=3` i po połączeniu trzy `PDI_SHIPSCOPE_*`; wygenerowane raz, nigdy nadpisywane |
| `logs/` | logi ShipScope i odbiornika |
| `run/` | pliki pid i wynik ostatniego sprawdzenia ci_for_sdlc |
| `ci-data/` | `CI_DATA_DIR` CLI ci_for_sdlc |

Sekrety trafiają do procesów tylko przez środowisko, nie przez argv. W Claude Code (`~/.claude.json`) jest zapisana
tylko komenda `uv run --directory <pdi> sdlc mcp pdi|shipscope`, która przy starcie czyta `~/.sdlc/env`, więc
żadnej wartości tam nie ma. Klucz `TOKEN_ENCRYPTION_KEY` ShipScope zostaje w jego `server/.env`, gdzie zapisuje go
`npm run dev`.

### Podpowiedzi po znaczeniu (P2b)

Podpowiedzi „decyzje związane z tą prośbą” dopasowują słowa i pliki; z pakietem `pdi[semantic]` dochodzi znaczenie
(parafrazy, polski ↔ angielski) z małego wielojęzycznego modelu liczonego lokalnie (DP9). Wektor prośby nie jest
zapisywany; wektory decyzji, szkiców i pozycji skrzynki leżą w `embeddings/index.json` rejestru.

```bash
uv sync --extra semantic            # albo obraz: docker build --build-arg PDI_EXTRAS=semantic .
export PDI_SEMANTIC=1               # bez tego (albo bez pakietu) zostają same słowa
# PDI_SEMANTIC_MODEL  domyślnie sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
# PDI_SEMANTIC_MIN    próg podobieństwa, domyślnie 0.45
# PDI_SEMANTIC_CACHE  katalog modelu (pierwsze użycie pobiera go z huggingface.co)
uv run pdi-records hints --embed    # policz wektory z góry (po wdrożeniu albo zmianie modelu)
uv run pdi-records hints --measures # pokazane / kliknięte / nietrafne, także osobno dla words, files i meaning
```

Model ładuje się kilka sekund raz na proces, potem prośba to milisekundy — włącz go w odbiorniku, zdalnym MCP
i konsoli, nie w hooku uruchamianym przy każdej prośbie ([plan](docs/plan-przegladanie-decyzji.md), P2b). Obraz
z CI (`ghcr.io/dbqm45/pdi`) ma już `pdi[semantic]` i `PDI_SEMANTIC_CACHE=/data/models`; w compose model leży
na woluminie `models`, więc pobiera się raz.

## Kontener (odbiornik i zdalny MCP na serwerze)

Na maszynie z Dockerem, za proxy TLS (Caddy suity albo inne): `Dockerfile` buduje jeden obraz, a `compose.yaml`
uruchamia z niego `pdi-receiver` (zdarzenia od ShipScope, tf, DI Definition) i `pdi-mcp --http` (zdalny MCP z
tokenami suity) na wspólnym woluminie rejestru `/data/registry`. Porty tylko na `127.0.0.1` maszyny (8787, 8790).

```bash
cp deploy/compose.env.example .env      # sekrety nadawców, adresy, wystawca suity; nigdy do repozytorium
docker compose up -d --build
```

- **Zdalny MCP za proxy:** `PDI_MCP_PUBLIC_URL` (np. `https://mcp.example.com`) to zasób OAuth `<adres>/mcp` w
  metadanych; ochrona przed DNS rebinding przepuszcza tylko ten Host i Origin. `PDI_MCP_LISTEN` (w compose `0.0.0.0`)
  działa tylko z publicznym adresem. Bez obu zmiennych `pdi-mcp --http` zostaje lokalny jak dotąd (127.0.0.1).
- **Agent suity** (token `client_credentials` z `private_key_jwt`, ADR 17 §2.6) musi prosić o `scope=openid`, bo MCP
  wymaga tego zakresu; bez niego dostaje 403 `insufficient_scope`.
- **Włączenie kilku organizacji** ([plan](docs/plan-wielodostepnosc.md)): każda organizacja suity ma własny rejestr;
  osoba z jednej nie widzi niczego z drugiej, a te same numery (`DEC-1`) istnieją w obu. Kolejność: wolumen
  `registries` (jest w `compose.yaml`) i jego kopia zapasowa; `PDI_CONNECTIONS_KEY` w `.env` z kopią trzymaną osobno;
  próba na kopii rejestru (`tools/tenancy_rehearsal.py`, instrukcja w planie); dopiero potem
  `PDI_REGISTRIES_PATH=/data/registries`. Wycofanie: poprzedni obraz; rejestr organizacji domyślnej nie zmienia
  formatu, rejestry innych firm zostają nietknięte w swoim wolumenie.
- **Kilka organizacji** (z `PDI_REGISTRIES_PATH`, [plan](docs/plan-wielodostepnosc.md), krok 4): narzędzia MCP
  i `/api/v1` pracują w organizacji z tokenu. Token z rolą w jednej organizacji działa w niej. Token z rolami w kilku
  dostaje odmowę z instrukcją: zaloguj klienta z zakresem `openid organization:<alias>` (Claude Code:
  `"oauth": {"scopes": "openid organization:<alias>"}`; strona Connect pokazuje gotową konfigurację dla organizacji
  bieżącej). Token osobisty należy do organizacji, w której go wydano, i leży w jej rejestrze;
  `PDI_PERSONAL_TOKENS_FILE` dotyczy tylko organizacji domyślnej. Konto usługowe czyta organizację z claimu
  `organization`, a bez niego organizację domyślną.
- **Połączenia innych organizacji** (krok 5 tego planu): organizacja domyślna bierze je ze zmiennych, jak dotąd.
  Inna ma je w `<rejestr>/.console/connections.json` (0600, poza gitem): adresy jawne, sekrety zaszyfrowane AES-GCM
  kluczem `PDI_CONNECTIONS_KEY` (32 losowe bajty w base64, np. `openssl rand -base64 32`; bez kopii klucza
  połączeń nie da się odczytać, więc trzymaj ją osobno od kopii danych). Ustawia je operator:
  `pdi-records connections set channels --organization globex --field url=https://… --secret secret < plik`
  (albo `--random secret`: wartość pokazana raz), `show` (sekrety jako „set”), `unset`, `check`. Ten sam sekret
  w dwóch organizacjach, także w zmiennych domyślnej, jest odrzucany przy zapisie i zatrzymuje start konsoli,
  odbiornika i MCP; tak samo plik, który nie otwiera się kluczem. Fazy tf innej organizacji idą przez jej
  repozytorium uruchomień (`dispatch`, pole `repo`) z tokenem aplikacji GitHub suity; `PDI_GITHUB_TOKEN` działa tylko
  w organizacji domyślnej. `pdi-records`, `pdi-deadlines`, `pdi-digest`, `pdi-impact-review`, `pdi-forecast`
  i `pdi-stats` przyjmują `--organization <alias>`; bez niego działają na organizacji domyślnej.
- **Zdarzenia innych organizacji** (krok 6, kontrakt 0.44.0): sekret nadawcy, który trzyma firma (tf, ShipScope,
  DI Quality, monitoring), organizacja inna niż domyślna ma w połączeniu `senders`
  (`pdi-records connections set senders --organization globex --random tf`); podpis tym sekretem wskazuje
  organizację, a pole `organization` zdarzenia, jeśli jest, musi się z nim zgadzać. DI Definition i DI Channels mają
  jeden sekret aplikacji i podają organizację w podpisanym polu `organization` (brak pola: organizacja domyślna).
  Organizacja niezgodna, nieznana albo nieobsługiwana: 403 z tym samym komunikatem, bez aliasów i bez zapisu. To samo
  `id` zdarzenia w dwóch organizacjach to dwa zdarzenia. Dziennik agentów, wyłącznik, `/model` i ping idą tą samą
  drogą; trasy Admin Console odpowiadają o każdej organizacji z rejestrem; formularz zgłoszeń tylko w domyślnej.
- **Rejestr:** wolumin; z katalogiem `.git` każdy zapis jest commitem (obraz ma `git`), bez niego zwykłe pliki.
  Kopię zapasową woluminu robi host.
- **Konsola za proxy (DA4 krok 1, [plan](docs/plan-da4-konsola-uslugi.md)):** usługa `console` (`pdi-console`).
  `PDI_CONSOLE_PUBLIC_URL` (np. `https://decide.example.com`) to adres powrotu logowania; `Host`, `Origin` i
  `Referer` muszą być tym adresem (inny `Host` → 421), a ciasteczka mają `Secure`. Wymaga logowania przez suitę
  (`PDI_SUITE_ISSUER`, `PDI_SUITE_CLIENT_SECRET`, `PDI_SUITE_ORGANIZATION`); token w adresie działa tylko lokalnie.
  `PDI_CONSOLE_LISTEN` (w compose `0.0.0.0`) tylko z publicznym adresem. Sesje w `<rejestr>/.console/sessions-v2.json`
  (0600, tylko skróty identyfikatorów), więc restart nie wylogowuje; z `PDI_CONSOLE_SESSIONS_FILE` obok wskazanego
  pliku, jako `<nazwa>-v2<rozszerzenie>`. Plik `sessions.json` starszego obrazu nie jest czytany: po wdrożeniu każdy
  loguje się raz ponownie, a po wycofaniu starszy obraz nie widzi sesji z organizacją
  ([plan wielodostępności](docs/plan-wielodostepnosc.md), krok 3). Z `PDI_REGISTRIES_PATH` osoba z rolą w kilku
  organizacjach pracuje w jednej naraz: przełącznik **Organization** w pasku górnym, rejestr organizacji powstaje przy
  pierwszym logowaniu osoby z rolą w niej, formularz ze strony innej organizacji daje 409 bez zapisu, a link
  w wiadomości niesie `?org=<alias>`.
  Opcjonalne `PDI_SUITE_HOME_URL` (adres strony startowej suity w Admin Console, np.
  `https://identity.example.com/admin`; https, bez zapytania i danych logowania) dodaje w pasku górnym przełącznik
  aplikacji (ikona siatki), a w sekcji **Connected** link „Manage ›” do
  `<adres>/o/<organizacja>/connections`. Siatka otwiera menu aplikacji zalogowanej osoby (`pdi.suite_apps`,
  kontrakt 0.38.0): konsola pyta `<host adresu>/api/suite/applications?organization=<alias>&sub=<id osoby>` tokenem
  własnego konta usługowego (client credentials klienta `di-decision`, rola `di-identity:applications-reader`
  z `configure` w di-identity) i pamięta wynik 5 minut. Bez roli, przy błędzie albo złej odpowiedzi (porażka
  pamiętana minutę, jedna linia w logu bez tokenu) siatka jest linkiem do strony startowej suity. Sekcję Connected widzi tylko admin: jeden wiersz, GitHub, ze stanem
  liczonym tak samo jak dla Admin Console (`pdi.suite_connections`: konfiguracja uruchamiania faz i ostatnie
  uruchomienia), bez tokenu, nazwy repozytorium i treści błędu. W trybie lokalnym nie ma ani przełącznika, ani
  sekcji.
- **Pliki zmiany bez klonu (DA4 krok 2):** konsola czyta `docs/project/changes/<CHG>/` i diff cięcia z gałęzi faz w
  `PDI_DISPATCH_REPO` przez API GitHuba (`pdi.change_files`), tokenem aplikacji GitHub DI Decision (tylko odczyt),
  a bez niej `PDI_GITHUB_READ_TOKEN` (tylko odczyt treści; pusty = `PDI_GITHUB_TOKEN`). Biała lista nazw, 256 KiB i odrzucanie symlinków jak przy klonie. Bez repo i tokenu
  ślad zmiany jest bez plików.
- **Czego nie ma w kontenerze:** lokalnego uruchamiania faz (`PDI_DISPATCH=local`, piaskownica Dockera); fazy idą
  przez GitHub Actions (`PDI_DISPATCH_REPO`). Konsola za proxy z `PDI_DISPATCH=local` albo `PDI_DISPATCH_CHECKOUT`
  nie wstaje.
- `tests/test_container.py` pilnuje obrazu i compose; CI buduje obraz. Każdy commit na `main` po zielonych testach
  publikuje go (po smoke teście odbiornika i metadanych MCP) jako `ghcr.io/dbqm45/pdi:latest` i `:sha-<commit>`;
  tagu wersji brak, bo pdi nie ma jeszcze workflow wydań.

Próba 2026-11-30 (lokalny Docker, Keycloak z próby `di-identity`, `https://id.suite.test`): podpisane
`decision.recorded` od DI Definition zapisane jako `DEC-0001` (ponowienie: `duplicate`, zły podpis: 401); agent
suity z rolą `viewer` dostał przez `Host: mcp.suite.test` 20 narzędzi do odczytu bez `record_decision`, a
`find_decisions` znalazł `DEC-0001` z woluminu wspólnego z odbiornikiem.

## Kierunek (od 2026-10-23)

- [`docs/15-jedna-platforma.md`](docs/15-jedna-platforma.md) — **propozycja: jeden produkt dla ludzi** zamiast czterech aplikacji: menu według pytań (Now, Problems, Work, Product, Releases, …), proces zamiast Jiry jako źródło, katalog funkcjonalności z przełącznikami per środowisko; backend łączony stopniowo, tf zawsze osobno. Makieta: [`design/platforma/`](design/platforma/README.md).
- [`docs/14-pdi-standalone.md`](docs/14-pdi-standalone.md) — **pierwszy krok: pdi jako niezależny rejestr decyzji** z zapisem jednym kliknięciem tam, gdzie decyzje zapadają (najpierw Claude CLI przez MCP i `/record-decision`, potem Slack, Confluence, Jira); flow SDLC korzysta z tego samego rejestru. Specyfikacja MVP i kryteria walidacji na sobie.

- [`docs/decyzje.md`](docs/decyzje.md) — decyzje właściciela (przyjęte: D1 kontrakt w [`contract/`](contract/README.md), od 2026-11-22 w repo di-contract (D-P3), D2/R1 podział rejestru decyzji).
- [`docs/plan-jeden-flow-sdlc.md`](docs/plan-jeden-flow-sdlc.md) — plan połączenia czterech projektów w jeden flow (fazy F0–F6, decyzje D1–D7).
- [`docs/plan-g1-g2.md`](docs/plan-g1-g2.md) — plan domknięcia luk G1 (plan wydania i MVP) i G2 (kształt historyjki
  i kryteriów akceptacji): reguły, zmiany plik po pliku w pdi, tf, ci_for_sdlc i ShipScope, kroki, decyzje DG1–DG7.
- [`docs/plan-automatyzacja-i-konsola.md`](docs/plan-automatyzacja-i-konsola.md) — gdzie jeszcze automatyzować
- [`docs/plan-zespol-jednoosobowy.md`](docs/plan-zespol-jednoosobowy.md) — zespół jednoosobowy: wywiad (greenfield), poznanie projektu (brownfield), przeglądarka na żywo; tabele braków, kroki Z1–Z6
- [`docs/plan-sdlc-lokalnie.md`](docs/plan-sdlc-lokalnie.md) — cały workflow lokalnie dwoma poleceniami (`sdlc up`), plan L1–L5
- [`docs/przebieg-na-sobie-s5.md`](docs/przebieg-na-sobie-s5.md) — przebieg jednej zmiany (sprintdeck S5) przez cały ekosystem, z poleceniami i dziennikiem
  (poziomy autonomii 0–3 zdobywane na danych, kroki A0–A8) i konsola pdi: oś zdarzeń, skrzynka decyzji, rozmowa z Claude.
- [`docs/kontekst-rozmowy.md`](docs/kontekst-rozmowy.md) — kontekst i przekazanie dla kolejnej sesji.
- [`docs/13-rola-pdi-w-sdlc.md`](docs/13-rola-pdi-w-sdlc.md) — **rola pdi w procesie**: co posiada, co wywołuje, na których etapach pojawia się człowiek w pdi; rozbieżności między wersjami mapy i planem (R1: gdzie żyje rejestr decyzji). Źródło: [mapa procesu, wersje 1 i 2](docs/zrodla/2026-10-23-mapa-sdlc.md).
- [`docs/12-zmiana-kierunku-sdlc.md`](docs/12-zmiana-kierunku-sdlc.md) — **jak wcześniejsza praca koncepcyjna (dokumenty 01–11, testy v1 i v2) przechodzi do nowego kierunku**: co wchodzi do kontraktu i modułów pdi, co jest wstrzymane, propozycje do D2 i F0.

## Wcześniejsza praca koncepcyjna (2026-10-19 – 2026-10-22)

Powstała, gdy pdi było projektowane jako samodzielne narzędzie dla PM-ów. Wnioski z niej zasilają nowy kierunek
(szczegóły w [dokumencie 12](docs/12-zmiana-kierunku-sdlc.md)); dokumenty zostają jako uzasadnienie i materiał wejściowy.

| Obszar | Dokumenty | Status w nowym kierunku |
|---|---|---|
| Model decyzji (statusy epistemiczne, założenia nośne, warunki unieważnienia) | [02](docs/02-living-decision-model.md), [`model/living-decision-model.schema.json`](model/living-decision-model.schema.json) | **wejście do kontraktu** (schemat decyzji w `contract/`, F0) |
| Wzorce ryzyka R1–R12 | [03](docs/03-decision-risk-radar.md) | wejście do wzbogacenia i przeglądu intencji (B1) |
| Zamykanie luk w wiedzy | [04](docs/04-knowledge-gap-closure.md) | wejście do pytań doprecyzowujących (intake) |
| Poziomy uwagi i reguły antyszumowe | [05](docs/05-attention-intelligence.md) | wejście do skrzynki bramek i powiadomień |
| Strażnik podstaw decyzji (decyzja 11) | [11](docs/11-propozycja-wartosci.md) | wejście do rejestru decyzji i oceny skutku |
| Testy v1 i v2 (metoda ewaluacji, wyniki) | [eval/status-zamowienia](eval/status-zamowienia/README.md), [eval/v2-pamiec-decyzji](eval/v2-pamiec-decyzji/README.md) | wejście do evali flow (F6) |
| Wizja, plan projektu, weryfikacja planu, MVP | [01](docs/01-wizja.md), [06](docs/06-mvp-i-pilotaz.md), [08](docs/08-plan-projektu.md), [09](docs/09-weryfikacja-planu.md) | **zastąpione** planem jednego flow |
| Ryzyka, analiza konkurencji | [07](docs/07-ryzyka-i-otwarte-pytania.md), [10](docs/10-analiza-konkurencji.md) | tło; pytanie „produkt czy narzędzie wewnętrzne” rozstrzygnięte na rzecz narzędzia w ramach flow |
| Pozyskiwanie design partnerów (zewnętrzni PM-owie) | [outreach/](outreach/profil-design-partnera.md) | **wstrzymane** |
| Przykład roboczy | [`examples/status-zamowienia.yaml`](examples/status-zamowienia.yaml) | materiał testowy |
