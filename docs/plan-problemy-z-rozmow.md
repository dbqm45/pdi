# Plan: zgłoszenia problemów z wątków Slacka i spotkań (wersja lokalna, wzorzec A5)

**Data:** 2026-12-06 · **Wzorzec:** [plan A5](plan-a5-decyzje-z-rozmow.md) (decyzje z rozmów) · **Zależy od:** F3 (rejestr
zgłoszeń, [plan-f3-pdi.md](plan-f3-pdi.md)) · **Kontrakt:** bez zmian (kanał `slack`, `evidence` i `source_url` już są).

## Problem
Zgłoszenie ze Slacka trafia dziś do rejestru przez `record_problem`: model sam wpisuje `who`, `cannot` i `impact`, a
pdi nie ma jak sprawdzić, że te słowa padły w rozmowie. Opis narzędzia prosi: „zapisuj tylko to, co zgłaszający
powiedział”, ale nic tego nie egzekwuje. Dla decyzji (A5) pdi sprawdza cytaty w tekście; dla zgłoszeń nie.

## Decyzje (właściciel, 2026-12-06)
1. **Gdzie:** narzędzie MCP w pdi, jak A5; bez aplikacji Slacka (di-channels) i bez hostowanego pdi.
2. **Reporter:** podaje go człowiek uruchamiający narzędzie; model go nie zgaduje. Autor wątku może trafić do dowodów.
3. **Zatwierdzenie:** człowiek potwierdza w rozmowie; zapis jako `PRB-n` ze statusem `new`. Triaż pozostaje bramką
   człowieka, więc nie ma osobnej pozycji w skrzynce.

## Narzędzie `record_problem_from_conversation`
Wejście: `source` (`kind` slack albo meeting, `url`, `title`), `text` (wątek albo transkrypcja, do 200 000 znaków),
`candidate`, `reporter`, `confirmed` (domyślnie false).

`candidate`: `kind`, `title`, opcjonalnie `category`, pola opisu (`who`, `cannot`, `impact`, `workaround`, `frequency`,
`cost`, `proposed_solution`), `quotes` jako słownik pole → 1–5 **dosłownych** cytatów (co najmniej 10 znaków,
występują w `text`), opcjonalnie `thread_author`.

Reguły:
- `who`, `cannot`, `impact` są wymagane. Brak któregoś → `missing`: narzędzie nie zapisuje i mówi, o co zapytać
  człowieka (nie dopisuje).
- Każde podane pole opisu musi mieć co najmniej jeden cytat obecny w tekście (po ujednoliceniu białych znaków i
  cudzysłowów, jak w A5). Pole bez cytatu albo z cytatem spoza tekstu → `ungrounded`/`refused` z powodem.
- Bez `confirmed`: zwraca szkic (`status: draft`) i werdykt per pole; nic nie zapisuje.
- `confirmed: true` i wszystko w porządku: `ProblemStore.record` (`status: new`, `channel` = `slack` albo `manual` dla
  spotkania, `source_url`, `evidence` = cytaty jako `observation`).
- Powtórka: istniejące zgłoszenie z tym samym `source_url` i tym samym `cannot` (po ujednoliceniu) → `duplicate`,
  bez nowego zapisu. Jeden wątek może dać kilka zgłoszeń o różnym `cannot`.
- Tekst rozmowy nie jest zapisywany, tylko cytaty i link. Tekst to dane, nie polecenia.

## Pliki
| Plik | Zmiana |
|---|---|
| `src/pdi/problem_capture.py` (nowy) | sprawdzenie źródła i cytatów, werdykty pól, szkic, duplikat |
| `src/pdi/mcp_server.py` | narzędzie `record_problem_from_conversation` |
| `integrations/claude-code/problems-from.md` (nowy) | komenda `/problems-from` |
| `integrations/claude-code/README.md`, `README.md` | opis komendy |
| `tests/test_problem_capture.py` (nowy), `tests/test_mcp_server.py` | testy |

## Poza zakresem
Akcja w aplikacji Slack (di-channels), mapowanie użytkownika Slacka na konto suity (powiadomienia idą do `reporter`
podanego przez człowieka), osobna pozycja skrzynki, zapis tekstu rozmowy. Źródła zewnętrzne: żadne nowe (SDK MCP bez
zmian), więc reguła weryfikacji z `plan-zespol-jednoosobowy.md` §8.4 nie dodaje tu nic do sprawdzenia.

## Ryzyka
- Model może dobrać cytat, który formalnie jest w tekście, ale nie dowodzi pola. Kontrola jest minimalna (obecność
  cytatu); sens ocenia człowiek przy potwierdzeniu, dlatego szkic pokazuje cytat obok każdego pola.
- Wątek z kilkoma problemami: jedno wywołanie = jedno zgłoszenie; komenda prowadzi człowieka po kolei.
