# Redesign całej suity — plan

Stan: 2026-12-10. **Właściciel przyjął 2026-12-10 decyzje W1–W12 i decyzje aplikacji (D1–D4, R1–R2, C1–C2, DF1,
SD1) według rekomendacji.** Obowiązuje więc to, co każda decyzja podaje jako rekomendację; „inne wyjście” zostaje
jako zapis odrzuconej możliwości. Praca w aplikacjach idzie w kolejności z części 7, każdy krok osobnym PR-em.

Źródło zakresu: `docs/plan-budowy-suity.md` §8.1a. Właściciel zdecydował 2026-12-10:

- cała suita przechodzi na wygląd kanwy „DI Suite — wspólny design v3”, która pokazuje wszystkie aplikacje;
- najpierw jeden plan całej suity (ten dokument), potem osobne PR-y w aplikacjach;
- wspólne komponenty to CSS w `dbqm45/di-contract` `design/`: `components.css` z klasami `dis-*` i znaki aplikacji
  jako SVG, przypinane przez aplikację tak jak `tokens.css`; HTML każda aplikacja pisze sama;
- interfejs każdej aplikacji jest po angielsku; dokumenty projektowe zostają po polsku.

Co już jest: tokeny w `di-contract` `design/` (`dbqm45/di-contract#83`), Admin Console w wyglądzie suity
(`dbqm45/di-identity#43`–`#49`, plan `docs/plan-admin-console-wyglad.md` w di-identity) i, od tego kroku,
`components.css` ze znakami (`dbqm45/di-contract#84`, scalony 2026-12-10). **Kroki 1 i 2 z części 7 są zrobione
2026-12-10:** czcionka i ikony w `design/` (`dbqm45/di-contract#85`), a Admin Console jest pierwszą aplikacją na
wspólnym arkuszu (`dbqm45/di-identity#50`, wydanie 0.1.38). Zamknięty szkic `dbqm45/pdi#298`
(`docs/plan-konsola-wyglad.md`) był materiałem do części o DI Decision; ten plan go zastępuje.

**Stan 2026-12-12: wszystkie kroki z części 7 są zrobione.** Każda aplikacja z interfejsem ma wygląd suity, tylko tryb
jasny i Inter z własnego serwera; sprawdza ją axe-core w CI. Aplikacje na serwerze są wdrożone przez di-deploy (PR-y i
wersje w części 7). Zostały: `configure` na serwerze dla motywu logowania (krok 8), wdrożenie Sprintdecka poza
serwerem suity (`dbqm45/di-deploy` README, „Sprintdeck”). Od 2026-12-13 wszystkie aplikacje przypinają ten sam wygląd
`f3ca912` (część 9, „Rozjazd wersji”).

## 1. Stan aplikacji (2026-12-10, sprawdzony w kodzie)

| Aplikacja | Repo i commit | Interfejs | Język UI | Kolory dziś | CSP stylów | Test w przeglądarce |
| --- | --- | --- | --- | --- | --- | --- |
| DI Admin Console | `di-identity` `2e253e5` (0.1.38) | HTML z serwera (Fastify), bez skryptu | angielski | tokeny i wspólne klasy suity, pin `f4b0306` | `'self'` | Playwright + axe-core, WCAG 2.2 A/AA |
| DI Decision | `pdi` `50ea479` (0.10.0) | HTML z serwera (`http.server`, f-stringi w `src/pdi/console.py`, 3002 linie), bez skryptu | angielski (`lang="en"`, P3) | tokeny i wspólne klasy suity, pin `f4b0306` (P1) | `'self'` (P1) | Playwright + axe-core, WCAG 2.2 A/AA (P2) |
| DI Release (ShipScope) | `evdt-service-shipscope` `a76b624` (0.2.84) | statyczny frontend w zwykłym JavaScripcie (`docs/`), ustawienia w `server/ui/` | angielski (`lang="pl"`, daty `pl-PL`) | zmienne CSS, domyślnie ciemny, jasny niedokończony | `'self' 'unsafe-inline'` + Google Fonts | Playwright, tylko układ |
| DI Release Control (Flags) | `evdt-shipscope-flags` `78c0742` (0.7.8) | React 19, Vite 8, Tailwind 4 | angielski | motyw Tailwind, domyślnie ciemny | `'self'` (nginx) | brak |
| DI Definition | `ci_for_sdlc` `d722b2b` (0.1.85) | React 19, Vite 8, jeden `styles.css` (2079 linii) | angielski | zmienne CSS „graphite”, tylko jasny | `'self' 'unsafe-inline'` | Playwright: axe-core A/AA i 5 zrzutów wzorcowych |
| SprintDeck (poza suitą) | `sprintdeck` `55f30b6` | Next.js 16, Tailwind 4 | angielski | zmienne CSS, ciemny z ustawień systemu, akcent pomarańczowy | `'self' 'unsafe-inline'` | Playwright e2e, bez axe |
| DI Quality | `qa-platform` | tylko CLI i generowany `report.html` | angielski | zmienne w `<style>`, jasny i ciemny | — (plik z dysku) | brak |
| DI Agent Factory | `tf` | terminal; lokalny `dashboard.html` | angielski | zmienne w `<style>`, domyślnie ciemny | — (plik z dysku) | brak |
| DI Knowledge | `knowledge-topology` | React 18, Vite 5, three.js | angielski | zmienne CSS, tylko ciemny | — | brak |
| DI Channels | `di-channels` `3976637` (0.1.14) | brak stron: tylko Slack i JSON | — | — | — | — |
| DI Team, DI Assistant, DI AI Registry | brak repo | — | — | — | — | — |

Poza di-identity żadna aplikacja nie ma dziś kopii `design/` ani pliku przypięcia wyglądu. Pin kontraktu mają pdi
(`tools/contract-pin.json`), DI Definition (`scripts/pdi-contract.json`), qa-platform (`tools/contract-pin.json`)
i ShipScope (kopie schematów w `server/schemas/`, bez skryptu); Flags i SprintDeck kontraktu nie przypinają.

## 2. Mapa: plansza kanwy → aplikacja → ekran

Plansze z `canvas.json` kanwy (wersja `1796925595-e7e7`). Plansze „Archiwum: …” nie obowiązują i nie mają
odpowiednika.

### Fundamenty i powłoka (wspólne)

| Plansza | Co pokazuje | Gdzie to trafia |
| --- | --- | --- |
| Soft: fundamenty i komponenty | kolory, stany, skala tekstu, kontrolki, lista uwagi, karta podsumowania | `tokens.css` i `components.css` w `di-contract` |
| Logotypy aplikacji suity; Wybrane znaki | znak suity i znaki aplikacji | `design/marks/*.svg` w `di-contract` |
| Komponent: menu boczne | przestrzeń, nawigacja aplikacji, Connected, osoba | klasy `dis-sidebar`, `dis-ws`, `dis-snav` w każdej aplikacji |
| Komponent: pasek górny | ścieżka, wyszukiwanie, dzwonek, przełącznik aplikacji | `dis-topbar`, `dis-crumbs`; wyszukiwanie i dzwonek później (reguła 4) |
| Powłoka: przełącznik aplikacji | siatka aplikacji ze znakami i licznikami | `dis-switcher`; dane: decyzja W5 |
| Soft: przełącznik przestrzeni | lista przestrzeni, prośba o dostęp | decyzja W6; pełny przełącznik później |
| Soft: powiadomienia (dzwonek) | wspólna skrzynka z każdej aplikacji | później: brak źródła danych |
| Soft: wyniki wyszukiwania w suicie | ⌘K, wyniki ze wszystkich aplikacji | później: brak źródła danych |

### Ekrany aplikacji

| Plansza | Aplikacja | Ekran w kodzie dziś |
| --- | --- | --- |
| DI Decision: ślad zmiany | DI Decision (pdi) | `/trace/CHG-n` (`_trace_body`) |
| Soft: szczegóły bramki | DI Decision (pdi) | karta bramki w `/inbox` i strona wyniku decyzji; osobnej strony bramki nie ma |
| DI Team: tablica Now | DI Decision (pdi), dopóki DI Team nie ma repo | `/now` (`_now_body`) |
| DI Release (ShipScope): środowiska | DI Release | zakładka Technical view: macierz usługa × środowisko, historia wdrożeń, dryf |
| Soft: kreator, krok 2 z 4 | DI Release | `/start` (pierwsza przestrzeń) i lista Getting started w ustawieniach |
| DI Release Control (ShipScope Flags): flagi | DI Release Control | `/` (`DashboardPage`) |
| DI Definition: historyjka i konflikt źródeł | DI Definition | `#/w/<ws>/item/<key>` |
| SprintDeck: pokój estymacji | SprintDeck | `/r/[slug]` |
| DI Admin Console: ludzie i dostęp | di-identity | People (zrobione, `#44`) |
| DI Admin Console: aplikacje i połączenia (AC2) | di-identity | Applications (zrobione) |
| DI Admin Console: połączone narzędzia | di-identity | Connections (zrobione) |
| Logowanie do suity; Soft: logowanie | di-identity (Keycloak) i strony logowania aplikacji | dziś domyślny motyw Keycloak; ShipScope `/auth/login`, Flags `LoginPage`, DI Definition `LoginScreen`, SprintDeck `/auth/suite/*` |
| Rejestracja: przyjęcie zaproszenia | di-identity | brak strony: zaproszenia e-mailem czekają na SMTP |
| DI Quality: raport przebiegu | DI Quality | `report.html` z `packages/qa_reporting/html.py`; usługi i UI nie ma |
| DI Agent Factory: Now, zadania, raport zadania | DI Agent Factory | brak: tf wysyła zdarzenia `task.*`, widok w suicie nie ma jeszcze gospodarza |
| DI Knowledge: mapa wiedzy | DI Knowledge | `#/universe` w knowledge-topology (poza logowaniem suity) |
| DI Assistant: rozmowa z cytatami | DI Assistant | brak kodu |

Menu każdej aplikacji według planszy „Komponent: menu boczne” i jego pokrycie w kodzie są w części 6.

## 3. Wspólne reguły

Obowiązują w każdej aplikacji i w każdym PR-ze tego planu.

1. **Jeden czarny przycisk na ekran** (`dis-btn--primary`): następna rzecz do zrobienia. Reszta to przyciski zwykłe
   albo `ghost`; działanie niszczące ma czerwony przycisk dopiero na stronie potwierdzenia.
2. **Fiolet tylko dla zaznaczenia i AI**: aktywna zakładka, bieżąca aplikacja w przełączniku, licznik przy pozycji
   menu, obrys fokusu, treść od agenta (`dis-ai`). Niebieski znaczy tylko „w toku”. Awatary w kolorach mają tylko
   ludzie; agent i aplikacja dostają kafelek ze znakiem.
3. **Stan zawsze jako `StatusPill`**: ikona i słowo (`dis-pill`), pięć stanów: `ok`, `progress`, `waiting`,
   `problem`, `neutral`. Sam kolor albo sama kropka nie wystarcza.
4. **Powłoka bez wyszukiwania i powiadomień**, dopóki nie mają źródła danych. Nie pokazujemy martwych kontrolek;
   strzałki wstecz i dalej robi przeglądarka. Pasek górny ma ścieżkę i przełącznik aplikacji.
5. **Tylko tokeny.** Własny arkusz aplikacji używa zmiennych z `tokens.css`; koloru ani rozmiaru spoza tokenów nie
   wpisuje. Klasa potrzebna co najmniej dwóm aplikacjom trafia do `components.css` w `di-contract`, a nie do
   aplikacji. Układ jednego ekranu zostaje w aplikacji pod jej przedrostkiem (jak `ac-` w Admin Console).
6. **Interfejs po angielsku** (`lang="en"`), nazwy z kanwy. Dokumenty projektowe i komunikaty CLI bez zmian.
7. **Nic z obcego serwera**: czcionka, arkusze i znaki idą z serwera aplikacji; CSP bez obcych hostów, a tam, gdzie
   to wykonalne, `style-src 'self'` bez `'unsafe-inline'`.
8. **Redesign nie zmienia reguł aplikacji**: trasy, role, zabezpieczenia i dane zostają. Zmienia się wygląd,
   nazwy w menu i język. Nowy ekran dochodzi tylko tam, gdzie plan mówi to wprost.
9. **Sprawdzenie w przeglądarce w CI** każdej aplikacji z interfejsem: reguły WCAG 2.2 A i AA z axe-core, brak
   przewijania w poziomie na komputerze i telefonie, brak błędu w konsoli (także odmowy CSP), zrzuty jako
   artefakt. Wzór: `browser-test/` w di-identity, zadanie CI w obrazie Playwright.
10. **Kanwa pokazuje układ, tokeny dają wartości.** Kanwa ma miejscami kolory spoza tokenów (np. tekst na pasku
    ostrzeżenia); w kodzie obowiązują tokeny, a brakujący kolor zgłasza się do design systemu, zamiast wpisywać go
    w aplikacji.

## 4. Wspólne klocki w `di-contract` `design/`

Po `dbqm45/di-contract#84`, `#85` (krok 1, scalony 2026-12-10) i poprawce `#86`:

- `tokens.css` (bez zmian) i **`components.css`**: powłoka (`dis-shell`, `dis-sidebar`, `dis-ws`, `dis-snav`,
  `dis-main`, `dis-page`, `dis-topbar`, `dis-crumbs`, `dis-content`, `dis-solo`, menu zwijane na telefonie bez
  skryptu), menu i przełącznik aplikacji (`dis-menu-pop`, `dis-pop`, `dis-switcher`, `dis-swtile`), `dis-mark-tile`,
  `dis-avatar`, `dis-pill`, `dis-tag`, `dis-count`, `dis-btn`, `dis-iconbtn`, `dis-tabs`, pola (`dis-field`,
  `dis-input` …), `dis-frame`, `dis-card`, `dis-stat`, `dis-table`, `dis-attn`, `dis-banner`, `dis-ai`,
  `dis-actions`. Źródłem był `console.css` Admin Console i plansza fundamentów.
- **`components.html`**: wzór znaczników do każdej klasy, bez skryptu i bez `style=`.
- **`marks/`**: 15 znaków SVG (`suite`, `suite-dark` i po jednym na aplikację, nazwa pliku to identyfikator
  klienta: `di-decision`, `di-release` …).
- **`icons/`**: 9 ikon wspólnych klas (`ok`, `progress`, `waiting`, `problem`, `neutral`, `menu`, `chevron`, `grid`,
  `spark`). Aplikacja wstawia je w treść HTML, więc biorą kolor tekstu; ikony własnego menu zostają w aplikacji.
- **`fonts/`**: Inter 4.001 jako czcionka zmienna (grubości 100–900): `inter-latin.woff2`, `inter-latin-ext.woff2`
  i `OFL.txt`, te same pliki co w di-identity 0.1.37. `@font-face` pisze aplikacja; reguły do skopiowania są w
  `design/README.md`.
- `tools/build_components.py` buduje arkusz z `design/components/*.css` i odmawia: selektora spoza `dis-*`,
  wartości spoza tokenów, koloru wpisanego wprost, `url()`/`@import`/`@font-face`, tekstu poniżej WCAG AA na jego
  tle, znaku, który jest czymś więcej niż kształtami w kolorach rodziny, ikony z własnym kolorem, stylem albo
  skryptem oraz pliku czcionki o innym SHA-256 niż zapisany. CI uruchamia go z `--check` i 78 testów.

### Przypięcie w aplikacji

Wszędzie ten sam format co w di-identity: plik **`design-pin.json`** z `{ "repo": "dbqm45/di-contract",
"commit": "<40 znaków>" }`, obok przypięcia kontraktu albo narzędzi repo. Skrypt kopiuje `tokens.css`,
`components.css`, `fonts/` oraz potrzebne `marks/*.svg` i `icons/*.svg` do katalogu aplikacji i ma tryb `check` dla
CI. Pierwszy commit z czcionką i ikonami to scalenie `dbqm45/di-contract#85`
(`339679d80996e9527154db84bfcaa42508d6d96a`), ale **aplikacja przypina co najmniej
`f4b0306271207cc16d9c4ae06064b1612f26c04c`** (scalenie `dbqm45/di-contract#86`). Wcześniejszy arkusz pokazywał
przycisk Menu także na szerokim ekranie: reguła, która go ukrywa, przegrywała z późniejszą `.dis-iconbtn`. Wykrył to
test w przeglądarce Admin Console w kroku 2. Tę wartość ma di-identity od 0.1.38.

| Aplikacja | Plik przypięcia | Skrypt | Kopia w repo |
| --- | --- | --- | --- |
| di-identity | `tools/design-pin.json` (jest) | `tools/sync-design.ts` (`npm run design:sync`, `design:check`) | `src/admin/design/` |
| DI Decision (pdi) | `tools/design-pin.json` | `tools/sync_design.py` (`check`, `sync`), obok `sync_contract.py` | `src/pdi/console_assets/design/` |
| DI Release (ShipScope) | `scripts/design-pin.json` | `scripts/sync-design.js` | `docs/design/` |
| DI Release Control | `scripts/design-pin.json` | `scripts/sync-design.mjs` | `frontend/src/design/` |
| DI Definition | `scripts/design-pin.json` | `scripts/design-pin.mjs`, obok `pdi-contract.mjs` | `packages/web/src/design/` |
| SprintDeck | `scripts/design-pin.json` | `scripts/sync-design.mjs` | `src/design/` |
| DI Quality | `tools/design-pin.json` | `tools/sync_design.py` | `packages/qa_reporting/design/` |

## 5. Decyzje wspólne (przyjęte 2026-12-10 według rekomendacji)

- **W1. Kolejność.** Rekomendacja: (1) di-identity przypina `components.css` i znaki, (2) DI Decision,
  (3) DI Release, (4) DI Release Control, (5) DI Definition, (6) SprintDeck, (7) logowanie suity w Keycloak,
  (8) raport DI Quality; reszta później (część 8). Powód pierwszego kroku: Admin Console ma już test w przeglądarce
  na produkcyjnej aplikacji, więc najtaniej sprawdza wspólny arkusz, zanim oprą się na nim inne. Inne wyjście:
  zacząć od DI Decision i przepiąć di-identity na końcu; wtedy dwie aplikacje mają przez ten czas dwie wersje klas.
- **W2. Tylko tryb jasny.** Tokeny mają jeden motyw (`light`). Rekomendacja: wygląd suity jest jasny; przełączniki
  motywu znikają (ShipScope `theme.js`, Flags `ThemeToggle`), a SprintDeck, raport DI Quality i podgląd tf przestają
  czytać ustawienie systemu. Tryb ciemny wraca dopiero z drugim motywem w eksporcie design systemu. Zamyka to „tryb
  jasny niedokończony” w ShipScope (§8.2). Inne wyjście: dorobić ciemny motyw tokenów przed aplikacjami; opóźnia
  wszystko i podwaja sprawdzanie kontrastu.
- **W3. Czcionka Inter.** Dziś ShipScope i DI Definition ładują Geist z Google Fonts (w DI Definition blokuje to jej
  własne CSP), a di-identity trzyma własne pliki Inter. Rekomendacja: dołożyć `design/fonts/` do `di-contract`
  (Inter `woff2`, zakresy latin i latin-ext, `OFL.txt`; te same pliki co w di-identity) i przypinać je z resztą;
  `@font-face` zostaje w arkuszu aplikacji, bo adres pliku jest jej sprawą. Inne wyjście: każda aplikacja kopiuje
  pliki sama. Zrobione w `dbqm45/di-contract#85`.
- **W4. Ikony.** `dis-pill` wymaga ikony, a kształty pięciu stanów są dziś tylko w `components.html` i w
  di-identity. Rekomendacja: `design/icons/*.svg` w `di-contract` (pięć stanów, menu, strzałka, siatka;
  `stroke="currentColor"`), sprawdzane jak znaki, dołożone razem z czcionką w jednym PR-ze przed krokiem DI
  Decision. Ikony pozycji menu zostają w aplikacjach. Zrobione w `dbqm45/di-contract#85`, z dziewiątą ikoną
  `spark`, bo pokazuje ją wspólna klasa `dis-ai__label`.
- **W5. Przełącznik aplikacji poza Admin Console.** Lista aplikacji z rolami i adresami jest tylko w di-identity.
  Rekomendacja: w pozostałych aplikacjach ikona siatki jest linkiem do strony startowej suity („Your apps”) z
  jednej zmiennej konfiguracji (`…_SUITE_HOME_URL`); bez niej przycisku nie ma, więc aplikacja działa też sama.
  Pełny panel w każdej aplikacji wymaga API „moje aplikacje” w di-identity i jest osobnym, późniejszym krokiem.
  Zrobione 2026-12-11: API w kontrakcie 0.38.0 i di-identity, menu w pdi (sekcja 6.2, „Menu aplikacji”).
- **W6. Przestrzeń na górze menu.** Kanwa pokazuje przestrzeń („EV Platform”) i organizację („CK Global”), ale
  usługa tożsamości zna tylko organizacje. Rekomendacja: każda aplikacja pokazuje to, co ma: ShipScope i DI
  Definition własną przestrzeń i organizację, pdi i Flags samą organizację z konfiguracji. Wspólna przestrzeń
  produktu i jej przełącznik to osobny plan w di-identity.
- **W7. Sekcja Connected.** Rekomendacja: aplikacja pokazuje tylko narzędzia, których sama używa, ze stanem z
  własnych danych, tylko swoim administratorom (jak w di-identity); „Manage ›” prowadzi do Connections w Admin
  Console, gdy jest adres z W5. Logotypy narzędzi jak w di-identity (simple-icons, CC0).
- **W8. Nazwy aplikacji w interfejsie.** Kanwa mówi „DI Release”, „DI Release Control”, „DI Definition”;
  aplikacje przedstawiają się jako „ShipScope”, „ShipScope — Flags”, „Quorum”. Rekomendacja: w menu bocznym nazwa
  z suity i pod nią dotychczasowa nazwa produktu (tak jak na planszy: „DI Release” / „ShipScope”), w tytule karty
  przeglądarki nazwa z suity. SprintDeck zostaje SprintDeckiem.
- **W9. Format dat i liczb.** ShipScope formatuje daty po polsku (`pl-PL`) przy angielskim interfejsie.
  Rekomendacja: w całej suicie `en-GB` („10 Dec 2026, 14:05”, zegar 24-godzinny) i `lang="en"`.
- **W10. Sprawdzenie w przeglądarce według stosu.** Rekomendacja: pdi w Pythonie (`tests/browser/`, Playwright dla
  Pythona i axe-core, osobna grupa zależności i zadanie CI); ShipScope rozszerza `browser-test/` o axe-core; Flags i
  SprintDeck dokładają axe-core do Playwright; DI Definition odnawia zrzuty wzorcowe. W pdi test dochodzi zaraz po
  powłoce, żeby pilnował kolejnych kroków.
- **W11. Znak DI Knowledge.** Znak z kanwy ma własny fiolet `#7a3fe0` (ze znaku Knowledge Topology) obok fioletu
  suity `#5b4fd6`. Rekomendacja: zostawić jak w kanwie; `di-contract` ma to jako nazwany wyjątek. Inne wyjście:
  zamienić na `--violet`.
- **W12. Logowanie i rejestracja z kanwy.** Strona logowania suity to dziś domyślny motyw Keycloak. Rekomendacja:
  własny motyw logowania w di-identity jako osobny krok z własnym planem (wymaga zmiany obrazu lub wolumenu Keycloak
  w di-deploy **[serwer]**); strony logowania aplikacji (ShipScope, Flags, DI Definition, SprintDeck) dostają
  wygląd „Soft: logowanie” w PR-ach tych aplikacji. Rejestracja z zaproszenia czeka na zaproszenia e-mailem (SMTP).

## 6. Plan według aplikacji

Każdy krok to osobny PR w repo aplikacji. Po wydaniu: wersja w `suite.yaml` (`di-contract`), potem tag w di-deploy
(commity i PR-y di-deploy bez adnotacji o AI) i wdrożenie.

### 6.1 DI Admin Console (di-identity)

- **Stos:** TypeScript, Fastify, HTML z serwera bez skryptu; arkusz `src/admin/assets/console.css`.
- **Co się zmienia:** `sync-design.ts` kopiuje też `components.css`, znaki, ikony i czcionkę; własne pliki Inter w
  `src/admin/assets/fonts/` i kształty pięciu stanów w `pages.ts` zastępują przypięte kopie; `console.css` traci
  powtórzone reguły `dis-*` i zostawia `ac-*` oraz `@font-face`; `ac-shell`, `ac-main`, `ac-card`, `ac-content`,
  `ac-menu*`, `ac-conn*` przechodzą na `dis-shell`, `dis-main`, `dis-page`, `dis-content`, `dis-menu*`,
  `dis-snav--tool`; kafelki z inicjałami aplikacji zastępują znaki (`<img>` z `/admin/assets/marks/`).
- **Kroki:** jeden PR (A1). Motyw logowania Keycloak to osobny krok (W12).
- **Ryzyka:** wspólny arkusz różni się drobiazgami od `console.css` (pozycja menu 16 px zamiast 15 px, tło karty
  osoby z tokenu `frame`); wychwyci to `browser-test/` i zrzuty.
- **Zrobione 2026-12-10:** `dbqm45/di-identity#50`, wydanie 0.1.38, pin `f4b0306`. `console.css` ma 94 linie zamiast
  219. Różnice wobec opisu wyżej: znaki są pod `/admin/assets/mark-<identyfikator klienta>.svg`; `design:check`
  zgłasza też plik w kopii, którego pin nie wymienia; ikony mają 20 px; strona poza powłoką ma 560 px szerokości
  (było 520). Sprawdzenie: 148 testów i 27 w Chromium (WCAG 2.2 A i AA, brak przewijania w poziomie, zwijane menu).
- **Zostaje w konsoli:** formularze i tabele na jej własnych regułach (zwykłe `button`, pola, `table`, `.role`,
  `.muted`, `section.app`). Przejście na `dis-field` i `dis-table` zmienia każdą stronę i nie należało do A1.

### 6.2 DI Decision (pdi) z tablicą DI Team

- **Stos:** Python, `http.server`, strony jako f-stringi w `src/pdi/console.py`, bez skryptu. Dwa tryby: lokalny
  (127.0.0.1, token w adresie) i usługa za Caddy z logowaniem przez suitę. 68 testów konsoli sprawdza teksty i
  znaczniki, kolejne w około 24 plikach.
- **Ekrany z kanwy:** ślad zmiany, szczegóły bramki, tablica Now (DI Team).
- **Menu.** Kanwa: Gate inbox, Problem reports, Decision log, Change trace, Autonomy. Dziś: Now, Discuss, Tablica,
  Skrzynka, Decyzje, Autonomia, Operating model, Przepływ, Drafts.
- **Decyzje:**
  - **D1. Menu.** Rekomendacja: grupa główna jak w kanwie: Gate inbox (`/inbox`, z licznikiem), Problem reports
    (nowa strona `/problems`: karty triażu wydzielone ze skrzynki), Decision log (`/decisions`), Change trace
    (`/board` i `/trace/<CHG>`), Autonomy (`/autonomy`); grupa „Team”: Now, Discuss, Drafts, Flow, Operating model.
    Adresy istniejących stron zostają.
  - **D2. Zasoby i CSP.** Rekomendacja: `/assets/` z białej listy (arkusz, czcionka, znaki) z sumą w adresie i
    `Cache-Control: immutable`, dostępne bez tokenu i sesji w obu trybach; CSP `style-src 'self'; font-src 'self';
    img-src 'self'`, bez `'unsafe-inline'` i bez nieużywanego dziś `nonce` skryptu.
  - **D3. Osoba i organizacja.** Rekomendacja: w trybie usługi organizacja z `PDI_SUITE_ORGANIZATION` na górze,
    osoba z sesji i jej rola na dole; w trybie lokalnym „Local” i bez osoby. Przełącznik aplikacji i „Manage ›”
    według W5 (`PDI_SUITE_HOME_URL`), Connected według W7 (dziś sam GitHub, stan z `suite_connections`).
  - **D4. Strona bramki.** Kanwa ma osobny ekran bramki (wybór decyzji jako karty, uzasadnienie, dowody, plan i
    budżet). Rekomendacja: nowa strona `/gate/<id>` tylko do wyświetlenia i wysłania tej samej decyzji co dziś
    z `/inbox`; reguły zapisu (`requireHuman`, Origin/Referer) bez zmian.
- **Kroki:** (P1) pin, `/assets/`, CSP, powłoka z dwiema grupami menu, wszystkie strony na `dis-*`, stany jako
  `dis-pill`, `/problems`; (P2) sprawdzenie w przeglądarce; (P3) język: cała konsola po angielsku; (P4) ekrany z
  kanwy: ślad zmiany, strona bramki, tablica Now, w granicach danych, które pdi już ma; (P5) Connected.
- **Ryzyka:** `console.py` jest duży, a testy sprawdzają teksty i znaczniki: P1 zmienia znaczniki, P3 teksty.
  Konsola lokalna musi wyglądać tak samo bez internetu. Rola `viewer` chowa dziś formularze drugim blokiem
  `<style>`; po zaostrzeniu CSP musi to robić klasa na `<body>`.
- **P1 (2026-12-10, `dbqm45/pdi#302`).** Pin `f4b0306` (`tools/design-pin.json`, `tools/sync_design.py`, krok w CI),
  kopia w `src/pdi/console_assets/design/` (tokeny, `components.css`, Inter, ikony, znak `di-decision`). `/assets/` z
  białej listy: arkusz (tokeny, wspólne klasy, `console.css`), dwa pliki czcionki i znak, każdy ze skrótem treści w
  nazwie i `Cache-Control: immutable`, bez tokenu i sesji. CSP: `default-src 'none'; style-src 'self'; font-src
  'self'; img-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'`; w stronach nie ma `<style>`,
  `style=` ani skryptu. Powłoka `dis-*` z dwiema grupami menu (D1) i licznikami, organizacja i osoba z rolą (D3; w
  trybie lokalnym „Local”), menu składane na telefonie. Strona `/problems` (triaż i zgłoszenia porzucone) wyjęta ze
  skrzynki. Stany jako `dis-pill` (ikona i słowo), klucze i rodzaje jako `dis-tag`, karty `dis-card`, pasy tablic
  jako `dis-frame`, filtry jako `dis-tab`, tabele jako `dis-table` w `dis-scroll`; pola formularzy mają etykiety
  związane z kontrolką. Odpowiedź dla kogoś bez tokenu albo sesji to sama karta (`dis-solo`), bez menu. Adresy, role
  i reguły zapisu bez zmian.
- **P2 (2026-12-11, `dbqm45/pdi#303`).** Sprawdzenie w przeglądarce według zasady 9 i W10: `tests/browser/`
  (Playwright dla Pythona 1.63.0 i axe-core 4.14.1 z pakietu `axe-playwright-python`, grupa zależności `browser`,
  której nie instaluje ani zwykłe `uv sync`, ani obraz) i zadanie `browser` w CI w obrazie Playwright tej samej
  wersji (`tests/test_browser_setup.py` pilnuje zgodności wersji). Prawdziwy serwer konsoli na `127.0.0.1` z danymi
  testów jednostkowych: 12 stron trybu lokalnego i 7 stron trybu suity (decydentka, admin, viewer), karta bez tokenu
  i karta odmowy logowania, każda w szerokości 1360 i 390 px; do tego menu składane na telefonie (klik i
  klawiatura), czcionka Inter spod `/assets/`, formularze decyzji schowane dla roli viewer i decyzja wysłana
  formularzem ze strony przy obowiązującym CSP. Zrzuty są artefaktem zadania. Pierwszy przebieg znalazł jedną
  usterkę: blok `<pre>` na stronie szkicu przewijał się w bok bez dostępu z klawiatury; każdy `<pre>` dostaje teraz
  `tabindex="0"`.
- **P3 (2026-12-11, `dbqm45/pdi#304`).** Cała konsola po angielsku, `lang="en"` (zasada 6): tytuły, nagłówki,
  etykiety pól, przyciski, stany, puste listy, tabele strony Flow i strony odmowy, które widzi przeglądarka.
  Nazwy: Gate inbox, Problem reports (Reports to triage, Stale reports), Decision log, Change trace (pasy „Design
  and build”, „Review and release”, „Deploy, observe, improve”), Autonomy, Flow; P4 zrówna je z kanwą tam, gdzie
  ekran z kanwy nazywa coś inaczej. Po polsku zostają z rozmysłem: komunikaty startu i CLI (`pdi-console`, `sdlc`),
  komunikaty modułów domeny, które konsola tylko pokazuje, a które czytają też MCP, CLI i powiadomienia (odmowy
  rejestru i skrzynki, powody zgłoszeń porzuconych, wiersz właściciela usługi z katalogu, sygnały przepływu,
  streszczenia pozycji typu „Prośba o bramkę B2”), oraz dane z rejestru. Formularz zgłoszenia problemu
  (`src/pdi/form.py`, odbiornik) nie jest częścią konsoli i zostaje bez zmian. Daty zostają w zapisie ISO (W9 nie
  jest tu stosowane: konsola nie formatuje dat). Instrukcja użytkownika, README i podpowiedzi MCP nazywają
  elementy interfejsu nowymi nazwami. Przy okazji poprawka P2: przeglądarka testów żyła całą sesję pytest i przy
  zainstalowanej grupie `browser` pełne `uv run pytest` psuło testy asynchroniczne (CI tego nie widziało, bo ma
  osobne zadania); teraz żyje jeden moduł (`br05`). Zrzut strony ma jedną ponowną próbę: Chromium bez okna raz
  w CI odmówił zrzutu („Unable to capture screenshot”), choć strona przeszła wszystkie sprawdzenia.
- **P4 (2026-12-11, `dbqm45/pdi#305`).** Trzy ekrany z kanwy, w granicach danych, które pdi już ma.
  - **Strona bramki** (D4, kanwa „SoftGate”): nowe `GET /gate/<id>` dla jednej pozycji skrzynki. Okruszki, tytuł
    „Gate B2 · …”, **Cancel** i jedyny czarny przycisk **Record decision**; wybór decyzji jako karty (radio, wybrana
    na fiolet: to wybór), pytania z prośby, **Decision statement**, **Rationale**, pola **Decides** (z operating
    modelu) i **Due** (termin z OM1 jako StatusPill), **Evidence** (ryzyko, przypięcie artefaktu, właściciele
    usług, testy, wybór planu, pliki zmiany), pytanie do zespołu i eskalacja; z boku karty „Request” i „Agent cost
    so far”. Formularz wysyła to samo co karta w skrzynce (`POST /inbox/<id>/decide`, `requireHuman`, token albo
    sesja, Origin/Referer, `loaded_at`): żadna trasa zapisu, rola ani reguła się nie zmieniła. Żadna karta nie jest
    zaznaczona z góry (kanwa zaznacza „Approve plan”): decyzja ma być czyimś wyborem, nie domyślnym kliknięciem;
    gdy możliwy jest jeden wynik (PR do przeglądu), jest zaznaczony. Viewer czyta stronę; przycisk i formularz
    chowa klasa na `<body>`, a zapis odrzuca serwer (403). Pozycja zamknięta pokazuje wynik i numer decyzji.
    `GET /inbox/<id>` przekierowuje (302) na stronę bramki: ten adres jest w powiadomieniach i w `source.url`
    zapisanych decyzji, a dotąd nie miał strony. Tytuł karty w skrzynce, „waiting for you” na karcie zmiany
    i przycisk **Decide** na tablicy Now prowadzą na stronę bramki. Karta w skrzynce zachowuje swój formularz.
  - **Ślad zmiany** (kanwa „AppDecision”): nagłówek z linią „CHG-n · from PRB-n · status”, ramka **Trace** z drogą
    zmiany jako kroki ze stanem („N of M steps done”: zgłoszenie, bramki, budowa, wydanie, środowiska, ocena
    skutku), ramka **Decisions on this change** (DEC, treść, rodzaj, data, StatusPill), tabela cięć i PR-ów, dalej
    pliki, właściciele, testy, pętla PR i panel postępu jak dotąd. Gdy zmiana ma otwartą pozycję skrzynki, czarny
    przycisk „Decide gate B2” prowadzi na stronę bramki; bez niej strona nie ma czarnego przycisku.
  - **Tablica Now** (kanwa „AppTeam”): pod tytułem zdanie „N agents running · M waiting for a decision · K in
    review”, filtr osób jako zakładki, kolumny z kropką stanu i liczbą kart; karta przebiegu: klucz (TSK · CHG),
    faza i agent, awatar z „Started by … · N min ago”, ramka z tym, co agent robi teraz (fioletowa kropka: AI),
    koszt i świeżość, w przeglądzie wiersze „Pull request / AI review / Change risk / Human review”; karta sprawy
    do decyzji z bursztynową ramką, postępem konsultacji „With team · a/b” jako segmenty, „Decides: …”
    z operating modelu i przyciskiem **Decide**. Tablica tylko czyta: nie ma na niej czarnego przycisku.
  - Etykieta pola „Why” to teraz **Rationale** (skrzynka, Discuss, triaż), jak na kanwie.
  - **Pominięte, bo pdi nie ma tych danych albo tej funkcji** (nie udajemy ich): przełącznik „Post to Slack”
    i „Internal notes” na stronie bramki, „Plan overview” z tygodniami i liczbą cięć, „Export as MADR”, „Effect
    since release” i „Autonomy for this decision type” na śladzie zmiany, „agents spent today”, filtry „Started by
    me” i „Agents only” oraz przyciski „Open” na tablicy Now. Koszt zostaje w zapisie „1.20 USD” (kanwa: „$1.20”).
  - Testy: strona bramki (formularz, wyniki per rodzaj pozycji, jeden główny przycisk, pozycja zamknięta, 404,
    przekierowanie, tryb suity i viewer), ślad i Now; w przeglądarce (P2) strona bramki lokalnie i w suicie dla
    decydenta i viewera, decyzja podjęta kartą i przyciskiem spoza formularza przy obowiązującym CSP.
- **Zostaje po P4.** Przełącznik aplikacji i Connected: P5. Lista skrzynki i strony Problem reports nie mają
  czarnego przycisku (kilka równorzędnych decyzji na karcie); główny przycisk jest na stronie bramki.
- **P5 (2026-12-11, `dbqm45/pdi#306`).** Przełącznik aplikacji (W5) i Connected (W7), tylko w trybie suity.
  - Nowa, opcjonalna zmienna `PDI_SUITE_HOME_URL`: adres strony startowej suity w Admin Console (np.
    `https://identity.example.com/admin`). Tylko https (http na localhost), bez danych logowania, zapytania
    i fragmentu; zły adres zatrzymuje start. Bez zmiennej konsola działa sama.
  - Pasek górny: ikona siatki (`dis-iconbtn`, „DI Suite applications”) jako link do tego adresu, dla każdej roli.
    Pełna siatka aplikacji z licznikami wymaga API „moje aplikacje” w di-identity (W5) i zostaje na później.
  - Menu: sekcja **Connected** pod grupą Team, tylko dla admina: GitHub z logo i stanem liczonym tą samą funkcją,
    z której odbiornik odpowiada Admin Console (`suite_connections.github_connection`): **Connected**,
    **Attention** (`expired`, `error`; stałe zdanie modułu w podpowiedzi) albo **Connect**. Wiersz i „Manage ›”
    prowadzą do `<adres>/o/<organizacja>/connections` (kotwica `#tool-github`): jedna zmienna na oba linki, więc
    pdi zakłada ścieżkę Connections w Admin Console (test ją pilnuje). Bez adresu wiersz jest tekstem („Not
    connected” zamiast „Connect”). Token, nazwa repozytorium i treść błędu nie trafiają do strony.
  - Logo GitHuba to własny plik konsoli (`src/pdi/console_assets/logos/`, simple-icons, CC0, ten sam co
    w di-identity), podawany spod `/assets/`. Gdy logotypów będzie potrzebować druga aplikacja, przenieść je do
    `design/` w di-contract.
  - W trybie lokalnym nie ma ani przełącznika, ani sekcji, nawet z ustawioną zmienną: nie ma tam suity ani tokenu.
  - Wdrożenie: `PDI_SUITE_HOME_URL` w `deploy/compose.env.example`; w di-deploy ustawia ją `compose.yaml`
    kontenera `pdi-console` z `ID_DOMAIN` (jak `PDI_SUITE_ISSUER`), razem z nowym `PDI_TAG`, więc na serwerze nie
    trzeba nic wpisywać ręcznie.
- **Po P5 krok 3 (DI Decision) jest zamknięty.** Zostaje poza planem: pełny przełącznik aplikacji i przestrzeni
  (po zmianach w di-identity, W5 i W6).
- **Menu aplikacji (2026-12-11, dalszy ciąg W5).** Siatka w każdej aplikacji otwiera menu zamiast prowadzić do
  Admin Console. Trzy kroki:
  1. Kontrakt 0.38.0 (`dbqm45/di-contract#88`): `applications.schema.json`, odpowiedź usługi tożsamości na
     `GET /api/suite/applications?organization=<alias>&sub=<id osoby>`: aplikacje włączone w organizacji w kolejności
     suity, każda z `app`, `name`, `url` (albo `null`) i `access`; bez e-maila i ról.
  2. di-identity (`dbqm45/di-identity#51`, wydanie 0.1.39): trasa z tokenem konta usługowego z rolą
     `di-identity:applications-reader` (nadaje ją `configure` DI Decision, DI Release, DI Definition i DI Release
     Control; usługa przyjmuje ich tokeny przez `OIDC_SERVICE_CLIENTS`). Adres strony aplikacji z nowej zmiennej
     `PAGE_URL_<KLIENT>` (dla DI Decision konsola, bo `APP_URL_DI_DECISION` to odbiornik pdi), inaczej z `APP_URL_…`.
  3. pdi (ten krok): `pdi.suite_apps` pobiera listę tokenem konta usługowego konsoli (client credentials klienta
     `di-decision`; Keycloak dopisuje `di-identity` do `aud`, bo konto ma rolę tego klienta), sprawdza ją schematem
     kontraktu i organizacją, pamięta 5 minut (porażkę minutę), limit czasu 3 s. Adres listy to host
     `PDI_SUITE_HOME_URL` (API i Admin Console są pod jednym hostem), więc nie ma nowej zmiennej. Menu to `<details>`
     (`dis-menu-pop`, `dis-switcher`, `dis-swtile`), bez skryptu: „Your apps” z rolą i adresem (DI Decision jako
     bieżąca, `aria-current`), „More in the suite” przygaszone z „No access” albo „No page here”. Znaki aplikacji
     z przypiętej kopii `design/marks/` (`tools/sync_design.py`, `MARKS`), aplikacja bez znaku ma inicjały. Bez
     listy siatka zostaje linkiem jak w P5. Kontrakt przypięty na 0.38.0.
  - Wdrożenie: nowe `DI_IDENTITY_TAG` i `PDI_TAG` w di-deploy, `OIDC_SERVICE_CLIENTS` i `PAGE_URL_DI_DECISION`
    usługi tożsamości w `compose.yaml`, potem raz `configure` na serwerze (nowa rola kont usługowych).
  - Pozostałe aplikacje (DI Release, DI Definition, DI Release Control) dostają menu w swoich repozytoriach, gdy
    przejdą na wspólny wygląd (sekcje 6.3–6.5).

### 6.3 DI Release (ShipScope)

- **Stos:** frontend bez bundlera (`docs/app-*.js`, znaczniki z szablonu `html`), `docs/style.css` (752 linie),
  ustawienia w `server/ui/`; działa też z dysku (`file://`) na danych przykładowych.
- **Ekrany z kanwy:** środowiska; kreator (`/start`, Getting started); logowanie.
- **Menu.** Kanwa: Release status, Environments, Deployment history, Release plan, Flow metrics. Dziś zakładki:
  Product view, Technical view, Delivery summary, Release plan, Insights; ustawienia mają własne menu boczne.
- **Decyzje:**
  - **R1. Menu.** Rekomendacja: Release status = Product view; Environments = Technical view (macierz, dryf,
    flagi); Deployment history = oś wdrożeń wydzielona z Technical view; Release plan bez zmian (tylko z warstwą
    pdi); Flow metrics = Insights (tylko gdy włączone); szósta pozycja Delivery summary, bo kanwa ma ją tylko jako
    przycisk na ekranie środowisk, a dziś jest zakładką. Ustawienia jako grupa „Workspace” w tym samym menu.
  - **R2. `'unsafe-inline'` w stylach.** Rekomendacja: obce hosty czcionek znikają od razu; `'unsafe-inline'`
    znika osobnym krokiem, po przeniesieniu atrybutów `style=` z generowanych znaczników do klas (wysokości wierszy
    ustawiane ze skryptu przez CSSOM zostają dozwolone).
- **Kroki:** (S1) pin w `docs/design/` (także na białej liście plików i pod `file://`), Inter, paleta z tokenów,
  tylko jasny, bez Google Fonts; (S2) powłoka dla pulpitu i ustawień, `StatusPill` z ikoną, daty według W9;
  (S3) ekran środowisk, kreator i logowanie według kanwy; (S4) axe-core w `browser-test/` i krok R2.
- **Ryzyka:** macierz wyrównuje wiersze skryptem i ma test układu: nowe odstępy zmieniają wysokości. Testy
  frontendu sprawdzają wygenerowane znaczniki. Tryb `file://` nie może niczego pobierać. `render.yaml` i
  `Dockerfile` muszą podawać nowe pliki. ShipScope działa też poza suitą, więc powłoka nie może wymagać adresu suity.

### 6.4 DI Release Control (ShipScope Flags)

- **Stos:** React 19, Vite 8, Tailwind 4 (motyw w `frontend/src/index.css`), własne komponenty; CSP już ścisłe.
- **Ekran z kanwy:** flagi.
- **Menu.** Kanwa: Flags, Services, Rules, Audit log, Notifications. Dziś: Flags, Services, Audit log, Settings
  (kandydaci do usunięcia i powiadomienia o zmianach na PROD na jednej stronie).
- **Decyzje:**
  - **C1. Tailwind.** Rekomendacja: zostaje jako narzędzie układu; jego motyw (`@theme`) wskazuje na tokeny, stare
    kolory (`ink-*`, `mist-*`, `signal-*`) znikają, a powłoka, stany i przyciski idą z `components.css`, ładowanego
    w warstwie przed narzędziami Tailwind. Inne wyjście: usunąć Tailwind; to przepisanie każdego komponentu.
  - **C2. Menu.** Rekomendacja: w pierwszym kroku Flags, Services, Audit log, Settings pod dotychczasowymi
    adresami; podział Settings na Rules i Notifications jak w kanwie osobnym PR-em, bo zmienia trasy.
- **Kroki:** (F1) pierwszy pin wyglądu w tym repo, motyw z tokenów, Inter, tylko jasny; (F2) powłoka (menu boczne
  zamiast `TopBar` i `NavTabs`), `Badge` jako `StatusPill` z ikoną; (F3) ekran flag według kanwy, Playwright z
  axe-core w CI; (F4) podział Settings (C2).
- **Ryzyka:** role sprawdzane w interfejsie muszą zostać zgodne z serwerem. Tryb demo (bez API) też dostaje
  powłokę. Arkusz spoza warstw CSS wygrywa z narzędziami Tailwind 4, stąd warstwa w C1. Testy komponentów
  (Vitest) sprawdzają klasy.

### 6.5 DI Definition (ci_for_sdlc)

- **Stos:** React 19, Vite 8, jeden `packages/web/src/styles.css` (2079 linii, paleta „graphite”), trasy w `#`.
- **Ekran z kanwy:** historyjka i konflikt źródeł.
- **Menu.** Kanwa: Readiness, Findings, Questions, Sources, Criteria and tests. Dziś: Project health, Backlog,
  Decisions, Drift, Impact analysis; dla administratora Settings i Audit log.
- **Decyzje:**
  - **DF1. Menu.** Kanwa opisuje menu z perspektywy jednej historyjki, aplikacja z perspektywy projektu.
    Rekomendacja: w redesignie zostaje dzisiejsza struktura i nazwy; zmiana struktury menu to decyzja produktowa
    poza tym planem. Ekran historyjki dostaje układ z kanwy.
- **Kroki:** (Q1) pin, tokeny zamiast „graphite”, Inter z własnego serwera zamiast zablokowanego importu z
  Google; (Q2) powłoka (szyna boczna → `dis-sidebar`, „Quorum” → nazwy według W8), stany z ikoną; (Q3) ekran
  historyjki według kanwy; nowe zrzuty wzorcowe.
- **Ryzyka:** największy arkusz w suicie, więc Q1 jest duży i najlepiej dzielić go po ekranach. Pięć zrzutów
  wzorcowych i migawki `aria` zmienią się w każdym kroku. Beta ma publiczne strony (`/beta`), które też zmieniają
  wygląd.

### 6.6 SprintDeck (poza suitą, ten sam wygląd)

- **Stos:** Next.js 16 (App Router), Tailwind 4, własne komponenty w `src/components/ui/`, Geist przez `next/font`.
- **Ekran z kanwy:** pokój estymacji. Menu z kanwy (Rooms, Estimation, Risk deck, History, Settings) w większości
  nie ma dziś stron.
- **Decyzje:**
  - **SD1. Menu i strona główna.** Rekomendacja: powłoka tylko z miejscami, które istnieją (pokój, Simulator), bez
    martwych pozycji; publiczna strona główna zostaje w dzisiejszym układzie, ale na tokenach. Akcent pomarańczowy
    znika z interfejsu i zostaje w znaku.
- **Kroki:** (K1) pin, motyw Tailwind z tokenów, Inter, tylko jasny; (K2) pokój według kanwy, `Badge` z ikoną,
  axe-core w e2e.
- **Ryzyka:** CSP dopuszcza `'unsafe-inline'` ze względu na Next.js i Turnstile; redesign tego nie zmienia.

### 6.7 DI Quality (qa-platform)

- **Dziś:** tylko `report.html`, samodzielny plik otwierany z dysku. Usługa i interfejs są w backlogu po MVP.
- **Co się zmienia:** raport wkleja przypięte `tokens.css` i `components.css` do `<style>` przy generowaniu (plik
  musi zostać samodzielny), stany scenariuszy jako `dis-pill` z ikoną, układ z planszy „raport przebiegu” w
  granicach danych raportu. Jeden PR, po aplikacjach z powłoką.

### 6.8 Aplikacje bez własnych stron

- **DI Channels:** brak stron. Wiadomości w Slacku nie zmieniają się w tym planie; znak `di-channels` jest tylko w
  przełączniku aplikacji.

## 7. Kolejność PR-ów (rekomendacja W1)

| Nr | Repo | PR | Zależy od |
| --- | --- | --- | --- |
| 0 | pdi, di-contract | ten plan; `components.css` i znaki (`dbqm45/di-contract#84`) | — |
| 1 | di-contract | czcionka i ikony w `design/` (W3, W4): **zrobione**, `dbqm45/di-contract#85` | decyzje W3, W4 |
| 2 | di-identity | A1: pin `components.css`, znaków, ikon i czcionki: **zrobione**, `dbqm45/di-identity#50` (0.1.38), z poprawką arkusza `dbqm45/di-contract#86` | 0, 1 |
| 3 | pdi | P1–P5: **zrobione**; P1: `dbqm45/pdi#302`, P2: `dbqm45/pdi#303`, P3: `dbqm45/pdi#304`, P4: `dbqm45/pdi#305`, P5: `dbqm45/pdi#306` (menu aplikacji z siatki: `dbqm45/pdi#307`) | 2 (sprawdzony arkusz), D1–D4 |
| 4 | evdt-service-shipscope | S1–S4: **zrobione**; S1: `#157`, S2: `#158`, S3: `#159`–`#161`, S4: `#162`, `#164`; wdrożone 0.2.88–0.2.91 (`dbqm45/di-deploy#37`–`#40`) | W2, W8, W9, R1, R2 |
| 5 | evdt-shipscope-flags | F1–F4: **zrobione**; F1: `#15`, F2: `#16`, F3: `#17`, F4: `#19`; wdrożone 0.7.10–0.7.13 (`dbqm45/di-deploy#41`, `#43`–`#45`) | W2, C1, C2 |
| 6 | ci_for_sdlc | Q1–Q4: **zrobione**; Q1: `#177`, Q2: `#178`, Q3: `#179`, Q4 (CSP stylów `'self'`): `#180`; wdrożone 0.1.87–0.1.90 (`dbqm45/di-deploy#46`–`#49`) | W8, DF1 |
| 7 | sprintdeck | K1–K2: **zrobione**; K1: `#24`, K2: `#25`; Sprintdeck nie działa na serwerze suity: jak go dołączyć, opisuje `dbqm45/di-deploy#51` | W2, SD1 |
| 8 | di-identity, di-deploy | motyw logowania Keycloak (własny plan): **zrobione**, `dbqm45/di-identity#52` (0.1.40, obraz `di-identity-keycloak`), wdrożone `dbqm45/di-deploy#50`; na serwerze zostaje `configure` | W12 **[serwer]** |
| 9 | qa-platform | raport: **zrobione**, `dbqm45/qa-platform#6` (0.2.0), `suite.yaml`: `dbqm45/di-contract#111`; CLI, bez wdrożenia na serwer | — |

Kroki 4–7 nie zależą od siebie i mogą iść równolegle: krok 2 potwierdził wspólny arkusz 2026-12-10. Każda zmiana w
`components.css` po kroku 2 idzie najpierw do `di-contract`, a aplikacje podnoszą pin.

## 8. Później (poza tym planem)

- **DI Team** jako osobna aplikacja: dziś ekran `/now` w konsoli DI Decision (krok P4); własne repo po decyzji
  G6/P1 z planu budowy suity.
- **DI Agent Factory w suicie** (plansze Now, zadania, raport zadania): tf wysyła już zdarzenia, ale widok nie ma
  gospodarza ani API (plan w tf: `docs/plans/2026-12-01-suite-etap-1.md`, kroki S4–S7). Lokalny `dashboard.html`
  w tf przechodzi na tokeny przy tej okazji.
- **DI Knowledge:** knowledge-topology nie loguje przez suitę i nie przypina kontraktu; redesign po dołączeniu do
  suity.
- **DI Assistant, DI AI Registry:** brak kodu; mają znak i miejsce w przełączniku jako niedostępne.
- **Wyszukiwanie w suicie (⌘K) i powiadomienia (dzwonek):** po wskazaniu źródła danych; osobne plany.
- **Przełącznik przestrzeni i pełny przełącznik aplikacji w każdej aplikacji:** po zmianach w di-identity (W5, W6).
- **Publiczna strona suity** pod adresem głównym: projektuje właściciel (§8.1a).

## 9. Ryzyka wspólne

- **Dwa źródła klas `dis-*`.** Design system ma własny `bundle.css`, którego nie ma w żadnym repo. Od tego kroku
  źródłem dla aplikacji jest `components.css` w `di-contract`; zmiana w design systemie wymaga PR-a tam.
- **Testy oparte na znacznikach i tekstach** są w każdej aplikacji; redesign zmienia je razem z kodem. Trasy,
  statusy i reguły w testach zostają.
- **Kontrast poza tekstem.** `build_components.py` sprawdza tekst na tle; obramowania pól i ikony (WCAG 1.4.11)
  sprawdza dopiero axe-core w aplikacji. Obramowanie pola z tokenu `line` na białym tle jest bardzo jasne; jeśli
  axe-core albo przegląd to wykaże, poprawka należy do tokenów.
- **Rozjazd wersji wyglądu między aplikacjami** w trakcie wdrażania: każda przypina commit, więc przez kilka
  tygodni aplikacje będą miały różne wersje. `suite.yaml` nie zna dziś pinu wyglądu; można go tam dopisać, gdy
  przypnie druga aplikacja. **2026-12-12:** Admin Console, DI Decision i DI Release przypinają `f4b0306`, DI Release
  Control, DI Definition, Sprintdeck i DI Quality nowszy `f3ca912` (`dbqm45/di-contract#100`: pozycje menu bocznego
  nie kurczą się w niskim oknie). Pierwsze trzy mają menu boczne, więc ta poprawka ich dotyczy; podniesienie pinu to
  jeden PR w każdej z nich i wdrożenie. **Zrobione 2026-12-13:** `dbqm45/di-identity#53` (0.1.41, także motyw
  logowania Keycloak), `dbqm45/pdi#314` (obraz `sha-7215d21`), `dbqm45/evdt-service-shipscope#166` (0.2.92);
  `suite.yaml` w `dbqm45/di-contract#112`, wdrożenie `dbqm45/di-deploy#52` (test dymny bez błędów). Wszystkie
  aplikacje mają teraz pin `f3ca912`.
- **Zakres.** Kanwa pokazuje też funkcje, których nie ma (liczniki w przełączniku, prośba o dostęp, skutek w
  liczbach na śladzie zmiany). Reguła 8: redesign nie dodaje funkcji; pole bez danych nie jest rysowane.

## 10. Przy okazji (osobne, drobne poprawki)

- `suite.yaml` w `di-contract` podawał di-identity 0.1.31 przy wdrożonym 0.1.37. Zapis 0.1.38 jest w
  `dbqm45/di-contract#87`, a tag do wdrożenia w `dbqm45/di-deploy#27`.
- `docs/index.html` w ShipScope ma `lang="pl"` przy angielskim interfejsie (wejdzie w S2).
- Opis modułu `src/pdi/console.py` mówił o statycznym pliku JS z `nonce`, którego konsola nie ma: poprawione w P1
  (`dbqm45/pdi#302`).
- W DI Definition produkcyjne CSP blokuje import czcionki z Google, więc aplikacja pokazuje dziś czcionkę zastępczą
  (zniknie w Q1).
