# Instrukcja użytkownika DI Suite

Instrukcja dla osób, które pracują w Delivery Intelligence Suite (DI Suite): co suita daje, z jakich produktów się
składa i jak przejść każdy proces od początku do końca. Opisuje to, co widzi użytkownik, a nie to, jak działa kod.
Szczegóły techniczne są w README każdego produktu i w planach w `docs/`.

Stan opisu: 2026-11-26, wydanie suity 2026.11 (`dbqm45/di-contract`, `suite.yaml`); rozdział o incydentach i miary
incydentów dopisane 2026-12-20 (AN2), rozdział o przeglądzie przebiegów 2026-12-22 (AN9, brakujące pytania 2026-12-29:
AN10), rozdział o Sprintdecku z organizacjami 2026-12-23, przestrzeń Slacka firmy w rozdziale o Slacku 2026-12-23,
organizacje w rozdziale o flagach 2026-12-24 (DI Release Control 0.7.18), wyszukiwanie decyzji w rozdziale o zmianie z
agentem 2026-12-30 (AN11), wyniki testów przy bramce i test regresji po incydencie 2026-12-31 (DV8). Nazwy przycisków i stron są przepisane z kodu produktów. Interfejsy są po angielsku, a
konsola pdi częściowo po polsku, więc etykiety podaję tak, jak je widać na ekranie. Miejsca, których nie sprawdzono w
kodzie, są oznaczone „(nie sprawdzono)”.

## Spis treści

1. [Co daje DI Suite](#co-daje-di-suite)
2. [Logowanie i dostęp](#logowanie-i-dostęp)
3. [Administracja organizacji](#administracja-organizacji)
4. [Cała ścieżka: od problemu do oceny skutku](#cała-ścieżka-od-problemu-do-oceny-skutku)
5. [Jak zgłosić problem albo pomysł](#jak-zgłosić-problem-albo-pomysł)
6. [Jak przyjąć albo odrzucić zgłoszenie (triaż)](#jak-przyjąć-albo-odrzucić-zgłoszenie-triaż)
7. [Jak prowadzić zmianę z agentem](#jak-prowadzić-zmianę-z-agentem)
8. [Jak sprawdzić gotowość historyjki](#jak-sprawdzić-gotowość-historyjki)
9. [Jak podjąć decyzję na bramce](#jak-podjąć-decyzję-na-bramce)
    - [Alert strażnika założeń](#alert-strażnika-założeń)
10. [Jak przedyskutować sprawę z zespołem](#jak-przedyskutować-sprawę-z-zespołem)
    - [Jak eskalować sprawę poza zespół](#jak-eskalować-sprawę-poza-zespół)
11. [Jak śledzić wdrożenia i status wydania](#jak-śledzić-wdrożenia-i-status-wydania)
12. [Jak zarządzać flagami funkcji](#jak-zarządzać-flagami-funkcji)
13. [Jak ocenić skutek wydania i pilnować metryk](#jak-ocenić-skutek-wydania-i-pilnować-metryk)
14. [Jak obsłużyć incydent](#jak-obsłużyć-incydent)
15. [Jak przejrzeć przebiegi, które poszły źle](#jak-przejrzeć-przebiegi-które-poszły-źle)
16. [Jak zobaczyć, co się dzieje](#jak-zobaczyć-co-się-dzieje)
17. [Rejestr decyzji](#rejestr-decyzji)
18. [Praca z agentem Claude (MCP)](#praca-z-agentem-claude-mcp)
19. [Slack](#slack)
20. [Sprintdeck](#sprintdeck)
21. [Cała suita na jednym komputerze](#cała-suita-na-jednym-komputerze)
22. [Słowniczek](#słowniczek)

## Co daje DI Suite

DI Suite prowadzi zmianę w produkcie od problemu zgłoszonego przez człowieka do sprawdzenia, czy wydanie coś
poprawiło. Agenci AI wykonują pracę: piszą intencję, wymagania, plan, kod i PR. Ludzie podejmują decyzje na
bramkach. Każda decyzja jest zapisana z uzasadnieniem i śladem, skąd przyszła. Suita odpowiada na pytania:
- co czeka na moją decyzję i do kiedy;
- czy historyjka jest gotowa do realizacji i czego w niej brakuje;
- gdzie jest kod tej zmiany i czy funkcja jest już widoczna dla użytkowników na PROD;
- dlaczego coś postanowiliśmy, kto i kiedy;
- czy wydanie dało efekt, który obiecywała intencja.

| Produkt | Repozytorium | Co daje | Gdzie |
| --- | --- | --- | --- |
| **DI Decision** (pdi) | `dbqm45/pdi` | skrzynka decyzji i bramek, rejestr decyzji, zgłoszenia, ocena skutku, prognoza, tablice postępu, pytanie zespołu i agenda dyskusji | konsola w przeglądarce, lokalnie `http://127.0.0.1:8788/` |
| **DI Agent Factory** (tf) | `dbqm45/tf` | agenci Claude Code, którzy przeprowadzają zmianę przez fazy i zadania aż do PR | Claude Code w repozytorium produktu |
| **DI Definition** | `dbqm45/ci_for_sdlc` | gotowość historyjek i epików w ośmiu wymiarach, ustalenia z dowodami, drift po zatwierdzeniu; w interfejsie marka „Quorum” | przeglądarka, lokalnie `http://localhost:4317` |
| **DI Release** (ShipScope) | `dbqm45/evdt-service-shipscope` | wdrożenia, flagi i zadania Jiry w jednym widoku: co jest na którym środowisku i czy jest widoczne dla użytkowników | przeglądarka, lokalnie `http://localhost:3000/` |
| **DI Release Control** (ShipScope Flags) | `dbqm45/evdt-shipscope-flags` | zarządzanie flagami funkcji w środowiskach test → qa → prod, z kolejnością i zależnościami | przeglądarka, lokalnie `http://localhost:5173` |
| **DI Channels** | `dbqm45/di-channels` | Slack: pytanie do historyjki z wiadomości, prywatne „czeka na Twoją decyzję” | Slack |
| **DI Identity** | `dbqm45/di-identity` | jedno logowanie do wszystkich produktów, organizacje, role, agenci; konsola administratora | logowanie suity; konsola `http://127.0.0.1:3200/admin` |

Produkty wymieniają zdarzenia według wspólnego kontraktu (`dbqm45/di-contract`): tf i DI Definition proszą pdi o
decyzję na bramce, pdi odsyła decyzję, a DI Release zgłasza zmianę etapu flagi i wydanie.

## Logowanie i dostęp

Wszystkie produkty logują przez **DI Identity** (Keycloak, realm `suite`). Nie ma osobnych haseł w produktach ani
samodzielnej rejestracji: do suity wchodzi tylko osoba dodana do organizacji.

Jak się zalogować:
1. Otwórz produkt i wybierz logowanie przez suitę (w DI Release i DI Definition przycisk „Log in with the suite”
   albo strona wyboru; konsola pdi przekierowuje od razu).
2. Keycloak pyta najpierw o nazwę użytkownika albo adres e-mail.
3. Jeśli Twoja organizacja ma własnego dostawcę tożsamości, a adres jest w jej domenie, trafisz do niego. W
   przeciwnym razie logujesz się przez Google.
4. Po zalogowaniu wracasz do produktu. Dostęp zależy od roli w tym produkcie.

Role w produktach (`keycloak/suite.json`):

| Produkt | Role |
| --- | --- |
| DI Decision | `viewer`, `editor`, `admin` |
| DI Definition | `viewer`, `editor`, `admin` |
| DI Release | `viewer`, `editor`, `admin` |
| DI Release Control | `viewer`, `editor`, `admin` |
| DI Channels | `viewer`, `admin` |
| DI Admin (konsola administratora) | `admin` |
| Sprintdeck | `member` |

Ogólnie: `viewer` czyta, `editor` zmienia i decyduje, `admin` także ustawia produkt. Szczegóły są przy każdym
procesie. Osoba bez roli w produkcie albo spoza organizacji zobaczy odmowę dostępu.

Produkty dostają tylko to, czego potrzebują: e-mail osoby trafia wyłącznie do DI Channels i konsoli administratora.
Pozostałe znają Cię po identyfikatorze i wyświetlanej nazwie.

### Kilka organizacji w DI Decision

Gdy instalacja obsługuje kilka firm, każda organizacja ma w DI Decision własne decyzje, skrzynkę, zgłoszenia,
incydenty i połączenia. Osoba z jednej organizacji nie widzi niczego z drugiej, a te same numery (`DEC-1`, `PRB-1`)
mogą istnieć w obu. Rola w DI Decision jest nadawana osobno w każdej organizacji.

- **Konsola:** pracujesz w jednej organizacji naraz. Na start jest organizacja instalacji, jeśli masz w niej rolę,
  inaczej pierwsza według nazwy. Nazwa bieżącej jest na górze menu bocznego. Masz rolę w kilku? W pasku górnym, obok
  ikony siatki, jest przycisk **Organization**: wybierz inną i strona otworzy się w niej, z Twoją rolą w tej
  organizacji. Po pierwszym wdrożeniu tej zmiany wszyscy logują się jeden raz ponownie.
- **Stara karta:** formularz otwarty przed przełączeniem nie zapisze się w innej organizacji. Zobaczysz komunikat
  „This page belongs to another organization…”; otwórz stronę ponownie.
- **Linki w wiadomościach** (Slack, powiadomienia) mają na końcu `?org=<nazwa>`. Jeśli link jest z innej Twojej
  organizacji, konsola pokaże przycisk **Switch to <nazwa>**; link z organizacji, w której nie masz roli, prowadzi
  do „No such page”.
- **Narzędzia z MCP (Claude Code, Cursor …):** token z rolą w jednej organizacji działa od razu. Gdy masz rolę w kilku,
  narzędzie musi zalogować się dla jednej. Strona **Connect** w konsoli pokazuje gotową konfigurację dla organizacji
  bieżącej (w Claude Code `claude mcp add-json pdi '{… "oauth": {"scopes": "openid organization:<nazwa>"}}'`).
  Bez tego pdi odmówi z instrukcją zamiast zgadywać, w której firmie zapisać.
- **Tokeny osobiste** działają tylko w organizacji, w której je wydano (strona Connect tej organizacji).

## Administracja organizacji

Dla administratora organizacji (rola `di-admin:admin`). Konsola: `http://127.0.0.1:3200/admin`, adres strony
`/admin/o/<organizacja>/<strona>`. Lokalnie i przez tunel; z hostingiem dostanie osobną domenę.

| Strona | Co na niej zrobisz |
| --- | --- |
| **People** | lista osób organizacji z rolami; **Add a person by e-mail** (osoba musi się raz zalogować); **Grant** i odebranie roli w produkcie; usunięcie osoby |
| **Invitations** | **Create an invitation link**: wybierasz role, konsola pokazuje link raz; link działa raz i przez 7 dni; otwarte zaproszenie można odwołać |
| **Agents** | agenci organizacji z właścicielem, celem i datą przeglądu; wyłączenie i włączenie agenta; wyłącznik wszystkich agentów organizacji; sekcja **Permissions**: co każdy agent może robić w każdym systemie (niżej) |
| **Sign-in** | własny dostawca tożsamości organizacji, OpenID Connect (wystawca, identyfikator i sekret klienta) albo SAML 2.0 (adres metadanych), oraz domena; **Save** |
| **Channels** | **Connect Slack**: przestrzeń Slacka firmy dla DI Channels; zasady powiadomień (godziny ciszy, zatwierdzający zapasowy, obserwowane kanały, propozycje); rozdział [Slack](#slack) |
| **Change log** | kto, co i kiedy zmienił (When, Who, What, About) |

### Jak zaprosić osobę

1. **Invitations** → wybierz role w produktach → **Create an invitation link**.
2. Skopiuj link od razu, bo konsola pokaże go tylko raz. Wyślij go sam: poczty jeszcze nie ma.
3. Osoba otwiera link i loguje się przez suitę. Trafia do organizacji i dostaje role z zaproszenia. Widzi stronę
   „You joined <organizacja>”.
4. W **Change log** pojawiają się utworzenie i przyjęcie zaproszenia.

### Jak podłączyć logowanie organizacji

Organizacja ma jednego dostawcę: OpenID Connect albo SAML 2.0. Zapisanie drugiego rodzaju zastępuje poprzedniego.

**OpenID Connect:**

1. **Sign-in** → podaj wystawcę (https), identyfikator i sekret klienta u swojego dostawcy, wybierz domenę → **Save**.
2. Od tej chwili osoby z tej domeny przy logowaniu trafiają do Waszego dostawcy. Przy pierwszym logowaniu powstaje
   nowe konto członka organizacji; konta, które już istnieją (np. z Google), logują się po staremu.
3. Role nadajesz dalej w konsoli, nie u dostawcy. Sekret zostaje w Keycloaku i nie jest nigdzie pokazywany.

**SAML 2.0** (np. AD FS, Entra ID, Okta):

1. U swojego dostawcy dodaj suitę jako usługodawcę z jej metadanych. Adres metadanych pokazuje strona **Sign-in**
   (`…/broker/org-<organizacja>/endpoint/descriptor`); odpowiedź idzie przez HTTP-POST na adres `…/endpoint`.
   Ustaw trwały identyfikator (NameID `persistent`) i podpisuj asercje. Jeśli możesz, wysyłaj e-mail, imię i
   nazwisko (atrybuty X.500 albo roszczenia Microsoftu); inaczej osoba poda je raz przy pierwszym logowaniu.
2. **Sign-in** → w części **SAML 2.0 provider** podaj adres metadanych swojego dostawcy (https), wybierz domenę →
   **Save**. Metadane bez certyfikatu podpisu są odrzucane.
3. Dalej jak przy OpenID Connect: nowe konto członka organizacji przy pierwszym logowaniu, role z konsoli.

### Agenci

Agent to osobny podmiot z właścicielem (osobą), celem i datą przeglądu (90 dni). Nigdy nie dostaje roli `admin`.
Agenta zakłada się poleceniem (`npm run identity -- agent create …`), a w konsoli się go wyłącza. Wyłącznik
organizacji zatrzymuje wszystkich agentów naraz.

Bez konsoli to samo robią polecenia w repo di-identity:

```bash
npm run identity -- role grant di-decision:editor <osoba>
```

Pozostałe: `org create`, `org add-member`, `role revoke`, `agent create`, `agent list`, `agent disable`,
`agent enable`, `agent disable-all` (README di-identity, „Polecenia”).

### Uprawnienia agentów

Sekcja **Permissions** na stronie **Agents** to macierz: wiersz to agent (nazwa, którą ma w dzienniku agentów, np.
`kuba-backend`), kolumna to system (`repo`, `github`, `jira`, `slack`, aplikacje suity, nazwa serwera MCP, `prod`
dla poleceń przeciw produkcji), a komórka to poziom:

| Poziom | Co agent może |
| --- | --- |
| `none` | nic w tym systemie, nawet czytać |
| `read` | tylko czytać |
| `propose` | przygotować zmianę do decyzji człowieka: edycja plików, gałąź, pull request, szkic |
| `execute` | zmienić coś bez dalszej zgody: polecenie w powłoce, scalenie, wdrożenie, zapis w systemie |

Wiersz `*` obowiązuje każdego agenta, który nie ma własnego wiersza, i każdy system, którego jego wiersz nie wymienia.
Gdy i tam nie ma wpisu, agent ma `read`. Organizacja bez macierzy działa jak dotąd, według zasad w repozytoriach.

Jak ustawić (rola admin organizacji):
1. Otwórz **Agents** i zejdź do **Permissions**.
2. Dodaj wiersz agenta albo wiersz `*`, a w razie potrzeby kolumnę („other system”). W komórce wybierz poziom albo
   „—” (brak wpisu).
3. Zapisz. Konsola wymienia nad tabelą każdą komórkę `execute`, bo tam agent działa bez niczyjej zgody. Zmiana trafia
   do **Change log**.

Polecenie w powłoce to zawsze `execute` w `repo`, nawet uruchomienie testów. Agent z `repo: propose` zmieni więc
pliki, ale nie uruchomi żadnego polecenia; agentom, którzy piszą kod, daj `repo: execute`.

Gdzie to działa:
- **Fabryka (tf):** `tf permissions pull` (i każde `tf update` po `tf login`) zapisuje kopię macierzy w projekcie,
  `tf permissions show` ją pokazuje. Hook trybu mode-pdi zatrzymuje działanie powyżej poziomu i mówi, który wiersz
  na to nie pozwala. Macierz tylko zaostrza: pytania o zgodę z repozytorium zostają nawet przy `execute`. Zmiana
  w Admin Console działa w projekcie po kolejnym `tf permissions pull` albo `tf update`.
- **DI Decision:** zakładka **Agent log** strony **AI inventory** oznacza działania powyżej poziomu (niżej,
  „Inwentarz AI”).

## Cała ścieżka: od problemu do oceny skutku

Tak wygląda jedna zmiana w suicie. Każdy krok ma osobny rozdział niżej.

1. **Zgłoszenie.** Ktoś zgłasza problem albo pomysł (PRB-n) w formularzu albo przez agenta.
2. **Triaż.** Decydent na stronie Problem reports w DI Decision przyjmuje zgłoszenie (powstaje zmiana CHG-n) albo je odrzuca z
   powodem.
3. **Intencja → B1.** Agent tf pisze `intent.md`: problem, opcje z kosztem, wybór, metryka sukcesu. pdi dostaje
   prośbę o bramkę B1 (kierunek).
4. **Wymagania → B2.** Agent pisze wymagania; DI Definition sprawdza gotowość. Bramka B2.
5. **Plan → B3.** Agent dzieli zmianę na cięcia TSK-n i linie wydania R1…Rn (`plan.md`, `release.yaml`). Bramka B3
   (plan i cele), przy niej prognoza czasu.
6. **Design** (gdy potrzebny) → `design-review`, potem **approve-for-implementation**.
7. **Budowa.** Agent przechodzi cięcia: test, kod, commit, PR. Człowiek scala PR.
8. **Wdrożenie.** Pipeline wdraża na test, qa, prod; DI Release pokazuje, co jest gdzie i czy funkcja jest
   widoczna (flagi).
9. **Wydanie.** B4 (gotowość do wydania) i B5 (autoryzacja wydania na PROD). Dziś tf o nie nie prosi, więc
   decydent wpisuje je w Skrzynce sam. Potem flaga przechodzi etapy na PROD; każdy etap na PROD to bramka w pdi.
10. **Ocena skutku.** Po wydaniu linii R1 (MVP) pdi otwiera ocenę: decydent ustala `met`, `not_met` albo `unknown`.
    Zgłaszający dostaje powiadomienia po triażu, wydaniu i ocenie.

W każdej chwili, gdy sprawa jest sporna, decydent może zapytać zespół i przenieść ją na spotkanie (rozdział 10).

Bramka nigdy nie zatwierdza się sama. Każda ma termin (rozdział 9); po przekroczeniu suita przypomina, a potem
wstrzymuje zmianę.

## Jak zgłosić problem albo pomysł

Dla każdego, kto widzi problem: użytkownika, wsparcia, członka zespołu.

Sposoby:
- **Formularz w przeglądarce** `/problems/new?t=<token>` w konsoli pdi (gdy administrator ustawił `PDI_FORM_TOKEN`;
  `uv run sdlc open` otwiera go razem z konsolą). Wpisujesz: kto ma problem, czego nie może zrobić, jaki jest
  skutek.
- **Przez agenta Claude** z serwerem MCP pdi: poproś o zapisanie zgłoszenia (narzędzie `record_problem`, rodzaj
  `problem` albo `idea`).
- **Automatycznie:** gdy metryka PROD wyjdzie poza pasmo kontrolne, tf zgłasza problem sam (rozdział 13).

Co dalej: zgłoszenie dostaje numer PRB-n i trafia do triażu. Agent może dopytać (do 5 pytań, status `clarifying`) i
poszukać podobnych zgłoszeń. Zgłaszający dostaje powiadomienie po triażu, po wydaniu i po ocenie skutku.

## Jak przyjąć albo odrzucić zgłoszenie (triaż)

Dla decydenta (`editor` albo `admin` w DI Decision).

1. Konsola pdi → **Problem reports** → sekcja **Reports to triage** (statusy `new`, `clarifying`,
   `ready_for_triage`).
2. Przeczytaj zgłoszenie. Agent tf może dać rekomendację, ale decydujesz Ty.
3. Wybierz:
   - **accept (open a CHG)**: powstaje zmiana CHG-n i rusza faza intencji;
   - **reject** z powodem z listy: out of strategy, works as designed, cost out of proportion, already exists,
     out of scope (recorded), no code, other reason. Przy „no code” podaj rodzaj (configuration, process change,
     existing feature) i opis.
4. Zgłaszający dostaje powiadomienie.

Na tej samej karcie są też **park** (wpisz warunek powrotu, np. „3 nowe zgłoszenia”) i **duplicate** (wpisz
oryginał, np. PRB-1). Triaż robisz tylko Ty, w konsoli — agent go nie wykona. Zgłoszenia odłożone ponad 90
dni wracają w sekcji **Stale reports**: **close** albo **validate again**.

## Jak prowadzić zmianę z agentem

Dla osoby, która pracuje w repozytorium produktu z Claude Code i DI Agent Factory (tf).

### Instalacja (raz)

1. Zainstaluj `tf` na komputerze (instrukcja w `dbqm45/tf`, `docs/setup.md`; Python 3.9+ i git).
2. W repozytorium produktu:

```bash
tf install
```

```bash
tf add mode-pdi
```

```bash
tf init --yes
```

`tf init` rozpoznaje polecenia, stos i wzorcowe pliki repozytorium i zapisuje to w `.claude/`; strony standardów
i uwagi z review PR czyta potem `/tf-init` w sesji Claude Code. `tf doctor` pokazuje stan instalacji, `tf update`
aktualizuje. Tryb `mode-pdi` łączy tf z suitą: zmiany mają dziennik w `docs/project/changes/CHG-n/`, a bramki
zatwierdza człowiek w pdi.

### Fazy zmiany

Zmiana CHG-n przechodzi fazy; po każdej agent prosi pdi o bramkę i czeka:

| Faza | Agent (persona) | Wynik | Bramka |
| --- | --- | --- | --- |
| intent | maja | `intent.md`: problem, opcje z kosztem, wybór, metryki, poza zakresem | B1 |
| requirements | ewa | wymagania | B2 |
| architecture | tomasz | `plan.md` (cięcia TSK-n) i `release.yaml` (linie R1…Rn, flagi) | B3 |
| design | natalia | projekt | `design-review` |
| delivery | `tf-task` | kod cięć, PR | bez bramki fazy |

Prośba o bramkę niesie podsumowanie, ścieżkę artefaktu, link do PR, pytania z sekcji `## Gate questions` i ocenę
ryzyka. Po Twojej decyzji w pdi workflow w repozytorium zapisuje ją w `decisions.md` i uruchamia następną fazę. PR
fazy scala człowiek, zanim ruszy kolejna. Jeśli ktoś zmieni artefakt po zatwierdzeniu, następna faza się nie
uruchomi.

### Zadanie (cięcie)

W Claude Code:
- `/tf-task TSK-n` (albo tekst zadania): kryteria akceptacji, specyfikacja, plan kawałków, dla każdego kawałka test,
  kod i commit, przegląd zakresu, na końcu PR z dowodami i raport kosztu;
- `/tf-task … --plan` kończy na planie, `--auto --budget <USD>` pracuje bez zatrzymań w limicie kosztu;
- `/tf <tekst>` to jednorazowe polecenie bez pętli, `/tf-design <temat>` to projekt.

Z `--comments` agent bierze też rozstrzygnięcia z komentarzy zgłoszenia: najpierw przyjęte w DI Definition (patrz
[Ustalenia z komentarzy](#ustalenia-z-komentarzy-from-comments)), a bez DI Definition czyta komentarze sam i każdą
pozycję podaje z numerem komentarza, autorem, datą i cytatem.

Commity kawałka mają stopkę `Change: TSK-n`, a kawałek za flagą także `Flag: <klucz>`. Dzięki temu DI Release łączy
wdrożenie z zadaniem i flagą. tf nie scala, nie wdraża i nie cofa wdrożenia: to robi człowiek albo pipeline.

### Decyzja w rozmowie

Gdy w rozmowie z agentem coś ustalicie, agent pokazuje szkic decyzji. Po Twojej zgodzie zapisuje ją w
`decisions.md` i w rejestrze pdi.

Zanim agent zaplanuje zmianę, szuka wcześniejszych decyzji w rejestrze (narzędzie `find_decisions`). Wyszukiwarka
dopasowuje słowa, nie znaczenie, ale zna inne formy słów („progu” znajdzie „próg”) i odpowiedniki po polsku
i angielsku („threshold” znajdzie „próg”), a obowiązującą decyzję pokazuje przed tą, którą zastąpiła. Jeśli agent nie
znalazł decyzji, o której wiesz, zapisz jego pytanie i numer decyzji w notatce przeglądu przebiegów albo zgłoś je
zespołowi pdi: trafia wtedy do zestawu pytań wzorcowych (`eval/an11-wyszukiwanie/pytania.yaml`), który pilnuje, żeby
kolejna zmiana wyszukiwarki tego nie zepsuła.

## Jak sprawdzić gotowość historyjki

Dla Product Ownera, analityka i zespołu. Produkt: **DI Definition** (interfejs „Quorum”, lokalnie
`http://localhost:4317`, `docker compose up -d --build` w repo ci_for_sdlc).

DI Definition czyta Jirę, Confluence i Figmę i mówi, czy historyjka albo epik jest gotowy do realizacji. Kodu nie
analizuje.

### Osiem wymiarów gotowości

Requirements, Design, Documentation, Architecture, User Journeys, Error Handling, Dependencies oraz Release plan (ten
ostatni tylko dla epików i feature). Wynik: `ready`, `not_ready` albo `needs_attention`. Ustalenie krytyczne
ustawia status niezależnie od średniej. Epik jest tak gotowy jak jego historyjki.

Rodzaje ustaleń: **Gap**, **Conflict**, **Ambiguity**, **Outdated**, **Missing coverage**, **Drift**. Ważność:
critical, warning, info.

### Krok po kroku

1. Zaloguj się: **Log in with the suite** albo **Log in with Atlassian**.
2. **Project health** → **Analyze now**: analiza wszystkich elementów.
3. **Backlog** → wybierz historyjkę. Widzisz gotowość, zakładkę **Acceptance criteria** i ustalenia.
4. Przy ustaleniu:
   - **WHY? — N sources**: dowody z cytatami ze źródeł;
   - odpowiedz na pytanie ustalenia i kliknij **Record decision**;
   - gdy wolno: **Accept risk** albo **Not applicable**;
   - ustalenie od AI potwierdź przyciskiem **Confirm AI finding**, zanim zacznie się liczyć.
5. Gdy odpowiedź znalazła się w źródle, DI Definition proponuje zamknięcie: **Accept**, **Edit** albo **Reject**.
   Zamknięte ma znacznik **Auto-closed**; decyzja trafia też do rejestru pdi.
6. **Challenge this feature (N)**: przegląd „adwokata diabła” przed zatwierdzeniem.
7. Gdy wszystko jest gotowe: **Approve for implementation**. Przy `not_ready` jest tylko **Force approve…** z
   obowiązkowym powodem, zapisanym w audycie.
8. Zatwierdzenie zamraża stan. Gdy ktoś później zmieni historyjkę w źródle, pojawia się **DRIFT DETECTED**:
   **Re-approve after review** albo **Withdraw approval**.
9. Dla historyjki zmiany CHG-n gotowość idzie do pdi sama (`readiness.changed`). Przycisk **Ask pdi to approve
   CHG-n** prosi pdi o bramkę, gdy chcesz decyzji mimo braków.

Pytania od ludzi (np. ze Slacka) mają znacznik **Not accepted yet**. Liczą się do gotowości dopiero po **Accept for
refinement** przez Product Ownera.

### Ustalenia z komentarzy (From comments)

W komentarzach zgłoszenia ludzie zapisują rozstrzygnięcia: „odrzuciliśmy wariant ze skanowaniem karty”, „karty
firmowe dopiero w R2”. DI Definition zbiera je w sekcji **From comments** na ekranie historyjki, żeby agent fabryki
nie zbudował odrzuconego wariantu.

1. Admin przestrzeni włącza raz **Settings → Jira → Read the stories' comments** (potrzebny model AI; odczyt
   liczy się do limitu AI). Od tej chwili przy każdej synchronizacji z Jirą DI Definition czyta komentarze
   historyjek i błędów, które się zmieniły. Boty, „+1”, zmiany statusu, cytaty i podpisy odsiewa regułami, bez modelu.
2. Model proponuje pozycje trzech rodzajów: **Rejected option** (odrzucony wariant), **Not in this story** (czego ta
   historyjka nie robi) i **Decision** (ustalenie, jak to zrobić). Każda ma dosłowny cytat, numer komentarza, autora
   i datę. Propozycja z cytatem, którego nie ma w komentarzu, w ogóle się nie pokazuje.
3. Przy każdej propozycji kliknij **Accept** albo **Strike** (rola `editor` albo `admin`; w DI Definition to Member
   i wyżej). Skreślona nie wróci przy następnym odczycie. **Undo** cofa decyzję. Każda zmiana trafia do **Audit log**.
4. Do fabryki idą tylko pozycje przyjęte. Agent pobiera je poleceniem `intake.py definition <KLUCZ>` (pod
   `/tf-task <KLUCZ> --comments`, gdy w środowisku jest `TF_DEFINITION_URL`, a osoba zalogowała się przez `tf login`)
   i wpisuje do specyfikacji z odnośnikiem `[DI Definition, comment #N, …]`. W Checkpoincie planu widzisz je osobno
   jako „Accepted in DI Definition”.

Komentarz nigdy nie zmienia kryteriów akceptacji. Gdy w komentarzu jest nowe wymaganie, dopisz je do historyjki
w Jirze albo zadaj pytanie. Żeby wycofać przyjętą pozycję, kliknij **Undo** w DI Definition; fabryka przy następnym
pobraniu zatrzyma specyfikację, dopóki pozycja nie zniknie też z `spec.md`. Bez włączonego przełącznika sekcji nie ma,
a agent czyta komentarze sam, jak dotąd.

Pozostałe ekrany: **Decisions** (decyzje), **Drift** (zmiany po zatwierdzeniu), **Impact analysis** (wpływ zmiany),
**Settings** (**Test connections**, **Save & re-analyze**, reguły w Policy), **Audit log**. Bramkę w CI daje
`npm run analyze -- --fail-on critical`.

## Jak podjąć decyzję na bramce

Dla decydenta (`editor` albo `admin` w DI Decision). Konsola pdi, lokalnie `http://127.0.0.1:8788/`.

### Skąd biorą się sprawy w Skrzynce

| Rodzaj | Skąd | Przyciski |
| --- | --- | --- |
| `gate` (bramka B1–B5, `design-review`, `approve-for-implementation`) | tf, DI Definition | **approve**, **changes requested**, **reject** |
| `gate` etapu flagi na PROD | DI Release (`release.stage_changed`) | jak wyżej |
| `impact_review` (ocena skutku) | DI Release po wydaniu R1 | **met**, **not met**, **unknown** |
| `problem` (zgłoszenie, przekroczona metryka) | formularz, agent, tf | triaż (rozdział 6) |
| `autonomy` (zmiana poziomu autonomii) | agent (`propose_autonomy_changes`) | decyzja człowieka |
| `pr_ready` (PR gotowy do przeglądu) | pętla PR agenta | odpowiedź w PR |
| `basis_invalidated` (podstawa decyzji może już nie stać) | strażnik założeń | **assumption holds**, **reconsider** i ocena trafności |

### Krok po kroku

1. Zaloguj się do konsoli i wejdź w **Gate inbox**. Karta pokazuje identyfikator, pas, rodzaj, opis, doradczą ocenę
   ryzyka (low/medium/high, nie zmienia bramki) i pytania z prośby.
2. Kliknij identyfikator, żeby zobaczyć **Change trace**: kroki, decyzje, pliki zmiany (`intent.md`, `plan.md`,
   `release.yaml`…), diff i postęp.
3. Wpisz **Decision statement** (do 800 znaków) i **Rationale** (do 2000 znaków). Oba pola są wymagane.
4. Kliknij wynik. Konsola pokaże numer decyzji DEC-n z linkiem do śladu.
5. Decyzja wraca do produktu, który prosił (`gate.decided`), i rusza następna faza.

Tę samą decyzję podejmiesz na **stronie bramki**: kliknij tytuł karty w skrzynce, przycisk **Decide** na tablicy
Now, „waiting for you” na karcie zmiany albo link z powiadomienia. Strona pokazuje jedną sprawę: wybór decyzji jako
karty (np. **Approve**, **Ask for changes**, **Reject**; żadna nie jest zaznaczona z góry), pytania z prośby,
**Decision statement** i **Rationale**, kto decyduje (**Decides**) i termin (**Due**), dowody (**Evidence**: ryzyko,
właściciele usług, testy, pliki zmiany), a z boku prośbę i dotychczasowy koszt agentów. Zapisujesz jednym czarnym
przyciskiem **Record decision**; **Cancel** wraca do skrzynki. Sprawa już zamknięta pokazuje wynik i numer decyzji.

Zabezpieczenia: jeśli ktoś zdecydował wcześniej albo strona jest nieaktualna, dostaniesz odmowę i trzeba odświeżyć.
Jeśli artefakt zmienił się po prośbie, zatwierdzenie zostanie odrzucone.

Gdy nie jesteś pewien, zapytaj zespół przed decyzją (rozdział 10).

### Wyniki testów przy bramce

Gdy projekt wysyła wyniki testów z DI Quality (polecenie `qa`), pod **Evidence** na stronie bramki, na karcie
w skrzynce i na śladzie zmiany (sekcja **Tests (DI Quality)**) jest najnowszy wynik dla każdego commita: wynik, liczby,
commit (z uwagą, czy to commit artefaktu bramki), środowisko, atrapy zamiast zależności i do kilku nieudanych testów.
Wynik jest dowodem do przeczytania: nie zatwierdza i nie blokuje bramki.

- **Known flaky** przy nieudanym teście znaczy, że DI Quality widziała już wcześniej, jak ten sam test na jednym
  commicie w jednym środowisku raz przechodził, a raz padał. Liczby mówią wtedy np. „2 failed, 1 of them known
  flaky”. Porażka może być prawdziwa: przeczytaj komunikat, a historię testu zobaczysz pod odnośnikiem
  **history in DI Quality** (strona przypadku). Brak znacznika nie znaczy, że test jest stabilny.
- Listę niestabilnych testów, testów zawsze przerwanych i powtórzeń projektu pokazuje DI Quality na stronie
  **Test trust** projektu (przycisk na stronie projektu); tam zespół decyduje, co z nimi zrobić.

### Alert strażnika założeń

Strażnik założeń porównuje nowe sygnały (przekroczona metryka, nieudane testy, nowe zgłoszenie) z założeniami
nośnymi zapisanych decyzji i ich warunkami „nieaktualne, jeśli…”. Ocenia model, a pdi sprawdza, czy cytat
naprawdę jest w sygnale. Do Skrzynki trafia tylko to, co model uznał za spełniony albo prawie spełniony warunek
(poziom 2–3), najwyżej 3 sprawy na osobę w tygodniu; reszta idzie do skrótu albo logu.

1. Karta **Decision basis** pokazuje decyzję, założenie z warunkiem, sygnał z cytatem i poziomem oraz ocenę modelu
   podpisaną **Agent assessment (not a fact)** — to ocena do sprawdzenia, nie fakt.
2. Wybierz wynik:
   - **Assumption holds** — założenie nadal stoi; decyzja zostaje bez zmian;
   - **Reconsider** — decyzję trzeba rozważyć ponownie; pdi zakłada zgłoszenie „Ponownie rozważyć DEC-n”, a nową
     decyzję, która zastąpi starą, podejmujesz zwykłą drogą.
3. Oceń alert (wymagane): **Accurate**, **Inaccurate**, **Already known** albo **Irrelevant**. Bez oceny konsola nie
   zapisze decyzji. Te oceny liczą trafność strażnika; jeśli po 30 ocenach trafność spadnie poniżej 40% albo szum
   (nietrafne + bez znaczenia) przekroczy 40%, strażnik sam przestaje wysyłać sprawy do Skrzynki, dopóki ktoś nie
   przejrzy metody i nie wznowi go (`pdi-records guardian resume --reason "…"`).
4. Wpisz **Decision statement** i **Rationale** jak przy każdej decyzji i zapisz.

Kto decyduje: osoba wskazana w operating modelu dla przeglądu podstawy decyzji, a bez osobnej reguły — decydent
typu przeglądanej decyzji. Właściciele usług, których dotyczy zmiana, widzą sprawę w dziennym skrócie.

### Terminy

| Bramka | Termin |
| --- | --- |
| triaż, B1, B2, `design-review`, `approve-for-implementation`, B4 | 2 dni robocze |
| B3 (plan i cele, trudna do odwrócenia) | 5 dni roboczych |
| B5 i etap flagi na PROD | 1 dzień roboczy |
| ocena skutku, zmiana autonomii | 5 dni roboczych |

Godziny ciszy: 18:00–8:00 i weekendy. Po terminie przychodzi przypomnienie, po 2 × termin zmiana jest
wstrzymana (**paused**; agent nie zaczyna następnego cięcia), a po 4 × termin trafia do przeglądu (**needs review**). Gdy
skonfigurowano Slack, dostajesz prywatne „Waiting for your decision” z linkiem **Decide in DI Decision** (rozdział
17).

## Jak przedyskutować sprawę z zespołem

Sprawa to pozycja w skrzynce pdi, która czeka na decyzję człowieka, na przykład prośba o bramkę B2 dla zmiany CHG-1,
ocena skutku albo zgłoszony problem. Jedna osoba decyduje, ale przed decyzją może zapytać zespół. Gdy zespół się
zgadza, decyzja zajmuje jedno kliknięcie. Gdy zdania są podzielone albo ktoś chce rozmawiać, sprawa trafia na
agendę spotkania „Discuss with team”, a decyzja zapada na spotkaniu.

### Ścieżka w skrócie

1. Sprawa pojawia się w **Skrzynce** konsoli pdi.
2. Decydent klika **Ask team**, wybiera osoby i czas na odpowiedź.
3. Każda zapytana osoba odpowiada: opcja i jedno zdanie uzasadnienia. Odpowiedzi są ukryte do zamknięcia pytania.
4. Pytanie się zamyka: po terminie, po komplecie odpowiedzi albo gdy decydent je zamknie.
5. Wynik:
   - **Team agrees: X**: decydent zatwierdza gotowy szkic decyzji w Skrzynce;
   - **To discuss**: sprawa trafia na agendę **Discuss** (krok 6);
   - **Nobody answered**: decydent decyduje sam albo pyta jeszcze raz.
6. Decydent wysyła zespołowi agendę, ustala kolejność i prowadzi spotkanie.
7. Na spotkaniu decyzja zapada wprost z karty sprawy na agendzie. Zapisuje się jako decyzja ze spotkania, z listą
   zapytanych i ich odpowiedziami.

### Kto co może

Konsola pdi rozpoznaje osoby przez logowanie suity (Google albo dostawca tożsamości organizacji, nigdy hasło w pdi).
Uprawnienia daje rola w produkcie **DI Decision** (klient `di-decision`):

| Rola | Co może |
| --- | --- |
| `viewer` | czyta Skrzynkę, tablice i agendę; **odpowiada**, gdy ktoś go zapyta |
| `editor` | to samo, a także **pyta zespół, decyduje i ustala kolejność agendy** |
| `admin` | to samo co `editor` |

Rolę nadaje administrator organizacji w konsoli DI Admin (strona ról osób, lokalnie `http://127.0.0.1:3200/admin`)
albo zaproszeniem linkiem z tą rolą. Osoba bez roli w DI Decision albo spoza organizacji zobaczy po zalogowaniu
odmowę dostępu (403).

Zapytać można tylko osoby, które **choć raz zalogowały się do tej konsoli**. Konsola zapamiętuje je przy logowaniu
(identyfikator i wyświetlana nazwa, bez adresu e-mail). Zanim zapytasz kogoś nowego, poproś go o jedno zalogowanie.

### Krok 1. Zaloguj się i znajdź sprawę

1. Otwórz konsolę pdi. Lokalnie po `uv run sdlc up` jest pod `http://127.0.0.1:8788/`; adres otwiera też
   `uv run sdlc open`.
2. Konsola przekieruje Cię do logowania suity. Keycloak pyta najpierw o nazwę użytkownika albo e-mail, potem o
   hasło albo przekierowuje do dostawcy organizacji.
3. W menu wybierz **Gate inbox**. Każda karta to jedna sprawa: identyfikator, pas, rodzaj (np. `gate`), opis, ryzyko i
   formularz decyzji.

Sprawy, które dotyczą Ciebie, widać też na tablicy **Now** w części „Awaiting decision”.

### Krok 2. Zapytaj zespół (decydent: `editor` albo `admin`)

1. Na karcie sprawy rozwiń **Ask team**.
2. Zaznacz osoby, które mają doradzić; siebie nie zaznaczasz. Lista pokazuje tylko osoby, które logowały się już do
   konsoli. Jeśli nikogo na niej nie ma, zobaczysz „Ask team: nobody else has signed in to this console yet”.
3. W **Closes in** wybierz czas na odpowiedź: **4 h**, **24 h** (domyślnie) albo **3 days**.
4. Kliknij **Ask**.

Od tej chwili karta pokazuje znacznik **With team · 0/N · closes …**: ile osób odpowiedziało z ilu zapytanych i do
kiedy. Ten sam znacznik jest na tablicy **Now**.

Pamiętaj:
- **Zespół doradza, decydujesz Ty.** Możesz zdecydować w każdej chwili, także przed zamknięciem pytania albo wbrew
  zespołowi. Decyzja zamyka wtedy pytanie, a odpowiedzi, które już przyszły, zapisują się przy decyzji.
- **Odpowiedzi są ukryte dla wszystkich, także dla Ciebie**, do zamknięcia pytania. Dzięki temu nikt nie sugeruje się
  zdaniem innych. Widać tylko liczbę odpowiedzi.

### Krok 3. Odpowiedz, gdy ktoś Cię zapyta (każda rola)

1. Zaloguj się do konsoli i otwórz **Gate inbox**.
2. Na karcie sprawy zobaczysz sekcję **Asked of you**.
3. Wybierz jedną opcję. Są to możliwe wyniki sprawy, np. dla bramki `approved`, `changes_requested` albo `rejected`,
   oraz dodatkowa opcja **`talk_live`**: „ta sprawa wymaga rozmowy”.
4. W polu **One sentence: why** napisz jedno zdanie uzasadnienia (do 300 znaków). Opcja i zdanie są wymagane.
5. Kliknij **Answer**.

Odpowiedź możesz zmienić, dopóki pytanie jest otwarte: wybierz inną opcję albo popraw zdanie i kliknij **Answer**
jeszcze raz. Po zamknięciu pytania odpowiedzi już się nie przyjmuje.

Jeśli przy opcjach jest sekcja **Agent on the options**, to agent (Claude przez MCP) opisał, co się stanie przy danej
opcji: plan, koszt, testy. Agent nie głosuje; to tylko informacja dla Ciebie.

### Krok 4. Zamknięcie pytania

Pytanie zamyka się, gdy spełni się pierwszy z warunków:
- minie wybrany czas;
- odpowiedzą wszyscy zapytani;
- decydent kliknie **Close the question now**;
- decydent podejmie decyzję.

Po zamknięciu wszyscy widzą odpowiedzi: kto, jaką opcję i dlaczego. Osoba, która nie zdążyła, ma przy nazwisku „—”.

### Krok 5. Wynik

| Znacznik na karcie | Kiedy | Co dalej |
| --- | --- | --- |
| **Team agrees: X** | wszyscy, którzy odpowiedzieli, wybrali tę samą opcję X i nikt nie wybrał `talk_live` | w **Gate inbox** treść decyzji i uzasadnienie są już wypełnione z odpowiedzi zespołu; sprawdź je i kliknij przycisk opcji X |
| **To discuss** | zdania są podzielone albo ktoś wybrał `talk_live` | sprawa trafia na agendę **Discuss**; przejdź do kroku 6 |
| **Nobody answered** | nikt nie odpowiedział przed zamknięciem | zdecyduj sam albo zapytaj jeszcze raz, np. z dłuższym terminem |

Przy zgodności liczą się tylko osoby, które odpowiedziały; kto nie odpowiedział, widać na liście.

### Krok 6. Przygotuj spotkanie: agenda „Discuss”

1. W menu wybierz **Discuss**. Strona **Discuss with team** pokazuje wszystkie otwarte sprawy z wynikiem
   **To discuss**, ponumerowane.
2. Kolejność ustala konsola według tego, co sprawa blokuje. Wyżej jest sprawa, która:
   1. wstrzymuje przebieg (przebieg zatrzymany albo wymaga przeglądu);
   2. jest po terminie;
   3. trzyma zmianę na bramce (np. „CHG-1 waits at B2”);
   4. ma więcej osób chętnych do rozmowy na żywo;
   5. czeka dłużej.

   Powód miejsca jest napisany słowami pod tytułem, w linii **Why now**, np. „the run is paused; CHG-2 waits at B2;
   1 wants to talk live; waiting 1 h”.
3. Jako `editor` albo `admin` możesz zmienić kolejność przyciskami **↑** i **↓** przy tytule. Twoja kolejność się
   zapisuje i obowiązuje wszystkich. Nowe sprawy dochodzą pod spodem, w kolejności według blokad.
4. Na dole strony rozwiń **Markdown for the invitation or notes** i skopiuj tekst. To gotowa agenda: sprawy w
   kolejności, powód miejsca, opcje i odpowiedzi zespołu. Wklej ją do zaproszenia na spotkanie albo do notatki.
5. Wyślij zaproszenie osobom, które odpowiadały. Konsola nie wysyła zaproszeń sama.

Na agendzie widać też, kto zadał pytanie (**asked by**), wszystkie odpowiedzi i opisy opcji od agenta.

**Pokój w sprintdecku** (gdy administrator połączył pdi ze sprintdeckiem): przycisk **Open a room in sprintdeck** nad
agendą otwiera pokój planowania, w którym każda sprawa z agendy to jedno zadanie z talią „Risk”, a Ty prowadzisz
spotkanie. Sprintdeck poprosi o **Sign in with the suite**; potrzebna jest rola `member` w Sprintdecku w organizacji
agendy (nadaje ją administrator organizacji). Pokój należy do tej organizacji i wchodzą do niego tylko jej
członkowie z tą rolą (rozdział [Sprintdeck](#sprintdeck)). Link działa 50 minut. W pokoju zespół głosuje w ciemno i
omawia rozbieżności.

Po sesji kliknij w podsumowaniu pokoju (**Summary**) **Send results to DI Decision**. Wrócisz do pdi na stronę
**Results from sprintdeck**, która pokazuje dla każdej sprawy ocenę końcową, głosy (ile osób na którą kartę, bez
nazwisk), stan zgody, liczbę rund i notatki. **Attach to the agenda** dołącza je do kart. Na agendzie przy sprawie
pojawia się blok **From the sprintdeck room** z linkiem do pokoju. Decyzję wpisujesz potem na karcie sprawy (krok 7):
wyniki z pokoju to materiał, nie decyzja.

### Krok 7. Spotkanie i decyzja

1. Na spotkaniu otwórz stronę **Discuss** i omawiajcie sprawy od góry.
2. Gdy zespół ustali wynik sprawy, decydent wpisuje na jej karcie:
   - **Decision statement**: co postanowiono;
   - **Rationale**: uzasadnienie z rozmowy.
3. Decydent klika przycisk wyniku, np. `approved`, `changes_requested` albo `rejected`.

Decyzja zapisuje się w rejestrze decyzji pdi jako decyzja ze spotkania. Ma w sobie:
- źródło „meeting”, z adresem agendy i datą („Discuss with team, <data>: <opis sprawy>”);
- listę zapytanych (`consulted`): kto, jaką opcję wybrał i dlaczego, a przy osobach bez odpowiedzi puste pola;
- osobę, która zdecydowała (z jej logowania).

Sprawa znika z agendy i z Gate inbox. Decyzję znajdziesz w menu **Decision log**. Dalej działa tak samo jak każda decyzja
pdi, np. przepuszcza zmianę przez bramkę.

Jeśli spotkanie nie rozstrzygnie sprawy, zostaw ją na agendzie; będzie tam do decyzji.

### Agent w procesie

Agent, np. Claude Code połączony z serwerem MCP pdi, może pomóc, ale nie decyduje:
- `add_option_effects`: dopisuje przy opcjach sprawy, co się stanie (plan, koszt, testy); zapytani widzą to przy
  odpowiadaniu;
- `list_inbox`: widzi stan pytania (liczby odpowiedzi, termin), ale nie widzi odpowiedzi przed zamknięciem;
- `discussion_agenda`: czyta agendę, np. żeby przygotować podsumowanie przed spotkaniem.

Agent nie odpowiada na pytanie zespołu, nie zamyka go i nie decyduje. To zawsze robi człowiek.

### Ograniczenia dziś

- Konsola działa lokalnie, na `127.0.0.1`. Zespół z różnych komputerów będzie mógł z niej korzystać dopiero z konsolą
  jako usługą. Do prób lokalnych zaloguj każdą osobę w osobnym profilu przeglądarki albo oknie prywatnym, bo sesja
  jest w ciasteczku.
- **Ask team** i odpowiadanie działają tylko z logowaniem przez suitę. W trybie z tokenem w adresie (bez suity) nie
  ma prawdziwych osób, więc nie ma też pytania do zespołu, a agenda zostaje pusta.
- Konsola nie wysyła powiadomień o pytaniu ani zaproszeń. Daj znać zapytanym sam, np. na czacie zespołu.
- Na agendzie są tylko sprawy ze Skrzynki pdi. Sprawy z historyjek DI Definition i pokój planowania w sprintdecku
  dojdą osobno.

### Jak eskalować sprawę poza zespół

Gdy zespół nie może albo nie powinien rozstrzygać sam (np. sprawa dotyka bezpieczeństwa, budżetu albo innego
zespołu), decydent przekazuje decyzję o **tej jednej sprawie** komuś innemu. Inaczej niż przy „Ask team”, od tej
chwili decyduje adresat, nie Ty (decyzja OM2).

1. Na karcie sprawy w **Skrzynce** rozwiń **Escalate**.
2. Wybierz adresata z listy **To**. Są na niej osoby z rolą `editor` albo `admin` w DI Decision, które logowały się do
   konsoli. Przy decyzjach chronionych (triaż, ocena skutku, wydanie B5) tylko osoby z rolą `admin`.
3. Wpisz powód (wymagany) i, jeśli chcesz, pytanie do adresata. Kliknij **Escalate**.
4. Karta pokazuje „Escalated to <adresat> · since …”. Ty już nie możesz zdecydować; otwarte pytanie do zespołu się
   zamyka, a adresat widzi odpowiedzi.
5. Adresat dostaje wiadomość w Slacku (gdy jest skonfigurowany) i widzi na karcie „<Ty> escalated this to you” z
   powodem i pytaniem. Decyduje tak samo jak na każdej bramce: treść, uzasadnienie, przycisk wyniku.
6. Jeśli adresat uzna, że to nie jego decyzja, klika **Give it back** z notatką. Wtedy karta pokazuje „<adresat> gave
   it back: …” i decydujesz znów Ty.

Termin sprawy się nie zmienia: przypomnienia i wstrzymanie zmiany idą do adresata. Decyzja zapisuje, kto eskalował, do
kogo i dlaczego, a po oddaniu także notatkę adresata.

## Jak śledzić wdrożenia i status wydania

Produkt: **DI Release** (ShipScope), lokalnie `http://localhost:3000/`. Odpowiada na pytanie: czy funkcja jest
naprawdę widoczna dla użytkowników, czy tylko wdrożona z wyłączoną flagą. Łączy trzy sygnały: zadania z Jiry
(albo zmiany z repozytorium), wdrożenia z GitHub Deployments i stan flag w środowiskach test, qa, prod.

### Pierwsze uruchomienie (administrator przestrzeni)

1. Zaloguj się (GitHub albo suita) i na stronie `/start` załóż przestrzeń (workspace).
2. Settings → **Getting started** prowadzi przez kroki:
   1. **Install the GitHub App** (wymagany);
   2. **Choose repositories to track** (wymagany): Settings → GitHub → **Track repository** → **Track**;
   3. **First deployments arrive** (wymagany): pipeline musi tworzyć GitHub Deployments ze środowiskiem test, qa
      albo prod;
   4. **Connect Jira** (opcjonalny);
   5. **Choose Jira boards** (opcjonalny);
   6. **Send feature flags** (opcjonalny);
   7. **Invite your team** (opcjonalny): Settings → Members → **Create invitation link** (rola member albo admin,
      link raz, 7 dni).
3. Po wymaganych krokach: **Open the dashboard**.

Role w przestrzeni: **member** widzi wszystko, **admin** zmienia ustawienia. Osoba z suity dostaje je z roli w DI
Release przy każdym logowaniu: `admin` → admin, `editor` i `viewer` → member, w przestrzeniach, które admin powiązał
z organizacją suity. Admin może potem w Settings → General → Sign-in zostawić tylko logowanie przez suitę.

### Ustawienia repozytorium

Settings → GitHub → ołówek przy repozytorium:
- **GitHub environments**: które środowisko GitHub to test, qa, prod, a które pominąć (`production` → prod,
  `dev` → test, `preprod` nigdy prod);
- **Version file**: plik z wersją wdrożenia (np. `version=v1.6.0`), gdy wersja nie przychodzi w samym wdrożeniu;
- **Paths not counted as drift**: ścieżki pomijane przy porównaniu środowisk;
- **Role**: np. „Frontend (what users see)”; potrzebne do ostrzeżenia „FE on, BE off”;
- **This repository has no feature flags**, gdy repo flag nie ma;
- **Sync deployments again**: odczyt wdrożeń od nowa.

### Jira

Settings → Jira → **Connect Jira** (logowanie Atlassian, tylko odczyt) → **Use this site** → zaznacz tablice →
**Save selection** → **Sync now**. Rytm tablicy: **Auto-detect**, **Program increments (SAFe)**, **Sprints
(Scrum)**, **Releases (Fix Version)**, **Monthly flow (Kanban)**. Powiązanie zadań z flagami: **Feature flags in
Jira** (etykieta z prefiksem `flag:` albo pole).

### Flagi w DI Release

Settings → **Sources**: źródło flag ma rodzaj **build** (wartość w buildzie) albo **runtime** (przełączana na żywo),
priorytet i usługi, których dotyczy. Zalecana droga:
1. **Add source** → token pokazany raz.
2. W pipeline adapter flag (GitHub Action albo CLI z `adapters/flags`) wysyła pełny stan flag na każde środowisko.
   Zacznij od `dry-run: true`, który niczego nie wysyła. Zamiast tokenu działa też OIDC z GitHub Actions.
3. W Sources widać ostatni przyjęty i ostatni odrzucony komunikat.

**Advanced sources**: odczyt flag wprost z plików w repo (**Find flags files**, **Preview**, **Read from code**)
albo z adresu https (**Test**, sekret podpisu).

### Dashboard

| Zakładka | Co pokazuje |
| --- | --- |
| **Product view** | zadania pogrupowane w epiki, z pigułką statusu na każde środowisko; kafelki **Released to PROD**, **Deployed to PROD (hidden)**, **Partially on PROD**, **Not on PROD**; filtry i wybór PI oraz sprintu |
| **Technical view** | karty środowisk, macierz usługa × środowisko, różnice między środowiskami (**Diff to TEST/QA**), historia wdrożeń (domyślnie 90 dni), lista flag |
| **Delivery summary** | co trafiło na PROD w każdym sprincie, funkcje i poprawki osobno; **Copy as Markdown** do notatki wydania |
| **Release plan** | linie R1…Rn (R1 = MVP) z ich statusem na PROD; flagi z ekspozycją i etapami z `release.yaml` |
| **Insights** | wykresy (status per sprint i priorytet, czas Done → PROD, stare flagi, wycofania i drift); włącza admin w Settings → General → **Show Insights on the dashboard** |

Znaczenie pigułek statusu:

| Pigułka | Znaczy |
| --- | --- |
| **Not deployed** | kodu nie ma na tym środowisku |
| **Deployed (hidden)** | kod jest, ale wszystkie flagi wyłączone: użytkownicy nie widzą |
| **Released** | kod jest i wszystkie flagi włączone: użytkownicy widzą |
| **Partial** | część usług albo rollout poniżej 100% |
| **Code deployed** | kod jest, nie ma flagi, która by to potwierdziła |
| **?** przy pigułce | pewności brak: usługa bez źródła flag albo dane flag nieaktualne; szczegóły w podpowiedzi |
| czerwony obrys i ⚠ | frontend ma flagę włączoną, a backend wyłączoną („FE on, BE off”) |

Dodatkowo: wycofanie wdrożenia (rollback) i pominięte środowisko („skipped QA”) są oznaczone w historii; flaga
włączona długo po zakończeniu zadań ma notkę 🧹 (stara flaga).

Jak FAQ liczy każdą liczbę i znacznik: `FAQ.md` w repo DI Release.

### Połączenie z DI Decision

Settings → Integrations → **pdi**: adres odbiornika pdi → **Connect**. Konsola pokaże raz trzy zmienne
(`PDI_SHIPSCOPE_URL`, `PDI_SHIPSCOPE_TOKEN`, `PDI_SHIPSCOPE_SIGNING_SECRET`) do wpisania w pdi. Stany: **Not
connected**, **Waiting for pdi**, **Connected**, **Connected, with problems**, **Disconnected**. Lokalnie `sdlc up`
robi to samo. Dopiero z połączeniem działają: plan wydania z repozytorium, zdarzenia do pdi, tokeny usługi i API dla
agenta.

Inne ustawienia: **Settings activity** (dziennik zmian, admin), czas przechowywania historii wdrożeń (7–730 dni,
domyślnie 90), **Danger zone** → **Delete workspace** (po wpisaniu nazwy). Publiczna strona stanu usługi: `/status`.

## Jak zarządzać flagami funkcji

Produkt: **DI Release Control** (ShipScope Flags), lokalnie `http://localhost:5173` (albo `http://localhost:8080`
w Dockerze). Jedno miejsce z flagami i ich stanem w test → qa → prod: kto utworzył flagę, kto i kiedy ją zmienił.
Pilnuje kolejności włączania i zależności, a przed usunięciem flagi ostrzega, że funkcja mogłaby się cicho wyłączyć.

DI Release Control to osobna aplikacja. DI Release czyta stan flag ze swoich źródeł (rozdział 11); czy dziś łączy
się z DI Release Control — nie sprawdzono.

| Rola | Co może |
| --- | --- |
| Viewer | czyta |
| Editor | tworzy flagi, zmienia stan i szczegóły, usuwa flagi |
| Admin | także rejestruje serwisy i wydaje im poświadczenia, ustawia próg usuwania i powiadomienia |

Z suitą rola to `di-release-control:<rola>`, nadawana osobno w każdej organizacji. Rola jest czytana przy
logowaniu, więc jej zmiana działa po ponownym zalogowaniu (najpóźniej po 12 h).

### Organizacje

Każda organizacja suity ma w DI Release Control własne flagi, serwisy, dziennik zmian i ustawienia; żadna inna ich
nie widzi. Osoba z rolą w kilku organizacjach loguje się raz i pracuje w jednej naraz, z rolą, którą ma w tej
organizacji (np. Admin w jednej, Viewer w drugiej). Nazwa bieżącej organizacji jest na początku okruchów nad stroną
i przy roli w pasku bocznym („Admin · acme”). Inną organizację wybierasz z listy **Organization** w górnym pasku;
lista pokazuje się tylko przy co najmniej dwóch organizacjach, a po wyborze dashboard wczytuje dane i rolę tej
organizacji. Organizacja, w której nie masz roli w DI Release Control, nie jest na liście; bez roli w żadnej
logowanie kończy się odmową. Na serwerze suity organizacją domyślną jest `di`: do niej należą dane sprzed
organizacji, dostęp awaryjny i wspólny token `SDK_TOKEN`.

### Krok po kroku

1. **Sign in with SSO**.
2. Zakładka **Flags**: wyszukiwarka, widok **By flag** albo **By service**, sortowanie **Needs attention first**.
   Etapy flagi: new, in testing, live, to clean up.
3. **Create flag**: Key, Description, Type, **Requires flag (optional)** (zależność), Owner, **Review by
   (optional)**, Tags, **Assign to services**.
4. Otwórz flagę → **Environment state** → przełącznik Test, QA albo Prod. Reguły:
   - włączasz w kolejności test → qa → prod („Enable in qa first — flags promote test → qa → prod in order.”);
   - flaga zależna włącza się dopiero tam, gdzie wymagana jest włączona;
   - wyłączasz od góry: prod → qa → test.

   Zablokowany przełącznik ma kłódkę i powód. Odmowa też trafia do dziennika.
5. **Assigned services**: które serwisy czytają flagę i jak (runtime, build-time albo oba).
6. Powiadomienia o zmianach na PROD (admin): strona **Notifications** → **Webhook URL** (np. Slack) →
   **Send test message**; przy fladze **Notify about prod changes of this flag**. Każda organizacja ma własny
   webhook.
7. Usunięcie: **Removing this flag** → **Retire flag** → **Confirm — remove <klucz>**. Gdy usunięcie nie jest
   bezpieczne, przycisk jest nieaktywny, a lista mówi dlaczego („Not safe to remove yet — a feature could silently
   switch off”), np. serwis wciąż czyta flagę w czasie działania. Usunięcie nie zmienia kodu serwisów.
8. Kandydaci do usunięcia: flaga typu release włączona wszędzie dłużej niż próg (strona **Rules**, domyślnie
   30 dni; ustawia admin).
9. **Audit log**: kto, kiedy, co, na czym; przechowywany 2 lata.

### Serwisy (admin)

Zakładka **Services** → podaj **Service key** → poświadczenie pokazuje się raz. Serwis pobiera swoje flagi:
`GET /api/v1/sdk/flags?env=prod` z nagłówkiem `Authorization: Bearer <poświadczenie>` i dostaje
`{ env, flags: { klucz: true/false } }`. Rotacja zostawia stare poświadczenie ważne przez 24 h; przy wycieku
**Revoke & reissue**. Serwis należy do organizacji, w której go zarejestrowano, a jego poświadczenie czyta tylko
flagi tej organizacji; ten sam klucz serwisu może istnieć w kilku organizacjach.

Bez serwera dashboard działa w trybie demo (baner, rola do wyboru w „Viewing as”). Gdy dostawca tożsamości nie
działa, admin wchodzi przez **Emergency access** (break-glass): sesja na godzinę, każde użycie jest w dzienniku.

## Jak ocenić skutek wydania i pilnować metryk

### Ocena skutku

1. Gdy DI Release zgłosi wydanie linii R1 (MVP), pdi planuje ocenę skutku: na dzień `review_by` z decyzji o
   intencji, albo na dzień wydania plus horyzont metryki sukcesu, albo za 30 dni.
2. W terminie w **Skrzynce** pojawia się pozycja `impact_review` z danymi z DI Release.
3. Decydent wpisuje treść i uzasadnienie i klika **met**, **not met** albo **unknown**.
4. Zgłaszający dostaje powiadomienie z wynikiem.

Lokalnie zaległe oceny otwiera `uv run sdlc impact-review`.

### Pasma kontrolne metryk

tf codziennie czyta z DI Release dzienną serię PROD: wycofania, nieudane wdrożenia, medianę czasu realizacji i
liczbę wdrożeń. Punkt poza 3σ w ostatnich 7 dniach to zgłoszenie problemu (`metric.breached`) w Skrzynce pdi, do
triażu. Słabsze sygnały: 2 z 3 punktów poza 2σ to „diagnose”, 8 z rzędu po jednej stronie to tylko wpis w logu.
Włączenie: `metric_watch.py workflow install` w repozytorium z tf.

### Prognoza

Przy `approve-for-implementation` pdi liczy prognozę zmiany: liczba cięć × mediana dni na cięcie, z przedziałem
P25–P75 i powodami wątpliwości. Widać ją w stanie zmiany. Trafność prognoz: `uv run sdlc forecast` albo agent
(`forecast_report`).

## Jak obsłużyć incydent

Incydent to awaria na produkcji: coś nie działa dla użytkowników. pdi go zapisuje, prowadzi decyzję o reakcji,
liczy czas przywrócenia (MTTR) i przechowuje raport po incydencie. Niczego nie wycofuje samo: rollback robi człowiek
w DI Release, a flagę wyłącza w DI Release Control. pdi nie ma dyżurów ani telefonów i nie łączy się z PagerDuty czy
Opsgenie; incydent przychodzi z monitoringu podpisanym webhookiem albo zgłasza go człowiek lub agent.

### Ścieżka w skrócie

1. Ktoś zgłasza incydent: formularz w konsoli, monitoring albo agent.
2. Incydent sev1 albo sev2 otwiera w **Skrzynce** decyzję „Rollback czy naprawa do przodu? (INC-n)”.
3. Decydent wybiera reakcję, a człowiek ją wykonuje w DI Release albo DI Release Control.
4. `editor` albo `admin` oznacza incydent jako rozwiązany i łączy go z wdrożeniem oraz zmianą.
5. `editor` albo `admin` pisze raport po incydencie; działania z raportu stają się zgłoszeniami (PRB).

### Kto co może

| Rola | Może |
| --- | --- |
| `viewer` | widzieć incydenty i raporty, zgłosić incydent |
| `editor`, `admin` | to samo, a do tego rozwiązać incydent, ustawić powiązania, napisać raport, zgłosić działanie jako problem |
| agent (MCP) | czytać incydenty i otworzyć nowy (`open_incident`); nie rozwiązuje go i nie decyduje o reakcji |
| decydent z operating modelu | podjąć decyzję o reakcji (typ `incident.response`) |

### Ważność

| Poziom | Znaczy | Co pdi robi |
| --- | --- | --- |
| **sev1** | produkt nie działa dla wszystkich | decyzja o reakcji w Skrzynce, raport wymagany |
| **sev2** | nie działa ważna funkcja albo nie działa dla części klientów | decyzja o reakcji w Skrzynce, raport wymagany |
| **sev3** | jest obejście | tylko zapis incydentu |
| **sev4** | kosmetyka | tylko zapis incydentu |

### Krok 1. Zgłoś incydent

1. W konsoli pdi otwórz **Incidents** (grupa Team).
2. W karcie **Report an incident** wpisz:
   - **What does not work**: kilka słów, co nie działa. Bez treści alertu, logów i danych osobowych.
   - **Severity**: sev1–sev4 (tabela wyżej).
   - **Services**: usługi z katalogu usług (pola wyboru); bez katalogu nazwy po przecinkach.
   - **Environment**: domyślnie `prod`.
   - **Change** (opcjonalnie): zmiana, którą podejrzewasz, np. `CHG-12`.
   - **Link** (opcjonalnie): alert albo strona statusu (`https://`).
3. Kliknij **Report incident**. Incydent dostaje numer `INC-n` i trafia do tabeli **Open**. Przy sev1 i sev2 kolumna
   z bramką prowadzi do decyzji w Skrzynce.

Zgłosić może każda rola. Z wiersza poleceń to samo robi `pdi-records incident open`, a z rozmowy z agentem narzędzie
`open_incident` (rozdział 18).

### Krok 2. Zdecyduj o reakcji (sev1 i sev2)

1. Decydent dostaje powiadomienie przez DI Channels. Decyduje osoba z operating modelu dla typu
   `incident.response`; bez reguły właściciel usługi z katalogu, a gdy jest nieobecny, jego zastępca.
2. Strona bramki „Rollback czy naprawa do przodu? (INC-n)” pokazuje pod **Evidence** incydent, właścicieli usług
   i stan flag z DI Release z chwili otwarcia.
3. Wybierz reakcję:
   - **Roll back**: wycofać wdrożenie;
   - **Fix forward**: naprawić nowym wdrożeniem;
   - **Turn the flag off**: wyłączyć flagę funkcji;
   - **No action**: nic nie robić.
4. Wpisz treść i uzasadnienie i zapisz decyzję. Typ jest chroniony (poziom autonomii 3 na stałe, jak wydanie na PROD),
   a termin to 1 dzień roboczy.
5. Wykonaj reakcję: rollback w DI Release, wyłączenie flagi w DI Release Control. Decyzja zostaje w rejestrze
   i w rekordzie incydentu (pola **Response** i **Decision** na stronie incydentu).

### Krok 3. Rozwiąż incydent i ustaw powiązania

Na stronie incydentu (`/incidents/INC-n`, z tabeli **Open**) rola `editor` albo `admin`:
1. W karcie **Links** wskazuje usługi, środowisko, zmianę (**Change**) i wdrożenie (**Deployment: service**,
   **Deployment: version or ref**, **Deployed at (UTC)**), o ile je zna, i klika **Save links**. Puste pole usuwa
   powiązanie. pdi samo nie dopasowuje incydentu do wdrożenia.
2. W karcie **Resolve** wpisuje **Resolved at (UTC)** (`YYYY-MM-DD HH:MM`; puste pole = teraz) i klika
   **Mark resolved**. Tu kończy się czas przywrócenia.

Incydent z polem **Change** widać na śladzie tej zmiany (`/trace/CHG-n`): krok „Incident” i tabela incydentów
z odnośnikiem do raportu.

### Krok 4. Napisz raport po incydencie

Raport jest wymagany przy sev1 i sev2. Incydent sev1 albo sev2 rozwiązany bez raportu ma znacznik **Report needed**.

1. Na stronie incydentu przewiń do raportu. Pole **Report (Markdown)** jest wypełnione szablonem: fakty (ważność,
   otwarcie, rozwiązanie, usługi, zmiana, reakcja) i sekcje przebieg, skutek, przyczyna, co zadziałało i
   `## Actions`.
2. Uzupełnij sekcje. W `## Actions` wpisz po jednym działaniu w wierszu, każde zaczynając od „- ”.
3. Kliknij **Save report**. pdi zapisuje plik `incidents/INC-n.md` w rejestrze (z commitem). Raport może mieć
   najwyżej 32 KB.
4. Pod raportem jest lista działań. Przy każdym kliknij **Report as a problem**: powstaje zgłoszenie PRB z kanałem
   `postmortem` i odnośnikiem do incydentu, które dalej idzie zwykłym triażem (rozdział 6). Przy działaniu, które ma
   już PRB, zamiast przycisku jest jego numer, więc drugi klik niczego nie dubluje.

Raport można poprawiać; zapis bez zmian niczego nie commituje. Rola `viewer` widzi raport, ale go nie edytuje.

### Krok 5. Dodaj test regresji

Po incydencie sev1 albo sev2 zespół dopisuje test, który złapałby ten błąd. Nie jest potrzebny przy sev3–sev4 i przy
reakcji **No action** (bez zmiany kodu).

1. Oznacz test tagiem z numerem incydentu, np. `@INC-7`, w scenariuszu `qa`, tak jak tag historyjki (przy
   `Scenario`, `Rule` albo `Feature`). `qa` wpisze klucz `INC-7` do wyniku, który wysyła do pdi. Test spoza
   scenariuszy `qa` może podać klucz przy uruchomieniu: `qa test … --item INC-7`.
2. Uruchom testy jak zwykle (`qa test` lokalnie albo w CI) z wysyłką do pdi.
3. Incydent jest pokryty, gdy przyjdzie wynik **passed** z tym kluczem. Nieudany przebieg go nie pokrywa, bo nie
   wiadomo, który test padł.

Na stronie incydentu wiersz **Regression test** pokazuje **Passed** z numerem przebiegu albo **No regression test
yet** z podpowiedzią tagu; to samo stoi w raporcie po incydencie i w kolumnie **Regression test** tabeli **Resolved**.
Otwarty incydent czeka na naprawę („after the fix”).

### Incydenty z monitoringu (webhook)

Administrator serwera ustawia sekret `PDI_MONITOR_SIGNING_SECRET` (bez niego adres odpowiada 404). Monitoring
wysyła na `POST <adres odbiornika pdi>/events/monitor` zdarzenie `incident.opened` albo `incident.resolved`
w kopercie kontraktu, z nagłówkami `X-PDI-Event` (ten sam typ co pole `type`), `X-PDI-Timestamp` (sekundy Unix,
najwyżej 5 minut różnicy) i `X-PDI-Signature: v1=<hex HMAC-SHA256(sekret, "<timestamp>.<treść>")>`.

- Ten sam `source_id` drugi raz niczego nie dubluje (`200` z tym samym numerem); nowy incydent to `202`.
- `incident.resolved` bez wcześniejszego otwarcia zapisuje incydent od razu jako rozwiązany.
- Monitoring nie przysyła numeru, reakcji ani raportu; to ustala człowiek w pdi.
- Gdy jest katalog usług, usługi incydentu muszą w nim być.

Narzędzie, które samo nie podpisuje, może wysłać zdarzenie krótkim skryptem. Sekret jest w zmiennej środowiskowej
i nie pojawia się na ekranie:

```bash
cat > incident.json <<'EOF'
{"id": "evt-alert-9f2c41d07b", "type": "incident.opened", "occurred_at": "2026-12-19T09:12:00Z",
 "source": "monitor", "contract_version": "0.42.0",
 "payload": {"source_id": "alertmanager:9f2c41d07b", "title": "Document upload fails with 502 for all users",
  "severity": "sev2", "opened_at": "2026-12-19T09:12:00Z",
  "detected_by": {"kind": "monitor", "tool": "alertmanager"},
  "services": ["document-processing"], "environment": "prod"}}
EOF
```

```bash
TS=$(date +%s); SIG=$(printf '%s.' "$TS" | cat - incident.json | openssl dgst -sha256 -hmac "$PDI_MONITOR_SIGNING_SECRET" -hex | sed 's/^.* //'); curl -sS -X POST "$PDI_EVENTS_URL/events/monitor" -H 'content-type: application/json' -H 'x-pdi-event: incident.opened' -H "x-pdi-timestamp: $TS" -H "x-pdi-signature: v1=$SIG" --data-binary @incident.json
```

`PDI_EVENTS_URL` to adres odbiornika pdi (lokalnie `http://127.0.0.1:8787`). Odpowiedź podaje numer w polu
`incident`. Rozwiązanie wysyła się tak samo, z `"type": "incident.resolved"` (także w nagłówku `x-pdi-event`)
i `resolved_at` w `payload`.

### Miary

- **MTTR** (M10): mediana godzin od otwarcia do rozwiązania incydentów rozwiązanych w tygodniu. Czas wykrycia
  (`detected_at`) jest pokazany, ale do MTTR nie wchodzi. Strona **Incidents** pokazuje medianę wszystkich
  rozwiązanych, a strona **Value** tydzień po tygodniu (rozdział 16).
- **Liczba incydentów** stoi obok CFR i go nie zmienia: na stronie **Value** i w tabeli „Queue and quality” na
  stronie **Flow**, gdzie dopisek „after PROD” liczy incydenty powiązane z wdrożeniem na PROD.
- `pdi-stats` drukuje sekcję „Incydenty (AN2)” z listą incydentów sev1–sev2 rozwiązanych bez raportu.
- **Test regresji** (DV8): rozwiązany incydent sev1–sev2 bez testu dłużej niż 7 dni stoi pod tabelą „Queue and
  quality” na stronie **Flow** z odnośnikiem do incydentu, a `pdi-stats` drukuje „Testy regresji po incydentach
  (DV8)”: ile z wymagających ma test, odsetek i numery tych bez testu.

Miary dotyczą systemu, nigdy osób.

## Jak przejrzeć przebiegi, które poszły źle

Raz w miesiącu zespół czyta małą próbkę zmian, w których coś poszło źle, i dwie losowe. Do każdej zmiany zapisuje
krótką notatkę: co poszło źle i w którym kroku. Notatki dostają kategorie, a kategorie liczą się przez miesiące
i zespoły. Tak widać nowe rodzaje błędów agentów, których nie ma na żadnej gotowej liście. Kategoria, która ma
naprawę, trafia do fabryki jako zgłoszenie (PRB), a fabryka robi z niej scenariusz testu regresji. pdi nie ocenia
przebiegów modelem i ich nie streszcza: czyta człowiek.

Notatki dotyczą przebiegu i warunków, nigdy osoby. pdi nie zapisuje w rundzie, kto uruchomił przebieg, kto
zatwierdził bramkę ani kto napisał notatkę.

### Ścieżka w skrócie

1. Na początku miesiąca `editor` albo `admin` przygotowuje próbkę poprzedniego miesiąca.
2. Ktoś czyta każdą zmianę z próbki na jej śladzie (`/trace/CHG-n`) i zapisuje notatkę.
3. Po przeczytaniu całej próbki rundę się zamyka.
4. Kategoria z naprawą idzie do fabryki przyciskiem **Report to the factory**.

### Kto co może

| Rola | Może |
| --- | --- |
| `viewer` | widzieć rundy, próbki, notatki i kategorie |
| `editor`, `admin` | to samo, a do tego przygotować próbkę, pisać i poprawiać notatki, zamknąć rundę, zgłosić kategorię do fabryki |
| agent (MCP) | czytać rundy, notatki i kategorie (`run_review`); nie przygotowuje próbki i nie pisze notatek |

### Krok 1. Przygotuj próbkę

1. W konsoli pdi otwórz **Run review** (grupa Team).
2. W karcie **Prepare a sample** wybierz **Month**: poprzedni albo bieżący miesiąc, o ile nie ma jeszcze jego rundy.
3. Kliknij **Prepare sample**. Runda zapisuje się w rejestrze jako `run-review/RRRR-MM.yaml`.

Próbka to najwyżej 10 zmian z tego miesiąca, w których był przebieg agenta, decyzja na bramce albo incydent:

| Powód (kolumna **Why in the sample**) | Najwyżej |
| --- | --- |
| bramka zatrzymała zmianę (odrzucenie albo prośba o poprawki) | 3 |
| co najmniej dwie oceny skutku `not_met` | 2 |
| incydent powiązany ze zmianą | 2 |
| nieudany przebieg albo PR oddany człowiekowi | 2 |
| najdroższe przebiegi | 2 |
| losowe spośród pozostałych | 2 |

Zmian z powodami jest razem najwyżej 8, do tego 2 losowe. Zmiana może mieć kilka powodów; tabela pokazuje wszystkie,
a obok fakty i repozytoria. Losowanie zależy tylko od miesiąca, więc ten sam miesiąc zawsze daje tę samą próbkę.
Miesiąc przygotowuje się raz; zmiana, która spełni powód później, czeka na następną rundę. Samo wejście na stronę
niczego nie zapisuje.

### Krok 2. Przeczytaj zmianę i zapisz notatkę

1. W tabeli próbki kliknij numer zmiany. Otwiera się jej ślad: przebiegi, decyzje, bramki, PR-y, incydenty i wydania.
2. Wróć na **Run review**. Kolumna **Note** pokazuje **To read** albo **Noted** i prowadzi do karty zmiany. Wypełnij:
   - **What went wrong**: krótko, co się stało i w jakich warunkach. Opisz warunki, nie osoby.
   - **First broken step**: faza albo krok śladu, w którym zaczął się problem; `none`, gdy nic nie poszło źle.
   - **Category**: krótka etykieta. Użyj już istniejącej, gdy pasuje (pole podpowiada wcześniejsze), żeby dało się
     ją policzyć.
   - **Fix (optional)**: co zmienić w fabryce, skillu, szablonie albo bramce, żeby to się nie powtórzyło.
   - **The agent decided alone and should have asked**: pole jest tylko przy zmianie zatrzymanej na bramce, o którą
     agent prosił bez pytań, albo z co najmniej dwiema ocenami skutku `not_met` (podpowiedź pod nim podaje bramkę).
     Zaznacz je, gdy agent rozstrzygnął coś sam, a powinien był zapytać człowieka. Nie zaznaczaj przy `none`.
3. Kliknij **Save note**. Notatkę można poprawiać do zamknięcia rundy.

Osobnego słownika kategorii nie ma: zmiana nazwy kategorii to poprawka notatek.

### Krok 3. Zamknij rundę

Po przeczytaniu próbki kliknij **Close the review of …** (nazwa miesiąca). Notatek nie da się już zmienić, ale ich
kategorie dalej się liczą.

### Krok 4. Zgłoś kategorię do fabryki

Tabela **Categories** zbiera kategorie ze wszystkich rund: liczbę notatek (**Notes**), rund (**Rounds**)
i repozytoriów (**Repositories**) oraz to, czy jest naprawa (**Has a fix**). Kategoria w co najmniej dwóch
repozytoriach ma znacznik **Several teams**: to wzorzec, którego fabryka w jednym projekcie nie zobaczy.

1. Przy kategorii ze znacznikiem **Has a fix** kliknij w kolumnie **Factory** przycisk **Report to the factory**.
2. pdi zakłada zgłoszenie (PRB) w kanale `postmortem`. Zgłoszenie opisuje problem, naprawy z notatek podaje jako
   proponowane rozwiązanie, a jako dowody zmiany z notatkami i linkami do przebiegów. Zgłaszającym jesteś Ty, bo to
   Ty odpowiesz na pytania triażu. Autorów notatek zgłoszenie nie zawiera.
3. W kolumnie **Factory** pojawia się numer PRB z linkiem do strony zgłoszeń. Drugie kliknięcie nie zakłada drugiego
   zgłoszenia.

Zgłoszenie idzie zwykłą drogą: triaż (rozdział 6), potem zmiana w fabryce. Scenariusz testu regresji pisze fabryka,
nie pdi. Kategoria bez naprawy nie ma przycisku: najpierw dopisz naprawę w którejś notatce otwartej rundy. Role bez
prawa zgłaszania widzą w tej kolumnie „Not reported yet”.

### Liczby

Tabela **Missed questions** pod kategoriami liczy zmiany z zaznaczonym brakującym pytaniem per bramka (**Gate**)
i repozytorium (**Repository**). Rundy przygotowane przed 29 grudnia 2026 nie znają nazwy bramki: ich zatrzymania są
w wierszu „unknown gate”, a dwie oceny `not_met` w wierszu „impact review”. Gdy kategoria takiej notatki idzie do
fabryki, zgłoszenie proponuje dodanie pytania do prośby o tę bramkę. Poziomów autonomii ta tabela nie zmienia.

`pdi-stats` drukuje wiersz „Przegląd przebiegów (AN9)”: rundy, zmiany w próbkach, notatki i kategorie, w tym
kategorie w kilku zespołach, oraz brakujące pytania na bramkach. Agent widzi rundy, notatki, kategorie i brakujące
pytania w narzędziu `run_review` (rozdział 18).

## Jak zobaczyć, co się dzieje

Strony konsoli pdi tylko do odczytu, dla każdej roli:

| Menu | Co pokazuje |
| --- | --- |
| **Gate inbox** | sprawy czekające na decyzję |
| **Problem reports** | zgłoszenia do triażu i zgłoszenia porzucone |
| **Decision log** | ostatnie 100 decyzji |
| **Change trace** | trzy pasy: „Design and build”, „Review and release”, „Deploy, observe, improve”; karty zmian z „waiting for you” |
| **Autonomy** | poziom autonomii każdego typu decyzji, szkice bez poprawek, cofnięte decyzje automatu i rekomendacja |
| **Now** | przebiegi agentów teraz: In progress, Awaiting decision, In review, Done, z liczbą kart w kolumnie; na karcie kto uruchomił i kiedy, co agent robi, koszt; przy sprawie do decyzji kto decyduje i przycisk **Decide** (strona bramki); filtr po osobie |
| **Discuss** | agenda spraw do omówienia (rozdział 10) |
| **Drafts** | szkice decyzji od agenta; zatwierdzasz albo odrzucasz z powodem, dopiero potem agent zapisuje decyzję |
| **Flow** | gdzie zmiany czekają, czas bramek (mediana, p90), czekanie i praca; w tabeli bramek kolumna „Too fast to read” (niżej); „Risk and gate outcome”: bramki według ryzyka zmiany (niżej); „Gate policy”: reguły polityki bramek, ich pomiar w cieniu i przejścia reguł włączonych (niżej); „Queue and quality”: tydzień po tygodniu kolejka bramek obok wdrożeń na PROD, CFR, nowych zgłoszeń i incydentów |
| **Value** | miary wartości systemu tydzień po tygodniu (autonomia, interwencja człowieka, szkice bez poprawek, skutek, PR oddane człowiekowi, koszt zmiany, czas przepływu, CFR, liczba incydentów, MTTR i zatwierdzenia szybsze niż czytanie) obok ostatniego baseline'u; przycisk **Propose baseline** tylko dla ról `editor` i `admin` |
| **Incidents** | otwarte i rozwiązane incydenty z medianą czasu przywrócenia i formularzem zgłoszenia dla każdej roli; strona incydentu z raportem po incydencie (rozdział 14) |
| **Operating model** | kto decyduje o którym typie decyzji, zastępstwa, terminy i nieobecności |
| **AI inventory** | systemy AI organizacji z klasą ryzyka wg Aktu o AI (zakładka Inventory), działania agentów (Agent log) i historia zmian inwentarza (Changes); dodaje i zmienia systemy tylko rola `admin` (niżej) |
| Change trace jednej zmiany (`/trace/CHG-n`, z karty) | droga zmiany jako kroki ze stanem (Trace: zgłoszenie, bramki, budowa, wydanie, środowiska, ocena skutku, incydent), decyzje o zmianie (Decisions on this change), cięcia i PR-y, pliki zmiany (Change files), diff, postęp na żywo (Progress), pętla PR (PR loop); gdy zmiana czeka na decyzję, czarny przycisk prowadzi na stronę bramki |
| Strona bramki (`/gate/<id>`, z karty w skrzynce, z tablicy Now i z powiadomienia) | jedna sprawa do decyzji: wybór, uzasadnienie, kto decyduje, termin, dowody; dla roli viewer bez formularza |

W konsoli działającej w suicie pasek górny ma po prawej ikonę siatki (**DI Suite applications**): otwiera menu
aplikacji suity. **Your apps** to aplikacje, w których masz rolę (DI Decision jest zaznaczone jako bieżące),
**More in the suite** to pozostałe włączone w organizacji, przygaszone, z dopiskiem **No access** (nie masz w niej
roli) albo **No page here** (aplikacja nie ma strony, np. DI Channels). Gdy usługa tożsamości nie poda listy, ikona
prowadzi do strony startowej suity w Admin Console. Osoba z rolą admin widzi też w menu, pod grupą Team, sekcję **Connected**
z GitHubem i jego stanem: **Connected**, **Attention** (GitHub odrzucił token albo ostatnie uruchomienie fazy się nie
udało; powód jest w podpowiedzi wiersza) albo **Connect** (konsola nie ma repozytorium lub tokenu). **Manage ›**
i sam wiersz otwierają stronę Connections w Admin Console. Oba linki są tylko wtedy, gdy administrator serwera
ustawił adres suity (`PDI_SUITE_HOME_URL`); w konsoli lokalnej ich nie ma.

### Kolejka a jakość

Na stronie **Flow** tabela „Queue and quality” pokazuje ostatnie 8 tygodni:
- prośby o bramkę, decyzje, medianę czekania i kolejkę na koniec tygodnia;
- z ShipScope udane i nieudane wdrożenia na PROD, rollbacki oraz CFR (odsetek nieudanych wdrożeń i rollbacków);
- nowe zgłoszenia problemów;
- incydenty otwarte w tygodniu, z dopiskiem „after PROD”, gdy część z nich przyszła po wdrożeniu na PROD (rozdział 14).

Jeśli w ostatnim pełnym tygodniu kolejka i CFR wzrosły razem, nad tabelą pojawia się podpowiedź „przegląd może nie
nadążać”. To temat do rozmowy, nie alarm, i dotyczy całego zespołu, nie osób. Bez połączenia z ShipScope kolumny
wdrożeń są puste, a strona mówi dlaczego. Agent widzi to samo w narzędziu `flow_quality`.

### Wartość i baseline

Strona **Value** (grupa Team) odpowiada na pytanie, czy suita pomaga: osiem ostatnich tygodni ISO, kolumna „8 weeks”
dla całego okna i kolumna „Baseline” z ostatnim zamrożonym pomiarem. Przy każdej liczbie jest jej podstawa („of 12”),
żeby mała próba była widoczna od razu; „—” znaczy brak danych, nigdy zero. Pole **Project** zawęża decyzje do jednego
projektu. Niżej autonomia per typ decyzji i porównanie zmian w jednym i w kilku repozytoriach (przy mniej niż 5
zmianach w grupie: „Too few data”). Wiersze „Incidents opened” i „M10 Median time to restore (hours)” liczą incydenty
z rejestru pdi (rozdział 14), a wiersz „M11 Approvals faster than reading” zatwierdzenia na bramkach szybsze, niż da
się przeczytać artefakt (niżej, „Pieczątki na bramkach”; dla całej organizacji, także przy wybranym projekcie). Czas
przepływu i CFR pochodzą z ShipScope; bez połączenia są puste, a strona mówi dlaczego: „ShipScope not set” (pdi nie
ma adresu i tokenu ShipScope, poproś administratora) albo „No data from ShipScope” z powodem (ShipScope nie
odpowiedział). Liczby dotyczą systemu, nie osób: strona nie pokazuje nazwisk ani treści decyzji.

Baseline zamraża człowiek:
1. Na stronie **Value** kliknij **Propose baseline** (rola `editor` albo `admin`). Konsola przechodzi na stronę
   bramki sprawy „Zamrozić baseline wartości (…)?”; pod **Evidence** stoi tabela miar ośmiu pełnych tygodni przed
   dzisiaj, czyli to, co zamrażasz.
2. Wybierz **Approve** albo **Reject**, wpisz treść decyzji i uzasadnienie, kliknij **Record decision**. Dopiero
   zatwierdzenie zapisuje plik `value/baseline-<data>.yaml` w rejestrze; plik się nie zmienia, kolejny baseline to
   nowy plik. Odrzucenie też jest decyzją w rejestrze, ale pliku nie zapisuje.
3. Strona **Value** porównuje odtąd bieżące tygodnie z tym baseline'em. Tego samego dnia nie zaproponujesz drugiego:
   strona mówi „Today's baseline is frozen”. Gdy sprawa czeka w Skrzynce, strona prowadzi do niej („Open the proposed
   baseline”) zamiast tworzyć drugą.

Pierwszy baseline zamroź przed pierwszym zespołem pilotażu (DW5). Agent widzi te same liczby w narzędziu
`value_report`, a `pdi-stats` drukuje je w sekcji „Wartość (AN3)”.

### Pieczątki na bramkach

Konsola mierzy, ile trwa decyzja na bramce: od chwili, w której formularz decyzji pierwszy raz zobaczy osoba, która
może decydować (na stronie bramki albo jako karta w Skrzynce), do kliknięcia **Record decision**. Przy decyzji
zapisuje sekundy i liczbę słów artefaktu bramki. Samo otwarcie strony niczego nie zapisuje, a decyzje ze spotkania
(agenda „Discuss”) nie są mierzone. Nikt nie musi czekać przed zatwierdzeniem.

Zatwierdzenie szybsze, niż da się przeczytać artefakt (krócej niż 30 sekund albo krócej niż sekunda na 10 słów, gdy
artefakt jest dłuższy), to **pieczątka**. Gdzie to widać:
- **Flow**, tabela bramek, kolumna „Too fast to read”: „N of M (x%)”, czyli ile zmierzonych zatwierdzeń bramki to
  pieczątki; przy mniej niż 10 zmierzonych dopisek „too few to judge”. Przy B5 (wydanie na PROD) stoi ostrzeżenie
  „protected gate: never simplified automatically”.
- **Value**, wiersz „M11 Approvals faster than reading”: udział pieczątek tydzień po tygodniu, z podstawą.
- **Skrzynka**: bramka, która czasem zatrzymuje zmiany, a w co najmniej połowie zatwierdzeń jest pieczątką, dostaje
  pozycję „zmniejszyć liczbę pytań w tej bramce?”; bramka, która nic nie zatrzymuje, dostaje „uprościć bramkę?”,
  a gdy ma też pieczątki, ich liczba trafia do uzasadnienia. Decyduje człowiek przyciskiem; pdi samo nie zmienia bramek. Propozycje pojawiają się
  dopiero, gdy bramka ma pełne okno 30 decyzji.

Liczby są per bramka albo dla całej organizacji, nigdy per osoba: konsola nie pokazuje, kto zatwierdza szybko.
Pieczątka to sygnał, że pytanie może być zbędne albo źle postawione, nie zarzut wobec decydującego. Agent widzi te
same liczby w narzędziach `process_report` i `value_report`.

### Ryzyko a wynik bramki

Fabryka ocenia ryzyko każdej zmiany (niskie, średnie, wysokie) i dołącza ocenę do prośby o bramkę. Strona **Flow**,
sekcja „Risk and gate outcome”, zestawia te oceny z decyzjami: dla każdej bramki i poziomu ryzyka ile decyzji
zapadło, ile zatwierdzeń, próśb o zmiany i odrzuceń, ile zatwierdzeń było pieczątkami, ile pozycji czeka i jakie
kategorie ryzyka padały najczęściej. Prośby bez oceny (starsze albo spoza fabryki) mają „no assessment”. Pod tabelą
jest rozkład miesiąc po miesiącu: decyzje i zatrzymania na każdy poziom.

Kolumna „Rule” mówi, czy bramkę przy tym poziomie ryzyka można oddać regule: „thresholds met”, gdy ostatnie 30
decyzji to co najmniej 95% zatwierdzeń i żadnego odrzucenia, „not yet” w przeciwnym razie. Dotyczy to tylko B1, B2
i design-review; pozostałe bramki mają „always a person”. Sama tabela niczego nie zmienia: regułę zapisujesz
w polityce bramek (niżej) i włączasz osobną decyzją. Liczby są per bramka, nigdy per osoba. Te same dane są
w `pdi-stats` i w narzędziu `risk_outcomes_report`.

### Polityka bramek

Polityka bramek to plik z regułami w stylu: „B1 i B2 przy niskim ryzyku mogą przejść same po czterech godzinach,
jeśli nikt ich nie zatrzyma”. Reguła może objąć tylko B1, B2 i design-review. B3, approve-for-implementation, B4
i B5 zawsze czekają na człowieka.

Bramki nie przepuszcza agent. Przepuszcza ją reguła, którą przyjąłeś decyzją w Skrzynce, a do końca okna weta możesz
ją zatrzymać. Bez polityki, i dopóki żadna reguła nie jest włączona, każda bramka czeka na Ciebie jak dotąd.

**Od czego zacząć:**

1. Sekcja „Risk and gate outcome” na stronie Flow (wyżej): przy których bramkach i poziomach ryzyka i tak
   zatwierdzasz prawie wszystko.
2. Plik polityki z regułą w trybie `shadow`: `gate-policy.yaml` w rejestrze (przykład tej treści w JSON:
   `contract/examples/gate-policy.json`). Sprawdzasz go poleceniem `pdi-records gate-policy check PLIK`, zgłaszasz
   poleceniem `pdi-records gate-policy propose PLIK` i zatwierdzasz w Skrzynce.
3. Cień: reguła tylko zapisuje, co by zrobiła, aż zbierze co najmniej 30 próśb, które by przepuściła.
4. Włączenie z propozycji pdi, gdy pomiar cienia spełni progi.
5. Po włączeniu: weto, gdy reguła przepuściłaby coś, czego nie powinna; zawieszona reguła wraca Twoją decyzją.

**Bez wyjątku do człowieka** idzie prośba:

- bez oceny ryzyka;
- z wysokim ryzykiem;
- dotykająca uwierzytelniania, płatności, schematu bazy, wdrożenia, specyfikacji albo osłabiająca testy.

**Zmiana polityki:**

- Politykę zmieniasz tylko decyzją w Skrzynce. Pozycja „Gate policy” pokazuje reguły po zmianie i plik, który zapisze
  zatwierdzenie.
- Nową wersję zgłasza się poleceniem `pdi-records gate-policy propose PLIK`.
- Każda reguła ma przykłady, których nie wolno jej przepuścić. Plik, w którym któryś by przeszedł, nie przejdzie
  sprawdzenia.

**Nowa reguła zaczyna w cieniu:**

- Przy każdej prośbie o bramkę pdi zapisuje, co reguła by zrobiła: „would pass” po oknie weta albo „keeps it with
  a person”. Widać to na stronie bramki i na karcie w Skrzynce.
- Decyzję podejmujesz Ty, jak dotąd; reguła w cieniu niczego nie przepuszcza.
- Strona **Flow**, sekcja „Gate policy”, pokazuje dla każdej reguły:
  - ile próśb by przepuściła;
  - jak zdecydowano ostatnie z nich;
  - czy jest gotowa do włączenia: gdy ostatnie 30 takich bramek to co najmniej 95% zatwierdzeń i żadnego odrzucenia.
    Wtedy pdi proponuje w Skrzynce włączenie reguły, a decyzja znów należy do Ciebie.

**Reguła włączona przepuszcza bramkę po oknie weta:**

- Gdy włączona reguła przepuszcza prośbę, strona bramki pokazuje „passes by gate policy” i godzinę końca okna weta,
  a wiadomość „czeka na Ciebie” ma tę godzinę w opisie. Prośba z pytaniami do Ciebie nigdy nie przechodzi sama.
- Do końca okna decydujesz jak zwykle:
  - „Approve” zatwierdza od razu, Twoją decyzją;
  - „Request changes” albo „Reject” to **weto**: bramka zostaje zatrzymana, a reguła przestaje przepuszczać tę bramkę
    w tym repozytorium.
- Gdy nikt nie zdecyduje, po końcu okna pdi sprawdza regułę jeszcze raz i zapisuje zatwierdzenie z
  `authority: policy`: w rejestrze widać regułę i wersję polityki, a fabryka dostaje `gate.decided` z tą regułą.
  Fabryka (tf od 25.53.0) zapisuje ją we wpisie bramki w `changes/CHG-n/decisions.md` (`authority: policy`, reguła,
  wersja polityki, koniec okna weta), więc w repozytorium widać, że bramkę przepuściła reguła, a nie człowiek.
  Jeśli w oknie polityka się zmieniła albo reguła już nie przepuszcza prośby, bramka zostaje u Ciebie, a strona
  bramki mówi dlaczego.
- Regułę zawiesza też notatka „agent powinien był zapytać” z przeglądu przebiegów (AN10) przy tej bramce.
  Zawieszona reguła wraca tylko Twoją decyzją: `pdi-records gate-policy propose-resume REGUŁA` otwiera w Skrzynce
  pozycję z powodami zawieszenia.
- Sekcja „Gate policy” na stronie Flow pokazuje przy każdej regule, ile bramek przepuściła, ile było wet, ile bramek
  jest w oknie weta i czy reguła jest zawieszona.

Te same dane są w `pdi-stats` i w narzędziu `gate_policy_report`.

### Inwentarz AI

Strona **AI inventory** (grupa Team) to lista systemów AI organizacji: funkcji, agentów, skilli, promptów i modeli,
z właścicielem, etapem (planned, pilot, production, retired), klasą ryzyka wg Aktu o AI i danymi, na których
pracują. Czyta ją każda rola; zmienia tylko `admin` organizacji (decyzja DO4).

Jak dodać albo zmienić system (rola `admin`):
1. Na stronie **AI inventory** kliknij **Add AI system** albo **Edit** przy systemie.
2. Wypełnij formularz: identyfikator (tylko przy nowym; potem się nie zmienia), nazwę, rodzaj, wersję i opis;
   właściciela i zastępcę z listy osób organizacji; gdzie działa (aplikacje, usługi z katalogu, repozytoria, modele); etap; klasę
   ryzyka z podstawą i datą następnego przeglądu; klasy danych. Źródła wiedzy formularz pokazuje, ale ich nie zmienia:
   są w pliku `ai-inventory.yaml` w rejestrze.
3. Kliknij **Save**. Konsola wraca do inwentarza i pokazuje zapisany system.

Co może pójść inaczej:
- **Zmiana klasy ryzyka bez podstawy** wraca do formularza z prośbą o podstawę. Data oceny ustawia się sama na dziś.
- **Ktoś zapisał inwentarz w międzyczasie:** formularz wraca z komunikatem, żeby przeładować stronę. Wpisane
  wartości widać jeszcze na ekranie, ale tej wersji formularza już nie zapiszesz: zanotuj swoje zmiany, otwórz
  system ponownie (**Edit**), sprawdź cudzą zmianę i wpisz swoje jeszcze raz.
- **Błąd w danych** (np. usługa spoza katalogu, system w pilotażu bez klasy ryzyka): formularz wraca z listą
  problemów, nic się nie zapisuje.
- **„Saved, but the git commit failed”:** zmiana jest w pliku, ale nie w historii gita rejestru; powiedz
  administratorowi serwera.
- Systemu się nie usuwa: ustaw etap **retired**. Gdy inwentarz pochodzi z pliku wskazanego przez administratora
  serwera (`PDI_AI_INVENTORY`), konsola go nie zmienia i mówi to w stopce.

Zakładka **Changes** pokazuje ostatnie 20 zmian: kiedy, kto i co (dodany system, zmienione pola, zmiana etapu i klasy
ryzyka). Każda zmiana jest też commitem w rejestrze.

Zakładka **Agent log** pokazuje działania agentów: kto, dla kogo, jakim modelem, co zrobił i kto zatwierdził. Gdy
organizacja ma uprawnienia agentów (rozdział „Uprawnienia agentów” wyżej), działanie powyżej poziomu agenta ma
znacznik **Above level** z dozwolonym poziomem i wierszem macierzy, który go dał, a filtr **Permissions: above the
agent's level** pokazuje tylko takie. Fabryka takie działania blokuje, więc znacznik zwykle znaczy, że agent działał
bez hooka albo przed pobraniem kopii macierzy. Działania ocenia macierz w obecnym kształcie (zdanie nad tabelą podaje
datę jej zmiany): gdy admin podniesie agentowi poziom, wcześniejsze znaczniki tego agenta znikną.

### Autonomia

Każdy typ decyzji ma poziom: 3 (decyduje człowiek), 2 (automat z prawem weta), 1 (automat z logiem), 0 (automat po
cichu). Wszystko startuje od 3. Poziom obniża tylko człowiek, decyzją w Skrzynce, gdy agent zaproponuje zmianę na
podstawie licznika akceptacji (95% z 30 decyzji). Typy chronione nie schodzą poniżej 3: triaż, zakres R1, wydanie
na PROD, ocena skutku, przegląd wrażliwy, migracja.

Działa to też w drugą stronę. Gdy wetujesz decyzję automatu albo zastępujesz ją własną decyzją, to cofnięcie się
liczy. Przy co najmniej 2 cofniętych i ponad 10% z ostatnich 30 decyzji automatu danego typu agent proponuje
w Skrzynce poziom o jeden wyżej (mniej autonomii), z numerami cofniętych decyzji. Dopóki w oknie jest cofnięcie, typ
nie dostanie propozycji obniżenia. Stronę **Autonomy** widzi każda rola: poziom, szkice bez poprawek, cofnięte
decyzje automatu i rekomendację z powodem; kto wetował, strona nie pokazuje.

## Rejestr decyzji

Każda decyzja w suicie ma numer DEC-n, treść, uzasadnienie, autora, datę, źródło i powiązania (zmiana, zadania,
zgłoszenie). Decyzji się nie cofa: nowa decyzja zastępuje starą (`supersede`).

Skąd biorą się decyzje:
- przyciski w Skrzynce i na agendzie Discuss;
- decyzje z tf (`decisions.md` zmiany) i z DI Definition (zamknięcia ustaleń);
- rozmowa: agent proponuje szkice decyzji z wątku Slacka albo transkrypcji spotkania (z cytatami), a one czekają w
  Skrzynce na zatwierdzenie;
- agent na Twoje polecenie (`/record-decision`). Agent wystawia szkic, a Ty zatwierdzasz go w konsoli: menu
  **Drafts** → szkic → **Approve** albo **Reject** z powodem. Samo „tak” w czacie nie zapisze decyzji. Zgoda dotyczy
  dokładnie pokazanej treści i jest ważna godzinę; zatwierdza rola `editor` albo `admin`.

Gdzie szukać: menu **Decision log** albo agent (`find_decisions`, `get_decision`).

## Praca z agentem Claude (MCP)

W Claude Code możesz rozmawiać z suitą przez serwery MCP:

| Serwer | Co daje |
| --- | --- |
| **pdi** | 51 narzędzi: 28 do odczytu (m.in. decyzje, Skrzynka, zmiany, ślad, zgłoszenia, przepływ, kolejka a jakość, ryzyko a wynik bramki, polityka bramek, wartość, prognozy, autonomia, agenda, dzienny skrót, kolejka strażnika założeń, incydenty, przegląd przebiegów) i 23 do zapisu (m.in. szkice decyzji i zapis po zatwierdzeniu, zgłoszenia (także z rozmów), terminy, skutki opcji, propozycje (także włączenia i wznowienia reguły polityki bramek), oceny strażnika założeń, otwarcie incydentu); decyzje o Skrzynce i triaż tylko przyciskiem w konsoli |
| **shipscope** (DI Release) | sześć narzędzi tylko do odczytu nad API usługi: zmiany, plan wydania, flagi, środowiska, status elementu, metryki (nazw narzędzi nie sprawdzono); potrzebny token usługi `shps_…` z Settings → General → Service tokens |
| DI Definition | odczyt gotowości (opis w `packages/mcp/README.md` repo ci_for_sdlc; nie sprawdzono) |

Zdalny serwer pdi (`pdi-mcp --http`, `http://127.0.0.1:8790/mcp`) loguje Cię przez suitę: `viewer` tylko czyta,
`editor` i `admin` też zapisują, a agent tylko czyta. Jeden wyjątek: incydent (`open_incident`) może otworzyć każda
rola i agent, bo zgłosić awarię ma być łatwo; rozwiązanie i decyzja o reakcji zostają dla człowieka. Lokalnie: `uv run sdlc mcp pdi` albo `uv run sdlc mcp
shipscope`.

Przykłady próśb: „co czeka na moją decyzję?”, „pokaż ślad CHG-12”, „zapisz zgłoszenie: …”, „przygotuj podsumowanie
agendy na spotkanie”, „czy EBO-123 jest już na PROD?”, „jakie incydenty są otwarte?”, „pokaż raport INC-3”,
„jakie kategorie błędów powtarzają się w kilku zespołach?”.

Agent nie decyduje na bramkach, nie zamyka spraw w Skrzynce, nie triażuje zgłoszeń i nie odpowiada za zespół —
to zawsze przycisk w konsoli. Zapisy przez agenta niosą Twój identyfikator z logowania.

## Slack

Produkt: **DI Channels**.

### Podłączenie Slacka Twojej firmy (administrator)

Każda firma w suicie ma własną przestrzeń Slacka. Jedna przestrzeń należy do jednej organizacji suity, a żadna
organizacja nie widzi przestrzeni, osób ani wiadomości innej. Podłącza osoba z rolą `di-channels:admin` w organizacji,
która w Slacku może instalować aplikacje.

1. W Admin Console wybierz organizację → **Channels** → **Connect Slack**.
2. Na stronie **Continue in Slack** kliknij **Continue in Slack**. Link działa raz, przez 10 minut.
3. Slack pyta o zgodę dla aplikacji **DI Suite**. W prawym górnym rogu sprawdź, że wybrana jest przestrzeń Twojej
   firmy, i kliknij **Allow**.
4. Wracasz na stronę **Channels** z komunikatem **Slack connected**; pod nim **Installed in <przestrzeń>** i zasady
   powiadomień. Kliknięcie **Cancel** w Slacku daje **Slack not connected: The installation was cancelled in Slack.**
5. Ustaw zasady na tej samej stronie (**Change the rules**): godziny ciszy i strefę, zatwierdzającego zapasowego,
   obserwowane kanały i propozycje.

**Disconnect Slack** odłącza przestrzeń: Slack usuwa z niej aplikację. Podłączenie i odłączenie trafiają do **Change
log**. Inne komunikaty po powrocie ze Slacka:

| Komunikat | Co zrobić |
| --- | --- |
| **This Slack workspace is already connected to another organization in the suite.** | wybierz przestrzeń swojej firmy; jedna przestrzeń nie może należeć do dwóch organizacji |
| **Your organization already has another Slack workspace connected: disconnect it here first.** | **Disconnect Slack**, potem **Connect Slack** z nową przestrzenią |
| **Slack did not complete the installation.** | spróbuj jeszcze raz; jeśli znowu się nie uda, operator suity sprawdzi log DI Channels |

Organizacja, od której suita się zaczęła, ma przestrzeń ustawioną na serwerze. Konsola pokazuje przy niej „The
workspace is set in DI Channels' environment” i przycisk **Move it to the console**, który nie jest potrzebny do pracy.

### Co działa w przestrzeni Twojej firmy

- Zasady powiadomień i model AI organizacji (strona **AI model**) są osobne dla każdej firmy.
- Wiadomości od DI Decision („czeka na Ciebie”, przypomnienia, pytania zespołu) przychodzą do osób Twojej firmy w jej
  przestrzeni, gdy DI Decision obsługuje Twoją organizację.
- **Add question to a story**, **Save a decision**, **Report a problem**, `/di-question` i propozycje w kanałach
  działają dziś tylko w organizacji, od której suita się zaczęła, bo DI Definition i DI Decision obsługują jeszcze
  jedną organizację. W przestrzeni innej firmy odpowiadają **This is not set up for your organization yet.**, a
  podsumowanie wątku przychodzi bez przycisków **Save decision** i **Report it**.

### Pytanie do historyjki z wiadomości

1. Najedź na wiadomość → **⋮** → **Add question to a story**.
2. W oknie **Question for a story** wpisz **Story key** (np. `PAY-123`) i **Question or thought** → **Add question**.
3. Albo komendą:

   ```
   /di-question PAY-123 Czy to działa offline?
   ```

4. Tylko Ty widzisz wynik: „Added: your question is on PAY-123 — <link>…”. Pytanie widzi cały zespół z Twoim
   nazwiskiem. Liczy się do gotowości, gdy Product Owner przyjmie je w DI Definition.

### „Czeka na Ciebie”

Zatwierdzający dostaje wiadomość prywatną, gdy sprawa czeka na jego decyzję, a potem przypomnienia: „Waiting for your
decision”, „Reminder…”, „Due today…”, „Overdue…”, „Overdue twice the deadline: the change is paused”, „Overdue four
times the deadline: on the review list”. Wiadomość podaje, co i przy jakiej zmianie, termin i link **Decide in DI
Decision**. W godzinach ciszy (18:00–8:00, weekendy) czeka do 8:00 następnego dnia roboczego. W Slacku nie ma
przycisków decyzji: decyzja zapada w DI Decision.

### Pytanie od zespołu i dzienny skrót

- **Gdy ktoś zapyta Cię przez „Ask team”**, dostajesz wiadomość prywatną: kto pyta, o co, jakie są opcje, do kiedy, i
  link **Answer in DI Decision**. Odpowiadasz w konsoli (rozdział 10). Działa, gdy w Slacku masz ten sam e-mail co w
  suicie; jeśli nie, decydent widzi przy pytaniu „Not reachable in Slack: <Twoje imię>”.
- **Dzienny skrót** przychodzi w dni robocze o 8:00, tylko gdy coś na Ciebie czeka. Zatwierdzający widzi:
  - **Waiting for your decision (N)**: do 10 najpilniejszych spraw (po terminie, wstrzymane, termin dziś) z
    przyciskiem **Decide**;
  - **With the team**: pytania do zespołu w toku, ile osób odpowiedziało i kiedy pytanie się zamyka;
  - **To discuss**: ile spraw jest na agendzie, z linkiem **Open the agenda**;
  - **Not reachable in Slack**: kogo nie udało się powiadomić.

  Osoba zapytana widzi w swoim skrócie **Asked of you**, dopóki nie odpowie.

Agent pokaże ten sam skrót w rozmowie (narzędzie `daily_digest`).

Serwer konfiguruje operator suity raz (`slack-setup.md` w repo di-channels): jedna aplikacja Slack suity z
manifestu, sekrety, adres usługi, połączenie z pdi i z suitą oraz podłączanie przestrzeni z konsoli (punkt 11).
Zatwierdzającego zapasowego i resztę zasad ustawia administrator organizacji na stronie **Channels**; dzienny skrót
wysyła `sdlc digest` z crona. Teams, głosowanie i odpowiedzi w wątku jeszcze nie działają.

## Sprintdeck

Sprintdeck (`dbqm45/sprintdeck`) to planning poker z „Consensus Engine”: zespół głosuje ukrytymi kartami, a aplikacja
pomaga zrozumieć rozbieżności i dojść do wspólnej decyzji. Ma też talię ryzyka. Na serwerze suity działa pod
`https://sprintdeck.<domena suity>/`. Interfejs jest po angielsku.

### Organizacje i dostęp

Pokoje należą do organizacji suity, tak jak dane w innych produktach: firma widzi tylko swoje pokoje.

- Do pokoju organizacji wchodzi tylko jej członek z rolą `member` w Sprintdecku, zalogowany przez **Sign in with the
  suite**. Dla każdego innego pokój nie istnieje: link pokazuje „This room doesn't exist, or it belongs to an
  organization you're not signed in to.”
- Rolę nadaje administrator organizacji w konsoli administratora (**People** → **Grant** albo zaproszenie z rolą).
  Odebrana rola przestaje działać przy następnym logowaniu, najpóźniej po 12 godzinach.
- Na serwerze suity pokoju nie da się założyć bez logowania. Lokalnie, bez suity, Sprintdeck działa jak dawniej: pokój
  bez konta, z linkiem.
- Osoba bez roli widzi po logowaniu powód odmowy, np. „Your suite account has no role in Sprintdeck in any of your
  organizations. Ask your administrator for the role member.”

### Jak założyć pokój

1. Otwórz stronę główną Sprintdecka i kliknij **Sign in with the suite**.
2. Jeśli należysz do kilku organizacji, obok Twojej nazwy jest lista z ich nazwami: wybierz tę, dla której jest
   spotkanie. Wybór zostaje w przeglądarce.
3. W **Start a room** podaj **Room title**, **Your name** i talię (**Deck**). Pole **For** pokazuje organizację pokoju.
4. **Create room**. Zostajesz prowadzącym (host). Gdy Sprintdeck pokaże **Save your host link**, kliknij **Copy host
   link** i zachowaj go: pozwala przejąć rolę prowadzącego z innego urządzenia i jest pokazywany tylko raz.
5. **Copy link** i wyślij link zespołowi. Działa tylko dla członków tej organizacji z rolą `member`.

### Jak dołączyć

1. Otwórz link od prowadzącego. Bez logowania Sprintdeck poprosi o **Sign in with the suite**.
2. Ekran dołączenia pokazuje „A room of <organizacja>”, tytuł i kto już jest w pokoju. Podaj **Your name**, wybierz
   **Voter** (głosujesz) albo **Observer** (tylko patrzysz) i kliknij **Join room**.

### Sesja

1. Prowadzący dodaje zadania (**Add an item to estimate**) i klika **Start voting**.
2. Każdy wybiera kartę. Nikt nie widzi wartości, dopóki prowadzący nie kliknie **Reveal cards**.
3. Po odkryciu Sprintdeck pokazuje rozkład głosów i pytania warte omówienia (**Questions**). Prowadzący zatwierdza
   ocenę (**Estimate**, opcjonalnie **Decision note**), zaczyna nową rundę (**Re-vote**) albo pomija zadanie
   (**Skip item**).
4. **Summary** pokazuje wszystkie zadania z ocenami; **Copy as Markdown** i **Download CSV** zabierają je dalej.
   **End session** kończy sesję.

Pokój z agendy „Discuss with team” w DI Decision powstaje jednym przyciskiem w organizacji tej agendy, a wyniki wracają
do DI Decision przyciskiem **Send results to DI Decision** w podsumowaniu (rozdział 10, krok 6).

### Ograniczenia dziś

- Nie ma gości spoza organizacji: zespół z innej firmy potrzebuje własnego pokoju w swojej organizacji.
- Zadania dodaje się ręcznie albo z agendy DI Decision; importu z Jiry nie ma.
- Pokój znika po 90 dniach bez aktywności. Usuwania wszystkich pokoi organizacji, która kończy pilot, jeszcze nie ma.

Szczegóły techniczne (podpis organizacji, ustawienia serwera, testy): README repozytorium, sekcja „Organizacje”.

## Cała suita na jednym komputerze

Do prób i pracy lokalnej, z repozytorium pdi. Wymagania: Docker, `gh` (zalogowany), `claude`, Node z `npm`, `uv` i
klony pdi, DI Release i DI Definition obok siebie.

```bash
uv run sdlc init
```

Raz: klony, klucze, opcjonalnie tożsamość suity (Keycloak) i Slack.

```bash
uv run sdlc up
```

Startuje i łączy wszystko, kończy się linią „gotowe”. Porty: DI Release 3000, DI Channels 3100, DI Identity 3200,
DI Definition 4317, Keycloak 8180, konsola pdi 8788.

```bash
uv run sdlc open
```

Otwiera konsolę pdi, DI Release i formularz zgłoszeń.

Pozostałe polecenia:

| Polecenie | Co robi |
| --- | --- |
| `sdlc status` | procesy, połączenia, sekrety (tylko ustawione/brak), Skrzynka |
| `sdlc sandbox <nazwa>` | repozytorium próbne z szablonu, śledzone w DI Release, z tf |
| `sdlc deploy prod` | próbne wdrożenie (GitHub Deployment) repo próbnego |
| `sdlc check` | ponownie wysyła gotowość zmian z DI Definition do pdi |
| `sdlc deadlines` | terminy Skrzynki: przypomnienia, wstrzymanie, lista do przeglądu |
| `sdlc digest` | dzienny skrót do Slacka (cron w dni robocze przed 8:00) |
| `sdlc impact-review` | oceny skutku, których termin minął |
| `sdlc forecast` | wyniki prognoz |
| `sdlc mcp pdi` / `sdlc mcp shipscope` | serwer MCP dla Claude |
| `sdlc down` | zatrzymuje procesy; dane zostają |
| `sdlc reset` | usuwa dane po wpisaniu „usuń” |

Cały przebieg na repozytorium próbnym, krok po kroku z oczekiwanymi wynikami: [`przebieg-lokalny.md`](przebieg-lokalny.md).

## Słowniczek

| Pojęcie | Znaczenie |
| --- | --- |
| **PRB-n** | zgłoszenie problemu albo pomysłu |
| **CHG-n** | zmiana: jednostka pracy od intencji do wydania, z dziennikiem w `docs/project/changes/CHG-n/` |
| **TSK-n** | zadanie (cięcie) w zmianie; jeden PR |
| **DEC-n** | decyzja w rejestrze |
| **Bramka** | punkt, w którym praca czeka na decyzję człowieka (triaż, B1–B5, `design-review`, `approve-for-implementation`, ocena skutku, etap flagi) |
| **Gate inbox** (skrzynka bramek) | lista spraw czekających na decyzję w konsoli pdi |
| **Strażnik założeń** | część pdi, która porównuje nowe sygnały z założeniami nośnymi decyzji i zgłasza do Skrzynki tylko te, które mogą unieważnić podstawę decyzji (rozdział 9) |
| **Pas** (lane) | jedna z trzech części procesu na stronie Change trace: Design and build; Review and release; Deploy, observe, improve |
| **Linia wydania R1…Rn** | grupa zadań wydawana razem; R1 to MVP |
| **Flaga funkcji** | przełącznik, który pokazuje albo chowa funkcję użytkownikom bez nowego wdrożenia |
| **Drift** | rozjazd: między środowiskami (DI Release) albo między zatwierdzoną historyjką a jej źródłem (DI Definition) |
| **Ocena skutku** | sprawdzenie po wydaniu MVP, czy zmiana dała efekt (`met`, `not_met`, `unknown`) |
| **Autonomia** | poziom 0–3: jak bardzo dany typ decyzji może iść bez człowieka |
| **Termin** | czas na decyzję w dniach roboczych; po 2 × termin zmiana jest wstrzymana, po 4 × trafia do przeglądu |
| **Kontrakt** | wspólny format zdarzeń i plików między produktami (`dbqm45/di-contract`) |
| **INC-n** | incydent: awaria na produkcji zapisana w pdi, z ważnością sev1–sev4 (rozdział 14) |
| **MTTR** | mediana czasu od otwarcia do rozwiązania incydentu (M10) |
| **Known flaky** | nieudany test, który DI Quality widziała już raz przechodzący, a raz padający na jednym commicie w jednym środowisku; tylko znacznik, bramka bez zmian |
| **Test regresji** | test z tagiem `@INC-n` dopisany po incydencie sev1–sev2; incydent jest pokryty, gdy przyjdzie wynik passed z tym tagiem |
| **Raport po incydencie** | plik `incidents/INC-n.md`: przebieg, skutek, przyczyna, co zadziałało i działania; wymagany przy sev1 i sev2 |
| **Runda przeglądu przebiegów** | miesięczna próbka zmian do przeczytania z notatkami, plik `run-review/RRRR-MM.yaml` (rozdział 15) |
