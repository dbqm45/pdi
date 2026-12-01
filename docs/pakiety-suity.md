# Pakiety aplikacji suity

Stan: 2026-12-01, przyjęte przez właściciela (część decyzji DS2 w [`decyzje.md`](decyzje.md)). Jak w Adobe Creative
Cloud: organizacja ma jedną aplikację, kilka albo całą suitę; każda aplikacja działa sama, ale kilka ma sens tylko
razem z innymi. Licencje i ceny — osobna decyzja, gdy będzie model sprzedaży.

## Zależności

| Aplikacja | Działa sama | Wymaga | Działa lepiej z |
|---|---|---|---|
| DI Release (ShipScope) | tak | — | DI Release Control (flagi), DI Decision |
| DI Release Control (flagi) | tak | — | DI Release |
| DI Definition | tak | — | DI Channels, DI Decision, DI Agent Factory |
| DI Agent Factory (tf) | tak | — | DI Decision, DI Definition |
| DI Decision (pdi) | tak | — | każdą (indeks decyzji suity) |
| DI Quality | tak | — | DI Decision (wynik testów przy bramce) |
| DI Channels (Slack) | **nie** | DI Definition **lub** DI Decision — jest oknem do nich w komunikatorze | — |
| DI Team (tablica agentów) | **nie** | DI Agent Factory **i** DI Decision — przebiegi i bramki | — |
| DI Assistant (planowany) | **nie** | co najmniej dwie aplikacje z danymi | — |
| DI Identity + Admin Console | **nie** | co najmniej jedna aplikacja | dokładane same od dwóch aplikacji w górę |

Dziś w kodzie zależność ma tylko DI Channels; DI Team i DI Assistant są w projekcie („DI Suite — wspólny design v3”),
ich zależności wynikają z tego, co pokazują.

## Pakiety

| Pakiet | Aplikacje | Po co razem |
|---|---|---|
| Release | DI Release, DI Release Control | wdrożenia i flagi: „wdrożone, ukryte” odróżnione od „wydane użytkownikom” |
| Definition | DI Definition, DI Channels | pytania o historyjki ze Slacka; Channels bez Definition nie ma sensu |
| Agentic delivery | DI Agent Factory, DI Decision, DI Team | agenci pracują, ludzie zatwierdzają bramki, tablica pokazuje stan |
| Quality gate | DI Quality, DI Decision | wynik testów jako dowód przy bramce |
| Cała suita | wszystkie, z DI Assistant | — |

## Zasady

- Każdy pakiet z co najmniej dwiema aplikacjami zawiera **DI Identity z Admin Console**: jedno logowanie, role per
  aplikacja, ekrany Applications i Connections. Pojedyncza aplikacja może mieć własne logowanie.
- DI Channels, DI Team i DI Assistant nie są oferowane osobno, tylko w pakiecie z aplikacjami, których wymagają;
  Admin Console nie pozwala ich włączyć bez tych aplikacji: strona Applications włącza i wyłącza aplikacje per
  organizacja i pokazuje pakiety (`dbqm45/di-identity` `docs/plan-admin-console-packages.md`; dziś reguła dla DI
  Channels, DI Team i DI Assistant dojdą, gdy staną się klientami DI Identity).
- Pakiety mogą się łączyć: Release i Agentic delivery to po prostu pięć aplikacji, bez osobnej oferty.
