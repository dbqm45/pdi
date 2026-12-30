# AN12: ustalenia i odrzucone decyzje z komentarzy w DI Definition: plan

Stan: decyzje 1–7 przyjęte 2026-12-30 z rekomendacjami; kroki 1–7 zrobione 2026-12-30 (PR-y w wierszu AN12
[`plan-budowy-suity.md`](plan-budowy-suity.md)). Źródło: wiersz AN12 w
[`plan-budowy-suity.md`](plan-budowy-suity.md) („najpierw deterministyczny filtr szumu (boty, „+1”, zmiany statusu),
potem model; każde ustalenie, kryterium i odrzucona decyzja ze źródłem (komentarz, autor, data); osobna lista
odrzuconych decyzji i non-goals; przekazanie do tf przez kontrakt, intake fabryki bierze je stamtąd”) i punkt 10
planu tf `docs/plans/2026-12-11-przeglad-skilli-i-reprodukcja-bledu.md`. Zależność „po D5” jest spełniona (D5
zrobione, ci_for_sdlc #149).

## Po co

W komentarzach zgłoszenia ludzie zapisują rozstrzygnięcia: „odrzuciliśmy wariant z eksportem CSV”, „tego w tej
wersji nie robimy”, „limit to 50, nie 100”. Kryteria i opis o nich nie wiedzą. Agent, który czyta tylko tytuł, opis
i kryteria, może zbudować wariant już odrzucony. Fabryka ma to częściowo rozwiązane lokalnie (niżej), ale tylko gdy
człowiek uruchomi `--comments` w sesji, a DI Definition, która ocenia gotowość historyjki, w ogóle tych komentarzy nie
widzi.

## Co jest dziś (sprawdzone 2026-12-30 na `main`)

- **tf** (punkt 10 planu tf, zrobione 2026-12-11): `intake.py comments <KEY>` (opcja `/tf-task <KEY> --comments`,
  domyślnie wyłączona) pobiera komentarze z GitHuba albo Jiry jednym GET-em, odsiewa szum regułami bez modelu (boty,
  same potwierdzenia, zmiany statusu, cytaty, podpisy; najwyżej 50 komentarzy po 2000 znaków) i zapisuje resztę jako
  dane w `comments.md` (`### Comment #N · <autor> · <data>`, N to miejsce u źródła). Model proponuje z nich pozycje do
  „Out of scope” i nowej sekcji „Rejected” w `spec.md` ze znacznikiem `[comment #N, <autor>, <data>: "<cytat>"]`;
  `spec_check.py` sprawdza znacznik względem `comments.md` (SPEC-011) i nie wpuszcza kryterium AC z komentarza
  (SPEC-010); Checkpoint pokazuje je człowiekowi przy bramce planu. tf nie czyta niczego z DI Definition.
- **DI Definition** (`dbqm45/ci_for_sdlc`): synchronizacja z Jirą (`packages/core/src/connectors/atlassian.ts`,
  `fetchJira`) bierze pola `summary`, `description`, kryteria, punkty, linie wydania, flagi i linki; komentarzy nie
  czyta. Ocena gotowości (`checkTask`) może pytać model przez gateway organizacji (AN14). Na zewnątrz wychodzą:
  zdarzenia do pdi (`decision.recorded`, D5), kryteria dla DI Quality (`GET /api/suite/criteria`, konto usługowe
  z rolą `items-reader`) i serwer MCP `ci-sdlc` (`get_item_readiness` i inne, tylko odczyt).
- **Kontrakt** (0.45.0): `story.schema.json` ma `scenarios` (kryteria), `source` i `links`; nie ma miejsca na
  ustalenia, odrzucone warianty ani na źródło kryterium.
- **DI Identity**: klient `di-agent-factory-cli` (`tf login`) ma odbiorców `di-decision` i, od AN16, `di-identity`.
  DI Definition nie przyjmuje tokenów tego klienta.

## Decyzje (przyjęte 2026-12-30)

Przy każdej rekomendacja pierwsza; w nawiasie, jak trudno ją cofnąć (`local`, `broad`, `one_way`).

1. **Gdzie czytać i odsiewać komentarze.**
   - **Zalecane:** w DI Definition, przy synchronizacji z Jirą (`/rest/api/3/issue/<KEY>/comment`), tym samym filtrem
     co tf: te same reguły i limity, zestaw przykładów szumu w di-contract (`contract/fixtures/comment-noise/`),
     który testują oba repozytoria, żeby filtry się nie rozjechały. Ustalenia widzi wtedy także ocena gotowości i człowiek na
     ekranie historyjki, nie tylko sesja agenta (`broad`).
   - Inaczej: zostawić tylko tf (`--comments`); DI Definition nic nie zmienia, a wiersz AN12 zamknąć jako zrobiony
     w fabryce.
2. **Kto wyciąga ustalenia.**
   - **Zalecane:** model przez gateway organizacji (AN14), dopiero na komentarzach po filtrze, z treścią oznaczoną jako
     dane (AN5). Każda pozycja ma rodzaj (`rejected` — odrzucony wariant, `non_goal` — czego nie robimy, `decision` —
     ustalenie, które zmienia sposób wykonania), tekst i źródło (`comment #N`, autor, data, cytat). Cytat sprawdza kod:
     musi być dosłownie w tym komentarzu po filtrze, inaczej pozycja przepada (jak SPEC-011). Bez połączenia z modelem
     DI Definition pokazuje tylko komentarze po filtrze (`broad`).
   - Inaczej: bez modelu; człowiek sam zaznacza na ekranie komentarz jako ustalenie.
3. **Kto zatwierdza.**
   - **Zalecane:** pozycje z modelu są propozycjami (`proposed`) w sekcji **From comments** ekranu historyjki;
     człowiek z rolą `editor` przyjmuje albo skreśla każdą. Na zewnątrz (kontrakt, tf) wychodzą tylko przyjęte.
     Kryterium AC z komentarza nie powstaje nigdy samo: przyjęte `decision`, które zmienia kryterium, staje się pytaniem
     w ocenie gotowości (`local`).
   - Inaczej: wychodzą też propozycje ze stanem `proposed`, a decyduje dopiero człowiek w Checkpoincie tf.
4. **Kontrakt.**
   - **Zalecane:** di-contract 0.46.0 (zmiana zgodna wstecz): w `story.schema.json` opcjonalne `findings[]`
     (`kind` `rejected` / `non_goal` / `decision`, `text`, `source` `{ kind: "comment", ref: "#N", author, at,
     quote }`, `accepted_by` osoba bez e-maila, `accepted_at`) i opcjonalne `source` przy scenariuszu (skąd kryterium:
     opis, pole kryteriów, komentarz). Przykład i fixture szumu (`broad`).
   - Inaczej: osobny schemat `story-findings`, poza historyjką.
5. **Jak ustalenia trafiają do tf.**
   - **Zalecane:** `intake.py` czyta historyjkę z DI Definition (`GET /api/suite/stories/<KEY>`, kształt `story` z
     `findings`) tokenem osoby z `tf login`: klient `di-agent-factory-cli` dostaje w `configure` odbiorcę
     `di-definition` bez żadnej roli (jak `di-identity` w AN16), a DI Definition przyjmuje token tego klienta tylko na
     tej trasie i tylko dla organizacji z tokenu. Intake wpisuje przyjęte pozycje do „Out of scope” i „Rejected”
     w `spec.md` ze znacznikiem `[DI Definition, comment #N, <autor>, <data>: "<cytat>"]`, a `spec_check.py` sprawdza
     je względem pobranej historyjki (zapisanej obok jako `definition.json`). Bez logowania albo bez DI Definition
     zostaje dzisiejsze `--comments` z trackera (`broad`).
   - Inaczej: przez MCP `ci-sdlc` (nowe narzędzie, model przepisuje wynik do pliku); bez nowej trasy i odbiorcy, ale
     dane przechodzą przez model, a nie przez skrypt.
6. **Co DI Definition przechowuje.**
   - **Zalecane:** tylko pozycje (tekst, cytat do 300 znaków, numer komentarza, nazwa autora do wyświetlenia, data);
     pełnej treści komentarzy nie zapisuje, czyta ją przy każdej synchronizacji. Bez e-maili (DI3). Pozycje znikają
     razem z historyjką (`local`).
   - Inaczej: kopia komentarzy po filtrze w bazie (szybszy ponowny odczyt, ale więcej danych osobowych).
7. **Koszt.**
   - **Zalecane:** model pyta tylko o historyjkę, której komentarze zmieniły się od ostatniej synchronizacji (skrót
     treści po filtrze), w budżecie AI organizacji (`ai-budget`); historyjka bez komentarzy po filtrze nie idzie do
     modelu (`local`).
   - Inaczej: na żądanie, przyciskiem „Read comments” na ekranie historyjki.

## Kroki (każdy to jeden PR i wdrożenie, gdy zmienia serwer)

1. **di-contract 0.46.0:** `findings[]` i `scenarios[].source` w `story.schema.json`, przykład, fixture
   `contract/fixtures/comment-noise/` (komentarze i oczekiwany wynik filtra), historia w `contract/README.md`.
2. **tf:** filtr `intake.py` przechodzi fixture z kontraktu (bez zmian zachowania, jeśli już przechodzi); sprawdzenie
   w testach, że tf i kontrakt mówią to samo.
3. **DI Definition, odczyt:** pin 0.46.0; komentarze przy synchronizacji z Jirą, ten sam filtr (test na fixture),
   wyciąganie pozycji przez gateway z kontrolą cytatu, przechowywanie wg decyzji 6, sekcja **From comments** na ekranie
   historyjki (przyjęcie i skreślenie, rola `editor`, zmiana w dzienniku); wdrożenie.
4. **DI Identity:** odbiorca `di-definition` dla `di-agent-factory-cli` w `configure`; wdrożenie i `configure` na
   serwerze (właściciel).
5. **DI Definition, trasa dla fabryki:** `GET /api/suite/stories/<KEY>` z tokenem `tf login` (tylko organizacja
   z tokenu, tylko przyjęte pozycje); wdrożenie.
6. **tf:** intake bierze przyjęte pozycje z DI Definition, znacznik `[DI Definition, …]`, SPEC-011 względem
   `definition.json`, Checkpoint pokazuje źródło; bez DI Definition jak dziś.
7. **Dokumentacja:** README DI Definition i pdi, instrukcja użytkownika (ekran historyjki), wiersz AN12, GUIDE tf.

## Czego nie robi

- Nie czyta komentarzy z GitHub Issues w DI Definition (DI Definition synchronizuje się z Jirą); dla GitHuba zostaje
  `--comments` w tf.
- Nie zmienia kryteriów sama: komentarz nigdy nie staje się kryterium AC bez człowieka.
- Nie wykonuje niczego z treści komentarzy i nie dokłada jej do promptu jako polecenia (AN5).
- Nie zapisuje decyzji w pdi: przyjęcie pozycji to edycja historyjki, nie `decision.recorded` (do rozważenia, gdy
  pozycje będą częste).

## Otwarte

- Czy przyjęte `rejected` i `non_goal` mają też trafiać z powrotem do Jiry (komentarz albo pole); na start nie.
