# Operating model — kto zatwierdza, w jakim terminie i co, gdy nie zatwierdzi

Data: 2026-11-22 · Status: **przyjęty 2026-11-22 (decyzja właściciela, OM1)**, eskalacja dopisana 2026-11-26 (OM2), konfiguracja dopisana 2026-12-07 (OM3, N1: §12), wariant z jednym zatwierdzającym · Realizuje
P1 z [`plan-program-ai-wg-aplikacji.md`](plan-program-ai-wg-aplikacji.md) i krok 8 / N1 z
[`plan-budowy-suity.md`](plan-budowy-suity.md) · Po przyjęciu: wpis w [`decyzje.md`](decyzje.md).

Wartości z §2–§8 przyjęte 2026-11-22 bez zmian względem szkicu (§11); zmienia je przegląd modelu.

## 1. Zakres

Dokument mówi, kto podejmuje decyzje na bramkach przebiegu zmiany w DI Decision, w jakim terminie, co się dzieje
po terminie i kto jest o czym informowany. Dotyczy zespołu, w którym **wszystkie bramki zatwierdza jedna osoba**.
Nie dotyczy decyzji operacyjnych AI (bramka `operational-ai`, P2/P3 planu programu) ani zobowiązań wobec klientów
(SLA ustala tylko człowiek i dopiero dla platformy z klientem, DZ17).

## 2. Role

| Rola | Kto | Co robi |
|---|---|---|
| **Zatwierdzający** | właściciel projektu (dbqm45) | decyduje na każdej bramce i przy każdym typie chronionym; jedyna osoba, która może obniżyć poziom autonomii |
| **Zastępca** | brak (2026-11-22): przy nieobecności bramki czekają, zmiany przechodzą w stan „wstrzymana” (§5); od OM3 wpisywany w `operating-model.yaml` (§12) | decyduje zamiast zatwierdzającego w czasie zapisanej nieobecności (§5) i od terminu pozycji (§12) |
| **Zgłaszający** | każdy, kto opisał problem | odpowiada na pytania doprecyzowujące; dostaje wynik triażu i informację o wydaniu |
| **Pytany** | osoba wskazana przez zatwierdzającego przy konkretnej sprawie | doradza w terminie; nie decyduje |
| **Agenci** (persony fabryki) | DI Agent Factory | przygotowują artefakt i rekomendację, proszą o bramkę; nie zatwierdzają niczego |

Zasady stałe:

- Zatwierdzający się nie zmienia przez to, że kogoś zapytał (ustalenie „Ask team”, `TODO.md`).
- Każdy typ decyzji startuje na poziomie autonomii 3 (decyzja człowieka); obniżenie poziomu jest zawsze decyzją
  zatwierdzającego (DA1, DA2). Typy chronione nigdy nie schodzą poniżej 3: `triage`, `scope.r1`, `release.go`,
  `outcome.assessment`, `review.sensitive`, `migration`.

## 3. Bramki

Bramki z `src/pdi/flow.py`. Kolumna „odwracalność” decyduje o terminie (§4) i o tym, co się dzieje po terminie (§5).

| Bramka | Co zatwierdza | Na podstawie czego | Odwracalność | Termin |
|---|---|---|---|---|
| triaż zgłoszenia | przyjąć, odrzucić albo odłożyć zgłoszenie | zgłoszenie, duplikaty, rekomendacja | łatwa (typ chroniony) | 2 dni robocze |
| B1 | kierunek zmiany | `intent.md` | łatwa | 2 dni robocze |
| B2 | wymagania i zakres | `requirements.md`, ustalenia DI Definition | łatwa | 2 dni robocze |
| B3 | plan rozwiązania i cele zmiany (`targets`) | `plan.md`; dla produktów AI progi ewaluacji (DZ7) | **trudna** (architektura) | 5 dni roboczych |
| design-review | projekt interfejsu | `design.md` z ramkami | łatwa | 2 dni robocze |
| approve-for-implementation | start budowy; od tej chwili zmiana ma punkt odniesienia dla driftu | gotowość z DI Definition, blokady przyjęte jako ryzyko | łatwa, ale uruchamia koszt agentów | 2 dni robocze |
| B4 | gotowość do wydania | wynik przeglądu, testy, stan celów | łatwa | 2 dni robocze |
| B5 | autoryzacja wydania na PROD | pas governance (DZ8), SLO (DZ15), plan wydania | **trudna** (typ chroniony `release.go`) | 1 dzień roboczy |
| ocena skutku | czy zmiana dała efekt (`met` / `not_met`) | metryki po wydaniu | łatwa (typ chroniony) | 5 dni roboczych |
| zmiana poziomu autonomii | obniżenie albo podniesienie poziomu dla typu decyzji | licznik akceptacji (próg 95% z 30 decyzji) | łatwa | 5 dni roboczych |
| zmiana etapu flagi na PROD | włączenie funkcji użytkownikom | stan wdrożenia i flag | łatwa (jest wyłącznik) | 1 dzień roboczy |

Stan na 2026-11-22: prośby o B4 i B5 nie przychodzą z fabryki (zgłasza tylko B1–B3 i `design-review`), więc te
dwie bramki są dziś decyzją wpisywaną ręcznie w skrzynce.

Od 2027-01-01 (DV2 część 2) B1, B2 i design-review może przepuścić reguła z polityki bramek (`gate-policy.yaml`
w rejestrze), przyjęta decyzją człowieka (typ chroniony `policy.gates`) i włączona osobną decyzją po pomiarze
w cieniu. Bramka czeka wtedy do końca okna weta; zatwierdzający z tej tabeli może do tego czasu zatwierdzić albo
zatrzymać ją jak zwykle, a weto zawiesza regułę dla bramki i repozytorium. Termin z §4 i eskalacja z §5 nie
zmieniają się. Pozostałych bramek z tej tabeli żadna reguła nie przepuści.

## 4. Terminy

Terminy są wewnętrzne (to nie SLA wobec klienta). Liczone w dniach roboczych od chwili, gdy prośba trafiła do
skrzynki.

| Rodzaj sprawy | Termin | Przypomnienie |
|---|---|---|
| bramka łatwa do cofnięcia | 2 dni robocze | po 1 dniu i w dniu terminu |
| bramka trudna do cofnięcia (B3) | 5 dni roboczych | po 3 dniach i w dniu terminu |
| wydanie na PROD (B5), etap flagi na PROD | 1 dzień roboczy | w połowie terminu |
| pytanie do osób pytanych („Ask team”) | ustala zatwierdzający; domyślnie 2 dni robocze | w dniu terminu |
| pytanie agenta w trakcie fazy | jak bramka, przy której padło | razem z bramką |

Godziny ciszy: **18:00–8:00 i weekendy** (Europe/Warsaw); powiadomienia z tego czasu czekają do 8:00 najbliższego dnia roboczego. Terminy liczone w dniach roboczych pomijają weekendy.

## 5. Co się dzieje po terminie

Przy jednym zatwierdzającym nie ma do kogo eskalować, więc model nie udaje eskalacji. Zamiast niej są trzy reguły.
Wyjątek od 2026-11-26 (**OM2**, DI Team T7): decydent może sam przekazać decyzję o jednej sprawie innej osobie z
rolą `editor` albo `admin` w DI Decision („Escalate”; przy typach chronionych tylko `admin`). Od tej chwili decyduje
tylko adresat, dopóki nie odda sprawy z notatką. Termin się nie zmienia: przypomnienia, „wstrzymana” i lista do
przeglądu idą do adresata. Decyzja zapisuje, kto eskalował, do kogo i dlaczego (`escalation`, kontrakt 0.27.0).

**1. Bramka nigdy nie zatwierdza się sama.** Po terminie bramka zostaje otwarta. Dzieje się tyle:

| Chwila | Co robi system |
|---|---|
| termin | powiadomienie „po terminie” do zatwierdzającego; karta zmiany pokazuje, od kiedy czeka i co stoi |
| 2 × termin | zmiana przechodzi w stan „wstrzymana”: agent kończy bieżące cięcie i nie zaczyna następnego, budżet fazy jest zwalniany |
| 4 × termin | sprawa trafia na listę „do przeglądu” w skrócie tygodniowym; zatwierdzający decyduje: zatwierdzić, odrzucić albo odłożyć zmianę z progiem powrotu |

**2. Pytanie w trakcie fazy nie blokuje całości.**

- Decyzja łatwa do cofnięcia: agent idzie dalej z opcją rekomendowaną, oznaczoną jako **tymczasowa** (najlepiej za
  flagą). Zatwierdzający potwierdza ją albo zmienia przy najbliższej bramce; zmiana oznacza poprawkę, nie nowe
  zgłoszenie.
- Decyzja trudna do cofnięcia (model danych, publiczne API, granica bezpieczeństwa, dostawca, koszt): agent
  zatrzymuje tylko tę część pracy, która od niej zależy, i robi resztę.
- Pytanie do osób pytanych zamyka się w terminie z tym, co zebrano; milczenie znaczy brak sprzeciwu. Decyzję i tak
  podejmuje zatwierdzający.

**3. Nieobecność jest zapisywana, nie domyślana.**

- Planowana nieobecność: zatwierdzający wyznacza zastępcę na określony czas i zakres bramek; wyznaczenie jest
  decyzją w rejestrze (kto, od kiedy, do kiedy, które bramki).
- Zastępca nie zatwierdza typów chronionych, chyba że wyznaczenie mówi o tym wprost.
- Bez zastępcy bramki czekają, a zmiany przechodzą w stan „wstrzymana” jak w tabeli wyżej.

## 6. Kto co dostaje

| Rola w sprawie | Kto (w tym modelu) | Jak |
|---|---|---|
| decydujesz | zatwierdzający albo zastępca w czasie nieobecności | od razu, z terminem i linkiem do decyzji |
| jesteś pytany | osoby wskazane przy sprawie | od razu, z terminem zamknięcia |
| informowany | zgłaszający (wynik triażu, wydanie), reszta zespołu | skrót zbiorczy albo tablica; bez powiadomienia |

Każda wiadomość „decydujesz” ma wymagać działania. Do czasu aplikacji kanałów (DI Channels) powiadomienia idą
istniejącym webhookiem i przez skrzynkę w konsoli.

## 7. RACI

R — wykonuje, A — odpowiada i zatwierdza, C — konsultowany, I — informowany.

| Czynność | Zatwierdzający | Zastępca | Pytani | Zgłaszający | Agenci |
|---|---|---|---|---|---|
| opis problemu | I | — | — | R | C (pytania doprecyzowujące) |
| triaż | A | — | C | I | R (rekomendacja) |
| kierunek, wymagania, plan, design (B1–B3, design-review) | A | A w czasie nieobecności | C | I przy B1 | R (artefakt) |
| start budowy | A | A w czasie nieobecności | — | — | R |
| budowa i przegląd | I | — | C przy pytaniu | — | R |
| gotowość i wydanie (B4, B5) | A | tylko gdy wyznaczenie obejmuje B5 | C | I | R (przegląd gotowości) |
| ocena skutku | A | — | C | I | R (dane) |
| poziom autonomii | A | — | — | — | R (propozycja z licznika) |

Podział CoE ↔ zespoły z P1 planu programu nie ma tu zastosowania: przy jednym zatwierdzającym CoE i zespół to ta
sama osoba. Wraca przy pierwszym zespole spoza autora (§9).

## 8. Miary

| Miara | Cel | Skąd |
|---|---|---|
| odsetek bramek zatwierdzonych w terminie | ≥ 80% | wymaga metryk kolejki bramek (G7 w `TODO.md`, niezrobione) |
| mediana czasu oczekiwania bramki | ≤ 1 dzień roboczy | jw. |
| liczba zmian w stanie „wstrzymana” dłużej niż 4 × termin | 0 | jw. |
| odsetek wiadomości „decydujesz” zamkniętych bez decyzji | ≤ 5% | DI Channels (N5) |
| odsetek decyzji tymczasowych zmienionych przy bramce | obserwować, bez celu | rejestr |

Przegląd modelu: **pierwszy 2027-01-03** (6 tygodni od przyjęcia), potem przy warunkach z §9.

## 9. Kiedy ten model przestaje wystarczać

Jeden zatwierdzający to świadome uproszczenie i pojedynczy punkt zatrzymania. Model trzeba rozdzielić, gdy zajdzie
jedno z poniższych:

- do zespołu dochodzi druga osoba z prawem decyzji albo pierwszy zespół spoza autora;
- odsetek bramek w terminie spada poniżej celu przez dwa kolejne przeglądy;
- pojawia się klient z umową (wtedy także SLA, DZ17).

Naturalny podział: właściciel produktu (triaż, B1, B2, ocena skutku), architekt (B3), projektant (design-review),
właściciel wydania (B4, B5, etapy flag), a obniżanie poziomu autonomii zostaje u jednej osoby.

## 10. Co trzeba zbudować, żeby model działał

Dokument opisuje zachowanie docelowe; dziś skrzynka nie zna terminów ani stanu „wstrzymana”.

| Element | Stan | Krok planu budowy suity |
|---|---|---|
| zatwierdzający i zastępca per typ decyzji w konfiguracji | **zrobione 2026-12-07** (§12, OM3) | N1 |
| termin, odwracalność, opcja tymczasowa w kontrakcie | brak (`reversibility` na liście w `TODO.md`) | N2 |
| przypomnienia i stan „wstrzymana” po terminie | brak | N3 |
| agent idzie dalej z opcją tymczasową | brak | N4 |
| trzy poziomy powiadomień | brak | N5 |
| metryki kolejki bramek | brak (G7) | do dopisania |

## 11. Przyjęte 2026-11-22

1. Zatwierdzający: właściciel projektu (§2).
2. Zastępca: brak (§2, §5).
3. Terminy z §3 i §4: jak w szkicu.
4. Mnożniki z §5 (2 × i 4 × termin): jak w szkicu.
5. Godziny ciszy: 18:00–8:00 i weekendy, Europe/Warsaw (§4).
6. Cele miar z §8; pierwszy przegląd 2027-01-03.

## 12. Konfiguracja (N1, przyjęte 2026-12-07 jako OM3)

Role i terminy z §2–§5 mają od N1 źródło w pliku `operating-model.yaml` w katalogu rejestru (obok `autonomy.yaml` i
`service-catalog.yaml`; inna ścieżka: `PDI_OPERATING_MODEL`). Bez pliku pdi działa jak przy OM1: decyduje każdy
z rolą `editor` albo `admin` w DI Decision, terminy z §3–§4.

```yaml
updated_at: 2026-12-07T09:00:00Z
decider: {name: Właściciel, id: <sub w usłudze tożsamości suity>}   # decydent każdego typu
deputy: {name: Zastępca, id: <sub>}                                  # opcjonalnie
deputy_after_deadline: true                                          # domyślnie true
types:                                                               # wyjątki per typ decyzji
  gate.b3: {decider: {name: Architekt, id: <sub>}, business_days: 5}
  gate.b5: {deputy_protected: true}
  gate.b4: {service_owner: may}
```

Typy decyzji są te same co w decyzji: `gate.b1`…`gate.b5`, `gate.design_review`, `gate.approve_for_implementation`,
`flag.stage_advance`, `triage`, `outcome.assessment`, `autonomy.level_change` i inne z kontraktu. Osobę wskazuje
`id` (`sub` z DI Identity), bo po nim konsola rozpoznaje, kto klika. Sprawdzenie pliku:
`pdi-records operating-model check`; zestawienie z nieobecnościami: `pdi-records operating-model show`; w konsoli
strona **Operating model** (zestawienie, edycja przez admina, nieobecności).

**Kto może zdecydować o pozycji skrzynki**, gdy plik jest (decyzja zapisuje to w `authority`, kontrakt 0.34.0):

| `authority` | Kto | Kiedy |
|---|---|---|
| `escalation` | adresat eskalacji (OM2) | zawsze, dopóki nie odda sprawy; pierwszeństwo przed resztą |
| `decider` | decydent typu | zawsze |
| `deputy` | zastępca typu | w czasie zapisanej nieobecności decydenta albo od terminu pozycji (`deputy_after_deadline`); przy typie chronionym tylko z `deputy_protected: true` |
| `service_owner` | właściciel albo zastępca usługi zmiany z katalogu usług (AN4) | gdy typ ma `service_owner: may`; nigdy przy typie chronionym |

Każdy inny dostaje odmowę z informacją, kto decyduje. Rola `editor` albo `admin` w DI Decision jest nadal
potrzebna; plik jej nie nadaje. Zły plik zatrzymuje decyzje, dopóki ktoś go nie poprawi: bezpieczniej niż zgadywać.
Triaż zgłoszenia (`triage`) i decyzja o porzuconym zgłoszeniu podlegają tym samym regułom.

**Właściciel usługi: może, nie musi.** `service_owner: inform` (domyślnie) zostawia go przy informacji z AN4 i N5.
`may` pozwala mu zatwierdzić bramkę zmiany jego usługi zamiast decydenta. Wariantu `must` (drugie zatwierdzenie
oprócz decydenta) nie ma: wymaga zatwierdzeń wieloosobowych w kontrakcie, w pozycji skrzynki i w tf. Wraca, gdy
zajdzie pierwszy warunek z §9.

**Nieobecność** zapisuje w konsoli sama osoba albo admin za kogoś: od–do (najwyżej 90 dni) i notatka, w
`absences.json` w rejestrze. Odwołuje ją ta osoba albo admin. W tym czasie zastępca każdego typu tej osoby decyduje
na równi z nią.

**Terminy.** `business_days` przy typie (1–20) zastępuje termin z §3 dla nowych pozycji tego typu; zapisuje się w
pozycji przy wpływie, więc zmiana pliku nie przesuwa terminów spraw już czekających. Termin z bramki (`closes_at`,
kontrakt 0.19.0) ma pierwszeństwo jak dotąd.

**„Decydujesz” (§6).** Wiadomość do DI Channels niesie adresatów (`to`): decydenta typu, a zastępcę także w
czasie nieobecności decydenta i od terminu; przy sprawie eskalowanej — adresata eskalacji. Bez pliku albo przy złym
pliku DI Channels wysyła jak dotąd stałemu zatwierdzającemu (`DI_CHANNELS_APPROVER`).

**Gdzie się to ustawia.** Admin DI Decision zmienia model na stronie **Operating model** w konsoli pdi (od
2026-12-07, tylko w trybie logowania przez suitę, bo autor zmiany pochodzi z sesji): regułę domyślną i regułę
każdego typu (puste pole = jak domyślnie, „none” = typ bez zastępcy), usuwa regułę typu. Osoby wybiera spośród
decydujących, którzy logowali się do konsoli, i już wpisanych w model. Zapis:

- sprawdza nowy model tak jak `pdi-records operating-model check`; zły nie trafia do pliku;
- odmawia (409), gdy plik zmienił się od otwarcia strony (porównanie `updated_at`), i nadaje nowe `updated_at`;
- dopisuje do `operating-model-history.jsonl` w rejestrze: kto, kiedy, co, cały plik przed i po; strona pokazuje
  ostatnie 20 zmian;
- zapisuje YAML bez komentarzy (ręczne komentarze znikają przy pierwszej zmianie z konsoli; tekst sprzed niej
  zostaje w historii).

Zły plik i plik spod `PDI_OPERATING_MODEL` (zarządzany gdzie indziej) konsola tylko pokazuje; poprawia się je
ręcznie.

**Z konsoli suity (AC3,** [plan](https://github.com/dbqm45/di-identity/blob/main/docs/plan-admin-console-ac3.md)**).**
Admin Console czyta i zmienia model przez odbiornik pdi, bez własnej kopii (kontrakt 0.36.0,
`operating-model.schema.json`): `GET` i `PUT /api/suite/operating-model?organization=<alias>`, tylko z
`PDI_SUITE_ADMIN_SECRET` (co najmniej 32 znaki, inny niż `PDI_SUITE_CONNECTIONS_SECRET`) i `PDI_SUITE_ORGANIZATION`;
bez nich tras nie ma (404) i zostaje strona w konsoli pdi. Podpis `X-DI-Signature: v1=HMAC-SHA256(sekret,
"<timestamp>.<METODA>.<ścieżka z zapytaniem>.<treść>")`, okno 5 minut (`src/pdi/suite_operating_model.py`). pdi ufa
podpisowi i autorowi z podpisanej treści; rolę `di-decision:admin` autora sprawdza konsola. Zapis to ten sam
`operating_model.save()` co w konsoli pdi (409 przy nieaktualnym `base`, 422 ze złym modelem, 403 dla pliku spod
`PDI_OPERATING_MODEL` albo złego pliku), a wpis w historii ma autora z konsoli i dopisek „via Admin Console”.
Odpowiedź nie niesie treści pliku przed i po.

## 13. Poziomy L0–L5 a poziomy autonomii (AN7)

Opis „AI Native IT” ([źródło](zrodla/2026-11-23-ai-native-it.md)) stopniuje autonomię agenta L0–L5; poziomy DA1
dotyczą pojedynczego typu decyzji (3 → 0). Odpowiedniość, bez nowej decyzji:

| L | Opis | Poziom DA1 | Uwagi |
|---|---|---|---|
| L0 | informuje | 3 | agent nie proponuje decyzji |
| L1 | rekomenduje | 3 | rekomendacja w skrzynce, decyduje człowiek |
| L2 | przygotowuje akcję, zatwierdzenie | 3 | szkic decyzji (drafts), zatwierdza człowiek |
| L3 | wykonuje ograniczone akcje według polityki | 2 albo 1 | automat z wetem albo z logiem, dla typu decyzji |
| L4 | autonomicznie realizuje proces, człowiek przy wyjątkach | 2 dla wielu bramek naraz | dotyczy całej zmiany: polityka „jaka zmiana, jakie bramki” (DV2 część 2, niżej) |
| L5 | koordynuje proces end-to-end | — | poza zakresem: typy chronione nigdy nie schodzą poniżej 3 (§2) |

**L4 w praktyce (DV2 część 2, od 2027-01-01):** polityka bramek
([`plan-dv2-polityka-bramek.md`](plan-dv2-polityka-bramek.md)) obniża B1, B2 i design-review do poziomu 2 (automat
z wetem) dla zmian, które reguła opisuje: ocena `tf risk` na poziomie, który reguła dopuszcza (nigdy `high`),
bez kategorii „zawsze człowiek” (auth, payments, schema, deploy, spec, tests-weakened) i bez pytań do człowieka,
opcjonalnie tylko w wybranych repozytoriach. Poziomu 1 (bez weta)
polityka nie daje, a B3, approve-for-implementation, B4 i B5 zostają na poziomie 3. To więc węższe L4 niż w opisie:
człowiek nie zatwierdza łatwych bramek niskiego ryzyka, ale może je zatrzymać, a o planie i wydaniu decyduje zawsze.
Regułę przyjmuje człowiek decyzją `policy.gates`, włącza osobną decyzją po pomiarze w cieniu (progi `lower_when`:
30 werdyktów, 95%), a weto albo notatka „agent powinien był zapytać” (AN10) ją zawiesza.
