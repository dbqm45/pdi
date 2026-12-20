# AN2: incydenty i domknięcie pętli wdrożenia: plan

Stan: 2026-12-20, plan zrobiony: kroki 1 (di-contract 0.41.0), 2, 3 (typ decyzji `incident.response`
w di-contract 0.42.0) i 4 wdrożone (ostatnie `dbqm45/di-deploy#82`), krok 5 to rozdział „Jak obsłużyć incydent”
w [`instrukcja-uzytkownika.md`](instrukcja-uzytkownika.md). Źródło: wiersz AN2
w [`plan-budowy-suity.md`](plan-budowy-suity.md) §3c („zdarzenie incydentu w kontrakcie, źródło przez webhook
ogólny; decyzja o rollbacku jako pozycja skrzynki pdi; raport po incydencie jako artefakt zmiany”) i decyzja DO7
w [`decyzje.md`](decyzje.md) („G8: bez zewnętrznego narzędzia incydentów; incydent przychodzi ogólnym podpisanym
webhookiem albo jest zapisywany w pdi”).

## Po co

Suita mierzy trzy metryki DORA (częstotliwość wdrożeń, czas przepływu, CFR), czwartej, czasu przywrócenia (MTTR), nie
ma. Gdy na produkcji coś się psuje, nie ma też miejsca, gdzie zapada i zostaje zapisana decyzja „wycofać czy
naprawiać do przodu”, ani śladu, które wdrożenie i która zmiana do tego doprowadziły. AN2 daje incydentowi rekord,
łączy go z wdrożeniem i zmianą, stawia decyzję o reakcji w skrzynce jak każdą inną i liczy MTTR.

## Co jest dziś (sprawdzone 2026-12-19 na `main`)

- W kontrakcie 0.40.1 nie ma schematu incydentu ani zdarzenia `incident.*` (`event.schema.json` zna 17 typów,
  m.in. `metric.breached` i `feature.released`). D1 (pole `origin` w decyzji) jest zrobione od 0.16.0, więc „schemat
  razem z D1” z wiersza AN2 nie wiąże już wydania: incydent dostaje własne wydanie kontraktu.
- W pdi nie ma kodu incydentów. CFR liczą `pdi.value` (M8) i tabela „Queue and quality” (G7) z `GET
  /api/service/v1/metrics` ShipScope: `(nieudane + rollbacki) / (udane + nieudane)` na PROD, dzień po dniu.
- Odbiornik (`pdi.receiver`) przyjmuje `POST /events/<nadawca>` od pięciu nadawców, każdy z własnym sekretem i tym samym
  podpisem `v1=HMAC-SHA256(sekret, "<timestamp>.<body>")`. Wzór „zdarzenie z zewnątrz → pozycja skrzynki” już jest:
  `metric.breached` od tf otwiera pozycję `kind: problem` (plan F5).
- API usługi ShipScope nie ma listy wdrożeń (jest `items`, `metrics`, `changes`, `release-plan`, `flags`,
  `environments`, `flow`). pdi nie zgadnie więc samo, które wdrożenie poprzedziło incydent; poda je nadawca albo
  człowiek, a automatyczne dopasowanie wymaga nowej trasy w ShipScope (poza tym planem).
- Katalog usług (AN4) zna właściciela i zastępcę usługi; operating model (AC3) zna decydenta per typ decyzji.

## Decyzje (proponowane w tym kroku; do zmiany przez właściciela)

1. **Rekord incydentu w kontrakcie 0.41.0** (nowy plik `incident.schema.json`, zmiana zgodna wstecz): `id`
   (`INC-n` nadaje pdi; nadawca może podać własny `source_id` dla idempotencji), `organization`, `title`, `severity`,
   `status` (`open` / `resolved`), `opened_at`, `detected_at` (opcjonalnie, gdy monitoring wie wcześniej),
   `resolved_at`, `detected_by` (`monitor` / `person` / `agent` z nazwą narzędzia, bez e-maila), `services` (nazwy
   z katalogu usług), `environment`, `deployment` (usługa, wersja albo ref, czas wdrożenia; opcjonalnie), `change`
   (`CHG-n`, opcjonalnie), `response` (`rollback` / `fix_forward` / `flag_off` / `none`, ustawia decyzja), `report`
   (odnośnik do raportu po incydencie). Bez treści alertów, logów i danych osobowych.
2. **Dwa zdarzenia:** `incident.opened` i `incident.resolved`, w kopercie kontraktu, `data` = rekord incydentu.
   Ponowne wysłanie tego samego `source_id` niczego nie dubluje; `incident.resolved` bez wcześniejszego otwarcia
   zapisuje incydent od razu jako rozwiązany (monitoring bywa szybszy niż człowiek).
3. **Skala ważności `sev1`–`sev4`** (sev1: produkt nie działa dla wszystkich; sev2: ważna funkcja albo część
   klientów; sev3: obejście istnieje; sev4: kosmetyka). Raport po incydencie jest wymagany przy sev1 i sev2.
4. **Źródło: ogólny podpisany webhook** `POST /events/monitor` z nowym sekretem `PDI_MONITOR_SIGNING_SECRET`
   (nadawca `monitor`, jak `source` w kopercie kontraktu 0.41.0), nagłówki `X-PDI-*` i podpis jak u pozostałych
   nadawców (znacznik czasu chroni przed powtórką). Bez osobnego trybu
   z samym tokenem w nagłówku: narzędzie, które nie umie podpisać, wysyła przez krótki skrypt, który README poda
   (curl z openssl). Do tego wpis ręczny: formularz w konsoli i `pdi-records incident open|resolve`.
5. **Kto:** incydent otwiera każda rola konsoli (zgłosić awarię ma być łatwo); rozwiązuje, łączy z wdrożeniem i
   zmianą oraz dopisuje raport `editor` albo `admin`. Agent może otworzyć incydent przez MCP (`detected_by: agent`),
   ale go nie rozwiązuje i nie decyduje o reakcji (DI4).
6. **Decyzja o reakcji w skrzynce:** incydent sev1–sev2 otwiera pozycję „Rollback czy naprawa do przodu? (INC-n)”
   z wyborem `rollback` / `fix_forward` / `flag_off` / `none`, nowy typ decyzji `incident.response`, chroniony
   (poziom 3 na stałe, jak wydanie na PROD). Decyduje osoba z operating modelu dla tego typu, a bez reguły właściciel
   usługi z katalogu (zastępca, gdy właściciel nieobecny). Dowody na stronie bramki: incydent, wdrożenie, zmiana,
   stan flag z ShipScope. pdi niczego nie wycofuje samo: rollback robi człowiek w DI Release albo wyłącza flagę
   w DI Release Control; decyzja zostaje w rejestrze z `origin`.
7. **MTTR = od `opened_at` do `resolved_at`** (mediana tygodnia, jak inne miary AN3); `detected_at`, gdy jest,
   pokazuje się obok jako czas wykrycia, ale MTTR go nie używa. **CFR zostaje jak dziś** (ShipScope); obok staje
   liczba incydentów powiązanych z wdrożeniem na PROD. Czy incydent bez rollbacku ma podnosić CFR, to osobna decyzja
   po pierwszych danych.
8. **Raport po incydencie:** plik Markdown `incidents/INC-n.md` w rejestrze (szablon: przebieg, wpływ, przyczyna,
   co zadziałało, działania), dopisywany w konsoli przy rozwiązaniu albo później; zmiana powiązana z incydentem
   pokazuje go na swoim śladzie (`/trace/CHG-n`). Każde działanie z raportu można jednym przyciskiem zamienić
   w zgłoszenie problemu (PRB), jak `metric.breached`.

## Kroki

1. **Kontrakt 0.41.0** (di-contract): `incident.schema.json`, typy `incident.opened` i `incident.resolved`
   w `event.schema.json`, przykłady i fixtures, historia w `contract/README.md`; `check_contract.py`.
2. **Rekord i odbiór w pdi** (pin 0.41.0): `pdi.incidents` (otwarcie, rozwiązanie, połączenie z wdrożeniem i zmianą,
   idempotencja po `source_id`, MTTR), zapis w `incidents/INC-n.json` rejestru z commitem; nadawca `monitor`
   w odbiorniku; `pdi-records incident open|resolve|list`; testy (podpis, powtórka, rozwiązanie bez otwarcia, zła
   organizacja, usługa spoza katalogu). Wdrożenie: `PDI_TAG` i pusty `PDI_MONITOR_SIGNING_SECRET` w szablonie
   `env.example/pdi.env` di-deploy.
3. **Konsola i decyzja:** strona „Incidents” (grupa Team: otwarte i rozwiązane, formularz otwarcia dla każdej roli,
   rozwiązanie i powiązania dla editor i admin), pozycja skrzynki `incident.response` dla sev1–sev2 z decydentem
   według operating modelu i katalogu usług, powiadomienie decydenta jak przy innych bramkach; testy konsoli
   i przeglądarki (axe). Wdrożenie.
   Kontrakt 0.42.0 dodaje `incident.response` do typów decyzji i do `protected_types` (poziom 3), a
   `check_contract.py` pilnuje, żeby typ chroniony był znanym typem z poziomem 3. Pozycja nosi właścicieli usług
   z katalogu z chwili otwarcia (`owners`) i stan flag z ShipScope (`flags`, `GET /api/service/v1/flags`, flagi usług
   incydentu albo jego zmiany); decydenta liczy z nich `operating_model.rule_for`, gdy model nie ma reguły dla typu.
   Termin pozycji to 1 dzień roboczy.
4. **MTTR i raport:** MTTR w `/value` (M10) i w `value_report`, kolumna incydentów w „Queue and quality”
   i `flow_quality`, `pdi-stats`; raport `incidents/INC-n.md` z szablonem, jego miejsce na śladzie zmiany, PRB
   z działania; narzędzia MCP `incidents` (odczyt) i `open_incident`. Wdrożenie.
5. **Dokumentacja:** README, `instrukcja-uzytkownika.md` (jak zgłosić incydent, jak podjąć decyzję, jak napisać
   raport, przepis na webhook z monitoringu), wiersz AN2. `suite.yaml` po każdym wdrożeniu.

## Czego nie robi

- Nie dodaje dyżurów, eskalacji telefonicznych ani integracji z PagerDuty, Opsgenie, Jira Service Management czy
  incident.io (DO7).
- Nie wykonuje rollbacku ani nie przełącza flag: decyzję wykonuje człowiek w DI Release albo DI Release Control.
- Nie dopasowuje sam incydentu do wdrożenia: to wymaga trasy listy wdrożeń w ShipScope (osobny krok w DI Release,
  zapisany jako następny, gdy pierwsze incydenty pokażą, że ręczne łączenie nie wystarcza).
- Nie zmienia definicji CFR (decyzja 7) ani nie analizuje przyczyn automatycznie (AIOps poza zakresem, DS1).
- Nie powiadamia w DI Channels; to może dojść później tym samym zdarzeniem.
