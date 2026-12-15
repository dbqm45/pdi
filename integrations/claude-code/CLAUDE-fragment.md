<!-- Fragment do ~/.claude/CLAUDE.md albo CLAUDE.md projektu: odczyt decyzji w trakcie pracy (dokument 14 §4.5). -->
## Decyzje (pdi)
- Na początku każdej prośby o rozwiązanie, plan, wybór albo zmianę wywołaj `decision_hints` (pdi) z treścią prośby
  i jej sednem: główne pojęcia z synonimami po polsku i po angielsku (pdi dopasowuje słowa, nie znaczenie),
  `project` = nazwa bieżącego repo i ścieżkami plików, o których mowa. Puste `hints` — nic o pdi nie mów. Inaczej
  przed odpowiedzią powiedz krótko: co już zapadło (ID), co jest w trakcie (szkic, skrzynka) i zapytaj, czy człowiek
  chce coś dodać albo przejrzeć decyzję. pdi nie zapisuje treści prośby — tylko liczbę i ID pokazanych podpowiedzi.
- Zanim zaproponujesz rozwiązanie w obszarze, który mógł być już rozstrzygnięty, sprawdź `find_decisions` (pdi) —
  najpierw z filtrem `project` = nazwa bieżącego repo, potem bez filtra.
  Gdy propozycja przeczy wcześniejszej decyzji, powiedz to wprost, podaj jej ID i zaproponuj zastąpienie
  (`present_decision_draft` z `supersedes`) zamiast cichej zmiany kursu.
- Decyzje zapisujesz tylko na prośbę człowieka (`/record-decision`): szkic (`present_decision_draft`), zatwierdzenie
  przez człowieka w konsoli pdi, dopiero potem `record_decision`.
- Wynik `present_decision_draft` ma `similar` — obowiązujące decyzje podobne do szkicu: pokaż je człowiekowi (w konsoli
  wybierze: zastąp, zapisz obok, odrzuć). Gdy szkic którejś przeczy, wywołaj `flag_contradiction` z dosłownym cytatem
  ze szkicu i z decyzji; czy to sprzeczność, rozstrzyga człowiek.
