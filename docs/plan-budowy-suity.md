# Plan budowy Delivery Intelligence Suite jako całości

Data: 2026-11-22 · Status: **propozycja; dwie decyzje właściciela z 2026-11-22 przyjęte** (osobne repozytorium
dla każdej części suity; usługa tożsamości suity), pozostałe pytania w §6 · Realizacja: stan na końcu §4 (ostatni 2026-11-30), co zostało — §8 (stan 2026-12-07) · Opis stanu z 2026-11-22: artefakt „Delivery Intelligence Suite v3”,
https://claude.ai/artifact/ChP4fFzYQS95Pc8VPf8MG9

Ten dokument uzupełnia [`plan-program-ai-wg-aplikacji.md`](plan-program-ai-wg-aplikacji.md). Tamten rozpisuje
zadania programu AI na aplikacje i fale; ten odpowiada na trzy pytania: gdzie mieszka kod (repozytoria), w jakiej
kolejności budować to, co łączy aplikacje w suitę, i jakie są pierwsze kroki. Tam, gdzie oba plany się różnią,
różnica jest nazwana wprost (§7).

## 1. Stan wyjściowy (sprawdzony 2026-11-22)

Sposób sprawdzenia: przeczytane README, changelogi, TODO, plany i kod przy wątpliwych opisach; uruchomione testy
jednostkowe i proste polecenia. **Żadne połączenie między aplikacjami nie było sprawdzone na żywo**, nie był
uruchamiany `sdlc up`, nie były sprawdzane wdrożone instancje ani linia EV Intelligence.

| Produkt | Repo | Wersja | Uruchomione | Kopia kontraktu | Czego brakuje do roli w suicie |
|---|---|---|---|---|---|
| DI Decision | pdi | 0.10.0, kontrakt 0.14.0 | 1133 testy przeszły; konsola wstała na pustym rejestrze | źródło | usługa dla wielu osób (konsola tylko `127.0.0.1`, jeden token; MCP bez logowania), role, operating model; automatyczne stosowanie decyzji na poziomach 0–2 |
| DI Definition | ci_for_sdlc | 0.1.60 (2026-11-16) | 1363 testy + 115 testów skryptów przeszły | zestawy 0.4.0–0.12.0 | refinement R1–R9 (nic nie zbudowane); recenzent AI nigdy nie oceniony na modelu; logowanie tylko Atlassian |
| DI Release | evdt-service-shipscope | 0.2.67 (2026-11-01) | 297 testów aplikacji przeszło; z 431 testów serwera 1–2 nie przeszły (`flag-file-parser.test.js`, przyczyna niezbadana) | 0.4.0 | incydenty (CFR, MTTR), SSO, połączenie z DI Release Control |
| DI Release Control | evdt-shipscope-flags | 0.7.3 (2026-11-02) | 254 testy przeszły | brak | wdrożenie, pierwszy konsument, wiele organizacji, jakiekolwiek połączenie z suitą |
| DI Agent Factory | tf | 22.2.0 (2026-11-21) | ok. 100 ze 131 plików testów przeszło, reszta nieuruchomiona; `tf doctor` OK | 0.13.0 | bramki B4/B5 (dziś B1–B3 i design-review), pętla przeglądu PR w GitHub Actions, eksport dziennika, zgłaszanie przebiegów ręcznych |
| DI Quality (kandydat) | qa-platform | 0.1.0, MVP zamknięte, kod na `main` | 894 testy przeszły; przykładowy projekt od walidacji po raport | brak | każde połączenie z suitą; usługa, logowanie, UI |
| sprintdeck (poza suitą) | sprintdeck | 0.1.0 (2026-10-27) | 98 testów silnika przeszło; pokój nieuruchomiony | brak | API, konta, wdrożenie |
| DI Assistant, DI Team, DI Model Gateway, DI AI Registry, DI Channels | brak repo | — | — | — | wszystko (DI Team: makieta i kroki T1–T7) |

Pięć faktów, które ustawiają plan:

1. **Kontrakt jest jedynym spoiwem, a jego kopie są w tyle.** Źródło ma 0.14.0; fabryka 0.13.0, DI Definition
   najwyżej 0.12.0, DI Release 0.4.0. Każde nowe pole (np. „kto uruchomił przebieg”) dotrze do konsumentów dopiero,
   gdy nadrobią zaległość.
2. **Nie ma wspólnej tożsamości.** Cztery sposoby logowania: Atlassian (DI Definition, opcjonalnie), GitHub
   (DI Release), dowolny OIDC (DI Release Control), token w adresie (konsola DI Decision). Żadna aplikacja nie wie,
   że „Ola” w jednej to „Ola” w drugiej.
3. **Nie ma żadnej aplikacji Slacka ani Teams.** Są tylko webhooki wychodzące (DI Decision, DI Release Control).
4. **DI Decision, węzeł suity, działa dla jednej osoby na jej komputerze.** DI Team i „czyja kolej” wymagają usługi.
5. **DI Release i DI Release Control nie są połączone.** DI Release nie czyta flag z DI Release Control.

## 2. Repozytoria: każda część suity w osobnym repozytorium

### Decyzja właściciela (2026-11-22)

**Każda część suity ma własne repozytorium.** Powód: łatwiej aktualizować, zmieniać i korelować wersje
poszczególnych części. Pierwotna propozycja tego planu (jedno `di-platform` na wszystkie nowe usługi) jest
odrzucona; zostaje po niej tylko troska o koszt utrzymania wielu repo przez jedną osobę, na którą odpowiadają
trzy warunki niżej.

- **Istniejące produkty zostają w swoich repozytoriach**, bez przenoszenia kodu i bez zmiany nazw.
- **Kontrakt wychodzi do własnego repo `di-contract`** (D-P3, zadanie X3 planu programu).
- **Każda nowa usługa i każdy nowy produkt dostaje własne repo** z prefiksem `di-`.
- **DI Team nie dostaje repo na start**: zaczyna jako ekran konsoli DI Decision (T3); repo dopiero, jeśli zapadnie
  decyzja o osobnym produkcie (G6/P1).
- **tf zostaje osobno zawsze** (`15-jedna-platforma.md` §1).

### Trzy warunki, żeby osobne repo nie kosztowały za dużo

1. **Szablon repo usługi (`di-service-template`).** Jedno repo-wzorzec: CI, wydania z Conventional Commits,
   przypięta kopia kontraktu ze skryptem synchronizacji, weryfikacja tokenu usługi tożsamości, podpisywanie
   i odbiór zdarzeń, instrukcje dla agentów. Każde nowe repo powstaje z szablonu.
2. **Manifest suity.** Osobne repo same nie dają korelacji wersji. W `di-contract` powstaje plik `suite.yaml`:
   wydanie suity → wersja każdego produktu i wersja kontraktu, którą ten produkt ma przypiętą; test w CI sprawdza,
   że zestaw jest spójny. Dziś takiego miejsca nie ma i dlatego kopie kontraktu rozjechały się od 0.4.0 do 0.14.0.
3. **Repo powstaje wtedy, gdy jest co do niego włożyć**, nie na zapas.

### Lista repozytoriów

| Repo | Produkt | Stan | Kiedy założyć | Kto zakłada |
|---|---|---|---|---|
| pdi | DI Decision (+ ekran DI Team na start) | jest | — | — |
| ci_for_sdlc | DI Definition | jest | — | — |
| evdt-service-shipscope | DI Release | jest | — | — |
| evdt-shipscope-flags | DI Release Control | jest | — | — |
| tf | DI Agent Factory | jest | — | — |
| qa-platform | DI Quality (kandydat, pyt. 7) | jest | — | — |
| sprintdeck | poza suitą; pokój refinementu, jeśli D-P11 | jest | — | — |
| **di-contract** | kontrakt + manifest suity | do założenia | **teraz** (krok 6) | właściciel |
| **di-service-template** | szablon repo usługi (nie produkt) | do założenia | **teraz** (krok 13a), po decyzji o stosie | właściciel |
| **di-identity** | usługa tożsamości suity i Admin Console (usługi wspólne) | do założenia | **teraz** (krok 14) | właściciel |
| **di-channels** | DI Channels | do założenia | po D-P9 (krok 16) | właściciel |
| di-model-gateway | DI Model Gateway | później | start fali z bramką modeli | właściciel |
| di-ai-registry | DI AI Registry | później | razem z bramką modeli | właściciel |
| di-assistant | DI Assistant | później | po kanałach i bramce `operational-ai` | właściciel |
| di-team | DI Team | tylko jeśli osobny produkt | po pierwszym zespole (G6/P1) | właściciel |
| di-admin | DI Admin Console | nie teraz (DS3, 2026-12-08): konsola zostaje w di-identity | gdy konsola dostanie własne dane albo własny rytm wydań (DS3) | właściciel |

Nazwy nowych repo różnią się od roboczych z planu programu (`ai-gateway`, `ai-registry`, `assistant`, `channels`,
`team`): prefiks `di-` i nazwa produktu z D-P8. Do potwierdzenia przy zakładaniu.

### Dlaczego nie monorepo „Suite”

| Powód | Szczegół (stan z repozytoriów) |
|---|---|
| Cztery stosy | Python + uv (pdi, qa-platform, tf), monorepo TypeScript z npm workspaces (ci_for_sdlc), Node + Fastify + Postgres (ShipScope), NestJS + Prisma (Flags), Next.js + Supabase (sprintdeck). Wspólne repo nie daje wspólnego kodu, tylko wspólny katalog |
| Wydania | ShipScope i Flags wydają się **przy każdym pushu na `main`** (commit `chore(release)`, tag `vX.Y.Z`, typ commita decyduje o wersji). W monorepo trzeba by przepisać oba mechanizmy na wydania per katalog z tagami z prefiksem i filtrami ścieżek; tf ma własne tagi `v22.x`, pdi taguje `contract-v…` |
| Przypięte kopie kontraktu | Trzy pliki przypięć wskazują `dbqm45/pdi` i konkretny commit. Po przeniesieniu wszystkie odwołania i skrypty synchronizacji trzeba zmienić naraz |
| Widoczność | pdi, ci_for_sdlc, ShipScope, tf, qa-platform są publiczne; Flags i sprintdeck prywatne. Monorepo ma jedną widoczność |
| Instalacja fabryki | tf instaluje się z adresu repo i referencji; użytkownicy fabryki musieliby klonować całą suitę |
| Reguły pracy | Każde repo ma własne instrukcje dla agentów i własne reguły commitów; ci_for_sdlc wymaga PR po każdej pracy. Jedno repo to jedne reguły albo reguły per katalog |
| Zasada produktu | „Każdy produkt da się uruchomić i sprzedać osobno” jest łatwiejsza do utrzymania, gdy granicą jest repo i kontrakt |

Koszt migracji do monorepo szacuję na 2–3 tygodnie pracy bez żadnej nowej funkcji [założenie; nie rozpisywałem
kroków], z ryzykiem zepsucia wydań w czterech repo.

### 2a. Tożsamość: jedna usługa dla całej suity (decyzja 2026-11-22)

Wzorzec wzięty z pakietów takich jak Adobe Creative Cloud (opis z ogólnej wiedzy o produkcie, bez sprawdzania
dokumentacji): aplikacje nie mają własnego logowania, tylko proszą centralną usługę tożsamości o token
(OAuth / OpenID Connect); konto może być federowane z dostawcą tożsamości firmy; administrator klienta w jednej
konsoli przypisuje ludziom produkty, a uprawnienie do produktu jest oddzielone od tożsamości.

Co z tego bierzemy:

- **Jeden wystawca tokenów.** Każda aplikacja suity ufa usłudze tożsamości suity, a ta federuje do dostawcy klienta
  (Atlassian, GitHub, Microsoft, Google). Aplikacja zna jeden adres i jeden format tokenu.
- **Trzy osobne rzeczy:** organizacja, osoba, uprawnienie do produktu („ta osoba ma DI Release jako edytor”).
  Dziś ci_for_sdlc trzyma organizacje i role u siebie, a Flags bierze rolę z tokenu dostawcy.
- **Jedno miejsce dla administratora klienta**: Admin Console (niżej).

Czego nie bierzemy: własnej bazy haseł i własnego silnika logowania pisanego od zera.

Przejście istniejących aplikacji jest stopniowe i każde to osobny PR: Flags (ma już ogólny OIDC, więc wystarczy
wskazać nowego wystawcę), konsola DI Decision przy przejściu na usługę, ci_for_sdlc (dziś Atlassian), ShipScope
(dziś GitHub). Dotychczasowe logowanie zostaje do czasu przełączenia.

### 2b. Admin Console (dopisane 2026-11-22)

Stan 2026-11-22: nie istnieje. Ustawienia administratora są dziś rozproszone: organizacje, role i panel operatora
w DI Definition, ustawienia i audyt w DI Release, reguły i powiadomienia w DI Release Control; DI Decision nie ma
żadnych ustawień w interfejsie.

Stan 2026-12-08: AC1–AC4 zrobione w `dbqm45/di-identity` (strony organizacji, osób i ról, Applications,
Connections, Operating model i Channels; szczegóły w §8.2). Konsola zmienia ustawienia trzech usług, ale nie trzyma
ich kopii, więc zostaje w di-identity bez osobnego repo `di-admin` (decyzja DS3 w [`decyzje.md`](decyzje.md), z
warunkami powrotu: własne dane konsoli, własny rytm wydań albo przewaga kodu innych usług w di-identity).

**Co to jest.** Jedno miejsce, w którym administrator klienta konfiguruje suitę. Nazwa produktu: DI Admin Console
[nazwa robocza, do potwierdzenia jak pozostałe]. Usługa wspólna, widoczna tylko dla administratorów.

**Gdzie mieszka.** Na start jako interfejs usługi tożsamości w repo `di-identity`: pierwsze rzeczy, którymi się
administruje (organizacja, ludzie, uprawnienia do produktów), to dane tej usługi. Osobne repo `di-admin` dopiero
wtedy, gdy konsola zacznie zarządzać ustawieniami kilku usług naraz (po AC3–AC4 rozstrzygnięte: nie teraz, DS3).

**Zakres, w kolejności budowy:**

| Etap | Co administrator ustawia | Dane należą do |
|---|---|---|
| AC1 | organizacja, użytkownicy, zaproszenia; uprawnienie osoby do produktu z rolą; podłączenie dostawcy tożsamości klienta; dziennik zmian ustawień | di-identity |
| AC2 | połączenia między aplikacjami: tokeny usług, sekrety podpisywania zdarzeń, stan i wiek połączenia | di-identity (tokeny), aplikacje (stan) |
| AC3 | operating model: zatwierdzający i zastępca per typ decyzji, terminy, godziny ciszy | DI Decision |
| AC4 | kanały: instalacja Slacka albo Teams, polityka powiadomień | di-channels |
| później | lista zatwierdzonych modeli i limity kosztu; rozliczenia | DI Model Gateway i inne |

**Zasady.**

- Ustawienie ma jednego właściciela. Konsola pokazuje je i zmienia przez API aplikacji-właściciela; nie trzyma
  własnej kopii (ta sama zasada co przy decyzjach, §3a).
- Ustawienia specyficzne dla produktu (np. reguły flag, źródła w DI Definition) zostają w produkcie; konsola do
  nich odsyła.
- Każda zmiana ma autora z sesji i trafia do dziennika (wzorzec z DI Release Control); dostęp awaryjny jak tam.
- Aplikacja działająca poza suitą zachowuje własne ustawienia i własny ekran administratora.

### Co się dzieje z wydaniami, CI i kopiami kontraktu

| Obszar | Co zostaje | Co się zmienia |
|---|---|---|
| Wydania produktów | bez zmian w każdym repo | nic |
| Kontrakt | format, SemVer, tagi `contract-v<wersja>`, test zgodności bajt w bajt u konsumentów | źródłem staje się `di-contract`; workflow `contract-release.yml` przenosi się tam; w pdi zostaje przypięta kopia jak u innych |
| Przypięte kopie | mechanizm (`tools/pdi-contract.json` w tf, `scripts/pdi-contract.json` w ci_for_sdlc, schematy w `server/schemas/` ShipScope) | pole `repo` na `dbqm45/di-contract` i wersja na bieżącą: trzy małe PR; Flags i qa-platform dostają kopię dopiero przy pierwszym zdarzeniu |
| CI | bez zmian w każdym repo | każde nowe repo dostaje CI z szablonu; `di-contract` dostaje walidację schematów, przykładów i manifestu suity |
| Korelacja wersji | — | `suite.yaml` w `di-contract`: wydanie suity → wersje produktów i przypiętego kontraktu |
| Historia | zostaje | `di-contract` zaczyna z historią katalogu `contract/` (wyciętą z pdi) albo od zera z odnośnikiem; do decyzji przy X3 |

Koszt: wydzielenie kontraktu (rząd 2–3 dni razem z PR u konsumentów), szablon repo usługi (2–3 dni), potem każde
nowe repo z szablonu rząd godzin [założenia].

## 3. Co odblokowuje resztę

```
decyzje właściciela (§6)
   │
   ├─ A. kontrakt: konsumenci na bieżącej wersji → repo di-contract → 0.15 (przebiegi, konsultacja, wynik testów)
   │        │
   │        ├─ C. DI Team „Now” (odczyt) w konsoli DI Decision
   │        └─ E. DI Quality jako dowód na bramce
   │
   ├─ B. tożsamość: jedna osoba i organizacja w suicie (di-identity)
   │        │
   │        ├─ D. DI Channels: instalacja + „dodaj pytanie” + „czeka na Ciebie”
   │        └─ konsola DI Decision jako usługa dla zespołu (wymaga też DA4)
   │
   └─ P1. operating model: kto zatwierdza bramki (dokument, nie kod)
```

| Element | Dlaczego blokuje | Co blokuje |
|---|---|---|
| **A. Kontrakt** | każde nowe połączenie to nowe pole albo zdarzenie; konsumenci są 1–10 wersji w tyle | DI Team (T1), DI Quality w suicie, DI Channels (akcje idą przez kontrakt), Registry |
| **B. Tożsamość** | karta „Started by”, „czeka na Ciebie”, powiązanie osoby z komunikatora i decyzja z komunikatora wymagają jednej osoby w całej suicie | DI Channels, DI Team dla wielu osób, konsola jako usługa, DI Assistant |
| **P1. Operating model** | bramki nie mają nazwanych zatwierdzających ani SLA | powiadomienia „czeka na Ciebie” (do kogo?), eskalacja (T7), bramka operacyjna |
| **Konsola jako usługa (DA4)** | DI Decision działa lokalnie dla jednej osoby | DI Team poza jednym komputerem, decyzja z komunikatora (CH3) |
| **Kanał (D-P9)** | nie wiadomo, Slack czy Teams | cały moduł kanałów |

### Kolejność

1. **Etap 0, decyzje** (§6). Bez nich nie zaczynać B, D i E.
2. **Etap 1, porządek w kontrakcie** (A): konsumenci na 0.14.0, potem wydzielenie `di-contract`, potem 0.15.
   Nie zależy od żadnej otwartej decyzji poza D-P3.
3. **Etap 2, równolegle:** tożsamość (B) w `di-identity`; „Now” tylko do odczytu w lokalnej konsoli (C, kroki
   T1–T3); operating model (P1); pytania od ludzi w aplikacji DI Definition (R1, bez komunikatora).
4. **Etap 3, kanał** (D): CH1 (instalacja, powiązanie tożsamości, „dodaj pytanie”), potem CH2 („czeka na Ciebie”).
5. **Etap 4:** konsola DI Decision jako usługa (po DA4), „Ask team” (T4), decyzja z komunikatora (CH3).
6. **Później, wg planu programu:** Model Gateway, AI Registry, bramka `operational-ai`, flaga `ai-feature`,
   DI Assistant.

### Co można robić równolegle, niezależnie od powyższego

- DI Release: zbadanie niestabilnego testu parsera pliku flag; konektor odczytu flag z DI Release Control (jest
  w roadmapie ShipScope jako „flag-platform connector”).
- DI Release Control: decyzja o hostingu i pierwszy konsument (otwarte pytanie nr 2 w PRD).
- DI Agent Factory: prośby o bramki B4/B5 z fazy dostawy; `tf standard` (odłożone, do porównania z `tf status`).
- DI Definition: pierwszy płatny przebieg ewaluacji recenzenta (wstrzymany, brak klucza); termin przeglądu przy
  zaakceptowanym ryzyku (opisany w dokumentach, nieobecny w kodzie).
- DI Decision: aktualizacja linii stanu w README (mówi o kontrakcie 0.13.0 i dacie 2026-10-28).

### Czego nie zaczynać przed decyzją

- `di-identity` przed zapisem decyzji o silniku i stosie (krok 13; pyt. 4a);
- czegokolwiek ze Slackiem albo Teams (pyt. 2, 3);
- warstwy spotkania refinementu (pyt. 6);
- zdarzenia `test-result` i połączeń DI Quality (pyt. 7);
- konsoli jako usługi (pyt. 5 i DA4).

## 3a. Decyzje: każda aplikacja u siebie, suita widzi wszystkie (dopisane 2026-11-22)

Zasada właściciela: aplikacje takie jak DI Agent Factory i DI Definition działają także poza suitą, więc **każda
trzyma swoje decyzje u siebie**; jako członek suity **udostępnia je pozostałym**.

### Stan (sprawdzony w kodzie pdi i tf, bez uruchamiania)

| Skąd decyzja | Gdzie jest zapisana | Czy widzi ją wyszukiwarka suity (`find_decisions` w pdi) |
|---|---|---|
| bramka zatwierdzona w DI Decision | rejestr pdi (`DEC-n.md`) | tak |
| decyzja o zmianie w trybie pdi fabryki | `docs/project/changes/CHG-n/decisions.md` w repo produktu | tylko gdy sesja miała serwer MCP pdi i agent ją przesłał (`record_decision`); inaczej czeka jako niewysłana |
| decyzja w zwykłej sesji fabryki | `docs/project/decisions.md` (D-NNN), `decisions.md` zadania, ADR | nie |
| decyzja przy pytaniu w DI Definition | baza DI Definition | tylko decyzje o odpowiedziach znalezionych przez AI (`decision.recorded`, typ `finding.auto_close`), gdy przestrzeń jest połączona z pdi; wysyłki pozostałych nie znalazłem |

- `find_decisions` przeszukuje tylko pliki rejestru pdi: ustalenie, uzasadnienie, rodzaj, opcje, założenia,
  zależności, tagi; dopasowanie fragmentów słów, bez dowodów i skutków, bez szukania po znaczeniu.
- Decyzja D2/R1 („pdi indeksuje decyzje z repo, nie kopiuje”) nie jest tak zrealizowana: w pdi nie ma kodu, który
  czyta `decisions.md` z repozytoriów; działa kopiowanie przez MCP.
  Zapis decyzji poprawiony w D6: DD1 w [`decyzje.md`](decyzje.md) zastępuje „odczyt z repo” publikacją zdarzeniem.
- Ile decyzji faktycznie jest w rejestrze, nie dało się policzyć: rejestr leży na komputerze właściciela.

### Model

1. **Źródłem prawdy jest aplikacja, w której decyzja zapadła.** Zapis lokalny zawsze, także bez suity. Fabryka i
   DI Definition już to mają.
2. **Jeden format:** Decision Record z kontraktu (znacznik `record: decision` w nagłówku, DR1). Lokalny
   identyfikator zostaje (`D-012`, `CHG-12/D1`); wpis dostaje pole pochodzenia: aplikacja, repo albo przestrzeń,
   ścieżka, commit.
3. **W suicie aplikacja publikuje decyzję zdarzeniem `decision.recorded`** (jest w kontrakcie; DI Definition już
   je wysyła). Poza suitą nie wysyła nic i nic nie traci.
4. **DI Decision jest indeksem suity, nie drugim źródłem prawdy.** Przyjmuje zdarzenie, nadaje numer `DEC-n`,
   trzyma treść do wyszukiwania i link do źródła. Zmiana decyzji idzie zawsze przez aplikację-właściciela.
5. **Pozostali członkowie czytają z indeksu i trzymają lokalną pamięć podręczną tylko do odczytu** (decyzja
   właściciela 2026-11-22). Wyszukiwanie przez MCP i API DI Decision; aplikacja, której decyzja dotyczy, dostaje
   zdarzenie (`decision.recorded`, `decision.basis_invalidated`). Pamięć podręczna pozwala pracować bez połączenia
   z suitą, a nie jest drugim rejestrem:
   - **zawartość:** decyzje innych aplikacji z tego samego zakresu (organizacja, projekt albo repo), w formacie
     Decision Record, z numerem `DEC-n`, pochodzeniem i datą pobrania;
   - **tylko odczyt:** aplikacja nie edytuje cudzej decyzji; zmiana idzie do aplikacji-właściciela, a pamięć
     podręczna dostaje nową wersję przy następnym odświeżeniu. Każdy plik ma znacznik „kopia, nie edytuj”,
     a sprawdzenie w CI aplikacji odrzuca ręczną zmianę;
   - **odświeżanie:** przy starcie sesji albo zadania i na żądanie, przyrostowo od ostatniego pobrania; decyzje
     zastąpione i unieważnione też są pobierane, żeby kopia nie pokazywała nieaktualnej decyzji jako obowiązującej;
   - **bez połączenia:** aplikacja używa ostatniej kopii i pokazuje jej wiek; własne decyzje zapisuje lokalnie
     i dosyła po powrocie połączenia (pkt 6);
   - **poza gitem:** pamięć podręczna leży poza plikami śledzonymi (w fabryce obok `.tf/cache/`), więc nie trafia
     do historii repo i nie rozjeżdża się tak jak przypięte kopie kontraktu;
   - **poza suitą:** pamięci podręcznej nie ma i aplikacja widzi tylko własne decyzje.
6. **Dołączenie do suity i przerwy w łączności:** aplikacja dosyła zaległe decyzje (fabryka ma już listę
   „niewysłanych”); zapis jest idempotentny po pochodzeniu, więc ponowne wysłanie niczego nie dubluje.
7. **Spec, plany i taski zostają w gicie przy zmianie**, bez indeksowania w suicie; fabryka przeszukuje je lokalnie
   przed nowym zadaniem.

### Kroki (każdy to jeden PR; niezależne od otwartych decyzji, równolegle z etapem 2)

| # | Repo | PR | Wynik | Zależy od |
|---|---|---|---|---|
| D1 | di-contract (albo pdi przed wydzieleniem) | pole pochodzenia w Decision Record i w `decision.recorded`; reguła idempotencji | decyzja z dowolnej aplikacji ma jednoznaczne źródło | krok 9 planu albo osobne wydanie kontraktu |
| D2 | pdi | odbiornik przyjmuje `decision.recorded` od każdego członka suity i indeksuje wpis z linkiem do źródła | jeden indeks decyzji suity | D1 |
| D3 | tf | rdzeń zapisuje D-NNN i ADR w formacie Decision Record; w suicie wysyła `decision.recorded`, poza suitą tylko zapis lokalny; dosyłanie zaległych | decyzje z codziennej pracy fabryki trafiają do indeksu | D1 |
| D4 | pdi | `find_decisions` szuka też w dowodach i skutkach, filtruje po aplikacji źródłowej, zwraca link do źródła | wyszukiwarka obejmuje całą suitę | D2 |
| D5 | ci_for_sdlc | `decision.recorded` w nowej wersji kontraktu z polem pochodzenia, także dla rozstrzygnięcia pytania, przyjęcia ryzyka i odrzucenia (dziś tylko odpowiedzi znalezione przez AI) | wszystkie decyzje DI Definition w indeksie | D1, krok 3 planu |
| D7 | pdi | odczyt przyrostowy indeksu: decyzje zmienione od podanego znacznika, z filtrem zakresu, razem z zastąpionymi i unieważnionymi | źródło dla pamięci podręcznej | D2 |
| D8 | tf | lokalna pamięć podręczna decyzji suity tylko do odczytu: pobranie przy starcie sesji i na żądanie, wiek kopii widoczny, przeszukiwana razem z lokalnymi `decisions.md` przed zadaniem | fabryka zna decyzje innych aplikacji także bez połączenia | D3, D7 |
| D9 | ci_for_sdlc | ta sama pamięć podręczna w DI Definition: decyzje spoza aplikacji widoczne przy ustaleniu i pytaniu, oznaczone jako pochodzące z suity | spójność definicji uwzględnia decyzje z fabryki i z bramek | D5, D7 |
| D6 | pdi | uzgodnienie zapisu D2/R1 w `decyzje.md` z tym modelem (publikacja zdarzeniem zamiast odczytu z repo) | dokumenty mówią to, co robi kod | — |

Stan 2026-11-23: **D1 zrobione** (di-contract #5, kontrakt 0.16.0: pole `origin`, reguła idempotencji w
`decision-record.md` §8; do tego 0.17.0, di-contract #6: `source.kind` `tf` i `shipscope`, bez czego decyzji z tych
aplikacji nie dało się zapisać). **D2 zrobione** w pdi (kontrakt przypięty na 0.17.0): `decision.recorded` od
ci_for_sdlc, tf i ShipScope, każdego typu; nowi nadawcy muszą podać `origin`; idempotencja po
`app` + `scope` + `local_id`, zmiana treści = nowa wersja zastępująca poprzednią.
**D4 zrobione** w pdi ([plan](plan-d4-wyszukiwanie-suity.md)): `find_decisions` szuka też w dowodach, skutkach,
sposobie potwierdzenia, odpowiedziach i numerze u właściciela, filtruje po aplikacji źródłowej (`app`) i zwraca
`app`, `link` do oryginału i `origin`.
**D7 zrobione** w pdi ([plan](plan-d7-odczyt-przyrostowy.md)): `Registry.changes_since`, polecenie
`pdi-records changes` (JSON, dla hooka fabryki) i narzędzie MCP `list_decision_changes` — decyzje zmienione od
znacznika `<changed_at>/<id>`, razem z zastąpionymi, z filtrami `project`, `app`, `scope`, każda z plikiem Decision
Record (`text`). API HTTP razem z usługą pdi (DA4).

Stan 2026-11-24: **wszystkie kroki D1–D9 zrobione.**
**D3 zrobione** w tf (#412, mode-pdi): hook `decision_publish.py` wysyła zaakceptowane wiersze D-NNN i ADR jako
`decision.recorded` z `origin` (repo, ścieżka, commit), stan wysłanych poza gitem, ponawianie przy 5xx; pliki w repo
bez zmian (warstwa publikacji).
**D5 zrobione** w ci_for_sdlc (#149): do pdi idzie każda decyzja o znalezisku — rozstrzygnięcie, przyjęcie ryzyka,
odrzucenie, potwierdzenie i wycofanie, obok odpowiedzi ze źródeł (A2b) — z `origin` (przestrzeń, `<KEY>/<finding>`),
kontrakt 0.17.0.
**D8 zrobione** w tf (#416): hook `decision_cache.py` trzyma kopię indeksu w `.tf/cache/suite-decisions/` (tylko do
odczytu, znacznik „nie edytuj”, wiek kopii w kontekście sesji), odświeżaną przyrostowo przez `pdi-records changes`;
`search` przeszukuje ją razem z lokalnymi decyzjami.
**D9 zrobione** w ci_for_sdlc (#150): ta sama kopia (`CI_SUITE_DECISIONS_CMD`), odświeżana przy starcie, co 15 min
i na żądanie; strona historyjki pokazuje decyzje zmiany i wyszukiwanie, z aplikacją, stanem i wiekiem kopii.
**D6 zrobione** w pdi: decyzja DD1 w [`decyzje.md`](decyzje.md), D2/R1 z odsyłaczem.
Do zrobienia później: kopia czyta dziś polecenie lokalne, bo rejestr pdi leży na komputerze właściciela; API HTTP
zastąpi je z usługą pdi (DA4). Decyzje suity jako źródło odpowiedzi AI w DI Definition — osobny krok.

Później: DI Release, DI Release Control i DI Quality publikują swoje decyzje tym samym zdarzeniem i dostają tę samą
pamięć podręczną, gdy będą miały
co publikować (np. zmiana flagi na PROD, przyjęcie wyniku testów). Szukanie po znaczeniu dopiero, gdy DI Decision
będzie usługą z bazą (DA4).

## 3b. Kto dostaje sprawę i co, gdy zespół milczy (dopisane 2026-11-22)

Pytania właściciela: jak sprawić, żeby wiadomości trafiały do właściwych osób, a nie do wszystkich; co zrobić, gdy
z dziesięciu osób odpowiedzą dwie i sprawa wisi tydzień; czy decyzje mają termin ważności; czy wisząca decyzja
blokuje zadanie.

### Zasady

1. **Decyduje jedna, nazwana osoba; zespół doradza.** To nie jest głosowanie, więc nie ma progu głosów ani kworum.
   Dwie odpowiedzi z dziesięciu to dwie opinie, a milczenie pozostałych to brak sprzeciwu. (Zgodne z ustaleniami
   „Ask team” w `TODO.md`: decydent się nie zmienia.)
2. **Powiadomienie wynika z roli w sprawie, nie z bycia w zespole:**

   | Rola w sprawie | Ile osób | Jak dociera |
   |---|---|---|
   | decydujesz | jedna | od razu, osobnym kanałem, z terminem i jedną akcją |
   | jesteś pytany | 2–4 wskazane | od razu, z terminem zamknięcia |
   | informowany | reszta | skrót zbiorczy raz dziennie albo tylko tablica, bez powiadomienia |

3. **Skąd wiadomo, kto jest kim:** decydent z operating modelu (typ decyzji → rola → osoba); pytani wskazani przez
   decydenta albo wynikający z własności (kto uruchomił zadanie, właściciel modułu); reszta nie dostaje nic.
4. **Kanał „decydujesz” musi być czysty:** każda wiadomość w nim wymaga działania. Miara: odsetek takich
   wiadomości zamkniętych bez decyzji; gdy rośnie, routing jest zły.
5. **Każde pytanie ma termin zamknięcia zależny od odwracalności** [wartości wyjściowe do potwierdzenia
   w operating modelu]: 1–2 dni robocze dla decyzji łatwej do cofnięcia, 3–5 dla trudnej. Tydzień nie jest
   wartością domyślną.
6. **Opcja domyślna po terminie:** pytający podaje ją przy pytaniu („jeśli do czwartku nikt nie zaprotestuje,
   robimy A”). Po terminie obowiązuje bez dodatkowego kroku, o ile decyzja jest łatwa do cofnięcia; przy trudnej
   decydent musi ją potwierdzić.
7. **Gdy milczy decydent:** eskalacja według operating modelu (zastępca, potem przełożony), nie czekanie.
8. **Pytanie wygasa, decyzja nie.** Decyzja ma datę przeglądu (`review_by`) i warunki unieważnienia przy założeniach
   (`invalidated_if`); oba pola są już w Decision Record.
9. **Blokowanie zależy od odwracalności:** przy decyzji łatwej do cofnięcia agent idzie dalej z opcją rekomendowaną,
   oznaczoną jako tymczasowa (najlepiej za flagą), i poprawia, jeśli decyzja wyjdzie inna. Decyzja trudna do
   cofnięcia (wydanie na PROD, model danych, bezpieczeństwo, koszt) blokuje, ale tylko tę część pracy, która od
   niej zależy. Koszt czekania jest widoczny na karcie.

### Skąd ten wzór

Praktyki znane z innych organizacji (z ogólnej wiedzy, bez sprawdzania źródeł): lazy consensus w projektach Apache
(brak sprzeciwu w 72 godziny oznacza zgodę), okres ostatnich uwag w procesie RFC Rusta, „rough consensus” w IETF
(liczą się nierozwiązane sprzeciwy, nie głosy), podział decyzji na odwracalne i nieodwracalne w Amazonie, jedna
osoba bezpośrednio odpowiedzialna (DRI w GitLabie, modele DACI i RAPID), pytanie o sprzeciw zamiast o poparcie
w socjokracji. Wspólne: jeden decydent, termin, milczenie jako zgoda, tempo zależne od odwracalności.

### Kroki (każdy to jeden PR)

| # | Repo | PR | Wynik | Zależy od |
|---|---|---|---|---|
| N1 | pdi | **zrobione 2026-12-07** (`dbqm45/pdi#266`, `dbqm45/di-contract#61`, `dbqm45/di-channels#24`; decyzja OM3): `operating-model.yaml` w rejestrze z decydentem i zastępcą per typ decyzji (zastępca przy nieobecności albo po terminie, nigdy na typie chronionym bez zgody), terminy w dniach roboczych, rola właściciela usługi z katalogu AN4 (`inform` albo `may`); kontrakt 0.34.0: `authority` w decyzji; przypomnienia idą do osób z modelu (pole `to`) | routing i terminy mają źródło | treść od właściciela (pyt. 9) |
| N2 | di-contract (albo pdi przed wydzieleniem) | pole `reversibility` w decyzji (jest na liście w `TODO.md`, niezrobione); w pytaniu: `closes_at`, `default_option`, lista pytanych; znacznik decyzji tymczasowej | dane dla terminów, opcji domyślnej i blokowania | razem z `consulted` (T4) |
| N3 | pdi, di-channels | **zrobione 2026-11-22 wg OM1** (zamiast pierwotnego opisu: przy jednym zatwierdzającym bramka nie zamyka się sama i nie ma do kogo eskalować): przypomnienia przed terminem i w dniu terminu, „po terminie”, zmiana „wstrzymana” po 2 × terminie, „do przeglądu” po 4 × terminie; terminy z tabeli OM1 w kodzie, nie z pól kontraktu (N2) | nic nie wisi bez końca | N1, N2 (obejście: terminy OM1 na sztywno) |
| N4 | tf | faza idzie dalej z opcją rekomendowaną jako tymczasową, gdy decyzja jest łatwa do cofnięcia; zatrzymuje tylko zależną część przy trudnej | wisząca decyzja nie blokuje całości | N2 |
| N5 | di-channels | **zrobione 2026-12-06** (`dbqm45/pdi#263`, `dbqm45/di-channels#23`, wydanie 0.1.7): trzy poziomy powiadomień (decydujesz, jesteś pytany, informowany) w polityce powiadomień; miara czystości kanału „decydujesz” w `pdi-stats` (próg ostrzeżenia 20%) | wiadomości trafiają do właściwych osób | krok 17 (CH2), N1 (obejście: właściciel z katalogu AN4 jest informowany i proponowany w „Ask team”, nie zatwierdza) |

## 3c. AI Native IT: czego brakuje w suicie (dopisane 2026-11-23)

Źródło: opis kierunku „AI Native IT” przekazany przez właściciela, zapisany bez zmian w
[`zrodla/2026-11-23-ai-native-it.md`](zrodla/2026-11-23-ai-native-it.md). Opis obejmuje całe IT w ośmiu obszarach:
Service Desk, SDLC, operacje, ITSM, wiedza, bezpieczeństwo, platforma AI, role. Porównanie z suitą zrobione na
dokumentach (ten plan, [`plan-program-ai-wg-aplikacji.md`](plan-program-ai-wg-aplikacji.md), `decyzje.md`,
[ADR 17](17-tozsamosc-suity.md)), bez przeglądu kodu pod tym kątem.

### Decyzja o zakresie (DS1, 2026-11-23)

**Suita zostaje przy delivery** (obszar ② opisu, z tym, czego delivery potrzebuje z obszarów ⑤–⑦). Pozostałe
obszary IT są zapisane niżej jako opcja do rozważenia po zakończeniu tego planu; nic z nich nie wchodzi do kroków.

### Co suita już pokrywa

| Z opisu | W suicie |
|---|---|
| ② cały cykl SDLC | DI Definition (wymagania), DI Agent Factory (architektura, kod, przegląd), DI Quality (testy), DI Release i DI Release Control (wdrożenie, flagi), DI Decision (bramki) |
| Human Approval | bramki B1–B5, OM1, terminy i stan „wstrzymana” (N3), „czeka na Ciebie” w Slacku (krok 17) |
| Poziomy autonomii i governance | DA1/DA2: poziomy 3→0 per typ decyzji, próg 95%, typy chronione; pas governance blokuje B5 (DZ8) |
| Evaluation Framework | `eval_gate.py` w tf, `targets` jako warunek B5 (P4) |
| AI Gateway, zarządzanie modelami | `models_approved` w tf; DI Model Gateway i DI AI Registry w planie programu, bez repo |
| Secure sandbox | kontener fazy (DZ9), osobna aplikacja GitHub dla agentów (DZ10) |
| Kill switch, rollback | flaga `ai-feature` z etapami (FL1) — tylko plan |
| Reusable Components | skille i nakładki tf, kontrakt suity |
| KPI delivery | lead time, częstotliwość wdrożeń w DI Release (3 z 4 DORA); koszt fazy `cost_usd` |

### Czego brakuje w obrębie delivery

| # | Brak | Dlaczego ważne dla delivery | Propozycja | Kiedy |
|---|---|---|---|---|
| AN1 | **Tożsamość agenta.** ADR 17 opisuje ludzi i tokeny usług; agent jako podmiot nie występuje | audyt musi odróżniać agenta od człowieka i wskazać człowieka odpowiedzialnego; uprawnienia agenta (T8) potrzebują podmiotu | agent jako podmiot w di-identity: identyfikator, właściciel-człowiek, zakres uprawnień, organizacja; tokeny krótkie jak w DZ10 | dopisać do ADR 17 **przed krokiem 14**, bo model danych tożsamości jeszcze nie powstał — **zrobione 2026-11-23: ADR 17 §2.6, przyjęte jako DI4** |
| AN2 | **Incydenty i domknięcie pętli wdrożenia.** CFR i MTTR (S1); G8 rozstrzygnięte 2026-12-19 (DO7: bez zewnętrznego narzędzia); plan [`plan-an2-incydenty.md`](plan-an2-incydenty.md) 2026-12-19 (kontrakt 0.41.0, odbiór w pdi, decyzja o reakcji w skrzynce, MTTR jako M10, raport po incydencie); **zrobione 2026-12-20**: schemat incydentu i zdarzenia `incident.opened`/`incident.resolved` w kontrakcie 0.41.0 (`dbqm45/di-contract#153`), odbiór `POST /events/monitor` i `pdi-records incident` (`dbqm45/pdi#350`), strona „Incidents” i chroniony typ `incident.response` w kontrakcie 0.42.0 (`dbqm45/di-contract#155`, `dbqm45/pdi#351`), MTTR (M10), raport po incydencie z działaniami jako PRB i narzędzia MCP `incidents`/`open_incident` (`dbqm45/pdi#352`, na serwerze od `dbqm45/di-deploy#82`); instrukcja użytkownika, rozdział „Jak obsłużyć incydent” | bez incydentu powiązanego z wdrożeniem nie ma 4. metryki DORA ani danych do decyzji o rollbacku | zdarzenie incydentu w kontrakcie (otwarcie, rozwiązanie, powiązane wdrożenie i zmiana), źródło przez webhook ogólny; decyzja o rollbacku jako pozycja skrzynki pdi; raport po incydencie jako artefakt zmiany | schemat w kontrakcie razem z D1 (jedno wydanie); źródło: webhook ogólny i zapis w pdi (DO7) |
| AN3 | **Pomiar wartości i baseline.** Dane są rozproszone, nie ma baseline'u sprzed AI ani jednego widoku | opis każe mierzyć autonomię razem z jakością; mamy oba sygnały, ale nikt ich nie składa | metryki z istniejących danych: odsetek autonomii i interwencji per typ decyzji (licznik DA2/A3), jakość (szkice zatwierdzone bez zmian, pętle `not_met` z DZ6), koszt na zmianę (`cost_usd`), lead time (DI Release); baseline zapisany przed pierwszym zespołem pilotażu; widok w konsoli DI Decision; dopisane 2026-12-11 (V. Mysore, ModulithBench: zmiana przez kilka modułów wyszła w całości 3/3 w monolicie i 0/3 w mikroserwisach, wczesny wynik jednego agenta): odsetek zmian dotykających więcej niż jednego repo suity oraz ich reverty i rundy `not_met` wobec zmian w jednym repo — czy wielorepo to u nas realny koszt | po D2 (indeks decyzji); księga wartości w DI AI Registry później; plan: [`plan-an3-pomiar-wartosci.md`](plan-an3-pomiar-wartosci.md) (przyjęty 2026-12-18, DW1–DW5); **zrobione 2026-12-19**: miary M1–M9 tydzień po tygodniu z podstawą (`pdi.value`, MCP `value_report`, `dbqm45/pdi#339`), baseline zamrażany decyzją człowieka `value.baseline` w `value/baseline-<data>.yaml` (MCP `propose_value_baseline`, `dbqm45/pdi#340`), strona „Value” w konsoli i sekcja w `pdi-stats` (`dbqm45/pdi#341`), sprawdzenie na żywo z poprawkami (`dbqm45/pdi#342`), na serwerze od `dbqm45/di-deploy#78`; M5 to udział PR oddanych człowiekowi (liczba rund poprawek wróci, gdy tf wyśle ją w zdarzeniu), M9 bez rollbacków (ShipScope nie przypisuje ich zmianie); zostaje pierwszy baseline na serwerze przed pierwszym zespołem pilotażu (DW5) |
| AN4 | **Katalog usług i właścicieli** (wycinek obszaru ⑤) | N5 kieruje pytania do „właściciela modułu”, a takiego źródła nie ma | plik w kontrakcie: usługa → właściciel → zależności → repo; czytają go DI Channels (routing), DI Release (usługi) i DI Decision (zatwierdzający) | przed N5 — **schemat zrobiony 2026-12-06: kontrakt 0.33.0, `service-catalog.schema.json` (`dbqm45/di-contract#56`)**; odczyt w DI Decision zrobiony tego samego dnia (`dbqm45/pdi#261`: plik `service-catalog.yaml` w rejestrze, właściciel przy bramce jako informacja); odczyt w DI Channels zrobiony tego samego dnia razem z N5 (`dbqm45/pdi#263`, `dbqm45/di-channels#23`: pdi czyta katalog i wysyła właścicieli w skrótach, DI Channels ich pokazuje); odczyt w DI Release zrobiony tego samego dnia (`dbqm45/evdt-service-shipscope#151`, wydanie 0.2.81: plik katalogu w śledzonym repo, rodzaj usługi zamiast ręcznej `service_role`, właściciel jako informacja) — **AN4 zamknięte** |
| AN5 | **Bezpieczeństwo AI w działaniu.** Jest prewencja (hooki tf, sandbox, lista modeli), nie ma reakcji (Z6) | DI Definition i DI Channels czytają tekst od ludzi (Jira, Confluence, Slack od kroku 16): to droga prompt injection | procedura incydentu AI (krótki dokument); treść z zewnątrz oznaczana jako dane w promptach; test z wstrzyknięciem w zestawie ewaluacyjnym recenzenta (C2) | dokument teraz; test przy C2 — **dokument zrobiony 2026-12-06: [`procedura-incydentu-ai.md`](procedura-incydentu-ai.md)**; oznaczanie treści z zewnątrz zrobione tego samego dnia (`dbqm45/di-channels#22`, `dbqm45/ci_for_sdlc#165`: tekst nie zamknie znaczników promptu ani nie doda fałszywego źródła-decyzji); przypadek C2 z fałszywym źródłem-decyzją zrobiony tego samego dnia (`dbqm45/ci_for_sdlc#167`) — **AN5 zamknięte** |
| AN6 | **Wyłącznik agentów, nie tylko funkcji.** FL1 wyłącza funkcję AI w produkcie; nie ma „zatrzymaj wszystkie przebiegi agentów w organizacji” | jeden przycisk na wypadek złego modelu, wycieku albo kosztu | stan organizacji „agenci wstrzymani” w DI Decision, honorowany przez tf przy starcie i w trakcie fazy | razem z honorowaniem stanu „wstrzymana” w trwającej fazie tf — **część w Keycloak zrobiona 2026-11-23** (`agent disable-all` w `di-identity`); **2026-11-30: stan, przycisk i odczyt w pdi, honorowanie przy starcie i w trwającej fazie tf** ([plan](plan-an6-wylacznik-agentow.md)) |
| AN7 | **Autonomia procesu, nie tylko decyzji.** Poziomy DA1 dotyczą pojedynczej decyzji; L4–L5 opisu dotyczą całego procesu | pytanie, kiedy cała zmiana może przejść bez bramek B1–B3, nie ma odpowiedzi | pytanie otwarte (nr 12 w §6), nie krok; mapowanie L0–L5 ↔ poziomy 3→0 w dokumencie operating modelu przy N1 | przy N1 — **połączone z DV2 (§3d)**: polityka „jaka zmiana, jakie bramki” zamiast samego pytania; mapowanie L0–L5 ↔ poziomy DA1 zrobione 2026-12-07 ([16-operating-model.md §13](16-operating-model.md)), polityka zostaje w DV2 część 2 |
| AN8 | **Zmęczenie zatwierdzaniem.** DV1 (zrobione) liczy, ile razy bramka przeszła bez uwag; nie odróżnia „bez uwag po przeczytaniu” od „bez uwag, bo nikt nie czytał” (dopisane 2026-12-11 po przeglądzie artykułów o agentach; poprawione tego samego dnia po zauważeniu DV1) | ludzie zatwierdzają prawie każde pytanie o zgodę, a zmęczeni przestają czytać; Anthropic: tryb auto w Claude Code łapie groźne komendy w 89% przypadków, ludzie przy ręcznych zgodach w 14% [liczby z artykułu N. Babicha, oryginału nie czytałem] — ręczna zgoda przy wszystkim chroni gorzej niż automat plus bramka tam, gdzie decyzji nie da się cofnąć | rozszerzenie `pdi.process` z DV1 o czas: mediana czasu od otwarcia bramki do decyzji i odsetek decyzji szybszych niż czas potrzebny na przeczytanie artefaktu (próg do ustalenia na danych, np. z rozmiaru diffu); bramka zatwierdzana bez uwag **i** szybciej, niż da się przeczytać, to pieczątka — szkic DV1 „uprościć?” dostaje to jako uzasadnienie; przy bramce, która czasem zatrzymuje zmiany, a mimo to bywa zatwierdzana odruchowo, szkic jest inny: „zmniejszyć liczbę pytań w tej bramce” (część do automatu wg ryzyka, DV2 część 2), nie „usunąć”; liczymy per typ bramki i zespół, nigdy per osoba | razem z AN3; plan: [`plan-an8-zmeczenie-zatwierdzaniem.md`](plan-an8-zmeczenie-zatwierdzaniem.md) (2026-12-20); **zrobione 2026-12-21**: pomiar czasu od pierwszego pokazania formularza decyzji (strona bramki albo karta w skrzynce) do zapisu i słów artefaktu w pozycji skrzynki i historii zmiany, bez pomiaru decyzji ze spotkania (`dbqm45/pdi#355`); pieczątka = zatwierdzenie szybsze niż max(30 s, słowa/10), w DV1 per bramka (nigdy per osoba), propozycja `reduce` w skrzynce, B5 tylko z ostrzeżeniem, kolumna „Too fast to read” na stronie Flow (`#356`); M11 na stronie Value, w `value_report` i `pdi-stats` (`#357`); na serwerze od `dbqm45/di-deploy#83`–`#85`; kontrakt bez zmian (0.42.0). Podział na projekty, gdy zmiana dostanie projekt |
| AN9 | **Analiza błędów na prawdziwych przebiegach.** Kategorie błędów agentów są ustalone z góry (`Rework-Cause` w tf: spec-gap, agent-error, requirement-change, unknown); nikt systematycznie nie czyta przebiegów, które poszły źle (dopisane 2026-12-11 po przeglądzie artykułów o ewaluacjach) | nowe rodzaje błędów odkrywa się, czytając przebiegi, nie licząc z góry ustalonych kategorii; pdi widzi przebiegi wszystkich zespołów, więc wzorzec powtarzający się w kilku zespołach widać tylko tu | raz w miesiącu próbka przebiegów do przeczytania w konsoli: zmiany z revertem, z odrzuceniem na bramce, z kilkoma rundami `not_met` (DZ6), najdroższe (`cost_usd`) i kilka losowych; osoba czyta przebieg i zapisuje krótką notatkę (co poszło źle, pierwszy krok, w którym się zepsuło); po kilku rundach notatki grupuje w kategorie i liczy; każda kategoria z naprawą trafia do tf jako scenariusz ewaluacji regresji (plan tf `2026-12-11-przeglad-skilli-i-reprodukcja-bledu.md` pkt 3.4); zasada pomiaru jak niżej: notatki o przebiegu i zespole, nigdy o osobie | po AN3 (te same źródła danych); scenariusze w tf razem z pkt 3 planu tf; plan: [`plan-an9-analiza-bledow.md`](plan-an9-analiza-bledow.md) (2026-12-21); **zrobione 2026-12-22**: próbka miesiąca (zatrzymania na bramkach, rundy `not_met`, incydenty, nieudane przebiegi, koszt, 2 losowe z ziarnem od miesiąca), notatki bez autora i kategorie liczone przez rundy i repozytoria w `run-review/RRRR-MM.yaml` (`dbqm45/pdi#360`); strona Run review (`#361`); kategoria z naprawą jako PRB fabryki w kanale `postmortem`, MCP `run_review`, wiersz w `pdi-stats` (`#362`); na serwerze od `dbqm45/di-deploy#86`–`#87`; kontrakt bez zmian (0.42.0). Scenariusze regresji pisze fabryka z PRB |
| AN10 | **Pytania, których agent nie zadał.** Licznik akceptacji DA2/A3 (zrobiony) mierzy pytania niepotrzebne — szkice zatwierdzane bez zmian podnoszą poziom autonomii; nie ma sygnału w drugą stronę (dopisane 2026-12-11, zawężone tego samego dnia po zauważeniu licznika A3) | licznik A3 tylko podnosi autonomię; decyzja podjęta przez agenta bez człowieka, która potem wraca jako revert albo odrzucenie na bramce, powinna ją obniżać — inaczej autonomia rośnie na danych z jednej strony | wskaźnik **pytań brakujących** per typ decyzji DA2 i zespół: zmiany z revertem albo odrzuceniem na bramce, w których agent nie zadał żadnego pytania, a przyczyna (AN9 albo `Rework-Cause: spec-gap`) wskazuje decyzję podjętą bez człowieka; przy progu — szkic w skrzynce „obniż poziom autonomii dla tego typu decyzji” (decyduje człowiek, jak w DV1) | po AN9 (przyczyny z przeglądu przebiegów); plan: [`plan-an10-pytania-brakujace.md`](plan-an10-pytania-brakujace.md) (2026-12-29); **zrobione 2026-12-29**: decyzje automatu zawetowane albo zastąpione przez człowieka (co najmniej 2 i ponad 10% z ostatnich 30) dają propozycję poziomu o jeden wyżej i blokują obniżenie, strona Autonomy z pełnym raportem (`dbqm45/pdi#383`); notatka AN9 „agent powinien był zapytać” przy zmianie zatrzymanej na bramce bez pytań, liczby per bramka i repozytorium na Run review, w MCP, `pdi-stats` i zgłoszeniu do fabryki, bez zmiany poziomów (`#384`); na serwerze od `dbqm45/di-deploy#134`–`#135`; kontrakt bez zmian (0.44.0). Reverty i `Rework-Cause` czekają na dostawcę danych z gita |
| AN11 | **Jakość wyszukiwania decyzji.** D4 (zrobione) rozszerzyło `find_decisions`, ale nikt nie mierzy, czy znajduje właściwą decyzję (dopisane 2026-12-11 po artykule „AI Engineering Interview Questions”) | agent dostaje decyzje z wyszukiwarki (DV3, `pdi-decisions` w tf); decyzja nieznaleziona to decyzja zignorowana, a błąd wyszukiwania wygląda wtedy jak błąd agenta | zestaw wzorcowy ok. 50 pytań z oczekiwanym numerem DEC (w tym zastąpione, synonimy, kody komponentów); trafienie w pierwszej piątce (Recall@5) i pozycja pierwszego trafienia (MRR) per pytanie, nie tylko średnia; test bez sieci w `tests/`, spadek blokuje zmianę wyszukiwania; zestaw rośnie z pytań, na które wyszukiwarka nie znalazła odpowiedzi (AN9) | przy najbliższej zmianie `find_decisions` — **zrobione 2026-12-30**: zestaw `eval/an11-wyszukiwanie/` (40 decyzji, 55 pytań i 15 kontrolnych), `pdi.search_eval` i test blokujący spadek (`dbqm45/pdi#386`); dopasowanie przez `pdi.search_text` (rdzenie, odpowiedniki PL↔EN, wagi pól, obowiązująca przed zastąpioną): Recall@5 0,782 → 1,0, MRR 0,673 → 0,961 (`dbqm45/pdi#387`, na prod od sha-f1c3e94); otwarte: pytania z prawdziwych nietrafionych zapytań agentów |
| AN12 | **Źródło każdego ustalenia i odrzucone decyzje z komentarzy w DI Definition** (dopisane 2026-12-11 po artykule V. Mysore „SDD at Scale: Jira → specs”) | decyzje zapisane w komentarzach zgłoszenia („odrzuciliśmy X”, „tego nie robimy”) nie trafiają do kryteriów, a intake fabryki czyta tylko tytuł, opis i kryteria — agent może zbudować odrzucony wariant | najpierw deterministyczny filtr szumu (boty, „+1”, zmiany statusu), potem model; każde ustalenie, kryterium i odrzucona decyzja ze źródłem (komentarz, autor, data); osobna lista odrzuconych decyzji i non-goals; przekazanie do tf przez kontrakt, intake fabryki bierze je stamtąd (plan tf `2026-12-11-przeglad-skilli-i-reprodukcja-bledu.md` pkt 10); treść komentarzy zostaje danymi (AN5) | po D5; pole w kontrakcie razem z najbliższym wydaniem dotykającym DI Definition; plan: [`plan-an12-ustalenia-z-komentarzy.md`](plan-an12-ustalenia-z-komentarzy.md) (2026-12-30, decyzje 1–7 przyjęte tego samego dnia z rekomendacjami) — **zrobione 2026-12-30**: `findings[]`, `scenarios[].source` i zestaw `fixtures/comment-noise/` w kontrakcie 0.46.0 (`dbqm45/di-contract#217`); filtr tf sprawdzany tym zestawem (`dbqm45/tf#586`); w DI Definition komentarze z Jiry, filtr, propozycje modelu z kontrolą cytatu i sekcja „From comments” z przyjęciem i skreśleniem (`dbqm45/ci_for_sdlc#203`, `#205`, 0.5.6); publiczność `di-definition` dla tokenów `tf login` (`dbqm45/di-identity#90`, 0.1.63); trasa `GET /api/suite/stories/<KLUCZ>` dla fabryki (`dbqm45/ci_for_sdlc#206`, 0.5.7); `intake.py definition`, znacznik `[DI Definition, …]` i SPEC-011 względem `definition.json` (tf 25.51.0, `dbqm45/tf#587`); otwarte: zwrot przyjętych `rejected` i `non_goal` do Jiry, komentarze GitHub Issues w DI Definition (dziś tylko `--comments` w tf) |
| AN13 | **Wspólny format wyniku ewaluacji** (dopisane 2026-12-15 z [oceny pokrycia](ocena-pokrycia-2026-12-15.md), obszar 02) | DI Quality, DI Definition i fabryka zapisują wyniki ewaluacji każda po swojemu; bramka B5 i porównanie w czasie potrzebują jednego kształtu | schemat `eval-result` w kontrakcie (zestaw, wersja, próg, wynik, koszt, model, który odpowiedział); DI Quality jako miejsce wyników ewaluacji obok wyników testów; `eval_gate.py` fabryki i zestawy DI Definition oraz qa-platform (`evals/assist/`) zapisują wynik w tym kształcie | z kontraktem przy następnym wydaniu; po pierwszym płatnym przebiegu zestawu `--assist` |
| AN14 | **Rola DI Model Gateway po decyzji z 2026-12-01** (dopisane 2026-12-15, obszar 03; **rozstrzygnięte tego samego dnia: DS5** w [`decyzje.md`](decyzje.md); **kroki 1–4 zrobione 2026-12-18**: schemat `model-connection` w kontrakcie 0.40.0 (`dbqm45/di-contract#142`, opisy poprawione w 0.40.1, `#144`); strona „AI model” w Admin Console DI Identity (`dbqm45/di-identity#57`, na serwerze od `dbqm45/di-deploy#70`); klient `di-definition-model` bez ról (`dbqm45/di-identity#58`) i wywołania gatewaya organizacji w DI Definition 0.1.93 (`dbqm45/ci_for_sdlc#184`, na serwerze od `dbqm45/di-deploy#71`); instrukcja dla gatewaya `docs/gateway-modelu.md` w DI Identity z przykładem dla Envoy sprawdzonym na realmie suity (`dbqm45/di-identity#59`); DI Channels 0.1.17 na modelu organizacji (sugestie i podsumowania wątków, `dbqm45/di-channels#33`, klient `di-channels-model` i rola do odczytu połączenia w `dbqm45/di-identity#60`, na serwerze od `dbqm45/di-deploy#72`) 2026-12-18; `qa scenario draft --assist` 0.2.10 na bramce organizacji przez DI Quality 0.1.6 (`GET /api/v1/model`: połączenie i krótki token klienta `di-quality-model`; 404 = Anthropic jak dotąd, nieczytelny wybór organizacji wyłącza `--assist`; `dbqm45/qa-platform#21`, `dbqm45/di-quality#7`, `dbqm45/di-identity#61`, na serwerze od `dbqm45/di-deploy#73`) 2026-12-18; drugi przegląd DI Decision na modelu organizacji: podpisane sekretem tf `GET /model` odbiornika pdi (połączenie i krótki token klienta `di-decision-model`; 404 = zmienne przebiegu jak dotąd, nieczytelny wybór organizacji = przegląd niedostępny; `dbqm45/pdi#336`, `dbqm45/di-identity#62`, na serwerze od `dbqm45/di-deploy#74`) 2026-12-18, a `second_review.py` w tf na bramce organizacji czeka w `dbqm45/tf#584`; do decyzji: odbiorca tokenu osobny dla każdej organizacji, gdy na jednej instalacji kilka organizacji użyje tokenu suity (dziś token nie wskazuje organizacji), i polecenie zmiany klucza podpisu realmu w DI Identity) | plan programu (§3.1) zakładał bramę z kluczami i limitem kosztu, a decyzja z 2026-12-01 (plan tf `2026-12-01-suite-etap-1.md`) mówi, że suita nie daje dostępu do modeli i za nie nie płaci; dziś model ustawia się w każdej aplikacji osobno | brama nie powstaje; model wskazuje organizacja (DS5). Kroki: (1) schemat `model-connection` w kontrakcie (adres, wykryty protokół, model domyślny i szybki, wynik sprawdzenia; bez sekretu); (2) ustawienie w DI Identity i strona w Admin Console: lista modeli z `GET /v1/models` gatewaya, „Sprawdź model”, ostrzeżenie, gdy modelu nie ma już na liście; (3) DI Definition jako pierwsza aplikacja (ma już `ai/providers.ts`), potem DI Channels, `qa --assist` i drugi model DI Decision, każda z zapasem na swoje zmienne środowiska; (4) opis dla organizacji, jak ustawić gateway, by ufał tokenom suity (JWKS); do tego czasu klucz zostaje w aplikacji | po AN15 (dziennik zapisuje model); przed G1 planu programu |
| AN15 | **Inwentarz AI i dziennik agentów przed DI AI Registry** (dopisane 2026-12-15, obszary 03, 04, 07; **zrobione tego samego dnia**: schematy `ai-inventory` (plik całego inwentarza, wpis `ai-system`) i `agent-audit-event` w kontrakcie 0.39.0, `dbqm45/di-contract#138`; w DI Decision `ai-inventory.yaml`, `pdi-records inventory`, `POST /audit/tf` i `pdi-records audit`, `dbqm45/pdi#330`, na serwerze od `dbqm45/di-deploy#68`; w fabryce hook `audit_report.py` trybu mode-pdi, który zapisuje działania agentów w `.tf/logs/agent-audit.jsonl` i wysyła je paczkami na `/audit/tf`, włączany przez `PDI_SUITE_ORGANIZATION`, `dbqm45/tf#583`; strona „AI inventory” w konsoli DI Decision (`/ai`, inwentarz i dziennik, tylko do odczytu, każda
rola) 2026-12-16; edycja inwentarza w konsoli tylko dla admina (decyzja DO4, plan `plan-an15-edycja-inwentarza.md`, `dbqm45/pdi#345`): reguły zapisu z konfliktem, historią i commitem w rejestrze (`dbqm45/pdi#346`), formularz `/ai/systems/…` i zakładka „Changes” (`dbqm45/pdi#347`, na serwerze od `dbqm45/di-deploy#79`) 2026-12-19; pierwszy prawdziwy inwentarz admin wpisał na serwerze 2026-12-26 (cztery systemy AI suity według karty w planie; `tf-phase-agents` czeka na agentów person, DO1); dalej: agent z kontem w DI Identity przez AN16) | bez wpisu o systemie AI i jego klasie wg Aktu o AI nie wolno uruchomić pilotażu na żywych danych; bez dziennika audyt nie wie, który agent co zmienił | schematy `ai-system` (rodzaj, wersja, właściciel, gdzie działa, klasa ryzyka, klasa danych, źródła) i `agent-audit-event` (agent z DI Identity, właściciel-człowiek, model, narzędzie, zmiana, kto zatwierdził) w kontrakcie; inwentarz jako plik w rejestrze DI Decision (jak `service-catalog.yaml`), dziennik przyjmowany przez DI Decision z eksportu fabryki; DI AI Registry przejmuje oba, gdy powstanie | pierwsze 6 tygodni (zmiana kolejności wobec planu programu, §7) |
| AN16 | **Uprawnienia agentów na poziomie organizacji** (dopisane 2026-12-15, obszar 03) | dziś autonomia i zakazy są per repozytorium (`autonomy.operations` fabryki); agent jest już podmiotem w DI Identity (DI4), ale bez zakresu na systemy | macierz agent → system → operacja (`read` / `propose` / `execute`) w DI Identity przy podmiocie agenta, kopiowana do fabryki przy `tf update` (T8 planu programu), zamiast w DI AI Registry (R4) | po AN15; plan: [`plan-an16-uprawnienia-agentow.md`](plan-an16-uprawnienia-agentow.md) (2026-12-30, decyzje 1–8 przyjęte tego samego dnia z rekomendacjami) — **zrobione 2026-12-30**: schemat `agent-permissions` w kontrakcie 0.45.0 (`dbqm45/di-contract#214`); macierz w DI Identity (tabela przy organizacji, API `GET /api/suite/agent-permissions`, sekcja Permissions na stronie Agents Admin Console; 0.1.62, `dbqm45/di-identity#89`); `tf permissions pull|show`, krok w `tf update` i hook `permissions_guard.py` w mode-pdi (tf 25.50.0, `dbqm45/tf#585`); w DI Decision znaczniki „Above level” w dzienniku agentów i wiersz w `pdi-stats` (`dbqm45/pdi#390`, na prod od sha-bc7896f); otwarte: tokeny DI Identity dla agentów fabryki (poza planem), klasyfikacja lokalnych poleceń powłoki jako `propose` (dziś `execute` w `repo`), gdy pilotaż pokaże potrzebę |
| AN17 | **Wymagane checki w produktach** (dopisane 2026-12-15, obszar 02) | przegląd AI (`ai-review/verdict`) i bramka ewaluacji działają, ale nie wiadomo, w których repozytoriach są wymagane przy scalaniu | lista: które produkty mają oba checki w ochronie gałęzi; brakujące ustawia właściciel **[serwer]** | teraz, bez kodu |

**Zasada pomiaru (dopisana 2026-11-23):** metryki suity liczymy tylko na poziomie zmiany, procesu i zespołu,
nigdy osoby. Dotyczy AN3 i wszystkich kroków DV z §3d; pomysły oparte na obserwowaniu pracy ludzi (przełączanie
kontekstu, spotkania, „niewidzialna praca”) świadomie zostają poza suitą.

Świadomie nie dopisujemy: oceny i priorytetyzacji przypadków użycia AI (sekcje 3 i 9 opisu) — to praca
warsztatowa, nie produkt; najwyżej pole oceny w triażu PRB, jeśli pilotaż o nie poprosi.

### Opcja: całe IT (do rozważenia po zakończeniu tego planu)

Zapisana, żeby wrócić do niej, gdy kroki §4, §3a, §3b i AN1–AN7 będą zrobione. Nic tu nie jest decyzją.

| Obszar opisu | Czego by wymagał | Co z suity da się użyć | Wariant minimalny (punkt styku zamiast produktu) |
|---|---|---|---|
| ① Service Desk | agent L1, diagnoza, bezpieczne akcje naprawcze, copilot analityka | DI Channels (rozmowa w Slacku), DI Decision (zgoda na akcję), tf (skille, sandbox), DI Assistant z planu programu | zgłoszenie z Service Desku, które wymaga zmiany w kodzie, wchodzi do pdi jako PRB |
| ③ Operacje, AIOps, SRE | korelacja alertów, analiza przyczyny, runbooki wykonywane przez agentów, koszty chmury | AN2 (incydent ↔ wdrożenie), DI Release (co i kiedy wdrożono), DI Release Control (flaga jako rollback) | analiza przyczyny ogranicza się do pytania „które wdrożenie” i propozycji rollbacku w skrzynce pdi |
| ④ ITSM (wnioski, dostępy, problemy, zmiany) | przeprojektowane procesy z regułami akceptacji i audytem | **DI Decision jako ogólna usługa Human Approval**: polityka, właściwy zatwierdzający, termin, audyt — ten sam wzór co bramka; typ `operational-ai` (P3) już otwiera tę drogę | zgłoszenia z Jira Service Management albo ServiceNow jako źródło PRB; Change Management = bramki pdi |
| ⑤ Warstwa wiedzy | jeden dostęp do Confluence, SharePoint, CMDB, ITSM, repo; RAG; graf usług | indeks decyzji suity (D2–D9), odczyt Confluence i Jiry w DI Definition, ev-intelligence jako wzór bazy wiedzy z cytatami, AN4 | katalog usług AN4 rozszerzony o dokumenty i decyzje |
| ⑥ AI dla bezpieczeństwa (SOC) | triaż alertów, threat hunting, analiza phishingu | skille bezpieczeństwa w tf | brak — poza suitą |
| ⑦ Platforma AI organizacji | Model Gateway, rejestr narzędzi, obserwowalność i guardrails dla wszystkich zespołów, nie tylko delivery | DI Model Gateway i DI AI Registry z planu programu, di-identity z AN1 | te same usługi, ale z najemcami spoza delivery |
| ⑧ Role i kompetencje | nowe role, ścieżki rozwoju | persony tf, RACI (T10) | materiał metodyczny, nie produkt |

Pytania do rozstrzygnięcia przy powrocie:

1. Czy DI Decision ma być sprzedawany jako ogólna usługa „Human Approval” dla procesów IT spoza delivery
   (najmocniejszy kandydat: dostępy i zmiany ITSM)?
2. Czy Service Desk i operacje to nowe produkty suity (z własnymi repo `di-…`), czy integracje z istniejącymi
   narzędziami klienta przez kontrakt?
3. Czy DI Model Gateway i DI AI Registry obsługują od początku całą organizację, czy tylko delivery
   (wpływa na model najemców i uprawnień w di-identity)?
4. Czy zmienia to nazwę „Delivery Intelligence”?

Sygnały, że warto wrócić wcześniej: klient pilotażu pyta o Service Desk albo dostępy; DI Decision dostaje
zapotrzebowanie na bramki spoza SDLC; DI Model Gateway powstaje i ktoś spoza delivery chce z niego korzystać.

## 3d. Inteligentny przepływ delivery: co dodać i gdzie (dopisane 2026-11-23)

Źródło: portfolio pomysłów „AI w SDLC” (72 przypadki użycia w 9 fazach, od Discover do Adapt) przekazane przez
właściciela 2026-11-23. Ocena na dokumentach i strukturze kodu pdi; repozytoriów ci_for_sdlc, tf i qa-platform
pod tym kątem nie przeglądałem. Około jednej trzeciej pomysłów suita już ma (wygasanie decyzji przez
`invalidated_if` i `decision.basis_invalidated`, pamięć odrzuconych opcji w `options`, prognoza G3, ocena skutku F5,
duplikaty w triażu, jakość wymagań w DI Definition, implementacja i przegląd w tf, gotowość wydania w B5). Przepływ
ciągły zamiast sprintów jest w suicie od początku (zmiana przechodzi przez bramki, sprintdeck służy konsensusowi
o ryzyku, nie estymacji). Niżej tylko to, co warto dodać. Pomysły odłożone albo spoza suity: artefakt „ck-sdlc”.

| # | Pomysł (nr w portfolio) | Repo | PR | Wynik | Zależy od |
|---|---|---|---|---|---|
| DV1 | AI Process Challenger + Deployment Policy Advisor (#64, #53) | pdi | licznik akceptacji z DA2 liczony też dla bramek (ile razy zatwierdzona bez uwag, ile razy zatrzymała zmianę); przy progu — szkic decyzji w skrzynce „obniż poziom bramki” albo „usuń krok”; decyduje człowiek | proces sam wskazuje kroki, które nie zmniejszają ryzyka | DV4 (czasy na bramkach) — **zrobione** (opis pod tabelą) |
| DV2 | Risk-based process / Change Confidence Score (#36, #40) | tf, di-contract, pdi | tf liczy ocenę ryzyka zmiany (rozszerzenie `tf risk`: złożoność, testy, zasięg zależności, historia podobnych zmian); kontrakt przenosi ją w zmianie i w `gate.requested`; pdi wybiera wymagane bramki z polityki w operating modelu | nie każda zmiana przechodzi ten sam proces; zastępuje pytanie AN7 | N1, N2 |
| DV3 | Context Reconstruction Agent (#27) | tf | skill na start zadania: dlaczego zmiana (intencja, PRB), decyzje i odrzucone opcje, powiązane PR i komponenty z grafu śladu pdi, otwarte pytania z DI Definition | krótszy czas do pierwszej wartościowej zmiany | wersja pełna po D8; wersja z grafem śladu od razu — **zrobiona 2026-11-24**: MCP `change_context` w pdi ([plan](plan-dv3-kontekst-zmiany.md)), skill `pdi-decisions` w tf woła je na start zadania |
| DV4 | Decision Delay + Delivery Waste Detector (#68, #66) | pdi (+ DI Release `/flow`) | czas w każdym stanie zmiany i na każdej bramce, od pytania do decyzji, od PR do wdrożenia; widok „gdzie zmiana czeka” w konsoli | dane dla AN3 i DV1 | N3 (zrobione) |
| DV5 | Scope Inflation Detector (#11) | ci_for_sdlc | porównanie intencji i `targets` zmiany z historyjkami i ich zmianami, obok istniejącego wykrywania rozjazdów; ustalenie „zakres poza celem” | mniejsze dostawy, mniej niepotrzebnego kodu | — **część z intencji zrobiona 2026-11-25**: reguła SCOPE-001 w ci_for_sdlc (cięcie z `plan.md` pokrywa się z punktem „Poza zakresem” intencji; ostrzeżenie z pytaniem, dbqm45/ci_for_sdlc `docs/SCOPE-PLAN.md`); porównanie z historyjkami w Jirze — po D8 |
| DV6 | Zombie Work Detector (#13) | pdi, ci_for_sdlc | okresowy przegląd zgłoszeń `parked` po progu powrotu (R7) i starych historyjek w Jirze; propozycja zamknięcia albo ponownej walidacji jako szkic decyzji | odzyskana przepustowość, czysty backlog | — **część pdi zrobiona 2026-11-25**: MCP `stale_problems` i `review_stale_problem`, sekcja w konsoli ([plan](plan-dv6-zgloszenia-porzucone.md)); stare historyjki w Jirze (ci_for_sdlc) — osobno |
| DV7 | Build vs. Don't Build / Simplification (#8, #12) | tf, pdi | rekomendacja triażu dostaje opcję „bez kodu” (konfiguracja, zmiana procesu, istniejąca funkcja) i powód w słowniku odrzuceń | mniej developmentu bez wartości | — **zrobione 2026-11-25**: kontrakt 0.24.0 (`no_code`), triaż w pdi (MCP, konsola, wiadomość do zgłaszającego), rekomendacja w tf ([plan](plan-dv7-bez-kodu.md)) |
| DV8 | Test Trust / Test Waste / Flaky / Production-to-Test (#44, #45, #47, #49) | qa-platform, di-contract | wiarygodność i wartość testów z historii wyników; test regresji z błędu produkcyjnego | pierwszy produkt DI Quality w suicie | `test-result` w kontrakcie (pyt. 7), AN2 dla błędów produkcyjnych; plan: [`plan-dv8-zaufanie-do-testow.md`](plan-dv8-zaufanie-do-testow.md) (2026-12-31, decyzje 1–8 przyjęte tego samego dnia z rekomendacjami) — **zrobione 2026-12-31**: `failures[].flaky` w `tests.completed`, kontrakt 0.47.0 (`dbqm45/di-contract#224`); w DI Quality wyniki przypadków (`test_results`), reguły niestabilności i testów zbędnych, lista `flaky` w odpowiedzi na wysyłkę (0.2.1, `dbqm45/di-quality#16`) oraz strony „Test trust” i przypadku testowego (0.2.2, `dbqm45/di-quality#17`); qa przenosi listę do zdarzenia (0.3.4, `dbqm45/qa-platform#31`); w DI Decision „Known flaky” przy wyniku testów i test regresji po incydencie (tag `@INC-n`) na stronach incydentów, na `/flow`, w `pdi-stats` i MCP (`dbqm45/pdi#396`, na prod od sha-9101742); otwarte: blokowanie bramki wynikiem testów albo niestabilnością, po zebraniu danych (pytanie 7) |

Stan 2026-11-24: **DV4 zrobione** w pdi ([plan](plan-dv4-gdzie-zmiana-czeka.md)): `pdi.delays` liczy z historii zmian czas czekania na każdej bramce (z rundami po `changes_requested`), czekanie i pracę zmiany oraz czas od wpływu do decyzji dla rodzajów pozycji skrzynki; strona konsoli `/flow` („Przepływ”: gdzie zmiana czeka, z etapem terminu) i narzędzie MCP `flow_delays`. Czas od PR do wdrożenia zostaje w DI Release, połączenie przy AN3.

**DV1 zrobione** w pdi ([plan](plan-dv1-bramki-do-uproszczenia.md)): `pdi.process` mierzy dla każdej bramki w oknie ostatnich decyzji (30, próg 95% jak licznik akceptacji szkiców), ile przeszło bez uwag, a ile zatrzymało zmianę; bramka, która prawie nie zatrzymuje zmian, dostaje w skrzynce szkic „uprościć?” (`kind: process`, typ `process.gate_change`, decyduje człowiek; B5 nigdy); narzędzia MCP `process_report` i `propose_process_changes`, kolumna „Zatrzymała” na stronie „Przepływ”.

**DV2 część 2 — polityka jako plik (dopisane 2026-12-11 po artykule o metodzie GROUND):** polityka „jaka zmiana, jakie bramki” w jednym pliku w rejestrze, zmieniana przez PR; każda decyzja polityki (przepuść / do człowieka / zablokuj) zapisana z powodem i wersją pliku polityki (hash), tak żeby dało się odtworzyć, która wersja reguł podjęła decyzję; każda reguła ma test „musi paść” na danych, które powinna zatrzymać, uruchamiany w CI przy każdej zmianie polityki. Wejście do polityki: ocena ryzyka (część 1), AN8 (pieczątki) i AN10 (jakość eskalacji agenta). Ontologia i graf wiedzy z artykułu niepotrzebne — przy kilkunastu regułach wystarczy plik reguł z testami.

**DV2 część 1 zrobiona** (decyzja DV2 w [`decyzje.md`](decyzje.md): na razie tylko ocena): kontrakt 0.20.0 (di-contract #9, `risk` w `gate.requested`), tf wysyła ocenę `tf risk` liczoną bez artefaktów zmiany, pdi zapisuje ją w pozycji bramki i pokazuje w skrzynce i w „Przepływie”. Część 2 (polityka bramek według ryzyka) — po danych, razem z N1. Plan części 2: [`plan-dv2-polityka-bramek.md`](plan-dv2-polityka-bramek.md) (2026-12-31, decyzje przyjęte z rekomendacjami).

**DV2 część 2 zrobiona 2027-01-01** (dopisek do decyzji DV2 w [`decyzje.md`](decyzje.md)): raport „ryzyko a wynik bramki” (`dbqm45/pdi#399`), kontrakt 0.48.0 z `gate-policy.schema.json` i `policy` w `gate.decided` (`dbqm45/di-contract#232`), polityka w cieniu z decyzją `policy.gates` (`dbqm45/pdi#400`), reguły włączone z oknem weta i bezpiecznikami (`#401`), reguła w `decisions.md` fabryki (`dbqm45/tf#592`, tf 25.53.0; pdi wysyła ją w `#402`). Reguła może przepuścić tylko B1, B2 i design-review, po oknie weta; B3–B5 zostają u człowieka. Inaczej niż w pierwotnym opisie: politykę zmienia decyzja w Skrzynce zamiast PR (rejestr nie ma przepływu PR), a `tf risk` nie liczy jeszcze złożoności, zasięgu zależności ani historii (otwarte w planie).

Kolejność rekomendowana: **DV4 → DV1 → DV2** (pierwsze dwa na danych, które już są; DV2 domyka AN7), potem DV3,
DV7, DV6, DV5; DV8 po decyzji o DI Quality.

## 4. Pierwsze kroki: każdy to jeden PR

Kolejność w tabeli jest kolejnością pracy. Kroki 1–12 nie wymagają żadnej otwartej decyzji poza treścią operating modelu przy kroku 8.
Szacunki tygodni przy jednej osobie pracującej w sesjach, jak dotąd [założenie].

| # | Tydz. | Repo | PR | Wynik | Zależy od |
|---|---|---|---|---|---|
| 1 | 1 | pdi | ten plan + linia stanu w README na 0.14.0 | plan w repo, README mówi prawdę | — |
| 2 | 1 | tf | przypięta kopia kontraktu 0.13.0 → 0.14.0 (`sync_contract.py`) | fabryka na bieżącym kontrakcie | — |
| 3 | 1 | ci_for_sdlc | zestaw przypięcia 0.14.0 obok istniejących | DI Definition zna bieżący kontrakt | — |
| 4 | 1–2 | evdt-service-shipscope | schematy zdarzeń 0.4.0 → 0.14.0 z testem zgodności | DI Release na bieżącym kontrakcie | sprawdzić, czy zmiany 0.5–0.14 są dla niego zgodne wstecz |
| 5 | 1–2 | evdt-service-shipscope | zbadanie i naprawa `flag-file-parser.test.js` | zielone testy serwera | — |
| 6 | 2 | di-contract (nowe) | wydzielenie `pdi/contract/` z workflow wydań | `contract-v0.14.0` z nowego repo | założenie repo przez właściciela |
| 7 | 2 | pdi, tf, ci_for_sdlc, ShipScope | po jednym PR: pole `repo` przypięcia na `di-contract` | wszyscy konsumenci czytają z jednego źródła | 6 |
| 8 | 2–3 | pdi | `docs/16-operating-model.md`: kto zatwierdza B1–B5, SLA, eskalacja (P1) | bramki mają zatwierdzających | treść od właściciela (pyt. 9) |
| 9 | 3 | di-contract | 0.15.0: `started_by`, zdarzenia `run.started` / `run.finished`, stan przeglądu PR (T1) | dane dla tablicy „Now” | 6 |
| 10 | 3 | pdi | odbiornik przyjmuje `run.started` / `run.progress` / `run.finished` z fabryki | przebiegi spoza pdi widoczne w rejestrze | 9 |
| 11 | 3–4 | tf | hook zgłaszający start, postęp i koniec przebiegu także dla sesji ręcznych (T2) | karta „In progress” ma dane | 9 |
| 12 | 4 | pdi | ekran `/now` w lokalnej konsoli, tylko odczyt, cztery kolumny, „Started by” (T3) | pierwsza wersja DI Team | 10 |
| 13 | 4 | pdi | zapis decyzji (ADR): usługa tożsamości suity, silnik, identyfikator osoby i organizacji, uprawnienie do produktu | podstawa pod B | pyt. 4a |
| 13a | 4 | di-service-template (nowe) | szablon: CI, wydania, przypięcie kontraktu, weryfikacja tokenu, zdarzenia | wzorzec dla nowych repo | stos (pyt. 4a, DA4) |
| 14 | 4–5 | di-identity (nowe) | usługa tożsamości: organizacja, osoba, uprawnienie do produktu, federacja z jednym dostawcą klienta, tokeny usług | jedna osoba w suicie | 13, 13a |
| 14b | 5–6 | di-identity | Admin Console AC1: organizacja, użytkownicy, uprawnienia do produktów, dostawca tożsamości, dziennik zmian (§2b) | administrator klienta ma jedno miejsce | 14 |
| 14a | 5 | di-contract | `suite.yaml` z testem spójności wersji | korelacja wersji w jednym miejscu | 6, 7 |
| 15 | 5 | ci_for_sdlc | R1a: pytanie od człowieka przy historyjce (pochodzenie `human` obok `rule`/`ai`/`drift`), w aplikacji | początek refinementu bez komunikatora | — |
| 16 | 5–6 | di-channels (nowe) | CH1: instalacja aplikacji na jednej platformie + akcja „dodaj pytanie” do DI Definition | pierwszy test refinementu z komunikatora | 14, 15, pyt. 2 |
| 17 | 6 | di-channels, pdi | CH2: „czeka na Ciebie” z bramek DI Decision | powiadomienie z linkiem do konsoli | 8, 16 |

Stan 2026-11-22: zrobione kroki 1–13, 14a, 15, 16 i 17; krok 8 przyjęty jako OM1 (`decyzje.md`). Krok 16 sprawdzony
na żywo 2026-11-22: `/di-question` w testowej przestrzeni Slacka zapisał pytanie przy historyjce w DI Definition
(di-channels uruchomione lokalnie przez tunel; instrukcja: `di-channels/slack-setup.md`). Krok 17: pdi wysyła
`gate.waiting` dla nowych pozycji skrzynki z terminem z OM1, di-channels pisze do zatwierdzającego w Slacku (w godzinach
ciszy wiadomość zaplanowana na 8:00); sprawdzony na żywo 2026-11-22 w testowej przestrzeni Slacka. Krok 14a: `suite.yaml` w `di-contract`
(wydanie suity 2026.11) ze sprawdzeniem w CI i `--live` wobec repozytoriów. Otwarte: 13a, 14, 14b — czekają na
decyzje: pierwszy dostawca tożsamości, hosting i stos usługi (DA4), e-mail osoby w aplikacjach.

Stan 2026-11-23: zrobiony też N3 z §3b (przypomnienia, „po terminie”, stan „wstrzymana”, `sdlc deadlines`).
Dopisana §3c (AI Native IT): zakres suity zostaje przy delivery (DS1), braki AN1–AN7, opcja całego IT na później.
Dopisana §3d: kroki DV1–DV8 z portfolio pomysłów „AI w SDLC”; zasada pomiaru tylko na poziomie zmiany, procesu i zespołu.
Decyzje 2026-11-23: pierwszy dostawca tożsamości Google (DI2), stos i hosting usług wg rekomendacji (DA4), e-mail osoby tylko dla aplikacji, które go potrzebują (DI3). Kroki 13a i 14 odblokowane; hosting: Hetzner Cloud (DA4a). Krok 13a zrobiony: szablon usługi `dbqm45/di-service-template` (v0.1.0, PR #1; v0.1.1 z rozróżnieniem osoby i agenta, PR #2). AN1 zrobiony: tożsamość agenta w ADR 17 §2.6 (DI4).
Krok 14 zrobiony w kodzie, niewdrożony: `dbqm45/di-identity` v0.1.0 (PR #1, repo publiczne) — realm `suite` na Keycloak 26.4 ze stanem w `keycloak/suite.json`, klienci aplikacji z rolami, e-mail tylko dla DI3, Google, organizacje, agenci (właściciel, data przeglądu, `private_key_jwt`, token 10 min) i wyłącznik agentów organizacji (AN6, w kodzie); CI testuje na prawdziwym Keycloak. Kontrakt 0.18.0 z agentem jako podmiotem: `dbqm45/di-contract#7`. Do wdrożenia potrzebne od właściciela: maszyna Hetzner, domena, klient OAuth Google; potem DI Release Control jako pierwsza aplikacja (ADR 17 §3).

Stan 2026-11-24: zrobione **N2** (di-contract #8, kontrakt 0.19.0: `reversibility` i `provisional` w decyzji, `closes_at`, `default_option` i `asked` w pytaniach; bez `consulted`, które czeka na T4 wg DR4) i **N4** (tf #420: znaczniki pytań bramki, delivery idzie dalej z opcją domyślną pytania łatwego do cofnięcia jako tymczasową, pytanie trudne zatrzymuje tylko swoje cięcia). pdi przypięte na 0.19.0: pozycja bramki zapisuje nowe pola, termin bierze z `closes_at` albo z OM1 (`one_way` na bramce bez własnego terminu → 5 dni), „czeka na Ciebie” podaje opcję domyślną ([plan](plan-terminy-z-bramek.md)). Bramka dalej nie zatwierdza się sama. Zostają N1 (przy drugim decydencie) i N5. Stan 2026-12-06: N5 zrobione (`dbqm45/pdi#263`, `dbqm45/di-channels#23`); zostaje N1. Stan 2026-12-07: N1 zrobione (`dbqm45/pdi#266`, kontrakt 0.34.0); kroki N1–N5 zamknięte.

Stan 2026-11-25: **DI Release Control podłączona do di-identity lokalnie** (pierwsza aplikacja wg ADR 17 §3), bez hostingu. Keycloak 26.4.7 z realmem `suite` z `di-identity` 0.1.3 (`configure`), organizacja `acme`, konto testowe z hasłem tylko w lokalnym Keycloaku; Release Control 0.7.5 z ustawieniami z jej `.env.example` loguje osobę z rolą `di-release-control:editor` jako Editor, bez e-maila (DI3), i odmawia osobie bez roli oraz spoza organizacji. Kod potrzebny tylko do czytelnej odmowy (`?login_error=not-member`) i poprawki testów e2e przy `.env` ustawionym na suitę: gałąź `claude/peaceful-franklin-z36yh1` w `evdt-shipscope-flags`, PR po zgodzie właściciela. Znalezione po drodze: test `di-identity` na prawdziwym Keycloaku uruchamia `configure` bez `REDIRECT_*` i zeruje adresy przekierowań we wspólnym lokalnym Keycloaku (osobny realm testowy — do zrobienia); `suite.yaml` podaje Release Control 0.7.3 (jest 0.7.5) — zaktualizować po wydaniu; [niezweryfikowane] przy logowaniu przez Google `preferred_username` może być adresem e-mail, co obeszłoby DI3 — sprawdzić z prawdziwym klientem Google.
Tego samego dnia, scalone: Release Control 0.7.6 (`evdt-shipscope-flags#7`), `di-identity#6` (test na Keycloaku we własnym realmie, nie zeruje już lokalnego realmu `suite`), `di-contract#21`–`#23` (`suite.yaml`, bez `__pycache__`). **DI Definition na tożsamości suity** (krok 2 ADR 17 §3): `ci_for_sdlc#154`, wersja 0.1.72 — „Log in with the suite” obok Atlassian, tylko członkowie `CI_SUITE_ORGANIZATION`, rola z tokenu (`admin` → Admin, `editor` → Member, `viewer` → Viewer), Owner dla osoby z `admin`, gdy organizacja go nie ma, bez e-maila (DI3); sprawdzone na żywo na lokalnym Keycloaku. Plan i ograniczenia: `ci_for_sdlc/docs/SUITE-LOGIN-PLAN.md` (jedna organizacja instalacji na suicie; konta suity i Atlassian tej samej osoby osobno do AC1). **DI Release na tożsamości suity, krok 1** (krok 3 ADR 17 §3): `evdt-service-shipscope#138`, wersja 0.2.70 — logowanie przez suitę obok GitHub, osoba suity jako osobny użytkownik (migracja 051, bez e-maila), workspace powiązany z organizacją suity przez admina, członkostwo z tokenu przy każdym logowaniu (`admin` → admin, `editor`/`viewer` → member, bez ostatniego admina); sprawdzone na żywo. Plan i kroki 2–3 (połączenie konta GitHub bez zmiany sesji, wyłączenie logowania GitHub): `evdt-service-shipscope/design-docs/SUITE-LOGIN-PLAN.pl.md`. Następne wg §3: konsola pdi (DI Decision).

Stan 2026-11-30: **suita gotowa do uruchomienia na jednej maszynie; brakuje tylko maszyny i kont.** Zrobione (wszystko scalone, wydania i obrazy z `main`):
- **Wdrożenie całej suity:** nowe repo `dbqm45/di-deploy` (#1) — `compose.yaml` z Caddy (domena na aplikację), jednym Postgresem (baza i rola bez superużytkownika na aplikację, `init.sql` idempotentny), DI Identity, DI Release, DI Decision (odbiornik + zdalny MCP), DI Channels, DI Definition i DI Release Control; skrypty `init.sh` (sekrety, wspólne sekrety par aplikacji, adresy), `suite-secrets.sh`, `smoke.sh`, `backup.sh`/`restore-check.sh`, `db-init.sh`; próba generalna na lokalnym Dockerze z domenami `*.suite.test`: smoke 15/15, logowanie przez suitę do strony realmu we wszystkich aplikacjach, tf → pdi → DI Channels, DI Definition → pdi → agent przez MCP, Slack → DI Channels → DI Definition, kopia pięciu baz odtworzona. Dostawca otwarty (Hetzner wg DA4a albo AWS — rozważane „wszystko u jednego dostawcy”).
- **Obrazy w GHCR, publiczne,** publikowane przez workflow każdego produktu po testach (smoke start/migracje/`/health`): `di-identity`, `evdt-service-shipscope`, `pdi`, `di-channels`, `evdt-shipscope-flags/{api,web,migrate}`, `ci_for_sdlc`, `di-service-template`.
- **Kontrakt 0.27.0 wszędzie:** tf #475, ci_for_sdlc #157, ShipScope #143, di-identity #17, szablon #5; `suite.yaml` zgodny z repozytoriami (`check_suite.py --live`, di-contract #41).
- **Poprawki znalezione przy próbach:** konsola i realm `master` Keycloak były publiczne (blokada w `Caddyfile` nie działała, di-identity #16); konsola przez tunel SSH (`KC_HOSTNAME_ADMIN`); zdalny MCP pdi za proxy (`PDI_MCP_PUBLIC_URL`, pdi #239); SIGTERM w DI Channels (#15); dostawca Google bierze nazwę użytkownika z identyfikatora, nie z e-maila (to rozwiązuje wątpliwość DI3 z 2026-11-25; sprawdzić z prawdziwym klientem).

Stan 2026-12-01: **role per organizacja, pakiety i Connections; próba generalna na nowych obrazach przeszła.** Zrobione:
- **Role per organizacja** (plan `di-identity/docs/plan-role-per-organizacja.md`, kroki 1–6): Keycloak 26.7 (di-deploy #8);
  rola trzymana w grupie organizacji `<klient>:<rola>`, claim `organization.<alias>.resource_access.<klient>.roles`
  z zakresu `organization:*`; wszystkie aplikacje czytają rolę tylko z organizacji (szablon, di-identity, pdi #24,
  DI Release, DI Definition, DI Release Control #11); `roles migrate [apply]` przenosi role nadane w całym realmie.
- **Pakiety (DS2)**: Admin Console włącza i wyłącza aplikacje organizacji (`admin_applications_off`, migracja 004).
- **Connections krok 1b**: konsola pyta każdą aplikację o stan połączeń podpisanym `GET /api/suite/connections`
  (kontrakt 0.29.0; DI Release, DI Decision, DI Definition, DI Channels).
  Połączenia z GitHubem (jedna aplikacja GitHub dla suity czy aplikacja na produkt; DI Decision bez tokenów
  osobistych): [plan](plan-github-app-suity.md), 2026-12-11, do decyzji właściciela.
- **Próba generalna, części 4–6** (`di-deploy/README.md`): aktualizacja działającej suity, Keycloak 26.4 → 26.7, migracja
  ról na nowych obrazach; `smoke.sh` 15/15, token agenta z rolą tylko w organizacji, MCP pdi przyjmuje go.
- `suite.yaml` z bieżącymi wersjami (di-contract #45).

Równolegle z tą tabelą idą kroki D1–D9 z §3a (decyzje widoczne w całej suicie). Kroki N1–N5 z §3b (routing i terminy) idą za krokami 8 i 17.
Kroki AN1–AN7 z §3c idą w terminach podanych w tabeli tam (AN1 przed krokiem 14). Kroki DV1–DV8 z §3d idą równolegle, w kolejności podanej tam. Etapy AC2–AC4 Admin Console (§2b) idą za krokami 14b, 8 i 16. Poza tabelą, do wstawienia po decyzjach: `consulted` w decyzji i „Ask team” (T4), zdarzenie `test-result`
i wysyłka z `qa summary` (DI Quality), konektor DI Release → DI Release Control, bramki B4/B5 z fabryki.

Kryterium po sześciu tygodniach: wszyscy konsumenci na jednej wersji kontraktu z jednego repo; tablica „Now”
pokazuje prawdziwy przebieg uruchomiony ręcznie i przez pdi; jedna osoba dodała pytanie do historyjki
z komunikatora; bramka ma nazwanego zatwierdzającego, który dostał „czeka na Ciebie”.

## 5. Ryzyka tego planu

| Ryzyko | Zabezpieczenie |
|---|---|
| Krok 4 (DI Release z 0.4.0 na 0.14.0) okaże się większy niż jeden PR | najpierw porównanie schematów zdarzeń między wersjami; jeśli są zmiany niezgodne, podział na PR per zdarzenie |
| Kilka nowych repo przy jednej osobie | szablon repo usługi, manifest suity, repo zakładane dopiero przy starcie pracy (§2) |
| Usługa tożsamości jako pojedynczy punkt awarii i nowa granica zaufania | gotowy silnik zamiast własnego kodu logowania; bez własnej bazy haseł; krok 13 jest decyzją na piśmie przed kodem; Flags ma już ogólny OIDC i dostęp awaryjny jako wzorzec |
| Kanał zbudowany przed operating modelem | CH2 w tabeli zależy od kroku 8 |
| GitHub Actions dalej zablokowane płatnością konta (wg `TODO.md`; nie sprawdzałem bieżącego stanu) | wszystkie kroki 1–17 dają się sprawdzić lokalnie; wydzielenie kontraktu wymaga jednak działającego workflow wydań albo ręcznego tagu |
| Plan oparty na stanie niesprawdzonym na żywo | przed krokiem 9 jeden pełny przebieg `sdlc up` na repo próbnym jako punkt odniesienia |

## 6. Pytania do właściciela

Odpowiedzi na 1–4 są potrzebne przed etapem 2; pozostałe przed krokiem, który wskazują.

| # | Pytanie | Rekomendacja | Co blokuje |
|---|---|---|---|
| 1 | Model repozytoriów; w tym D-P3: kontrakt do osobnego repo | **rozstrzygnięte 2026-11-22: osobne repo dla każdej części**, z szablonem i manifestem suity (§2) | — |
| 2 | D-P9: Slack czy Teams na start | **rozstrzygnięte 2026-11-22: Slack**; tożsamość na start bez di-identity (autor z nazwy w Slacku) | — |
| 3 | D-P10: kanały jako osobna usługa wspólna czy część DI Assistant; nazwa | **osobna usługa wspólna we własnym repo `di-channels`**, nazwa DI Channels | krok 16 |
| 4 | Z7: wspólna tożsamość | **rozstrzygnięte 2026-11-22: usługa tożsamości suity** (§2a): aplikacje ufają jednemu wystawcy tokenów, który federuje do dostawcy klienta | — |
| 4a | Silnik i stos usługi tożsamości; pierwszy federowany dostawca | **rozstrzygnięte: silnik Keycloak (DI1, 2026-11-22); pierwszy dostawca Google (DI2, 2026-11-23); stos TypeScript + Fastify + Postgres (DA4); e-mail tylko dla aplikacji, które go potrzebują (DI3)**; hosting Hetzner Cloud (DA4a, [ADR 17 §5](17-tozsamosc-suity.md#5-do-decyzji-właściciela)) | — |
| 5 | G6/P1: DI Team jako osobny produkt czy powłoka suity; oraz DA4: stos usługi pdi | **zacząć jako ekran konsoli DI Decision; decyzja po pierwszym zespole**; DA4 **rozstrzygnięte 2026-11-23**: TypeScript + Fastify + Postgres z wzorcami ShipScope, serwer MCP w Pythonie, usługi suity na jednym hostingu kontenerów | etap 4 (tylko G6/P1) |
| 6 | D-P11: gdzie mieszka warstwa spotkania refinementu | **sprintdeck jako pokój refinementu, ale dopiero po R1–R4 w DI Definition**; sprintdeck nie ma dziś API, kont ani wdrożenia, więc to nie jest tani krok | warstwa spotkania |
| 7 | Czy DI Quality wchodzi do planu programu jako produkt suity | **tak, jako produkt, z jednym połączeniem na start**: wynik testów jako dowód dla bramki B4/B5 przez kontrakt; usługa centralna później | `test-result` w kontrakcie |
| 8 | DI Release Control: zostaje produktem suity mimo braku wdrożenia i konsumenta, czy staje się modułem DI Release | **zostaje osobno, ale przed FL1 potrzebuje wdrożenia i jednego serwisu-konsumenta**; inaczej flaga `ai-feature` nie ma czego przełączać | FL1, konektor flag |
| 9 | D-P4: kto zatwierdza bramki B1–B5 i w jakim SLA | **rozstrzygnięte 2026-11-22 (OM1)**: właściciel, bez zastępcy, terminy ze szkicu ([16-operating-model.md](16-operating-model.md)) | — |
| 10 | Nazwy repo: czy stare się zmieniają; czy nowe dostają prefiks `di-` (lista w §2) | **stare zostają; nowe z prefiksem `di-`** | zakładanie repo |
| 11 | Kolejność wobec planu programu: fala 1 tamtego planu to Model Gateway i AI Registry; ten plan stawia przed nimi kontrakt, tożsamość, „Now” i kanał | **najpierw to, co łączy istniejące aplikacje** (ten plan), potem bramka modeli; do potwierdzenia, bo zmienia to kolejność fal | §7 |
| 12 | Autonomia procesu (§3c, AN7): kiedy cała zmiana może przejść bez bramek B1–B3; mapowanie poziomów L0–L5 z opisu AI Native IT na poziomy 3→0 (DA1) | **rozstrzygnięte 2027-01-01**: mapowanie L0–L5 ↔ DA1 w [16-operating-model.md §13](16-operating-model.md) (2026-12-07); DV2 część 2: B1, B2 i design-review zmiany, którą opisuje włączona reguła polityki bramek, przechodzą po oknie weta (poziom 2); B3 nigdy bez człowieka | DV2 część 2 |
| 13 | Zakres suity: tylko delivery czy całe IT (§3c) | **rozstrzygnięte 2026-11-23 (DS1): tylko delivery**; opcja całego IT zapisana w §3c do rozważenia po zakończeniu planu | — |

## 7. Różnice wobec planu programu

- **Repozytoria:** zgodnie z planem programu każda nowa aplikacja ma osobne repo; ten plan dodaje szablon repo
  usługi, manifest suity, repo usługi tożsamości i nazwy z prefiksem `di-`.
- **Tożsamość:** plan programu zostawia ją jako Z7 poza zakresem; tutaj jest usługą wspólną budowaną przed kanałami.
- **Kolejność:** plan programu zaczyna od bramki modeli i inwentarza; ten plan od kontraktu, tożsamości, tablicy
  „Now” i kanału. Operating model (P1) jest w obu na początku.
- **Stan fabryki:** plan programu mówi o tf 20.1.0 i o T4/T6 czekających na gałęzi; na `main` fabryki 22.2.0 oba są
  (`eval_gate.py`, `models_approved`).
- **DI Quality:** w planie programu go nie ma; tutaj jest pytaniem nr 7.
- **Inwentarz AI, dziennik agentów i uprawnienia agentów** (2026-12-15): plan programu umieszcza je w DI AI Registry
  (R1, R3, R4); ten plan zaczyna od schematów w kontrakcie, inwentarza i dziennika w DI Decision oraz uprawnień w
  DI Identity (AN15, AN16), a DI AI Registry przejmuje je później. DI Model Gateway nie powstaje: model wskazuje
  organizacja, własnym gatewayem albo API dostawcy (DS5, AN14).
- **Stan kopii kontraktu, tożsamości i połączenia DI Release z DI Release Control** nie jest w planie programu
  opisany; §1 tego dokumentu go dopisuje.

## 8. Co zostało (stan 2026-12-08; braki z oceny pokrycia 2026-12-15 w §8.4)

Zebrane z TODO, ROADMAP i planów każdego repo (odczyt 2026-11-30, uzupełniony 2026-12-07). Oznaczenia:
**[serwer]** — potrzebna maszyna, domena, konto albo pieniądze; **[decyzja]** — decyzja właściciela. Kolejność w każdej liście:
od najważniejszego.

Zrobione od 2026-12-01 we wszystkich aplikacjach z logowaniem przez suitę: role brane per organizacja i tylko z
organizacji tokenu (pdi `#248`/`#249`, ci_for_sdlc `#161`/`#162`, ShipScope `#147`/`#148`, Release Control
`#10`/`#11`, sprintdeck `#22`/`#23`; w DI Identity `#25`–`#30`, Keycloak 26.7). Od 2026-12-06 każdy produkt w
`suite.yaml` jest na kontrakcie 0.32.0 i `check_suite.py --live` nie pokazuje rozbieżności (`dbqm45/di-contract#54`,
`#55`); przypięcia: tf `#489`, ShipScope `#150`, qa-platform `#3`, ci_for_sdlc `#164`, di-identity `#33`. Tego samego
dnia kontrakt 0.33.0 dodał tylko schemat katalogu usług (AN4, niżej); produkty zostają na 0.32.0, dopóki go nie czytają.
pdi czyta go od `dbqm45/pdi#261` i jest przypięty do 0.33.0 (`suite.yaml`: `dbqm45/di-contract#58`).
ShipScope czyta go od `dbqm45/evdt-service-shipscope#151` (0.2.81, `suite.yaml`: `dbqm45/di-contract#60`), a od
`#152` (0.2.82) wszystkie jego kopie schematów są z 0.33.0. 2026-12-07 kontrakt 0.34.0 dodał opcjonalne `authority` w
decyzji (N1, `dbqm45/di-contract#61`). Tego samego dnia wszystkie produkty z przypięciem przeszły na 0.34.0: tf
`#492` (24.39.0), ci_for_sdlc `#168`, ShipScope `#153` (0.2.83), DI Channels `#28` (0.1.12), DI Identity `#34`
(0.1.25), qa-platform `#4`; `suite.yaml` (`dbqm45/di-contract#67`) jest w całości na 0.34.0, a `check_suite.py --live`
nie pokazuje rozbieżności. Tego samego dnia kontrakt 0.35.0 dodał opcjonalne `started_by` w `tests.completed`
(`dbqm45/di-contract#74`); przypięte są pdi (`#280`) i qa-platform (`#5`), reszta zostaje na 0.34.0, dopóki tego
zdarzenia nie wysyła ani nie czyta (`suite.yaml`: `dbqm45/di-contract#75`). Wydania z DA4 (tf 24.41.0, DI Definition
0.1.85, DI Identity 0.1.27) są w `suite.yaml` od `dbqm45/di-contract#76`. 2026-12-08 kontrakt 0.36.0 dodał schemat
modelu operacyjnego (AC3, `dbqm45/di-contract#78`); przypięte są pdi (`#290`) i DI Identity (`dbqm45/di-identity#39`,
0.1.29), reszta zostaje na 0.34.0/0.35.0, dopóki go nie czyta. Tego samego dnia kontrakt 0.37.0 dodał schemat
ustawień DI Channels (AC4, `dbqm45/di-contract#80`); przypięte są DI Channels (`dbqm45/di-channels#30`, 0.1.14) i
DI Identity (`dbqm45/di-identity#41`, 0.1.30), `suite.yaml` od `dbqm45/di-contract#81`.

### 8.1 Uruchomienie na serwerze (tylko właściciel)

**Suita działa na serwerze od 2026-12-08.** Dostawca: Hetzner Cloud, Helsinki (DA4a), maszyna x86 z 8 GB RAM.
Adresy: `*.deliveryintelligence.dev`, nazwami produktów zamiast nazw repozytoriów (`identity.`, `release.`,
`release-control.`, `decision.`, `decision-events.`, `decision-mcp.`, `channels.`, `definition.`). Uruchomiono ją wg
`di-deploy/HETZNER.md` (`dbqm45/di-deploy#15`), z obrazami wydania 2026.11 z `suite.yaml`.

Sprawdzenie: `smoke.sh` przechodzi we wszystkich 20 punktach. Działają: certyfikaty Let's Encrypt, logowanie
prawdziwym kontem Google, organizacja `di` z administratorem w Admin Console, DI Release z GitHub App i śledzonymi
repozytoriami, DI Channels połączony ze Slackiem. Po starcie zrobione: stały administrator Keycloak przez `kcadm`
(bez tunelu), codzienna kopia na Hetzner Storage Box z udaną próbą odtworzenia, `monitor.sh` co 5 minut z alarmami
na prywatny kanał Slacka i healthchecks.io.

Pierwsze uruchomienie wykazało i poprawiło:
- `org add-member` nie znajdował organizacji po aliasie, bo wyszukiwanie Keycloak dopasowuje nazwę, a nie alias:
  `dbqm45/di-identity#42` (0.1.31, w `suite.yaml` od `dbqm45/di-contract#82`).
- `HETZNER.md` obiecywał start DI Release i DI Channels bez kluczy; brakowało w nim też swapu, czekania na Keycloak i
  ponownego logowania: `dbqm45/di-deploy#16`.
- `backup.sh` nie czytał `BACKUP_REMOTE` z `.env`; opis GitHub App, aplikacji Slack, Storage Box i stałego
  administratora: `dbqm45/di-deploy#17`.

Zostało:
1. Connector MCP w Claude.ai: adres zwrotny Claude.ai w kliencie `di-decision-mcp` **[serwer]**.
2. DI Decision ↔ tf: sekret nadawcy z `env/pdi.env` w ustawieniach fabryki, `PDI_URL` w tf **[serwer]**.
3. `ANTHROPIC_API_KEY` dla propozycji i podsumowań DI Channels; aplikacja Atlassian dla DI Release i DI Definition
   (`CI_BOOTSTRAP_EMAIL`, poczta) **[serwer]**.
4. DI Release nie ma czego pokazać w macierzy: suita wdraża obrazy przez `di-deploy` i nie zostawia wpisów GitHub
   Deployments. Rozstrzygnięte 2026-12-08: zapisze je workflow wdrożenia z 8.1b.
5. Klient Google jest w trybie Testing: logować się mogą tylko konta z listy Test users. Przed dopuszczeniem kolejnych
   osób trzeba je dopisać albo opublikować aplikację **[decyzja]**.
6. Kwartalny `restore-check.sh` w kalendarzu (pierwszy 2027-03) **[serwer]**.

### 8.1a Wspólny wygląd suity (od 2026-12-08; kroki 1–2 zrobione 2026-12-09; od 2026-12-10 plan całej suity, jego kroki 1–2 zrobione)

**Reguła: cała suita ma jeden wygląd** według „DI Suite Design System” (zasady, tokeny, komponenty powłoki, znaki
aplikacji; ekrany w kanwie „DI Suite — wspólny design v3”, kontekst w `di-contract/PRODUCT.md`). Projekt jest gotowy
od 2026-12-05, ale 2026-12-08 nie używa go jeszcze żadna aplikacja. Każda aplikacja musi na niego przejść. Nowy
ekran powstaje od razu w nim, a zmiana starego ekranu nie dokłada starego wyglądu. Wygląd przenoszą tokeny (zmienne
CSS) i, od 2026-12-10, wspólny arkusz `components.css` z klasami `dis-*` w `di-contract` `design/`; HTML każda
aplikacja pisze sama, bo aplikacje mają różne stosy.

**Decyzja właściciela 2026-12-10: redesign obejmuje całą suitę według kanwy, a prowadzi go jeden plan:
[`docs/plan-redesign-suity.md`](plan-redesign-suity.md).** Plan ma mapę plansz kanwy na aplikacje i ekrany, wspólne
reguły, nazwy przypięć wyglądu, kroki każdej aplikacji i kolejność PR-ów. Zastępuje listę kroków 3–6 poniżej, która
zostaje jako zapis pierwotnej kolejności. Interfejs każdej aplikacji jest po angielsku.

Pierwotna kolejność (kroki 1–2 zrobione; dalsze według planu redesignu):
1. **Tokeny** w `dbqm45/di-contract` `design/`: `tokens.json` z design systemu i generowany z niego `tokens.css`; CI
   sprawdza zgodność i kontrast WCAG AA (`dbqm45/di-contract#83`). Aplikacje przypinają kopię jak kontrakt.
2. **Admin Console (di-identity)**: powłoka (menu 248 px z przełącznikiem przestrzeni i sekcją Connected, pasek górny
   z wyszukiwaniem i powiadomieniami, przełącznik aplikacji ze znakami) i jej strony. W tym kroku także **strona
   startowa suity** dla każdego członka organizacji: logowanie, potem „Your apps” jak w przełączniku aplikacji.
3. **DI Decision (pdi, Python)**: konsola decyzji, gdzie człowiek decyduje najczęściej.
4. **DI Release (ShipScope, statyczny frontend)**: zamyka też tryb jasny (8.2).
5. **DI Definition** i **DI Release Control** (React: komponenty design systemu wprost).
6. **SprintDeck** (poza suitą, ten sam wygląd).

W każdej aplikacji: tokeny, ta sama powłoka, stany jako `StatusPill` (ikona i słowo), jeden czarny przycisk na ekran,
fiolet tylko dla zaznaczenia i AI. Sprawdzenie: zrzut ekranu w Chromium w CI i kontrast WCAG 2.2 AA.

**Stan 2026-12-09: kroki 1 i 2 zrobione i wdrożone** na produkcję (`dbqm45/di-deploy#21`–`#26`).
- Krok 1: tokeny w `dbqm45/di-contract#83`.
- Krok 2: Admin Console według planu `docs/plan-admin-console-wyglad.md` w di-identity (`dbqm45/di-identity#43`):
  - powłoka, tokeny przypięte z `design/` (`tools/design-pin.json`), Inter z własnego serwera, jeden arkusz, CSP bez
    `'unsafe-inline'` (`#44`, 0.1.32);
  - pytanie na osobnej stronie przed każdym działaniem niszczącym (`#45`, 0.1.33);
  - strona startowa suity dla każdego członka organizacji: „Your apps” i „More in the suite”; strony konsoli dalej
    tylko z `di-admin:admin`, członek dostaje 403 z linkiem do strony startowej (`#46`, 0.1.34);
  - sekcja Connected w menu: narzędzia z logo (simple-icons, CC0) i stanem z ostatniego odczytu, trzymanym 5 minut
    (`#47`, 0.1.35);
  - sprawdzenie w Chromium w CI (zadanie `browser`): reguły WCAG 2.2 A i AA z axe-core, brak przewijania w poziomie
    na komputerze i telefonie, brak błędu w konsoli (także odmowy CSP), zrzuty jako artefakt; poprawki, które
    wykazało: kontrast, nazwy pól, tabele na telefonie (`#48`, 0.1.36);
  - menu boczne zwijane na telefonie, bez skryptu (`#49`, 0.1.37).
- Różnice wobec opisu kroku 2:
  - pasek górny nie ma wyszukiwania ani powiadomień, bo nie mają jeszcze źródła danych, a bez skryptu nie działa
    skrót klawiszowy (decyzja 5 planu w di-identity);
  - znaki aplikacji to dalej kafelki z inicjałami; SVG znaków dochodzą w `di-contract` `design/marks/`
    (`dbqm45/di-contract#84`), a Admin Console przypina je w pierwszym kroku planu redesignu;
  - sekcję Connected widzi tylko administrator organizacji.
- Wzorzec dla kolejnych kroków: test w przeglądarce z `browser-test/` w di-identity. Zadanie CI działa w obrazie
  Playwright, bo `playwright install --with-deps` na runnerze GitHub potrafi przekroczyć 10 minut.

**Stan 2026-12-10: plan całej suity i wspólny arkusz.**
- `docs/plan-redesign-suity.md`: plan redesignu wszystkich aplikacji. Właściciel przyjął 2026-12-10 decyzje wspólne
  W1–W12 i decyzje aplikacji według rekomendacji.
- `dbqm45/di-contract#84` (scalony 2026-12-10): `design/components.css` (klasy `dis-*` budowane z
  `design/components/*.css`), `design/components.html` (wzór znaczników) i `design/marks/*.svg` (15 znaków). CI odmawia selektora spoza `dis-*`,
  wartości spoza tokenów, koloru wpisanego wprost i tekstu poniżej WCAG AA. Bez wersji kontraktu: `design/` jest
  poza `contract/`.
- `dbqm45/di-contract#85` (scalony 2026-12-10, commit `339679d`): krok 1 planu redesignu. `design/fonts/` (Inter
  4.001, czcionka zmienna, dwa pliki `woff2` i licencja) oraz `design/icons/` (9 ikon wspólnych klas, wstawianych w
  treść HTML). CI sprawdza kształt ikon i SHA-256 plików czcionki. Ten commit jest pierwszą wartością przypięcia
  wyglądu w aplikacjach.
- `dbqm45/di-identity#50` (scalony 2026-12-10, wydanie 0.1.38): krok 2 planu redesignu. Admin Console przypina
  `components.css`, znaki, ikony i czcionkę; powłoka, pigułki, kafle i okna są ze wspólnego arkusza, a kafle
  aplikacji pokazują znaki zamiast inicjałów. To pierwsza aplikacja na wspólnym arkuszu.
- `dbqm45/di-contract#86` (scalony 2026-12-10, commit `f4b0306`): poprawka arkusza, którą wykrył test w przeglądarce
  Admin Console (przycisk Menu był widoczny także na szerokim ekranie). Aplikacje przypinają ten commit albo
  późniejszy, nie `339679d`.
- Wdrożenie 0.1.38 czeka na `dbqm45/di-deploy#27` i workflow Deploy; zapis w `suite.yaml` to `dbqm45/di-contract#87`.
- DI Decision (krok 3; kolejność: część 7 planu redesignu): P1 w `dbqm45/pdi#302` (pin wyglądu, `/assets/`, CSP
  bez `'unsafe-inline'`, powłoka z dwiema grupami menu, strona `/problems`); P2 w `dbqm45/pdi#303` (strony w
  Chromium w CI: axe-core WCAG 2.2 A/AA, brak przewijania w bok, brak błędu konsoli, zrzuty); P3 w
  `dbqm45/pdi#304` (cała konsola po angielsku, `lang="en"`); P4 w `dbqm45/pdi#305` (ekrany z kanwy: strona
  bramki `/gate/<id>` z jednym głównym przyciskiem, ślad zmiany jako kroki i decyzje, karty tablicy Now); P5
  w `dbqm45/pdi#306` (przełącznik aplikacji i sekcja Connected z `PDI_SUITE_HOME_URL`). Siatka otwiera menu
  aplikacji osoby od kontraktu 0.38.0 (`dbqm45/di-contract#88`), API listy w `dbqm45/di-identity#51` i menu
  w konsoli pdi ([plan redesignu](plan-redesign-suity.md), 6.2, „Menu aplikacji”). P1–P4 są na serwerze od
  2026-12-11 (`dbqm45/di-deploy#28`, workflow Deploy na `9c70a9c`).

**Adres główny i strona dla odwiedzających.** Od `dbqm45/di-deploy#18` adres samej suity (`ROOT_DOMAIN`, dla
serwera z 8.1 `deliveryintelligence.dev`) przekierowuje tymczasowo (302) na logowanie i Admin Console. Docelowo w tym
miejscu będzie publiczna strona suity (tryb Persuade z `PRODUCT.md`): czym jest suita, co jest dostępne, cennik,
demo wideo i wejście do logowania. Zaprojektuje ją właściciel w tym samym design systemie. Do tego czasu zostaje
przekierowanie. Strona startowa zalogowanego (krok 2) i publiczna strona to dwie różne rzeczy.

### 8.1b Środowiska dev, test i prod (decyzja właściciela 2026-12-08)

Do 2026-12-08 suita ma jedno środowisko: produkcję z 8.1, aktualizowaną ręcznie (`git pull` i `docker compose` na
serwerze). Właściciel chce trzech środowisk. Osobnego QA na razie nie ma: przy jednej ścieżce wydań i jednej osobie
jego rolę pełni test. QA dojdzie tak samo jak test, gdy ktoś spoza zespołu będzie sprawdzał wydania przed produkcją.

| Środowisko | Gdzie | Adresy | Dane i aplikacje zewnętrzne |
|---|---|---|---|
| dev | laptop, `docker compose` (próba lokalna z README `di-deploy`) | `localhost` | dane przykładowe, bez Slacka |
| test | druga, mała maszyna Hetzner Cloud (np. CX22), ten sam `di-deploy` | `*.test.deliveryintelligence.dev` | własny realm i konta testowe, własna GitHub App, aplikacja Slack i klient Google; bez Storage Box |
| prod | serwer z 8.1 | `*.deliveryintelligence.dev` | bez zmian |

Test stoi na osobnej maszynie, a nie jako drugi zestaw kontenerów na serwerze produkcji, żeby nie dzielić z nią
pamięci i portów Caddy i żeby zmianę compose albo Caddyfile próbować tam, gdzie jej błąd nie zatrzyma produkcji.

Wdrożenie przez GitHub:
1. **GitHub Environments** `test` i `prod` w `dbqm45/di-deploy`, każde z własnymi sekretami (adres serwera, klucz SSH
   tylko do wdrożeń, `known_hosts`). `prod` ma regułę *Required reviewers*: wdrożenie czeka na zatwierdzenie właściciela.
2. **Workflow `deploy.yml`**: merge do `main` wdraża na test (`git pull`, `docker compose pull && up -d`,
   `scripts/smoke.sh`), a po zatwierdzeniu te same wersje obrazów idą na prod, znów ze `smoke.sh`. Różnią się tylko
   pliki `.env` i `env/` na serwerach; nie ma budowania osobno dla środowiska.
3. Każde wdrożenie zapisuje wpis **GitHub Deployments** ze środowiskiem `test` albo `prod`, więc DI Release pokazuje w
   swojej macierzy wdrożenia samej suity (zamyka punkt 4 z 8.1).

Kolejność, każdy krok po sygnale właściciela: (a) `deploy.yml` z Environments i Deployments dla prod, na razie z
ręcznym uruchomieniem; (b) opis środowiska test w `HETZNER.md` (maszyna, rekordy DNS `*.test`, osobne aplikacje
zewnętrzne) **[serwer]**; (c) wdrożenie na test po merge'u i prod po zatwierdzeniu.

### 8.2 Według aplikacji

**DI Decision (pdi)**
- Konsola jako usługa (DA4; [plan](plan-da4-konsola-uslugi.md), decyzja DA4b z 2026-12-07: najpierw w Pythonie jako
  trzeci kontener obok odbiornika i MCP, bez przepisywania na TS). Krok 1 zrobiony 2026-12-07: tryb usługi za proxy
  (publiczny adres, tylko z logowaniem przez suitę, sesje na wolumenie, usługa `console` w compose, `#283`); krok 2
  tego samego dnia: pliki zmiany i diff z GitHuba zamiast klonu, za proxy bez lokalnych faz (`#284`); krok 3: API do odczytu w `pdi-mcp --http` (`/api/v1/inbox`, `/api/v1/decisions/changes`, `/api/v1/context`, token suity
  jak w MCP, `#285`); konta usługowe innych aplikacji tylko z `PDI_SERVICE_CLIENTS`, tylko z rolą `decisions-reader` i
  tylko na `/decisions/changes` (`#286`). Na API przeszły tf (`PDI_URL`, token z `TF_PDI_TOKEN_CMD`, `dbqm45/tf#495`,
  24.41.0) i DI Definition (`CI_PDI_URL`, własne konto usługowe, `dbqm45/ci_for_sdlc#175`, 0.1.85; rola z
  `dbqm45/di-identity#36`). Krok 4 tego samego dnia: usługa `pdi-console` w di-deploy pod `DECIDE_DOMAIN`, za Caddy,
  sekret klienta z `suite-secrets.sh` (`dbqm45/di-deploy#12`). Token dla osoby w tf bez skryptu zrobiony 2026-12-08
  (`tf login`, S4, niżej). Suita działa na serwerze od 2026-12-08 (8.1); zostaje połączenie z tf tam (8.1, punkt 2). Bez `PDI_URL` tf dalej czyta lokalnie `pdi-records inbox`
  (`dbqm45/pdi#269`, `dbqm45/tf#491`).
- AN2 incydenty (CFR, MTTR; G8 rozstrzygnięte, DO7), AN3 baseline wartości (zrobione 2026-12-19), AN8 zmęczenie zatwierdzaniem (zrobione 2026-12-21), AN9 analiza błędów na przebiegach (zrobione 2026-12-22), AN10 pytania, których agent nie zadał (zrobione 2026-12-29), AN11 jakość wyszukiwania decyzji (zrobione 2026-12-30), AN12 źródła i odrzucone decyzje w DI Definition (zrobione 2026-12-30); DV2 część 2 (polityka bramek wg ryzyka, zrobione 2027-01-01);
  DV8 (wyniki testów z DI Quality są od 2026-12-01: `tests.completed`, `dbqm45/pdi#243`); blokowanie bramki złym wynikiem testów — po zebraniu danych **[decyzja]**. AN5 zamknięte
  2026-12-06 (procedura, treść z zewnątrz jako dane w promptach, przypadek C2 z fałszywym źródłem-decyzją,
  `dbqm45/ci_for_sdlc#167`). AN4 w pdi zrobione 2026-12-06 (`#261`): katalog usług organizacji w
  `service-catalog.yaml` w rejestrze (albo `PDI_SERVICE_CATALOG`), `pdi-records catalog check|show`, właściciel i
  zastępca usług zmiany (z repozytoriów jej przebiegów tf) przy bramce, na śladzie zmiany, w `change_context` i w
  skrócie zatwierdzającego — informacja, nie uprawnienie. N5 zrobione 2026-12-06 (`#263`): polityka trzech
  poziomów (`NOTIFICATION_POLICY`), właściciel i zastępca usługi dostają w dziennym skrócie „In your services”
  bramki swoich usług (czekające i rozstrzygnięte w ciągu doby), „Ask team” proponuje ich zaznaczonych, a
  `pdi-stats` liczy czystość kanału „decydujesz” (pozycje zamknięte bez decyzji zatwierdzającego, ostrzeżenie
  powyżej 20%; konsola nie ma strony statystyk). N1 zrobione 2026-12-07 (`#266`, OM3): `operating-model.yaml` w
  rejestrze (albo `PDI_OPERATING_MODEL`), `pdi-records operating-model check|show`, decydent i zastępca per typ
  decyzji, nieobecności zapisywane w konsoli (strona „Operating model”), właściciel usługi z katalogu `inform` albo
  `may` (rozstrzyga pytanie z AN4), `authority` w zapisanej decyzji. Edycja modelu w konsoli przez admina
  zrobiona 2026-12-07 (reguła domyślna i reguły typów, historia zmian). AC3 zrobione 2026-12-08
  ([plan](https://github.com/dbqm45/di-identity/blob/main/docs/plan-admin-console-ac3.md)): z `PDI_SUITE_ADMIN_SECRET`
  odbiornik daje konsoli suity podpisane `GET`/`PUT /api/suite/operating-model` (`#290`), Admin Console ma stronę
  „Operating model” edytowaną tylko z `di-decision:admin` (`dbqm45/di-identity#39`), sekret pary z `init.sh`
  (`dbqm45/di-deploy#13`); godziny ciszy zostają w DI Channels (AC4); dzienny skrót idzie dalej do jednego zatwierdzającego.
  AC4 zrobione 2026-12-08 ([plan](https://github.com/dbqm45/di-identity/blob/main/docs/plan-admin-console-ac4.md)):
  DI Channels trzyma ustawienia powiadomień (godziny ciszy, zatwierdzający zapasowy, obserwowane kanały, propozycje
  problemów i decyzji) w pliku na wolumenie i z `SUITE_ADMIN_SECRET` daje konsoli podpisane `GET`/`PUT
  /api/suite/channels-settings` (`dbqm45/di-channels#30`); Admin Console ma stronę „Channels” ze stanem instalacji
  Slacka, edytowaną z `di-admin:admin` i `di-channels:admin` (`dbqm45/di-identity#41`); sekret pary z `init.sh`
  (`dbqm45/di-deploy#14`). Zmienna środowiskowa wygrywa z plikiem (pole w konsoli tylko do odczytu); token Slacka
  zostaje w środowisku DI Channels; Teams poza AC4.
- Karta zatwierdzenia jako MCP App zrobiona 2026-12-01 (`dbqm45/pdi#250`); zostaje pomiar czasu zapisu (W2) w
  dogfoodingu. Zrobione 2026-12-06: odbiornik przyjmuje `problem.reported` (nowy PRB, `#254`) i `decision.recorded`
  (`#255`) z DI Channels, MCP zapisuje problem z rozmowy ze sprawdzonymi cytatami (`#253`).
- Checki PR jako Definition of Done (plan przyjęty, wdrożenie odłożone, otwarte pytania o zakres **[decyzja]**).
- **[decyzja]** instalacja tf w pdi (F0); szybki tor obok tf (`propozycja-szybki-tor.md`); DI Team jako osobny
  produkt (G6/P1); kto emituje dryf specyfikacji (G7); otwarte w `decyzje.md`: D4, D6, D7, DA3, DA5, DA6, G5, D-F3 (G8 rozstrzygnięte 2026-12-19, DO7).

**DI Agent Factory (tf)**
- Zrobione 2026-12-01–06: kolejka i wysyłka zdarzeń przebiegu do suity z poziomami (S1–S3, `dbqm45/tf#481`/`#482`),
  `tf work` w osobnych slotach z portami (`#486`) i czuwanie nad PR (`tf work --prs`, `#487`), decyzje agenta z
  `source.tool` (`#489`). Od 24.41.0 (`#495`) skrzynka i kopia decyzji suity z API pdi. S4 zrobione 2026-12-08: `tf login` /
  `whoami` / `token` / `logout` (kod urządzenia z PKCE, sesja offline: 24 h bezczynności, najwyżej 14 dni), mode-pdi
  bierze token z tej sesji, gdy nie ma `TF_PDI_TOKEN_CMD` (`dbqm45/tf#496`, `#497`, 24.42.0); klient
  `di-agent-factory-cli` w realmie (`dbqm45/di-identity#37`, 0.1.28), API pdi przyjmuje jego tokeny osób (`#288`);
  `suite.yaml`: `dbqm45/di-contract#77`. Zostają S5–S7 (ustawienia firmy i wersja fabryki z suity, dashboard w
  suicie); czekają na API suity (`docs/todo.md`).
- Bramki B4/B5 z fabryki (dziś B1–B3 i design-review) **[decyzja]**.
- Pętla przeglądu PR w GitHub Actions — sprawdzić, czy płatność konta jeszcze blokuje **[serwer]**.
- Przegląd luk integracji z pdi L1–L10 zrobiony 2026-12-07 (`dbqm45/tf#490`): zamknięte L1, L2, L4, L7, L9; L3 + L10
  zrobione lokalnie (skrzynka wyżej, `#491`); L5, L6, L8 zostają przy R5–R6 ci_for_sdlc (R2–R4 zrobione
  2026-12-07) i S7.
- Spójność spec/plan/zadania w mode-pdi zrobiona 2026-12-07 (`dbqm45/tf#493`, 24.40.0; `suite.yaml`:
  `dbqm45/di-contract#73`): sekcja `## Decisions` w `plan.md` (decyzja → cięcia → wymaganie → jak albo „n/a — powód”),
  pola `reversibility`, `verify` i `supersedes` we wpisach `decisions.md`, wysyłane do pdi jako `reversibility`,
  `confirmation` i `supersedes`; `decision_record.py check` na razie ostrzega o braku śladu, śladzie bez treści i
  cytowaniu zastąpionej decyzji, a decyzja `broad`/`one_way` bez `verify` jest błędem. Zostaje: zamiana ostrzeżeń w
  błędy, gdy projekty uzupełnią sekcję. „Choice” wskazujący odrzuconą opcję sprawdza konsola pdi (dziennik w repo
  nie trzyma odrzuconych opcji): ostrzeżenie przy bramce i na śladzie zmiany (`dbqm45/pdi#282`). Adaptery decyzji Teams/Confluence/Miro bez właściciela.
- **[decyzja]** przepisanie historii (commit `40b0a3d` z `Co-authored-by`); ustawienia firmy z DI Suite.

**DI Definition (ci_for_sdlc)**
- Zamknięta beta (T1–T9: hosting w UE, aplikacja Atlassian, limit AI, kopie, monitoring, usuwanie danych, przegląd
  bezpieczeństwa) i sprawdzenia przed TRUST.md **[decyzja] [serwer]**.
- Pierwszy płatny przebieg ewaluacji recenzenta AI (brak `ANTHROPIC_API_KEY`, ~0,1–0,2 USD); po nim cztery pozycje
  recenzenta **[serwer]**.
- Refinement R5–R6 czekają na pomiar hipotezy w becie; R7–R9 **[decyzja]**; pokój sprintdecka czy prosty tryb (D-P11)
  **[decyzja]**. (R2–R4 zrobione 2026-12-07, wydanie 0.1.82: brzmienie pytania proponowane przez AI
  `dbqm45/ci_for_sdlc#169`, łączenie pytań o to samo `#171`, odłożenie do daty i „to też moje pytanie” `#172`;
  zależności `#170`; `suite.yaml`: `dbqm45/di-contract#70`. Zostaje płatny przebieg ewaluacji R2
  `npm run eval:rephrase`, jak recenzenta.)
- Pytanie o kontrprzykład przy progu (czy reguła łączy się z innymi rabatami, zwrotem, wartością ujemną), tylko jeśli
  AC-005 nie da szumu na danych bety. (Tabele z Confluence z nagłówkami zrobione 2026-12-07, wydanie 0.1.83,
  `dbqm45/ci_for_sdlc#173`; reguła AC-005 „próg bez scenariusza na granicy” tego samego dnia, wydanie 0.1.84, `#174`;
  `suite.yaml`: `dbqm45/di-contract#71`. MCP `check_task` zrobione 2026-12-01: `dbqm45/ci_for_sdlc#159`, w tf tryb
  `mode-quorum`, `dbqm45/tf#478`; zostaje płatna ewaluacja skilla za zgodą.)
- Stan połączeń dla Admin Console jest od 2026-12-01 (`dbqm45/ci_for_sdlc#160`); zostaje więcej organizacji na
  jednej instalacji.

**DI Release (ShipScope)**
- Podsumowanie połączeń dla Admin Console jest od 2026-12-01 (`dbqm45/evdt-service-shipscope#146`).
- Odczyt katalogu usług AN4 zrobiony 2026-12-06 (`dbqm45/evdt-service-shipscope#151`, wydanie 0.2.81): admin
  wskazuje plik katalogu w śledzonym repo (Settings → GitHub), rodzaj usług (frontend/backend) ustala rolę repo dla
  ostrzeżenia „FE on, BE off” zamiast ręcznej `service_role`, właściciel widoczny w Settings i w macierzy jako
  informacja. Od 0.2.83 (`#153`) wszystkie kopie schematów z 0.34.0; w `suite.yaml` przypięty 0.34.0.
- Zrobione 2026-12-07 (`dbqm45/evdt-service-shipscope#154`, wydanie 0.2.84; `suite.yaml`: `dbqm45/di-contract#69`):
  metryki API usług liczą kilka rekordów tego samego wdrożenia (usługa, środowisko, ref i wynik w ciągu godziny)
  jako jedno, a środowisko z „prod” i słowem kroku przed produkcją (np. `production-approval`, `prod-gate`) czeka na
  potwierdzenie admina w Settings zamiast od razu trafiać na PROD.
- Brak incydentów (CFR, MTTR) i połączenia z DI Release Control; „konektor platformy flag” w ROADMAP dotyczy
  zewnętrznych platform (np. LaunchDarkly) **[decyzja]**.
- Kopia poza Renderem i zewnętrzny monitor — przy di-deploy zastąpione jego skryptami i monitoringiem (8.1, działa od 2026-12-08).
- `JIRA_WEBHOOK_REQUIRE_EXP=1` na produkcji po kilku tygodniach bez tokenu bez `exp`.
- Rola tylko do odczytu dla osób z suity (dziś `viewer` → member) **[decyzja]**; reguła ochrony `main`
  (wymaga planu GitHub albo publicznego repo) **[serwer]**. Test układu w przeglądarce w CI zrobiony 2026-12-07
  (`dbqm45/evdt-service-shipscope#155`: Chromium sprawdza wyrównanie macierzy, wspólne przewijanie flag i karty bez
  poziomego paska). Trybu jasnego nie robimy osobno: ShipScope i pozostałe aplikacje przejdą na wspólny wygląd
  DI Suite (8.1a, krok 4).

**DI Release Control (evdt-shipscope-flags)**
- Hosting — rozwiązany przez di-deploy po wyborze dostawcy; pierwszy konsument i walidacja FR-012 w usługach
  pilotażowych (warunek przed FL1, pytanie 8) **[decyzja]**.
- Lista sesji z wylogowaniem dla Admina (rola obowiązuje do końca 12-godzinnej sesji) **[decyzja]**.

**DI Identity (di-identity)**
- Zrobione 2026-12-01: strona Applications (`dbqm45/di-identity#19`), pakiety — aplikacje włączane per organizacja
  (`#23`), strona Connections z narzędziami i stanem, który zgłaszają DI Release, DI Definition, DI Decision i
  DI Channels (`#21`, `#22`, `#24`; sekrety w di-deploy `#5`/`#6`), role nadawane per organizacja (`#25`–`#30`).
  Od 0.1.27 (`#36`) role tylko dla kont usługowych (`serviceOnlyRoles`, nie do nadania osobie ani agentowi):
  `di-decision:decisions-reader` dla DI Definition. Od 0.1.29 strona Operating model (AC3, `#39`): model DI Decision
  przez API pdi, bez kopii w konsoli. Od 0.1.30 strona Channels (AC4, `#41`): stan instalacji Slacka i ustawienia
  DI Channels przez jego API. Od 0.1.32 do 0.1.37 wygląd suity, strona startowa suity, sekcja Connected i
  sprawdzenie w Chromium w CI (8.1a, krok 2, `#44`–`#49`).
- Zostaje krok 2 Connections („połącz raz”, decyzja: później, gdy będzie wiadomo, ile organizacji i jak często
  wygasają zgody); zaproszenia e-mailem (brak SMTP) **[serwer]**.
- Strona logowania bez formularza hasła (`#18`); przekierowanie po domenie do dostawcy organizacji działa — wcześniejsze
  „nie działa” wzięło się z osoby testowej z hasłem, którą Keycloak 26.4 kieruje dalej (`#20`).

**DI Channels (di-channels)**
- Zrobione 2026-12-01–06: stan połączenia Slacka dla Admin Console (`dbqm45/di-channels#17`), skrót „Report a
  problem” (`#18`), propozycje zgłoszenia problemu i zapisu decyzji z obserwowanych kanałów (`#19`, `#20`) i
  „Summarize thread” (`#21`); kontrakt 0.31.0 (`problem.reported`); tekst ze Slacka jako dane w prompcie (AN5,
  `#22`, wydanie 0.1.6); N5 i AN4 (`#23`, wydanie 0.1.7): skrót zatwierdzającego pokazuje właścicieli usług,
  osobisty skrót ma sekcję „In your services” (do wiadomości, bez działania); katalog czyta pdi, DI Channels
  pokazuje to, co pdi wyśle. N1 (`#24`, wydanie 0.1.8): przypomnienie `gate.waiting` idzie do osób z pola `to`
  (decydent i zastępca z modelu operacyjnego pdi), bez niego do zatwierdzającego. Znaczniki „już wysłane” w
  katalogu na wolumenie (`#25`, wydanie 0.1.9; w di-deploy wolumen `channels-data`, `dbqm45/di-deploy#11`): restart
  ani druga replika nie wysyłają drugi raz wiadomości ponowionej przez pdi. Propozycja decyzji z całego wątku (`#26`,
  wydanie 0.1.10): odpowiedź w wątku model ocenia z wcześniejszymi wiadomościami wątku (do 20), więc krótka zgoda daje
  decyzję, do której doszedł wątek; w długim wątku kontekstem jest pierwsza wiadomość i najnowsze przed odpowiedzią
  (`#27`, wydanie 0.1.11). „Summarize thread” czyta długi wątek stronami i daje modelowi pierwszą wiadomość i
  najnowsze ze znacznikiem pominiętych (`#29`, wydanie 0.1.13). Ustawienia powiadomień na wolumenie i API dla
  konsoli suity (AC4, `#30`, wydanie 0.1.14).
- Głosowanie, odpowiedzi w wątku, Teams.

**DI Quality (qa-platform)** — połączona 2026-12-01: `qa` wysyła `tests.completed` do pdi (`dbqm45/qa-platform#2`,
kontrakt 0.28.0, wpis w `suite.yaml`; od 2026-12-07 przypięty 0.34.0, `#4`). Logowanie przez suitę zrobione
2026-12-07: `qa login` / `qa whoami` / `qa logout` przez DI Identity (device grant RFC 8628 z PKCE, klient
`di-quality-cli` w `dbqm45/di-identity#35`, wydanie 0.1.26; sesja w `~/.config/qa-platform`, 0600), a `qa test`
wysyła zalogowaną osobę jako `started_by` (kontrakt 0.35.0, `dbqm45/qa-platform#5`); pdi pokazuje ją przy wyniku na
bramce (`#280`). CI nie loguje się. Sesja trwa tyle, co sesja SSO realmu (bez `offline_access`); dłuższa —
**[decyzja]**. Usługa centralna i UI dopiero po lokalnym przepływie.

**DI Contract (di-contract)** — od 2026-12-01: 0.28.0 (`tests.completed`), 0.29.0 (podsumowanie połączeń), 0.31.0
(`problem.reported` z DI Channels, `#52`), 0.32.0 (`source.kind: agent` z `source.tool`, `#53`),
0.33.0 (katalog usług i właścicieli AN4, `service-catalog.schema.json`, `#56`: usługa → właściciel i zastępca →
zależności → repozytoria, nazwa jak `applies_to.components`, bez e-maili), 0.34.0 (`authority` w decyzji:
decydent, zastępca, eskalacja albo właściciel usługi; N1, `#61`), 0.35.0 (`started_by` w `tests.completed`, `#74`), 0.36.0 (model operacyjny, AC3, `#78`), 0.37.0 (ustawienia
DI Channels, AC4, `#80`). Schemat incydentu (AN2) nie istnieje; konwencje
`acceptance_criteria` (DG1–DG2) i `jira.release_line` (DG4) wciąż „nieprzyjęte” **[decyzja]**.

**sprintdeck (poza suitą)** — wdrożenie (Supabase Frankfurt, Vercel, domena, Turnstile, polityka prywatności i
retencja przed pilotażem) **[serwer]**; brak API poza trasami pdi; silnik jako usługa dla „Ask team” **[decyzja]**;
status MVP (M7–M11, S1–S5) niezapisany.

### 8.3 Niespójności w dokumentach (do poprawy przy okazji)

Poprawione 2026-11-30: tf „zatwierdzenie związane z dowodem” (`dbqm45/tf#477`); ci_for_sdlc blokada R1c na
di-channels i data listy `TODO.md` (`dbqm45/ci_for_sdlc#158`; data w `ROADMAP.md` dotyczy jednej pozycji i zostaje);
Release Control FR-003 (`dbqm45/evdt-shipscope-flags#9`); ShipScope ślad audytowy w `FEATURES` (`#145`) i znaczniki
konfliktu w `design-docs/TODO.md` (`#144`). Ostrzeżenie `No CI_READ_TOKEN` w trybie kont było już poprawione
(ci_for_sdlc #156).
Poprawione 2026-12-01: K-2 w `plan-automatyzacja-i-konsola.md` (skrzynka i graf śladu są w konsoli), „jeszcze nie
zrobione” w `17-tozsamosc-suity.md`, „role realmowe” w README di-identity (`dbqm45/di-identity#31`), opis logowania w
CLAUDE.md Release Control (`dbqm45/evdt-shipscope-flags#12`).
- Tabela §1 tego planu jest stanem z 2026-11-22; bieżący stan to §4 i ta sekcja.

### 8.4 Braki z oceny pokrycia (2026-12-15)

[`ocena-pokrycia-2026-12-15.md`](ocena-pokrycia-2026-12-15.md) porównała sekcję dla CTO artefaktu „Strategia AI
2027–2029” (przegląd repozytoriów z 2026-11-08) z `main` repozytoriów suity z 2026-12-15. Każdy brak w obrębie suity
ma miejsce w planach: istniejący punkt albo nowy AN13–AN17 (§3c). Braki poza suitą (CPMS, linie domenowe, decyzje
organizacji) są w ocenie, §3.

| Obszar | Brak | Gdzie w planach |
|---|---|---|
| 01 | jedno polecenie „standard repo” w CI aplikacji suity | T2 planu programu (`tf standard` odłożone 2026-11-19) |
| 01 | fabryka w DI Decision | P7 planu programu |
| 01, 05 | DI Definition na pakietach fabryki zamiast 99 kopii skilli | C3 / X2 planu programu |
| 01 | jeden język instrukcji dla agentów | D-P6 planu programu **[decyzja]** |
| 02 | wspólny format wyniku ewaluacji, DI Quality jako miejsce wyników | **nowe: AN13** |
| 02 | pierwszy płatny przebieg zestawu `--assist` | qa-platform `docs/plan-scenario-draft.pl.md`, D5 **[decyzja]** (koszt i dane dostępowe właściciela) |
| 02 | przegląd AI i bramka ewaluacji jako wymagane checki | **nowe: AN17** **[serwer]** |
| 03 | centralny dziennik działań agentów | **nowe: AN15** (wcześniej T7 / R3 planu programu) |
| 03 | rola DI Model Gateway | **nowe: AN14**, rozstrzygnięte w DS5 (model wskazuje organizacja) |
| 03 | uprawnienia agentów na poziomie organizacji | **nowe: AN16** (wcześniej T8 / R4 planu programu) |
| 03 | sandbox dla agentów operacyjnych na danych produkcyjnych | T12 planu programu |
| 04 | inwentarz systemów AI z klasą wg Aktu o AI | **nowe: AN15** (wcześniej R1 / R2 planu programu) |
| 04 | polityka danych dla modeli | R2 / G2 planu programu, przy połączeniu z modelem z AN14 |
| 04 | DPIA jako artefakt fazy | P6 / R7 planu programu |
| 04 | bramka `operational-ai` | P3 planu programu (operating model ją dziś wyłącza) |
| 05 | kanał dla ludzi spoza wytwarzania | DI Assistant jako akcja DI Channels: CH4, §3.7 planu programu |
| 05 | Teams obok Slacka | CH5, §3.7 planu programu |
| 05 | podgląd pracy fabryki w suicie | tf `docs/plans/2026-12-01-suite-etap-1.md` |
| 06 | operating model dla wielu osób, zastępca | N1, [`16-operating-model.md`](16-operating-model.md) §12 |
| 06 | polityka „jaka zmiana, jakie bramki” | DV2 część 2 (§3d) |
| 06 | właściciel decyzji AI w operacjach, cykl życia modelu ↔ poziomy autonomii | P2 i T9 planu programu |
| 06 | flaga `ai-feature` z etapami | FL1 planu programu |
| 07 | change failure rate i MTTR | AN2 (G8 rozstrzygnięte, DO7) |
| 07 | koszt i efekt w jednym widoku, punkt odniesienia przed pilotażem | AN3 (później R5 planu programu) |
| 07 | adopcja agentów | G3 / R5 planu programu; z dziennika AN15 (brama nie powstaje, DS5) |
| 07 | zatwierdzanie bez czytania, przegląd przebiegów, pytania niezadane | AN8, AN9, AN10 |
| 07 | metryki modeli w produkcji | R6 planu programu |

Kolejność z oceny na najbliższe 6 tygodni: AN15 (inwentarz i dziennik; zrobione 2026-12-15), AN14 (decyzja zapadła
2026-12-15, DS5; kroki 1–4, DI Channels i `qa --assist` zrobione 2026-12-18), AN3 (zrobione 2026-12-19; CFR z ShipScope),
AN2 (zrobione 2026-12-20; MTTR i incydenty w M8 i M10; G8 rozstrzygnięte 2026-12-19, DO7), AN8 (zrobione 2026-12-21; pieczątki w DV1 i M11, plan
[`plan-an8-zmeczenie-zatwierdzaniem.md`](plan-an8-zmeczenie-zatwierdzaniem.md)), AN9 (zrobione 2026-12-22;
przegląd przebiegów w konsoli, kategorie z naprawą jako PRB fabryki, plan
[`plan-an9-analiza-bledow.md`](plan-an9-analiza-bledow.md)).
Dalej (decyzja właściciela 2026-12-22): pilot z kilkoma firmami z zewnątrz: wielodostępność w każdej aplikacji, dostęp,
środowisko test (§8.1b), landing page, dokumentacja po angielsku i Sprintdeck z wydaniami, plan
[`plan-pilot-uzytkownikow.md`](plan-pilot-uzytkownikow.md).
