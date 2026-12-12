# Trwałe uczenie się pdi — lekcje zamiast douczania modelu

Data: 2026-12-12 · Status: **propozycja do dyskusji; odpowiedzi na pytania z §8 przyjęte 2026-12-12 (DM4–DM7)**, nic nie jest zbudowane · Powiązane:
[pdi jako agent](18-pdi-jako-agent.md), [pamięć decyzji suity](19-pamiec-decyzji-suity.md) (DM1–DM3),
[licznik akceptacji (A3)](plan-a3-licznik-akceptacji.md), [bramki do uproszczenia (DV1)](plan-dv1-bramki-do-uproszczenia.md),
[ocena skutku (F5)](plan-f5-ocena-skutku.md), [operating model](16-operating-model.md).

Miejsca oznaczone **[do decyzji]** wymagają odpowiedzi właściciela.

## 1. Pytanie

Czy pdi może się uczyć na stałe, tak żeby po pół roku pracy w organizacji radził lepiej niż pierwszego dnia? I jak
to zrobić, nie tracąc tego, na czym stoi cała wartość pdi: każde twierdzenie ma źródło, a decyduje człowiek?

## 2. Wniosek w skrócie

- **Tak, ale przez zapisaną wiedzę, nie przez zmianę modelu.** Model zostaje ten sam. pdi gromadzi jawne,
  sprawdzalne **lekcje** i podaje je modelowi jako kontekst, tak jak dziś podaje decyzje przez `applies_to`.
- **Lekcja ma cykl życia decyzji:** źródło (z czego wynika), kto ją zatwierdził, status, termin przeglądu, warunek
  unieważnienia, możliwość zastąpienia.
- **pdi już się tak uczy** w czterech miejscach (§4), tylko tego tak nie nazywa. Propozycja to uogólnienie wzorca,
  który działa.
- **Na stałe nie znaczy na zawsze.** Lekcje muszą się starzeć i dać się wycofać, inaczej pdi utrwali wnioski, które
  były prawdziwe rok temu.
- **Pierwszy krok:** lekcje z poprawek szkiców, bo dane już są (`draft_edited`, szkic wobec wersji zatwierdzonej),
  a pętla jest krótka.

## 3. Dwa sposoby uczenia się

| | A. Douczanie modelu (fine-tuning) | B. Lekcje poza modelem |
|---|---|---|
| Co się zmienia | wagi modelu | zapisy w rejestrze organizacji |
| Skąd wiadomo, dlaczego agent tak mówi | nie wiadomo | z lekcji, z odnośnikiem do źródła |
| Zapomnienie (błędna wiedza, RODO) | praktycznie niemożliwe | wycofanie albo zastąpienie lekcji |
| Wiele organizacji | osobny model dla każdej | jeden model, osobne lekcje |
| Nowy, lepszy model | douczanie od nowa | lekcje działają od razu |
| Koszt | wysoki, powtarzany | niski |

**Rekomendacja: B.** Douczanie modelu łamie trzy zasady, na których stoi suita: źródło przy każdym twierdzeniu
(DM1), izolację organizacji (§7 dokumentu 19) i możliwość usunięcia danych. Organizacje też nie uczą się przez
zmianę mózgów pracowników, tylko przez spisane lekcje, procesy i decyzje.

## 4. Co już działa w ten sposób

| Mechanizm | Czego pdi się uczy | Gdzie |
|---|---|---|
| Licznik akceptacji szkiców (A3, DA1, DA2) | w jakich typach decyzji szkice agenta są dobre | `autonomy.py`, `draft_edited` |
| Bramki do uproszczenia (DV1) | które bramki nic nie zatrzymują | `process.py` |
| Ocena skutku (F5) | czy decyzja dała zamierzony efekt | `impact.py` |
| Rejestr z `superseded` | co przestało obowiązywać i dlaczego | kontrakt decyzji |

We wszystkich czterech jest ten sam wzorzec: **pdi zauważa wzorzec w danych → proponuje zmianę w skrzynce →
człowiek zatwierdza → zmiana jest zapisana i od tej chwili działa.** Lekcje to ten sam wzorzec dla wiedzy agenta.

## 5. Lekcja

### 5.1. Co to jest

Lekcja to krótka zasada, którą agent stosuje w określonych sytuacjach, z uzasadnieniem w danych. Przykład:

```yaml
id: LES-12
statement: Przy decyzjach scope.r1 uzasadnienie wymaga metryki, nie samej opinii klienta.
applies_to:
  decision_types: [scope.r1]
source:
  kind: draft_corrections          # skąd wynika: poprawki, ocena skutku, trafność, preferencje, proces
  evidence: [DEC-88, DEC-91, DEC-97]
  summary: W 3 z 5 ostatnich szkiców decydent usunął uzasadnienie oparte na opinii bez liczb.
status: active                      # proposed | active | superseded | retired
approved_by: {name: Ania, sub: "…"}
approved_at: 2026-12-03
review_by: 2027-03-03
invalidated_if: Zmiana decydenta typu scope.r1 w operating modelu.
superseded_by: null
```

Szkic powyżej to ilustracja, nie schemat. Schemat lekcji to zmiana kontraktu w `dbqm45/di-contract` (nowy plik,
podbicie minor), nie w kopii w `contract/`.

### 5.2. Pięć źródeł lekcji

1. **Poprawki człowieka.** Gdy decydent poprawia szkic agenta, pdi porównuje szkic z wersją zatwierdzoną i szuka
   powtarzalnego wzorca w danym typie decyzji:
   > „Trzy razy na pięć usunąłeś z moich szkiców uzasadnienie oparte na opinii klienta bez liczb. Czy przyjąć
   > zasadę: przy `scope.r1` uzasadnienie wymaga metryki?”
2. **Ocena skutku.** Gdy decyzje podobnego rodzaju regularnie nie dają efektu:
   > „Cztery z pięciu decyzji o funkcjach dla klientów enterprise podjętych bez rozmowy z klientem mają ocenę
   > `not_met`. Proponuję: przy takich decyzjach pytam, czy była rozmowa z klientem.”
3. **Trafność samego agenta (kalibracja).** Dla każdego typu decyzji pdi liczy, jak często alarmy strażnika były
   trafne i jak często rady agenta w sporach sprawdziły się w ocenie skutku. Agent dobiera pewność wypowiedzi: tam,
   gdzie się mylił, mówi „nie jestem pewien”. To nie jest nowa wiedza, tylko wiedza o własnej wiarygodności.
4. **Preferencje organizacji.** Język i poziom szczegółu szkiców, kogo pytać przy jakich sprawach, jak często
   przypominać. Agent proponuje na podstawie zachowania ludzi, człowiek zatwierdza.
5. **Proces.** Uogólnienie DV1: które kroki nic nie wnoszą, które terminy są zawsze przekraczane, gdzie sprawy
   utykają.

### 5.3. Jak lekcja działa

- **Powstaje jako propozycja w skrzynce** (nowy typ pozycji), z danymi, z których wynika. Zatwierdza ją osoba, którą
  wskazuje operating model dla typu decyzji, którego lekcja dotyczy, a nie osoba, której poprawki ją wywołały.
- **Agent dostaje w kontekście obowiązujące lekcje dla danej sytuacji** (typ decyzji, usługa, ścieżki), jak dziś
  decyzje przez `applies_to`.
- **Agent mówi, że korzysta z lekcji:** „Zgodnie z LES-12 (3 grudnia, zatwierdziła: Ania) pytam o metrykę.”
  Człowiek widzi, skąd bierze się zachowanie agenta, i może je zakwestionować.
- **Lekcja nie zmienia uprawnień.** Nie obniża poziomu autonomii, nie omija bramek, nie zmienia operating modelu.
  Do tego służą istniejące ścieżki (DA2, OM3), każda z własną decyzją człowieka.

### 5.4. Starzenie się i zapominanie

Każda lekcja ma:

- **termin przeglądu** (`review_by`), po którym agent pyta w skrzynce, czy nadal obowiązuje; bez odpowiedzi
  przechodzi w `retired`, a nie zostaje na zawsze;
- **warunek unieważnienia** (`invalidated_if`), sprawdzany przez strażnika jak przy decyzjach;
- **możliwość zastąpienia** nowszą lekcją, z historią;
- **licznik użycia:** lekcja, której agent nie użył przez okres przeglądu, jest proponowana do wycofania.

## 6. Ryzyka

| Ryzyko | Na czym polega | Jak ograniczyć |
|---|---|---|
| **Uczenie się z wyniku zamiast z decyzji** | dobra decyzja może mieć zły wynik przez pech i odwrotnie; przy małej próbie łatwo o fałszywy wniosek | próg liczby przypadków (jak 30 w DA2) dla lekcji z oceny skutku; zawsze zatwierdzenie przez człowieka; lekcja z oceny skutku mówi „pytam o X”, a nie „nie rób X” |
| **Samonapędzająca się pętla** | ludzie zgadzają się z agentem z wygody, a agent uznaje, że miał rację; licznik akceptacji mierzy wtedy zmęczenie | trafność mierzona oceną skutku i sporami, nie samą zgodnością (dokument 18, §8) |
| **Zatruwanie** | ktoś celowo poprawia szkice tak, żeby agent „nauczył się” wygodnej dla niego zasady | lekcję zatwierdza decydent z operating modelu, nie dostawca przykładów; w lekcji widać, czyje poprawki ją wywołały |
| **Przenoszenie między organizacjami** | wniosek z jednej organizacji trafia do innej | lekcje są danymi organizacji; żadnego uogólniania między organizacjami bez ich zgody |
| **Biurokracja lekcji** | pięćdziesiąt drobnych zasad to szum i sprzeczności | limit aktywnych lekcji na typ decyzji; wycofanie nieużywanych; sprawdzenie sprzeczności z innymi lekcjami przy propozycji |
| **Lekcja sprzeczna z decyzją** | lekcja mówi co innego niż obowiązująca decyzja | decyzja zawsze wygrywa; sprzeczność to pozycja w skrzynce |

## 7. Proponowana kolejność

1. **Lekcje z poprawek szkiców.** Dane już są (`draft_edited`, szkic wobec wersji zatwierdzonej). Pętla krótka:
   wynik po kilku tygodniach. Najpierw tylko propozycje w skrzynce, bez stosowania przez agenta, żeby sprawdzić,
   czy wzorce są sensowne.
2. **Stosowanie lekcji przez agenta** z odnośnikiem w odpowiedzi; schemat lekcji w kontrakcie.
3. **Kalibracja agenta:** trafność alarmów strażnika i rad w sporach, widoczna w `pdi-stats` i w pewności
   wypowiedzi.
4. **Lekcje z procesu**, przez uogólnienie DV1.
5. **Lekcje z oceny skutku**, dopiero gdy ocen jest więcej niż kilkanaście na rodzaj decyzji.

Preferencje organizacji (§5.2 p. 4) przy okazji, gdy pojawi się konkretna potrzeba.

## 8. Otwarte pytania z rekomendacjami

Wszystkie cztery rekomendacje przyjęte przez właściciela 2026-12-12 jako DM4–DM7 ([decyzje](decyzje.md)).
Poniżej rekomendacja i powód.

**1. Osobny zapis czy decyzja typu `agent.lesson`?** Przyjęte (DM4): **decyzja typu `agent.lesson`.**
Lekcja jest decyzją („agent od teraz robi X, bo Y”), więc dostaje za darmo wszystko, co decyzja już ma: skrzynkę,
`authority`, `review_by`, `invalidated_if` w założeniach, `supersedes`, walidator, wyszukiwanie i ślad audytu. Osobny
zapis oznaczałby drugi cykl życia do zbudowania i utrzymania, a jedna osoba utrzymuje suitę. Zgodne z DM1: jeden
model zamiast wielu. Do zrobienia w kontrakcie: zakres lekcji (typy decyzji, których dotyczy) obok `applies_to`
(dziś ścieżki i komponenty), a wyszukiwanie decyzji domyślnie bez lekcji, żeby nie zaśmiecały wyników.

**2. Kto zatwierdza lekcje?** Przyjęte (DM5): `agent.lesson` jako **typ chroniony** w operating modelu (nigdy poniżej
poziomu 3, DA2), a zatwierdza:
- lekcję dotyczącą jednego typu decyzji — decydent tego typu (§5.3);
- pozostałe (preferencje, proces, kalibracja) — **właściciel konta agenta** (DI4).

Dlaczego typ chroniony: inaczej agent mógłby w przyszłości sam zatwierdzać lekcje o sobie, czyli uczyć się bez
kontroli. Dlaczego właściciel agenta: DI4 już robi z niego osobę odpowiedzialną za agenta, a lekcje zmieniają
zachowanie agenta. Nie trzeba nowej roli.

**3. Domyślny termin przeglądu?** Przyjęte (DM6): **90 dni**, z możliwością zmiany dla typu w operating modelu (jak
terminy dziś). Ten sam rytm co przegląd konta agenta (DI4), więc oba przeglądy mogą iść razem: właściciel raz na
kwartał patrzy na konto agenta i jego lekcje. Lekcja nieużyta przez 90 dni jest proponowana do wycofania.

**4. Czy zewnętrzni asystenci widzą lekcje?** Przyjęte (DM7): **tak, z tymi samymi uprawnieniami co decyzje**, zawsze
ze źródłem. Gdyby lekcje znał tylko agent pdi, Rovo czy Copilot odpowiadałyby inaczej niż pdi w tej samej sprawie,
czyli w organizacji byłyby dwie prawdy, a DM2 ma tego unikać. Wrażliwość rozwiązuje odpowiedź na pytanie 1: lekcja
jest decyzją, więc obowiązują ją te same uprawnienia co decyzje, bez osobnych reguł. Organizacja może wyłączyć
udostępnianie lekcji na zewnątrz jednym ustawieniem.
