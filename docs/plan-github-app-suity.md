# Połączenia suity z GitHubem — plan

Stan: 2026-12-11. Plan odpowiada na pytanie, czy suita może mieć jedną aplikację GitHub (GitHub App) zamiast trzech
osobnych połączeń, i jak do tego dojść bez łamania DS2 (każda aplikacja suity działa sama, połączenia z narzędziami
należą do aplikacji). Tabele sprawdzone w kodzie na `main`: pdi `013f3ee`, evdt-service-shipscope `2cf5f9c`, di-deploy
`8a57532`, di-identity `f3a3f01`. Fakty o GitHubie sprawdzone w dokumentacji GitHuba 2026-12-11 (źródła w §7).

Plan dotyczy tylko GitHuba. Atlassian, Slack i Figma zostają przy kroku 2 planu Connections („połącz raz”, każda
aplikacja ma własną zgodę): [`di-identity/docs/plan-admin-console-connections.md`](https://github.com/dbqm45/di-identity/blob/main/docs/plan-admin-console-connections.md).

## 1. Jak jest dziś

| Aplikacja | Jak łączy się z GitHubem | Uprawnienia | Gdzie jest sekret | Kod |
|---|---|---|---|---|
| DI Release (ShipScope) | własna GitHub App: instalacja na przestrzeń, tokeny instalacji, logowanie użytkownika przez tę samą aplikację, webhooki | tokeny tylko do odczytu: actions, contents, deployments, metadata | `env/shipscope.env`: `GITHUB_APP_ID`, `_CLIENT_ID`, `_CLIENT_SECRET`, `_SLUG`, `_PRIVATE_KEY`, `_WEBHOOK_SECRET` | `server/lib/github-app.js` (`TOKEN_PERMISSIONS`), `server/lib/github-oauth.js`, `routes/webhooks.js` |
| DI Decision (pdi) | dwa tokeny osobiste (PAT) w pliku | `PDI_GITHUB_TOKEN`: `workflow_dispatch` fazy tf (zapis Actions) i stan PR-ów; `PDI_GITHUB_READ_TOKEN`: pliki zmiany (Contents, Blobs, Compare), bez niego ten pierwszy | `env/pdi.env` | `src/pdi/dispatch.py`, `src/pdi/pr_state.py`, `src/pdi/change_files.py`, `src/pdi/suite_connections.py` |
| DI Agent Factory (tf) | `GITHUB_TOKEN` w CI każdego repozytorium produktu | blok `permissions:` w workflow | GitHub Actions | np. `core/factory/templates/team-factory-update.yml` |
| DI Definition (ci_for_sdlc) | brak API GitHuba; bramka działa w CI (adnotacje, `GITHUB_STEP_SUMMARY`) | — | — | — |
| DI Quality (qa-platform) | brak API GitHuba; działa w CI | — | — | — |

Konsola pokazuje to jako „GitHub connected 3 times” i „Access: read-only, 2 exceptions” (DI Decision z zapisem
i tf w CI). Najsłabszy punkt to DI Decision: token osobisty nie wygasa sam, jest przypisany do konta osoby i widzi
wszystko, co ta osoba, a nie tylko repozytorium produktu.

Decyzja DZ10 (2026-11-02, krok Z8b) już przewiduje osobną aplikację GitHub dla agentów, jedną na organizację,
z uprawnieniami contents i pull requests do repozytoriów produktu. Jeszcze jej nie zbudowano.

## 2. Cel

1. Admin organizacji łączy GitHub raz: jedna wizyta na GitHubie, jeden wybór repozytoriów.
2. Żadna aplikacja suity nie trzyma tokenu osobistego. Każda dostaje tokeny instalacji, które GitHub wydaje na
   godzinę, zawężone do repozytoriów i uprawnień potrzebnych w danym wywołaniu.
3. DS2 zostaje: aplikacja kupiona bez reszty suity łączy się z GitHubem sama. Konsola pokazuje i koordynuje, niczego nie
   przechowuje i niczego nie wydaje.
4. Audyt odróżnia, która aplikacja i czy agent, czy człowiek, coś zrobili na GitHubie (DZ10).

## 3. Sedno: jedna aplikacja GitHub to jeden klucz prywatny

Token instalacji wydaje się wywołaniem `POST /app/installations/{id}/access_tokens` z JWT podpisanym kluczem
prywatnym aplikacji. Wywołanie może zawęzić token: `repositories` albo `repository_ids` (do 500) i `permissions`.
Nie może dać więcej niż uprawnienia aplikacji. Każdy klucz prywatny aplikacji uwierzytelnia ją w całości: kto ma klucz,
ten może sam wydać token z pełnymi uprawnieniami aplikacji. Zawężenie jest więc dobrowolne, a nie wymuszone.

Stąd trzy warianty:

| | (a) jedna aplikacja „DI Suite”, wspólny klucz | (b) jedna aplikacja na produkt, „połącz raz” w konsoli | (c) usługa wydająca tokeny |
|---|---|---|---|
| Jak | jedna GitHub App z sumą uprawnień; ten sam klucz w DI Release i DI Decision; każda aplikacja sama zawęża swoje tokeny | DI Release (jest), DI Decision (nowa), agenci (DZ10); każda z własnym kluczem i minimalnymi uprawnieniami; konsola prowadzi admina po instalacjach po kolei | jedna GitHub App, klucz tylko w małej usłudze suity, która wydaje aplikacjom zawężone tokeny |
| Ile razy admin idzie na GitHub | raz | tyle, ile aplikacji w pakiecie (dziś 2, z agentami 3), każde przejście to jedno kliknięcie i powrót do konsoli | raz |
| Skutek wycieku z jednej aplikacji | pełne uprawnienia sumy: wyciek z DI Release (dziś tylko odczyt) daje zapis Actions i wszystko, co dostaną agenci | tylko uprawnienia tej aplikacji | wyciek z usługi: pełne uprawnienia; z aplikacji: token na godzinę |
| DS2 | łamie w praktyce: DI Release sprzedany sam musi albo instalować „DI Suite”, albo mieć drugą, własną ścieżkę | spełnia: każda aplikacja ma swoją aplikację GitHub i działa sama | łamie: to skarbiec tokenów, odrzucony w DS2 i w planie Connections |
| DZ10 (agent ≠ człowiek ≠ aplikacja) | commit agenta i odczyt DI Release z tej samej tożsamości | osobne tożsamości | jedna tożsamość, chyba że usługa trzyma kilka aplikacji (wtedy to (b) z pośrednikiem) |
| Webhooki | jeden adres webhooka na aplikację: zdarzenia trafiają tylko do jednej usługi, pozostałe potrzebują rozsyłania | każda aplikacja ma swój adres | jak (a) |
| Logowanie przez GitHub (DI Release) | wspólne adresy powrotu (do 10 na aplikację), logowanie „DI Suite” zamiast „DI Release” | bez zmian | jak (a) |

**Rekomendacja: (b).** Cel 1 osiąga się w konsoli, nie przez wspólny klucz: admin klika „Połącz GitHub” raz,
a konsola prowadzi go po instalacjach kolejnych aplikacji z tym samym wyborem repozytoriów. Cena to dwa albo trzy
ekrany zgody GitHuba zamiast jednego. W zamian żadna aplikacja nie ma więcej uprawnień niż potrzebuje, aplikacja
sprzedana sama działa bez zmian, a audyt widzi osobno DI Release, DI Decision i agenta.

(a) ma sens tylko wtedy, gdy suita byłaby sprzedawana wyłącznie w całości i z tymi samymi uprawnieniami dla każdej
aplikacji. DS2 mówi co innego.

## 4. Uprawnienia na aplikację (wariant b)

| Aplikacja GitHub | Kto ją trzyma | Uprawnienia aplikacji | Token na wywołanie |
|---|---|---|---|
| DI Release | evdt-service-shipscope | actions, contents, deployments, metadata: odczyt; logowanie użytkownika; webhooki | bez zmian (`TOKEN_PERMISSIONS`); później zawężony do repozytorium synchronizowanego (`repository_ids`), gdzie synchronizacja idzie po jednym repo |
| DI Decision | pdi | actions: zapis (uruchomienie fazy), contents: odczyt, pull requests: odczyt, metadata: odczyt; bez webhooków i bez logowania | `workflow_dispatch`: `{actions: write}` tylko dla `PDI_DISPATCH_REPO`; pliki zmiany i stan PR-a: `{contents: read, pull_requests: read}` dla tego repo |
| Agenci (DZ10, Z8b) | tf w kontenerze fazy (krok Z8b) | contents i pull requests: zapis, tylko repozytoria produktu | token na jeden przebieg fazy, z jednym repozytorium |
| DI Definition, DI Quality, tf w CI | — | bez aplikacji: `GITHUB_TOKEN` w CI z blokiem `permissions:` | — |

Zapis Actions w DI Decision zostaje wyjątkiem w karcie „Access”, ale zawężonym do jednego repozytorium i godziny,
a nie do konta osoby bez końca.

## 5. Kroki

Każdy krok to osobny PR w repozytorium produktu, wydanie, zmiana wersji w `di-deploy` (`env.example/root.env`), Deploy
z akceptacją w środowisku `prod` i `suite.yaml` w di-contract.

1. **DI Decision na GitHub App** (pdi). Nowe ustawienia `PDI_GITHUB_APP_ID` i `PDI_GITHUB_APP_PRIVATE_KEY`;
   instalację pdi znajduje sam (`GET /repos/{owner}/{repo}/installation` dla `PDI_DISPATCH_REPO`). JWT RS256 na
   `cryptography`, które pdi już ma (bez nowej zależności). Tokeny zawężone wg §4, trzymane w pamięci do 5 minut
   przed `expires_at`, ponowione raz po 401. Bez założeń o długości tokenu (GitHub od kwietnia 2026 wprowadza tokeny
   w nowym formacie, dłuższe niż 40 znaków). `PDI_GITHUB_TOKEN` i `PDI_GITHUB_READ_TOKEN` działają dalej, gdy
   aplikacja nie jest ustawiona; `suite_connections.py` podaje, którą drogą łączy się pdi. Manifest aplikacji
   (uprawnienia z §4) w repo, żeby założenie jej było jednym kliknięciem, jak `server/scripts/dev.js` w ShipScope.
   Potem w di-deploy: nowe zmienne w `env.example/pdi.env`, tokeny osobiste puste.
   **Stan 2026-12-12:** kod zbudowany (dbqm45/pdi#310) i wdrożony (`PDI_TAG=sha-89a2e73…` w di-deploy), zmienne
   w `env.example/pdi.env` puste. Na serwerze nie ma ani tokenu osobistego GitHuba, ani aplikacji. Założenie aplikacji
   DI Decision na GitHubie i ustawienie `PDI_GITHUB_APP_ID`, `PDI_GITHUB_APP_PRIVATE_KEY` i `PDI_DISPATCH_REPO`
   w `env/pdi.env` jest **odłożone do pierwszego repozytorium produktu** (decyzja 5 w §6): do chwili, gdy pierwszy
   produkt będzie uruchamiał fazy tf z DI Decision na produkcji. Instrukcja: `HETZNER.md` w di-deploy, „GitHub App
   (DI Decision)”.
2. **Usunięcie tokenów osobistych z DI Decision** (pdi), gdy krok 1 działa na produkcji: zostaje tylko aplikacja
   i tryb lokalny (`gh`, `PDI_DISPATCH=local`). Na produkcji nie ma tokenu, więc nic nie trzeba unieważniać; zostaje
   usunięcie obsługi `PDI_GITHUB_TOKEN` i `PDI_GITHUB_READ_TOKEN` z kodu, bez pośpiechu.
3. **Aplikacja agentów** (Z8b, DZ10; tf i pdi) według planu zespołu jednoosobowego, nie tutaj. Ten plan dodaje tylko
   jedno: ta sama ścieżka instalacji w konsoli co w kroku 4.
4. **„Połącz GitHub” w konsoli** (di-identity, kontrakt, aplikacje). Część kroku 2 planu Connections, tylko dla
   GitHuba. Każda aplikacja podaje w podsumowaniu połączeń adres swojej instalacji (nowe pole w
   `connections-summary`, np. `connect_url`; zmiana kontraktu). Konsola otwiera je po kolei; strona powrotu każdej
   aplikacji (Setup URL jej aplikacji GitHub) wraca do konsoli tylko na adres z konfiguracji, nigdy z treści żądania.
   Instalację wiąże aplikacja, jak dziś ShipScope (po sprawdzeniu tokenem użytkownika, że ma do niej dostęp), nie
   konsola.
5. **Zawężenie tokenów DI Release do repozytorium** (ShipScope), opcjonalnie: `repository_ids` przy synchronizacji
   jednego repo. Niezależne od pozostałych kroków.

Aplikacja sprzedana sama: krok 1 daje DI Decision własną aplikację GitHub tak jak DI Release; bez konsoli admin
instaluje ją przyciskiem w aplikacji, z konsolą przez krok 4.

## 6. Decyzje właściciela

1. **Wariant:** (a) wspólna aplikacja „DI Suite”, (b) aplikacja na produkt z „połącz raz” w konsoli, (c) usługa
   wydająca tokeny. Rekomendacja: **(b)**; (c) odpada z DS2. **Decyzja 2026-12-11: (b)** (DS4 w
   [`decyzje.md`](decyzje.md)); krok 1 rozpoczęty tego dnia, kod gotowy w dbqm45/pdi#310.
2. **Kolejność:** krok 1 (DI Decision bez tokenów osobistych) przed krokiem 4, bo usuwa największe ryzyko bez czekania
   na konsolę. Rekomendacja: **tak**.
3. **Krok 4 teraz czy później:** decyzja z 2026-12-01 odłożyła „połącz raz” do czasu, gdy będzie wiadomo, ile
   organizacji i jak często zgody wygasają. Dla GitHuba zgody nie wygasają (tokeny wydaje aplikacja sama), więc
   zysk jest tylko przy pierwszym połączeniu. Rekomendacja: **później**, razem z krokiem 2 planu Connections dla
   Atlassiana.
4. **Kto zakłada aplikacje GitHub dla klienta:** jedna publiczna aplikacja na produkt, prowadzona przez nas (klient
   tylko instaluje), albo każda organizacja zakłada własne z manifestu. Rekomendacja: **publiczna aplikacja na
   produkt** dla instalacji, którą prowadzimy (di-deploy); manifest dla klienta, który hostuje suitę sam.
5. **Kiedy założyć aplikację DI Decision na GitHubie:** teraz, z sprintdeck jako pierwszym repozytorium produktu, albo
   dopiero gdy pierwszy produkt będzie uruchamiał fazy z DI Decision na produkcji. Bez repozytorium produktu aplikacja
   nie ma czego uruchamiać, a jej klucz byłby sekretem bez użytku. Rekomendacja: **później**. **Decyzja 2026-12-11:
   odłożone do pierwszego repozytorium produktu**; wtedy aplikacja powstaje razem z `PDI_DISPATCH_REPO` (krok 1, stan).

## 7. Źródła (sprawdzone 2026-12-11)

- Tokeny instalacji, ważność godzina, zawężanie `repositories`/`repository_ids`/`permissions`:
  [Generating an installation access token for a GitHub App](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app),
  [REST: Create an installation access token for an app](https://docs.github.com/en/rest/apps/apps#create-an-installation-access-token-for-an-app).
- Klucze prywatne aplikacji: [Managing private keys for GitHub Apps](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/managing-private-keys-for-github-apps).
- Pamięć tokenów i minimalne uprawnienia: [Best practices for creating a GitHub App](https://docs.github.com/en/apps/creating-github-apps/about-creating-github-apps/best-practices-for-creating-a-github-app).
- Adresy powrotu logowania (do 10): [About the user authorization callback URL](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/about-the-user-authorization-callback-url).
- Jeden adres webhooka na aplikację: formularz rejestracji aplikacji GitHub (pole „Webhook URL”); wniosek z formularza,
  nie zdanie z dokumentacji.
