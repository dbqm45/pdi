<!-- Fragment do AGENTS.md, CLAUDE.md albo pliku reguł narzędzia agentowego. Zamień <nazwa-narzędzia>, np. cursor. -->
## Decyzje (pdi)
- Na początku każdej prośby o rozwiązanie, plan, wybór albo zmianę wywołaj `decision_hints` (pdi) z treścią prośby
  i jej sednem: główne pojęcia z synonimami po polsku i po angielsku (pdi dopasowuje słowa, nie znaczenie),
  `project` = nazwa bieżącego repo i ścieżkami plików, o których mowa. Puste `hints` — nic o pdi nie mów. Inaczej
  przed odpowiedzią powiedz krótko: co już zapadło (ID), co jest w trakcie (szkic, skrzynka) i zapytaj, czy człowiek
  chce coś dodać albo przejrzeć decyzję. pdi nie zapisuje treści prośby — tylko liczbę i ID pokazanych podpowiedzi.
- Zanim zaproponujesz rozwiązanie w obszarze, który mógł być już rozstrzygnięty, sprawdź `find_decisions` (pdi),
  najpierw z `project` = nazwa bieżącego repo. Gdy propozycja przeczy wcześniejszej decyzji, powiedz to i podaj jej ID.
- Gdy w rozmowie zapadnie decyzja (wybór między opcjami, odrzucenie podejścia, ustalony próg), zaproponuj jej zapis.
  Po zgodzie człowieka wywołaj `present_decision_draft` z `source: {kind: "agent", tool: "<nazwa-narzędzia>",
  excerpt: <krótki cytat z rozmowy>}` i `drafted_by: "ai"`. Pisz tylko to, co padło w rozmowie.
- Wynik `present_decision_draft` ma `similar` — obowiązujące decyzje podobne do szkicu: pokaż je człowiekowi (w konsoli
  wybierze: zastąp, zapisz obok, odrzuć). Gdy szkic którejś przeczy, wywołaj `flag_contradiction` z dosłownym cytatem
  ze szkicu i z decyzji; czy to sprzeczność, rozstrzyga człowiek.
- Szkic zatwierdza człowiek (konsola pdi albo karta w rozmowie). Po zatwierdzeniu w konsoli wywołaj
  `record_decision` z `draft_id` i `sha256`. Nigdy nie zapisuj decyzji bez zgody człowieka.
