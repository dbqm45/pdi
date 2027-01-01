# DV2 część 2: polityka „jaka zmiana, jakie bramki”: plan

Stan: decyzje 1–7 przyjęte 2026-12-31 z rekomendacjami; kroki 1–3 zrobione 2026-12-31, kroki 4–6 2027-01-01.
Plan zamknięty; zostają punkty z „Otwarte”.
Źródło: wiersz DV2 w
[`plan-budowy-suity.md`](plan-budowy-suity.md) (§3d) i akapit „DV2 część 2 — polityka jako plik”, decyzja DV2
w [`decyzje.md`](decyzje.md) („każda zmiana dalej przechodzi przez wszystkie bramki; polityka, gdy będzie rozkład
ryzyka na prawdziwych zmianach”), pytanie 12 w §6 i mapowanie L0–L5 w
[`16-operating-model.md` §13](16-operating-model.md) (L4 = polityka całej zmiany). Warunek „razem z N1” jest
spełniony: operating model działa od 2026-12-07. Warunek „po danych” spełnia dopiero krok 1 tego planu.

## Po co

Każda zmiana przechodzi dziś przez te same bramki B1–B5, niezależnie od tego, czy poprawia literówkę w dokumentacji,
czy dotyka płatności. AN8 pokazało, czym to grozi: przy bramce, która prawie zawsze przechodzi, ludzie zatwierdzają
szybciej, niż da się przeczytać artefakt, a pieczątka chroni gorzej niż reguła. DV2 część 2 pozwala organizacji
zapisać regułę „zmiana o niskim ryzyku przechodzi B1 i B2 bez czekania na człowieka, który może ją zatrzymać”,
sprawdzić ją najpierw na cieniu, a włączyć dopiero wtedy, gdy dane pokażą, że ludzie i tak takie zmiany przepuszczają.

Cel jest węższy niż „autonomia zmiany”: zdjąć z ludzi bramki, w których nic nie wnoszą, i zostawić je tam, gdzie
zmiany trudno cofnąć.

## Co jest dziś (sprawdzone 2026-12-31 na `main`: pdi `7447d38`, tf `6b8cf53`, di-contract `8b7716f`)

- **Ocena ryzyka (część 1):** `tf risk` (`core/factory/risk_triage.py`) liczy deterministycznie, bez modelu, z samego
  `git diff base...HEAD`: `high` dla auth, payments, schema, deploy, spec i osłabionych testów, `medium` dla nowego
  katalogu bez ADR, `low` dla samej dokumentacji albo zależności. Złożoności, zasięgu zależności ani historii
  podobnych zmian nie liczy (wiersz DV2 je wymienia, nie ma ich w kodzie). `phase_run.py` dokłada ocenę do
  `gate.requested` jako `risk {level, items[], files, base}` (kontrakt 0.20.0, opis pola: „doradcza — nie zmienia,
  przez które bramki przechodzi zmiana”). tf wysyła tylko B1, B2, B3 i design-review; B4 i B5 nie.
- **pdi:** `Inbox.receive` zapisuje `risk` w pozycji bramki (`inbox/<id>.yaml`); pokazuje go karta w skrzynce, strona
  bramki i „gdzie czeka” w Flow. Bramki z `flow.GATES` decyduje tylko człowiek (`Inbox.decide`); kolejność jest
  pokazywana, nie wymuszana. Żadna bramka nie przechodzi sama. Ścieżka automatu istnieje tylko dla
  `decision.recorded` (poziomy DA1 z `autonomy.yaml`, typy chronione odrzucane).
- **Operating model:** typ decyzji bramki to `gate.<slug>` (`gate.b1`…`gate.b5`); B5 (`release.go`) i inne typy
  chronione z `contract.json autonomy.protected_types` zawsze mają poziom 3. Progi obniżania poziomu w kontrakcie:
  `lower_when {30, 0.95}`.
- **Dane do polityki:** AN8 (`process.report()`) daje per bramka: decyzje, zatrzymania, odsetek przepuszczonych,
  pieczątki i rekomendację `keep|challenge|reduce`; AN10 (`run_review.missed_questions()`) daje pytania, których agent
  nie zadał, per bramka i repo.
- **Kontrakt:** `gate.decided` (`change, gate, outcome, decision, note?, artifact_sha256?`) nie mówi, kto zdecydował.
  Nie ma schematu polityki bramek. Rejestr nie ma przepływu PR (`Registry.commit()` to lokalny commit).
- **Zasada DI4:** agent nie zatwierdza bramek, decyzji poziomu 3 ani typów chronionych.

## Decyzje (przyjęte 2026-12-31)

Przy każdej rekomendacja pierwsza; w nawiasie, jak trudno ją cofnąć (`local`, `broad`, `one_way`).

1. **Gdzie leży polityka i kto ją zmienia.**
   - **A (rekomendacja): plik `gate-policy.yaml` w rejestrze, zmieniany tylko decyzją człowieka w skrzynce**, jak
     `autonomy.yaml`: nowy typ chroniony `policy.gates` z decydentem z operating modelu. Każda wersja ma skrót
     SHA-256 pliku; historia w `gate-policy-history.jsonl` (kto, kiedy, przed i po). Zmiana reguł procesu to decyzja
     z uzasadnieniem i śladem w rejestrze (`broad`).
   - B: edycja w konsoli przez admina, jak operating model, z historią i wykrywaniem konfliktu. Szybciej, ale bez
     decyzji w rejestrze (`local`).
   - C: PR do repozytorium rejestru, jak mówi pierwotny opis. Rejestr nie ma dziś przepływu PR, więc to osobna praca
     (`broad`).

2. **Co polityka może zrobić z bramką.**
   - **A (rekomendacja): tylko obniżyć B1, B2 i design-review do poziomu 2** (automat z wetem: bramka przechodzi po
     oknie weta, jeśli człowiek jej nie zatrzyma). B3 (plan i cele, trudne do cofnięcia), approve-for-implementation,
     B4 i B5 zostają zawsze u człowieka; tego nie zmieni żaden plik polityki. Polityka niczego sama nie blokuje:
     domyślnie bramka idzie do człowieka (`broad`).
   - B: dodatkowo poziom 1 (bez weta, tylko wpis) dla `low` (`one_way` w praktyce: zmiana przechodzi, zanim ktoś
     spojrzy).
   - C: dopuścić też B3 (`one_way`).

3. **Kto „zatwierdza” bramkę przepuszczoną przez regułę (DI4).**
   - **A (rekomendacja): reguła przyjęta przez człowieka, nie agent.** Decyzja bramki w rejestrze ma
     `authority: policy`, identyfikator reguły i skrót wersji polityki; decydent bramki z operating modelu dostaje
     pozycję z oknem weta i do jego końca może wybrać „changes requested” albo „rejected”, co cofa przejście. DI4
     zostaje bez zmian (agent nadal nie zatwierdza niczego); do decyzji DV2 dopisek, że bramkę może przepuścić
     reguła z `gate-policy.yaml` w granicach decyzji 2 (`one_way`: zmienia zasadę).
   - B: nie ruszać zasady; reguła tylko przygotowuje decyzję („propozycja: zatwierdzić”), a człowiek klika. Zysk
     niewielki, za to bez zmiany zasad (`local`).

4. **Co reguła czyta.**
   - **A (rekomendacja): ocenę `tf risk` i bramkę**, np. „B1 i B2, `level: low`, żadna pozycja z kategorii auth,
     payments, schema, deploy, tests-weakened”, opcjonalnie zawężone do repozytoriów. Brak oceny, ocena bez `base`
     albo zmiana w kategorii z listy stałej suity = człowiek (domyślnie zamknięte). AN8 i AN10 to bezpieczniki, nie
     wejścia: reguła zawiesza się sama dla bramki i repozytorium, gdy w oknie było weto po jej przejściu albo pytanie,
     którego agent nie zadał (AN10), i wraca dopiero decyzją człowieka (`local`).
   - B: najpierw rozszerzyć `tf risk` o złożoność, zasięg zależności i historię podobnych zmian (wiersz DV2), potem
     politykę. Więcej pracy w tf przed jakimkolwiek zyskiem (`local`).

5. **Jak przejść od reguły do działania.**
   - **A (rekomendacja): najpierw dane, potem cień, potem włączenie regułami.** Krok 1 to raport „ryzyko a wynik
     bramki” z historii skrzynki od 2026-11-24: ile zmian `low`, `medium`, `high` przy każdej bramce, ile z nich
     człowiek zatrzymał, ile było pieczątkami. Każda nowa reguła startuje w trybie `shadow`: pdi liczy werdykt przy
     każdym `gate.requested` i zapisuje go obok pozycji, bez wpływu na bramkę. Włączenie (`active`) to osobna decyzja
     człowieka, proponowana przez pdi, gdy reguła ma co najmniej 30 werdyktów „przepuść” w cieniu, człowiek
     zatwierdził bez zmian co najmniej 95% z nich i żadna nie była `rejected` (progi `lower_when` z kontraktu)
     (`local`).
   - B: włączyć od razu jedną regułę `low` dla B1. Szybciej, ale wbrew decyzji DV2 „po danych” (`broad`).

6. **Test „musi zostać u człowieka”.**
   - **A (rekomendacja): przykłady w pliku polityki i stały zestaw suity.** Każda reguła ma `must_stay_human`:
     przykłady (bramka i kształt `risk`), których nie wolno jej przepuścić. Zapis polityki jest odrzucany, gdy
     któryś przykład by przeszedł; to samo robi `pdi-records gate-policy check`. Niezależnie od pliku pdi ma w kodzie
     stały zestaw z testami w CI: B3–B5, `high`, typy chronione, brak oceny (`local`).
   - B: tylko stały zestaw w kodzie (`local`).

7. **Kontrakt.**
   - **A (rekomendacja): 0.48.0, zgodne wstecz.** Nowy `gate-policy.schema.json` (reguły, tryb `shadow|active`,
     `must_stay_human`, okno weta) i opcjonalne `policy {rule, version, veto_until}` w `gate.decided`, żeby fabryka
     zapisała w `decisions.md`, że bramkę przepuściła reguła, a nie człowiek. Opis pola `risk` w `gate.requested`
     dostaje odesłanie do polityki. Bez nowego pola nadawca i odbiorca działają jak dziś (`broad`).
   - B: polityka tylko w pdi, bez schematu w kontrakcie; `gate.decided` bez śladu reguły. Fabryka nie odróżni
     decyzji człowieka od reguły (`local`).

## Kroki (każdy to jeden PR i wdrożenie, gdy zmienia serwer)

1. **pdi, dane:** raport „ryzyko a wynik bramki” z historii skrzynki (decyzja 5): sekcja w `pdi-stats`, tabela na
   stronie Flow, narzędzie MCP do odczytu; per bramka, repo i miesiąc, nigdy per osoba. Wdrożenie. Po nim właściciel
   patrzy na liczby i dopiero wtedy przyjmuje decyzje 2 i 5 albo je zmienia.
   **Zrobione 2026-12-31:** `pdi.risk_outcomes` (sekcja w `pdi-stats`, „Risk and gate outcome” na stronie Flow,
   narzędzie MCP `risk_outcomes_report`). Odstępstwo: per bramka, poziom ryzyka i miesiąc, bez repo, bo
   `gate.requested` nie niesie repozytorium; podział na repo wróci, gdy zdarzenie je dostanie (krok 2 albo później).
   Kolumna „Rule” pokazuje, czy ostatnie 30 decyzji bramki i poziomu spełnia progi z decyzji 5 (≥ 95% zatwierdzonych,
   żadna odrzucona); B3 i dalsze bramki mają „always a person”.
2. **di-contract 0.48.0:** `gate-policy.schema.json` z przykładem i odrzucanymi wariantami w `check_contract.py`,
   `policy` w `gate.decided`, przykład zdarzenia, historia w `contract/README.md`, typ chroniony `policy.gates`
   w `autonomy.protected_types`.
   **Zrobione 2026-12-31:** dbqm45/di-contract#232, tag `contract-v0.48.0`. Ponad plan: `gate_policy` w
   `contract.json` (bramki i stała lista kategorii „zawsze człowiek”: auth, payments, schema, deploy, spec,
   tests-weakened), wspólne przypadki werdyktu `fixtures/gate-policy/cases.json` z wzorcową implementacją
   w `check_contract.py`, `authority: policy` w decyzji z `automation.policy_version`, `repos` w regule.
3. **pdi, polityka w cieniu:** pin 0.48.0; `gate_policy.py` (wczytanie, walidacja ze schematem i `must_stay_human`,
   stały zestaw suity, czysta funkcja werdyktu), decyzja `policy.gates` w skrzynce z historią i skrótem wersji,
   werdykt cienia w pozycji bramki, na stronie bramki i w Flow, propozycja włączenia reguły (decyzja 5).
   Wdrożenie.
   **Zrobione 2026-12-31:** `pdi.gate_policy`, pozycja skrzynki `kind: gate_policy` (zastąpienie pliku albo włączenie
   reguły, najwyżej jedna otwarta naraz, odrzucona przy zmianie pliku od propozycji), `pdi-records gate-policy
   check|show|propose|propose-activations`, `policy_shadow` przy każdej prośbie o bramkę, sekcja „Gate policy” na
   stronie Flow, wiersze w `pdi-stats`, narzędzia MCP `gate_policy_report` i `propose_gate_policy_activations`.
   Odstępstwa: włączona reguła też działa w cieniu do kroku 4; zastąpienie pliku nie może włączyć reguły (tylko
   propozycja z pomiaru cienia); `gate.requested` nie niesie repozytorium, więc reguła z `repos` na razie nigdy nie
   przepuszcza (od kroku 4 repozytorium pochodzi z przebiegów zmiany).
4. **pdi, reguły aktywne:** przejście bramki z `authority: policy` po oknie weta, pozycja z wetem dla decydenta,
   cofnięcie, `gate.decided` z `policy`, bezpieczniki AN8 i AN10 (decyzja 4), wiersz w `pdi-stats` i `value_report`,
   narzędzie MCP. Wdrożenie.
   **Zrobione 2027-01-01:** `policy_pass` przy prośbie, gdy włączona, niezawieszona reguła przepuszcza, a prośba nie
   ma pytań; bramka zostaje otwarta do `veto_until`, a decyzja człowieka w oknie wygrywa („changes requested” albo
   „rejected” = weto, `policy_veto`). Po oknie `Inbox.settle_policy_passes` (wątek `pdi-receiver` co minutę,
   `pdi-records gate-policy settle`) sprawdza regułę jeszcze raz i zapisuje decyzję z `authority: policy`
   i `automation`, a `gate.decided` dostaje `policy`; gdy reguła już nie przepuszcza, `policy_pass.dropped` z powodem.
   Bezpieczniki liczone z pozycji i rund przeglądu przebiegów (`gate_policy.suspensions`), wznowienie decyzją
   `policy.gates` bez zmiany pliku (`propose-resume`, narzędzie MCP `propose_gate_policy_resume`). Raport, Flow,
   strona bramki i `pdi-stats` pokazują przejścia, weta, okna weta, odwołania i zawieszenia. Odstępstwa: przejście
   następuje dopiero po oknie weta (do jego końca bramka czeka, więc weto to zwykła decyzja człowieka i jedyne
   `gate.decided`; kontrakt mówi o „nowym `gate.decided`” po wecie, co pasuje do modelu „przejście od razu, cofnięcie
   wetem” — do doprecyzowania w 0.48.x); prośba z pytaniami nigdy nie przechodzi regułą; repozytorium z przebiegów
   zmiany, bo `gate.requested` go nie niesie; `value_report` bez osobnego wiersza (M1 liczy decyzje reguły jako
   decyzje automatu); AN8 (pieczątki) nie jest bezpiecznikiem, bo przy przejściu regułą nikt nie czyta artefaktu.
5. **tf:** pin 0.48.0; `decision_record.py` zapisuje w `decisions.md` bramkę przepuszczoną przez regułę (reguła,
   wersja polityki); wydanie.
   **Zrobione 2027-01-01:** dbqm45/tf#592, wydanie tf 25.53.0: pin 0.48.0, `decision gate --policy` (JSON
   `{rule, version, veto_until}` jak `gate.decided.policy`, tylko `approved` na B1, B2 i design-review) zapisuje
   `authority: policy`, `policy_rule`, `policy_version` i `veto_until`; `check` i `export` je znają. Ponad plan, bo
   inaczej tf nie dostałby reguły: szablon `sdlc-phase.yml` ma wejście `policy`, `inbox_sync.py` czyta `automation`,
   a pdi wysyła regułę przy uruchomieniu następnej fazy (wejście `policy`, także w trybie lokalnym i przy ponowieniu;
   starszy szablon dostaje fazę bez niego, z ostrzeżeniem) i podaje `automation` w skrzynce sesji
   (`pdi-records inbox`, `GET /api/v1/inbox`).
6. **Dokumentacja:** instrukcja użytkownika pdi (polityka, cień, weto), `16-operating-model.md` §13 (L4), wiersz
   DV2, decyzja DV2 z dopiskiem (decyzja 3), ten plan.
   **Zrobione 2027-01-01:** instrukcja użytkownika („Od czego zacząć”, zasada „bramki nie przepuszcza agent”, zapis
   w `decisions.md` fabryki, usunięte zdania o kroku, który już jest), README (krok 5, zasada), `16-operating-model.md`
   (§3: które bramki reguła może przepuścić; §13: L4 = poziom 2 dla B1, B2 i design-review, bez poziomu 1),
   `decyzje.md` (dopisek do DV2 i odesłanie w OM1), `plan-budowy-suity.md` (DV2 część 2 zrobiona, pytanie 12
   rozstrzygnięte). Do doprecyzowania w kontrakcie 0.48.x: opis „nowego `gate.decided`” po wecie (krok 4).

Kolejność: 1 pierwszy i niezależny od decyzji. 2 przed 3 i 5, 3 przed 4. Kroki 4 i 5 mogą iść równolegle.

## Czego nie robi

- Nie dotyka B3, approve-for-implementation, B4, B5 ani typów chronionych: żaden plik polityki ich nie obniży.
- Nie blokuje zmian sam: domyślną drogą jest człowiek, a reguła może tylko zdjąć z niego czekanie.
- Nie zmienia `tf risk`: nowe wejścia (złożoność, zasięg zależności, historia) to osobna praca, gdy dane pokażą,
  że sam diff nie wystarcza.
- Nie daje agentowi prawa zatwierdzania (DI4): bramkę przepuszcza reguła przyjęta decyzją człowieka, z wetem.
- Nie mierzy ludzi: raport i bezpieczniki liczą per bramka, repo i miesiąc.
- Nie używa modelu: werdykt jest czystą funkcją nad oceną i plikiem polityki.

## Otwarte

- Poziom 1 (bez weta) dla najprostszych zmian, gdy cień i weto pokażą, że nikt ich nie zatrzymuje (decyzja 2 B).
- Reguły „do konkretnej osoby” (np. `high` w schemacie do właściciela usługi z katalogu AN4): dziś robi to
  operating model i CODEOWNERS w `tf risk`.
- Rozszerzenie `tf risk` o wejścia z wiersza DV2 (decyzja 4 B).
