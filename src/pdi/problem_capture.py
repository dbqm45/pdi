"""Zgłoszenia problemów z wątków Slacka i transkrypcji spotkań (plan docs/plan-problemy-z-rozmow.md).

Wzorzec A5 (`pdi.capture`) dla zgłoszeń: model wyciąga kandydaturę w rozmowie z człowiekiem, a pdi sprawdza, że
każde pole opisu ma co najmniej jeden dosłowny cytat, który naprawdę jest w tekście. Pola wymagane przez kontrakt
(`who`, `cannot`, `impact`), których w rozmowie nie ma, wracają jako braki do zadania człowiekowi, nie do dopisania.
Tekstu rozmowy pdi nie zapisuje — tylko cytaty (`evidence`) i link (`source_url`).
"""

from __future__ import annotations

from typing import Any

from pdi.capture import MAX_QUOTES, MAX_TEXT, SOURCE_KINDS, normalize, quote_problem
from pdi.problems import InvalidProblem, ProblemStore

CONTENT_FIELDS = ("who", "cannot", "impact", "workaround", "frequency", "cost", "proposed_solution")
REQUIRED = ("who", "cannot", "impact")
KINDS = ("problem", "idea")
CATEGORIES = ("bug", "enhancement")
# Kanał zgłoszenia wg rodzaju źródła (kontrakt: `channel`).
CHANNEL_OF = {"slack": "slack", "meeting": "manual"}


def _check_source(source: dict[str, Any], text: str, reporter: str) -> None:
    if source.get("kind") not in SOURCE_KINDS:
        raise InvalidProblem(f"source.kind: {' albo '.join(SOURCE_KINDS)}.")
    if not str(source.get("url") or "").strip():
        raise InvalidProblem(
            "source.url: podaj link do wątku, nagrania albo pliku — zgłoszenie bez źródła nie ma dowodu."
        )
    if not text.strip():
        raise InvalidProblem("Brak tekstu rozmowy: wklej wątek albo transkrypcję.")
    if len(text) > MAX_TEXT:
        raise InvalidProblem("Tekst rozmowy dłuższy niż 200 000 znaków — podziel go na części.")
    if not reporter.strip():
        raise InvalidProblem(
            "reporter: podaje go człowiek (login, e-mail albo zespół) — na ten adres przyjdą powiadomienia; "
            "nie zgaduj go z wątku."
        )


def _verdict(given: Any, text: str) -> dict[str, Any]:
    """Werdykt jednego pola: `grounded` z cytatami albo powód, dla którego pole nie ma oparcia w tekście."""
    quotes = [str(q) for q in given] if isinstance(given, list) else []
    if not quotes:
        return {"status": "ungrounded", "reason": "brak cytatu z rozmowy — pole bez cytatu nie zostanie zapisane"}
    if len(quotes) > MAX_QUOTES:
        return {"status": "refused", "reason": f"najwyżej {MAX_QUOTES} cytatów na pole"}
    for quote in quotes:
        problem = quote_problem(quote, text)
        if problem:
            return {"status": "refused", "reason": problem}
    return {"status": "grounded", "quotes": quotes}


def check(source: dict[str, Any], text: str, candidate: dict[str, Any], reporter: str) -> dict[str, Any]:
    """Werdykt kandydatury: `ready`, werdykt per pole, lista powodów blokady i (gdy gotowe) szkic do `record`.

    Błąd źródła, tekstu albo reportera to wyjątek `InvalidProblem` (nic do oceniania); reszta wraca jako dane, żeby
    model mógł zapytać człowieka o brakujące pole zamiast je dopisać.
    """
    _check_source(source, text, reporter)
    quotes = candidate.get("quotes")
    quotes = quotes if isinstance(quotes, dict) else {}
    problems: list[str] = []
    fields: dict[str, dict[str, Any]] = {}

    if candidate.get("kind") not in KINDS:
        problems.append(f"kind: {' albo '.join(KINDS)}.")
    if candidate.get("category") not in (None, *CATEGORIES):
        problems.append(f"category: {' albo '.join(CATEGORIES)}.")
    if not str(candidate.get("title") or "").strip():
        problems.append("title: krótki tytuł jest wymagany.")

    for name in CONTENT_FIELDS:
        value = str(candidate.get(name) or "").strip()
        if not value:
            if name in REQUIRED:
                fields[name] = {"status": "missing", "reason": "tego nie ma w rozmowie — zapytaj człowieka"}
                problems.append(f"brak: {name} — zapytaj człowieka, nie dopisuj")
            continue
        fields[name] = _verdict(quotes.get(name), text)
        if fields[name]["status"] != "grounded":
            problems.append(f"{name}: {fields[name]['reason']}")
    for name in quotes:
        if name not in CONTENT_FIELDS:
            problems.append(f"quotes.{name}: nie ma takiego pola opisu ({', '.join(CONTENT_FIELDS)}).")

    result: dict[str, Any] = {"ready": not problems, "fields": fields, "problems": problems}
    if not problems:
        result["draft"] = _draft(source, candidate, reporter, fields)
    return result


def _draft(source: dict[str, Any], candidate: dict[str, Any], reporter: str, fields: dict[str, Any]) -> dict[str, Any]:
    url = str(source["url"]).strip()
    draft: dict[str, Any] = {
        "kind": candidate["kind"],
        "title": str(candidate["title"]).strip(),
        "reporter": reporter.strip(),
        "channel": CHANNEL_OF[source["kind"]],
        "source_url": url,
    }
    if candidate.get("category"):
        draft["category"] = candidate["category"]
    for name in fields:
        draft[name] = str(candidate[name]).strip()
    seen: set[str] = set()
    evidence: list[dict[str, str]] = []
    for name in fields:
        for quote in fields[name]["quotes"]:
            if normalize(quote) not in seen:
                seen.add(normalize(quote))
                evidence.append({"text": quote.strip(), "source_url": url, "epistemic_status": "observation"})
    author = str(candidate.get("thread_author") or "").strip()
    if author:
        evidence.append(
            {
                "text": f"Autor wątku (podany przez zgłaszającego): {author}",
                "source_url": url,
                "epistemic_status": "observation",
            }
        )
    draft["evidence"] = evidence
    return draft


def _duplicate(store: ProblemStore, draft: dict[str, Any]) -> str | None:
    """Id zgłoszenia z tego samego źródła o tym samym `cannot` (jeden wątek może dać kilka różnych zgłoszeń)."""
    cannot = normalize(draft["cannot"])
    for existing in store.all():
        if existing.get("source_url") == draft["source_url"] and normalize(str(existing.get("cannot") or "")) == cannot:
            return str(existing["id"])
    return None


def capture(
    store: ProblemStore,
    source: dict[str, Any],
    text: str,
    candidate: dict[str, Any],
    reporter: str,
    *,
    confirmed: bool = False,
) -> dict[str, Any]:
    """Szkic albo zapis zgłoszenia z rozmowy.

    Bez `confirmed` zwraca szkic i nic nie zapisuje; z `confirmed` (po „tak” człowieka) zapisuje `PRB-n` ze statusem
    `new`. Kandydatura z brakami albo bez oparcia w tekście nie jest zapisywana nigdy.
    """
    result = check(source, text, candidate, reporter)
    if not result["ready"]:
        return {"status": "refused", "fields": result["fields"], "problems": result["problems"]}
    draft = result["draft"]
    existing = _duplicate(store, draft)
    if existing:
        return {"status": "duplicate", "problem": existing}
    if not confirmed:
        return {
            "status": "draft",
            "draft": draft,
            "fields": result["fields"],
            "next": "Pokaż człowiekowi szkic z cytatem przy każdym polu; po jego „tak” wywołaj z confirmed=true.",
        }
    return {"status": "recorded", "problem": store.record(draft)}
