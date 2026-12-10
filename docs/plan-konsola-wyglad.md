# Konsola DI Decision w wyglądzie suity — plan

Stan: 2026-12-10, **decyzje 1–7 czekają na właściciela** (rekomendacje niżej). Źródło zakresu:
`docs/plan-budowy-suity.md` §8.1a, krok 3 (DI Decision: konsola decyzji, gdzie człowiek decyduje najczęściej). Wygląd:
„DI Suite Design System” i kanwa „DI Suite — wspólny design v3” (ekrany „DI Decision: ślad zmiany”, „Soft: szczegóły
bramki”, komponenty „menu boczne” i „pasek górny”). Tokeny w `dbqm45/di-contract` `design/` (`dbqm45/di-contract#83`).
Wzór wykonania: Admin Console w di-identity (`docs/plan-admin-console-wyglad.md`, `dbqm45/di-identity#44`–`#49`).

## Co jest dziś

- Konsola to strony HTML z serwera w `src/pdi/console.py` (ok. 2900 linii, w tym logika POST), działająca na dwa sposoby:
  lokalnie (127.0.0.1, token w adresie) i jako usługa za Caddy (`DECIDE_DOMAIN`, logowanie przez suitę, DA4).
- Styl to jeden blok `_STYLE` w `<style>` (niebieski akcent `#2846B5`, `system-ui`), CSP
  `style-src 'self' 'unsafe-inline'`. Skryptu strony nie używają.
- Menu to poziomy pasek dziewięciu pozycji: Now, Discuss, Tablica, Skrzynka, Decyzje, Autonomia, Operating model,
  Przepływ, Drafts. Do tego ślad zmiany `/trace/<CHG>` i strony bramek.
- Język stron jest mieszany: większość po polsku (`lang="pl"`), nowsze strony (Now, Discuss, Drafts, Operating model)
  po angielsku. Design suity i Admin Console są po angielsku.
- Stany to słowa w kolorze (`pill open`, `pill decided`), bez ikony.

## Zasady (z design systemu i §8.1a)

- Ta sama powłoka co w Admin Console: menu boczne 248 px (przestrzeń, nawigacja aplikacji, sekcja Connected, osoba),
  pasek górny w białej karcie ze ścieżką, menu zwijane na telefonie bez skryptu.
- Tokeny z `di-contract` `design/tokens.css`, klasy `dis-*` jak w Admin Console.
- Stan zawsze jako `StatusPill` (ikona i słowo), jeden czarny przycisk na ekran, fiolet tylko dla zaznaczenia i AI.
- Konsola zostaje bez skryptu; CSP zaostrzone do `style-src 'self'`.
- Zasady bezpieczeństwa konsoli (token, sesja suity, Origin/Referer, biała lista plików, escapowanie) się nie zmieniają.
  Zmienia się wygląd i język tekstów; reguły decyzji i trasy zostają.

## Decyzje do przyjęcia

1. **Skąd tokeny i czcionka.** Rekomendacja: jak w di-identity: `tools/design-pin.json` (commit `main` di-contract,
   ten sam co w di-identity) i `tools/sync_design.py` (`--check` w CI, obok `sync_contract.py`), kopia w
   `src/pdi/console_assets/tokens.css`. Inter (OFL) jako własne pliki `woff2` w tym samym katalogu; trafia do wheela i
   obrazu bez zmian w `pyproject.toml`.
2. **Arkusz i zasoby.** Rekomendacja: `/assets/console.css`, `/assets/inter-*.woff2`, `/assets/logo-*.svg` z białej
   listy, z sumą w adresie (`?v=<sha256[:12]>`) i `Cache-Control: immutable`; dostępne bez tokenu i bez sesji (to
   tylko wygląd), w obu trybach. CSP `style-src 'self'; font-src 'self'; img-src 'self'`, bez `'unsafe-inline'`.
3. **Menu aplikacji.** Rekomendacja: grupa główna jak w designie, potem grupa „Team”:
   - **Gate inbox** (dziś Skrzynka, z licznikiem otwartych pozycji), **Problem reports** (dziś karty triażu w Skrzynce,
     wydzielone na własną stronę z licznikiem), **Decision log** (Decyzje), **Change trace** (Tablica i ślad każdej
     zmiany), **Autonomy** (Autonomia);
   - **Team**: Now, Discuss, Drafts, Flow (Przepływ), Operating model.
   Adresy stron zostają (`/inbox`, `/board`, `/trace/<CHG>`…), dochodzi tylko `/problems`.
4. **Język.** Rekomendacja: cała konsola po angielsku (`lang="en"`), jak design i Admin Console; nazwy w menu z
   punktu 3. Osobny krok, bo dotyka większości tekstów i testów. Dokumentacja i komunikaty CLI zostają po polsku.
5. **Przestrzeń, osoba i przełącznik aplikacji.** Rekomendacja:
   - w trybie usługi na górze menu organizacja z `PDI_SUITE_ORGANIZATION`, na dole osoba z sesji i jej rola w DI
     Decision; w trybie lokalnym „Local” i bez osoby (token nie mówi, kto to);
   - przełącznik aplikacji jako link do strony startowej suity („Your apps” w Admin Console) z nowej zmiennej
     `PDI_SUITE_HOME_URL`; bez niej przycisku nie ma. Lista aplikacji z rolami jest w Admin Console, więc konsola jej
     nie powiela;
   - bez wyszukiwania i dzwonka (jak w Admin Console: brak źródła danych i skryptu).
6. **Sekcja Connected.** Rekomendacja: tylko narzędzia, których DI Decision używa sam: dziś GitHub, ze stanem z
   `suite_connections` (connected, expired, error, not connected), w trybie usługi. „Manage ›” prowadzi do Connections
   w Admin Console, gdy jest `PDI_SUITE_HOME_URL`. W trybie lokalnym sekcji nie ma.
7. **Sprawdzenie w przeglądarce.** Rekomendacja: jak w di-identity, ale w Pythonie: `tests/browser/` z Playwright dla
   Pythona i axe-core (plik JS wstrzykiwany przez `page.evaluate`), w osobnej grupie zależności `browser` (nie w `dev`),
   osobne zadanie CI w obrazie `mcr.microsoft.com/playwright/python`. Każda strona na komputerze i telefonie: status,
   zrzut, brak błędu w konsoli, brak przewijania w poziomie, WCAG 2.2 A/AA.

## Kroki

Każdy krok to osobny PR w pdi. Po scaleniu CI buduje obraz `sha-<commit>`, a di-deploy przypina go w `PDI_TAG`
(`env.example/root.env`) i wdraża workflow Deploy.

0. **Ten plan** (`docs/plan-konsola-wyglad.md`).
1. **Tokeny, czcionka, arkusz i powłoka** (decyzje 1, 2, 3, 5): `/assets/`, CSP bez `'unsafe-inline'`, menu boczne z
   dwiema grupami i zwijaniem na telefonie, pasek górny ze ścieżką, strona Problem reports; wszystkie strony na klasach
   `dis-*` (ramki, tabele, pola, przyciski), stany jako `StatusPill`, jeden czarny przycisk na ekran. Testy: każda
   strona ma powłokę, najwyżej jeden przycisk główny, żadnego `style=` ani `<script>`, każdy stan z ikoną i słowem.
2. **Język** (decyzja 4): teksty stron po angielsku, testy na nowe teksty.
3. **Ekrany z designu:** ślad zmiany (nagłówek z kluczem i źródłem, etapy w kartach z ikonami, decyzje zmiany ze
   stanem, panel skutku i autonomii) i bramka (wybór decyzji jako karty, uzasadnienie, dowody, panel planu i budżetu),
   w granicach danych, które pdi już ma; brakujące pola (np. skutek w liczbach) tylko gdy są w stanie zmiany.
4. **Sekcja Connected** (decyzja 6).
5. **Sprawdzenie w przeglądarce** (decyzja 7) i poprawki, które wykaże.

Po każdym kroku `docs/plan-budowy-suity.md` §8.1a odnotowuje postęp.

## Ryzyka

- `console.py` jest duży, a testy (`tests/test_console.py`, `tests/test_console_suite.py`) sprawdzają teksty i
  znaczniki. Krok 1 zmienia znaczniki, krok 2 teksty, więc testy zmieniają się razem z nimi; trasy, statusy i reguły
  decyzji w testach zostają bez zmian.
- Konsola lokalna (`sdlc up`) musi wyglądać tak samo bez internetu: stąd czcionka i arkusz z własnego serwera.
