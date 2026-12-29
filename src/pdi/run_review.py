"""AN9: analiza błędów na prawdziwych przebiegach (plan: docs/plan-an9-analiza-bledow.md).

Raz w miesiącu osoba przygotowuje próbkę zmian do przeczytania (graf śladu `/trace/CHG-n`), zapisuje do każdej krótką
notatkę (co poszło źle, pierwszy krok, który się zepsuł, kategoria, opcjonalnie naprawa), a kategorie z notatek liczą
się przez rundy i repozytoria. Runda to plik `run-review/RRRR-MM.yaml` w katalogu rejestru, wewnętrzny dla pdi (bez
kontraktu).

Próbka: zmiany, które w danym miesiącu miały przebieg agenta albo wpis w historii, wybierane po powodach w kolejności
`REASONS`, każdy do swojego limitu, razem najwyżej `SIGNAL_LIMIT`; potem `RANDOM_COUNT` losowych spośród pozostałych,
z ziarnem z miesiąca, więc tę samą próbkę da się odtworzyć. Zmiana wybrana z jednego powodu ma zapisane wszystkie
powody, które spełnia. Przebieg bez zmiany nie wchodzi do próbki.

AN10 (docs/plan-an10-pytania-brakujace.md, krok 2): notatka może zaznaczyć `missed_question` — agent zdecydował sam,
a powinien był zapytać — przy zmianie zatrzymanej na bramce, o którą prosił bez pytań, albo z co najmniej dwiema
rundami `not_met`. `missed_questions()` liczy je per bramka i repozytorium; poziomów autonomii to nie zmienia.

Notatki i fakty są o przebiegu i zespole, nigdy o osobie: runda nie zapisuje, kto uruchomił przebieg, kto zatwierdził
bramkę ani kto napisał notatkę.
"""

from __future__ import annotations

import random
import re
import threading
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeAlias

import yaml

from pdi import delays
from pdi.registry import Registry

Round: TypeAlias = dict[str, Any]

ROUND_DIR = "run-review"
# (powód, limit) w kolejności wyboru; „random” jest osobno, na końcu.
REASONS: tuple[tuple[str, int], ...] = (
    ("gate_stopped", 3),
    ("not_met_rounds", 2),
    ("incident", 2),
    ("failed_run", 2),
    ("top_cost", 2),
)
SIGNAL_LIMIT = 8
RANDOM_COUNT = 2
NOT_MET_ROUNDS = 2
REASON_LABELS = {
    "gate_stopped": "a gate stopped the change",
    "not_met_rounds": "two or more impact reviews not met",
    "incident": "an incident linked to the change",
    "failed_run": "a failed run or a PR handed to a human",
    "top_cost": "among the most expensive",
    "random": "random",
}
NOTHING_WRONG = "none"
WHAT_MAX = 1000
FIX_MAX = 1000
STEP_MAX = 80
CATEGORY_MAX = 60
IMPACT_REVIEW = "impact review"  # „bramka” zmiany z rundami `not_met` (to ocena skutku, nie prośba o bramkę)
UNKNOWN_GATE = "unknown gate"  # runda sprzed AN10: zatrzymanie bez nazwy bramki w faktach
YES = ("1", "true", "yes", "on")

_MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
_CHANGE_NUMBER = re.compile(r"(\d+)$")
_STOPPED = ("rejected", "changes_requested")


class InvalidRound(ValueError):
    """Zły miesiąc, zła notatka albo zmiana spoza rundy."""


class AlreadyPrepared(RuntimeError):
    """Rundę tego miesiąca już przygotowano; drugi raz się jej nie losuje."""


class RoundClosed(RuntimeError):
    """Runda jest zamknięta: notatek już się nie zmienia."""


class RoundNotFound(LookupError):
    """Rundy tego miesiąca jeszcze nie przygotowano."""


def check_month(month: str) -> str:
    if not _MONTH.match(month):
        raise InvalidRound(f"month: „{month}” is not a month like 2026-12")
    return month


def valid_month(month: str) -> bool:
    """Czy tekst to miesiąc `RRRR-MM` (bez wyjątku, do parametrów z formularza)."""
    return bool(_MONTH.match(month))


def month_of(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m")


def seed(month: str) -> str:
    return f"run-review-{month}"


def _in_month(value: Any, month: str) -> bool:
    at = delays.parse_at(value)
    return at is not None and month_of(at) == month


def _cost(run: dict[str, Any]) -> float:
    cost = run.get("cost_usd")
    return float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) and cost > 0 else 0.0


def _change_order(change: str) -> tuple[int, str]:
    found = _CHANGE_NUMBER.search(change)
    return (int(found.group(1)) if found else 0, change)


def _failed(run: dict[str, Any]) -> bool:
    review = run.get("review")
    return run.get("status") == "failed" or (isinstance(review, dict) and review.get("status") == "needs_human")


def facts(
    month: str,
    states: Sequence[dict[str, Any]],
    runs: Sequence[dict[str, Any]],
    incidents: Sequence[dict[str, Any]] = (),
    gate_items: Sequence[dict[str, Any]] = (),
) -> dict[str, dict[str, Any]]:
    """Fakty o każdej zmianie aktywnej w miesiącu (przebieg, wpis historii albo incydent): zatrzymania na bramkach,
    rundy `not_met`, incydenty, nieudane przebiegi, koszt i repozytoria przebiegów z tego miesiąca. Rundy `not_met`
    liczą się z całej historii, gdy ostatnia przypada na ten miesiąc (to jedna długa pętla poprawek, nie zdarzenie
    jednego dnia).

    `gate_items` (AN10): prośby o bramki ze skrzynki; `stopped_gates` podaje każde zatrzymanie z miesiąca z bramką
    i tym, czy prośba o nią miała pytania (`asked`; None, gdy prośby nie ma w skrzynce)."""
    check_month(month)
    asked: dict[tuple[str, str], bool] = {}
    for item in gate_items:
        if item.get("kind") == "gate" and item.get("change") and item.get("gate"):
            key = (str(item["change"]), str(item["gate"]))
            asked[key] = asked.get(key, False) or bool([q for q in item.get("questions") or [] if str(q).strip()])
    out: dict[str, dict[str, Any]] = {}

    def entry(change: str) -> dict[str, Any]:
        return out.setdefault(
            change, {"gate_stops": 0, "not_met": 0, "incidents": 0, "failed_runs": 0, "cost_usd": 0.0, "repos": set()}
        )

    for run in runs:
        change = run.get("change")
        if not change or not (_in_month(run.get("started_at"), month) or _in_month(run.get("finished_at"), month)):
            continue
        f = entry(str(change))
        f["cost_usd"] += _cost(run)
        if run.get("repo"):
            f["repos"].add(str(run["repo"]))
        if _failed(run) and _in_month(run.get("finished_at"), month):
            f["failed_runs"] += 1
    for state in states:
        change = state.get("change")
        history = [h for h in state.get("history") or [] if isinstance(h, dict)]
        if not change or not any(_in_month(h.get("at"), month) for h in history):
            continue
        f = entry(str(change))
        stops = [
            h
            for h in history
            if h.get("what") == "gate.decided" and h.get("outcome") in _STOPPED and _in_month(h.get("at"), month)
        ]
        f["gate_stops"] = len(stops)
        f["stopped_gates"] = [
            {"gate": str(h.get("gate") or UNKNOWN_GATE), "asked": asked.get((str(change), str(h.get("gate"))))}
            for h in stops
        ]
        not_met = [h for h in history if h.get("what") == "impact.reviewed" and h.get("outcome") == "not_met"]
        if not_met and _in_month(not_met[-1].get("at"), month):
            f["not_met"] = len(not_met)
    for incident in incidents:
        change = incident.get("change")
        if change and _in_month(incident.get("opened_at"), month):  # incydent po wydaniu też czyni zmianę aktywną
            entry(str(change))["incidents"] += 1
    for f in out.values():
        f["cost_usd"] = round(f["cost_usd"], 2)
        f["repos"] = sorted(f["repos"])
    return out


# Powód → (pole faktów, najmniejsza wartość, od której zmiana go spełnia).
_SIGNAL: dict[str, tuple[str, float]] = {
    "gate_stopped": ("gate_stops", 1),
    "not_met_rounds": ("not_met", NOT_MET_ROUNDS),
    "incident": ("incidents", 1),
    "failed_run": ("failed_runs", 1),
    "top_cost": ("cost_usd", 0.01),
}


def _ranked(found: dict[str, dict[str, Any]], reason: str) -> list[str]:
    """Zmiany spełniające powód, od najmocniejszego sygnału; remis rozstrzyga numer zmiany (rosnąco)."""
    key, least = _SIGNAL[reason]
    hits = [c for c, f in found.items() if f[key] >= least]
    return sorted(hits, key=lambda c: (-found[c][key], _change_order(c)))


def sample(month: str, found: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Próbka miesiąca z faktów (`facts`): zmiany z powodami i faktami, w kolejności wyboru."""
    check_month(month)
    ranked = {reason: _ranked(found, reason) for reason, _ in REASONS}
    qualifies = {reason: set(ranked[reason]) for reason, _ in REASONS}
    qualifies["top_cost"] = set(ranked["top_cost"][: dict(REASONS)["top_cost"]])
    chosen: list[str] = []
    for reason, limit in REASONS:
        taken = 0
        for change in ranked[reason]:
            if len(chosen) >= SIGNAL_LIMIT or taken >= limit:
                break
            if change not in chosen:
                chosen.append(change)
                taken += 1
    rest = sorted((c for c in found if c not in chosen), key=_change_order)
    lucky = random.Random(seed(month)).sample(rest, min(RANDOM_COUNT, len(rest)))  # noqa: S311 — losowanie próbki
    out = []
    for change in chosen + lucky:
        reasons = [reason for reason, _ in REASONS if change in qualifies[reason]]
        if change in lucky:
            reasons.append("random")
        out.append({"change": change, "reasons": reasons, "facts": found[change], "note": None})
    return out


def missed_question_gates(item: dict[str, Any]) -> list[str]:
    """Bramki, przy których zmiana z próbki może mieć notatkę „agent powinien był zapytać” (AN10): zatrzymanie na
    bramce, o którą prośba nie miała pytań (albo jej nie znamy), i ocena skutku przy co najmniej dwóch `not_met`."""
    found = item.get("facts") or {}
    stopped = found.get("stopped_gates")
    if isinstance(stopped, list):
        gates = [str(g.get("gate")) for g in stopped if isinstance(g, dict) and g.get("asked") is not True]
    else:  # runda sprzed AN10: wiemy tylko, ile było zatrzymań
        gates = [UNKNOWN_GATE] if int(found.get("gate_stops") or 0) else []
    if int(found.get("not_met") or 0) >= NOT_MET_ROUNDS:
        gates.append(IMPACT_REVIEW)
    return list(dict.fromkeys(gates))


def check_note(note: dict[str, Any]) -> dict[str, Any]:
    """Notatka do zapisu: `what` (co poszło źle), `first_step` (faza albo krok, `none` = nic nie poszło źle),
    `category` (etykieta, małe litery, pojedyncze spacje), opcjonalnie `fix` i `missed_question` (AN10: agent
    zdecydował sam, a powinien był zapytać; nie przy `none`). Przy `none` opis i kategoria mogą być puste; inaczej są
    wymagane.

    Raises:
        InvalidRound: brak wymaganego pola albo za długi tekst.
    """
    what = " ".join(str(note.get("what") or "").split())
    step = " ".join(str(note.get("first_step") or "").split())
    category = " ".join(str(note.get("category") or "").split()).lower()
    fix = " ".join(str(note.get("fix") or "").split())
    if not step:
        raise InvalidRound("first_step: say where it first broke, or none when nothing went wrong")
    if step.lower() == NOTHING_WRONG:
        step = NOTHING_WRONG
    elif not what:
        raise InvalidRound("what: say what went wrong")
    elif not category:
        raise InvalidRound("category: give a category, e.g. one already used")
    for name, text, limit in (("what", what, WHAT_MAX), ("first_step", step, STEP_MAX),
                              ("category", category, CATEGORY_MAX), ("fix", fix, FIX_MAX)):  # fmt: skip
        if len(text) > limit:
            raise InvalidRound(f"{name}: at most {limit} characters")
    missed = note.get("missed_question")
    missed = missed is True or str(missed or "").strip().lower() in YES
    if missed and step == NOTHING_WRONG:
        raise InvalidRound("missed_question: only when something went wrong")
    out: dict[str, Any] = {"what": what, "first_step": step, "category": category}
    if fix:
        out["fix"] = fix
    if missed:
        out["missed_question"] = True
    return out


def categories(rounds: Sequence[Round]) -> list[dict[str, Any]]:
    """Kategorie z notatek wszystkich rund: liczba notatek, rund i różnych repozytoriów, naprawy i zmiany; od
    najczęstszej. `across_teams` = kategoria w co najmniej dwóch repozytoriach. Notatki „nic nie poszło źle” bez
    kategorii się nie liczą."""
    found: dict[str, dict[str, Any]] = {}
    for r in rounds:
        for item in r.get("changes") or []:
            note = item.get("note")
            if not isinstance(note, dict) or not note.get("category"):
                continue
            c = found.setdefault(note["category"], {"notes": 0, "rounds": set(), "repos": set(), "fixes": [],
                                                    "changes": []})  # fmt: skip
            c["notes"] += 1
            c["rounds"].add(r["month"])
            c["repos"].update((item.get("facts") or {}).get("repos") or [])
            if note.get("fix"):
                c["fixes"].append(note["fix"])
            c["changes"].append({"month": r["month"], "change": item["change"]})
    out = [
        {
            "category": name,
            "notes": c["notes"],
            "rounds": len(c["rounds"]),
            "repos": sorted(c["repos"]),
            "across_teams": len(c["repos"]) >= 2,
            "fixes": c["fixes"],
            "changes": c["changes"],
        }
        for name, c in found.items()
    ]
    return sorted(out, key=lambda c: (-c["notes"], -len(c["repos"]), c["category"]))


def missed_questions(rounds: Sequence[Round]) -> list[dict[str, Any]]:
    """Brakujące pytania (AN10) ze wszystkich rund: per bramka i repozytorium liczba zmian z notatką
    `missed_question` i te zmiany; od najczęstszej. Zmiana bez repozytorium liczy się pod `repo: null`."""
    found: dict[tuple[str, str | None], list[dict[str, str]]] = {}
    for r in rounds:
        for item in r.get("changes") or []:
            note = item.get("note")
            if not isinstance(note, dict) or not note.get("missed_question"):
                continue
            repos = list((item.get("facts") or {}).get("repos") or []) or [None]
            for gate in missed_question_gates(item):
                for repo in repos:
                    found.setdefault((gate, repo), []).append({"month": r["month"], "change": item["change"]})
    out = [{"gate": g, "repo": repo, "count": len(c), "changes": c} for (g, repo), c in found.items()]
    return sorted(out, key=lambda m: (-m["count"], m["gate"], m["repo"] or ""))


def suggestions(rounds: Sequence[Round]) -> list[str]:
    """Kategorie już użyte, alfabetycznie: podpowiedzi formularza notatki."""
    return sorted({c["category"] for c in categories(rounds)})


def summary(rounds: Sequence[Round]) -> dict[str, Any]:
    """Liczby do `pdi-stats` i MCP: rundy, zmiany w próbkach, notatki, kategorie, kategorie w kilku zespołach."""
    cats = categories(rounds)
    return {
        "rounds": len(rounds),
        "changes": sum(len(r.get("changes") or []) for r in rounds),
        "notes": sum(1 for r in rounds for i in r.get("changes") or [] if isinstance(i.get("note"), dict)),
        "categories": len(cats),
        "across_teams": sum(1 for c in cats if c["across_teams"]),
        "missed_questions": sum(
            1
            for r in rounds
            for i in r.get("changes") or []
            if isinstance(i.get("note"), dict) and i["note"].get("missed_question")
        ),
    }


FACTORY_REPORTER = "pdi run review"
FACTORY_EVIDENCE_MAX = 20


def factory_marker(category: str) -> str:
    """Tekst dowodu PRB z kategorii; po nim konsola poznaje, że kategoria ma już zgłoszenie do fabryki."""
    return f"pdi, przegląd przebiegów (AN9), kategoria: {category}"


def factory_problem(problems: Sequence[dict[str, Any]], category: str) -> str | None:
    """Numer zgłoszenia (PRB) założonego już z tej kategorii; None, gdy jeszcze go nie ma."""
    marker = factory_marker(category)
    for p in problems:
        if any(isinstance(e, dict) and e.get("text") == marker for e in p.get("evidence") or ()):
            return str(p["id"])
    return None


def factory_reports(problems: Sequence[dict[str, Any]], rounds: Sequence[Round]) -> dict[str, str]:
    """Kategoria → numer PRB dla kategorii, które mają już zgłoszenie do fabryki."""
    out = {}
    for c in categories(rounds):
        found = factory_problem(problems, c["category"])
        if found:
            out[c["category"]] = found
    return out


def factory_problem_draft(
    rounds: Sequence[Round],
    category: str,
    *,
    reporter: str,
    run_urls: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Szkic zgłoszenia problemu z kategorii z naprawą (kanał `postmortem`, jak działanie z raportu incydentu w AN2):
    opis problemu, naprawy z notatek jako proponowane rozwiązanie, zmiany z notatkami i linkami do przebiegów w CI
    jako dowody, żeby fabryka miała z czego wypełnić pole `source` scenariusza regresji. Bez autorów notatek."""
    found = next((c for c in categories(rounds) if c["category"] == category), None)
    if found is None:
        raise InvalidRound(f"No notes with the category {category!r}.")
    if not found["fixes"]:
        raise InvalidRound(f"The category {category!r} has no fix yet: add one to a note first.")
    urls = run_urls or {}
    repos = found["repos"]
    where = f" ({', '.join(repos)})" if repos else ""
    teams = ", w kilku zespołach" if found["across_teams"] else ""
    fixes = list(dict.fromkeys(found["fixes"]))
    evidence: list[dict[str, Any]] = [{"text": factory_marker(category), "epistemic_status": "observation"}]
    missed: set[str] = set()
    for r in rounds:
        for item in r.get("changes") or []:
            note = item.get("note")
            if not isinstance(note, dict) or note.get("category") != category:
                continue
            if len(evidence) > FACTORY_EVIDENCE_MAX:
                break
            text = f"{item['change']} ({r['month']}), krok {note['first_step']}: {note['what']}"
            if note.get("missed_question"):
                text += f"; brakujące pytanie na bramce {', '.join(missed_question_gates(item)) or UNKNOWN_GATE}"
                missed.update(missed_question_gates(item))
            entry: dict[str, Any] = {"text": text, "epistemic_status": "observation"}
            if urls.get(item["change"]):
                entry["source_url"] = urls[item["change"]][0]
            evidence.append(entry)
    draft: dict[str, Any] = {
        "kind": "problem",
        "title": f"Powtarzający się błąd przebiegów agentów: {category}"[:200],
        "who": f"Zespoły, których przebiegi agentów trafiły na błąd „{category}”{where}"[:500],
        "cannot": f"Polegać na tym, że fabryka nie powtórzy błędu „{category}”"[:500],
        "impact": (
            f"{found['notes']} notatek w {found['rounds']} rundach przeglądu przebiegów, "
            f"{len(repos)} repozytoriów{teams}"
        ),
        "proposed_solution": "\n".join(fixes)[: FIX_MAX * 3],
        "reporter": reporter[:120] or FACTORY_REPORTER,
        "channel": "postmortem",
        "evidence": evidence,
    }
    if missed:  # AN10: brakujące pytanie jako osobna propozycja dla szablonu albo skilla w fabryce
        ask = f"Dodać pytanie do prośby o bramkę: {', '.join(sorted(missed))}"
        draft["proposed_solution"] = f"{draft['proposed_solution']}\n{ask}"[: FIX_MAX * 3]
    first = next((u[0] for c in found["changes"] if (u := urls.get(c["change"]))), None)
    if first:
        draft["source_url"] = first
    return draft


def run_urls(runs: Sequence[dict[str, Any]]) -> dict[str, list[str]]:
    """Zmiana → adresy jej przebiegów w CI (pole `url`), w kolejności przebiegów, bez powtórzeń."""
    out: dict[str, list[str]] = {}
    for run in runs:
        change, url = run.get("change"), run.get("url")
        if change and isinstance(url, str) and url.startswith("https://") and url not in out.get(str(change), []):
            out.setdefault(str(change), []).append(url)
    return out


def report(rounds: Sequence[Round], problems: Sequence[dict[str, Any]], month: str | None = None) -> dict[str, Any]:
    """Odczyt dla agentów (MCP `run_review`): liczby, rundy z próbką i notatkami (bez autorów, bo runda ich nie
    zapisuje) i kategorie ze zgłoszeniem do fabryki, jeśli jest. `month` zawęża rundy do jednej; kategorie liczą się
    zawsze ze wszystkich rund."""
    if month is not None:
        check_month(month)
    reported = factory_reports(problems, rounds)
    chosen = [r for r in rounds if month is None or r.get("month") == month]
    return {
        "summary": summary(rounds),
        "rounds": [
            {
                "month": r["month"],
                "prepared_at": r.get("prepared_at"),
                "closed_at": r.get("closed_at"),
                "changes": [
                    {
                        "change": i["change"],
                        "reasons": list(i.get("reasons") or []),
                        "facts": i.get("facts") or {},
                        "note": (
                            {
                                k: i["note"][k]
                                for k in ("what", "first_step", "category", "fix", "missed_question")
                                if k in i["note"]
                            }
                            if isinstance(i.get("note"), dict)
                            else None
                        ),
                    }
                    for i in r.get("changes") or []
                ],
            }
            for r in chosen
        ],
        "categories": [{**c, "factory_problem": reported.get(c["category"])} for c in categories(rounds)],
        "missed_questions": missed_questions(rounds),
    }


_lock = threading.Lock()


def _iso(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class RunReviewStore:
    def __init__(self, registry: Registry) -> None:
        self._registry = registry
        self._dir = registry.root / ROUND_DIR

    def path(self, month: str) -> Path:
        return self._dir / f"{check_month(month)}.yaml"

    def get(self, month: str) -> Round | None:
        path = self.path(month)
        if not path.is_file():
            return None
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None

    def all(self) -> list[Round]:
        """Rundy od najnowszego miesiąca."""
        if not self._dir.is_dir():
            return []
        found = [r for p in self._dir.glob("*.yaml") if _MONTH.match(p.stem) and (r := self.get(p.stem)) is not None]
        return sorted(found, key=lambda r: str(r.get("month")), reverse=True)

    def prepare(
        self,
        month: str,
        states: Sequence[dict[str, Any]],
        runs: Sequence[dict[str, Any]],
        incidents: Sequence[dict[str, Any]] = (),
        gate_items: Sequence[dict[str, Any]] = (),
    ) -> tuple[Round, str | None]:
        """Losuje i zapisuje rundę miesiąca (jeden commit rejestru); zwraca rundę i ostrzeżenie, gdy commit git się nie
        udał. Pusta próbka też jest rundą: miesiąc bez przebiegów zostaje odnotowany.

        Raises:
            InvalidRound: zły miesiąc albo miesiąc z przyszłości.
            AlreadyPrepared: runda tego miesiąca już jest.
        """
        now = self._registry.now()
        if check_month(month) > month_of(now):
            raise InvalidRound(f"month: {month} has not started yet")
        with _lock:
            if self.get(month) is not None:
                raise AlreadyPrepared(f"the sample for {month} is already prepared")
            record: Round = {
                "month": month,
                "prepared_at": _iso(now),
                "seed": seed(month),
                "closed_at": None,
                "changes": sample(month, facts(month, states, runs, incidents, gate_items)),
            }
            failure = self._write(record, f"przegląd przebiegów: próbka {month}")
        return record, failure

    def save_note(self, month: str, change: str, note: dict[str, Any]) -> tuple[Round, str | None]:
        """Zapisuje (albo poprawia) notatkę do zmiany z próbki; zwraca rundę i ostrzeżenie o nieudanym commicie.

        Raises:
            RoundNotFound: rundy nie ma.
            RoundClosed: runda zamknięta.
            InvalidRound: zmiany nie ma w próbce albo notatka jest zła.
        """
        clean = check_note(note)
        with _lock:
            record = self._open_round(month)
            item = next((i for i in record["changes"] if i.get("change") == change), None)
            if item is None:
                raise InvalidRound(f"change: {change} is not in the sample for {month}")
            if clean.get("missed_question") and not missed_question_gates(item):
                raise InvalidRound(
                    "missed_question: only for a change stopped at a gate it asked no questions about, or with two "
                    "or more impact reviews not met"
                )
            item["note"] = {**clean, "at": _iso(self._registry.now())}
            failure = self._write(record, f"przegląd przebiegów: notatka {month} {change}")
        return record, failure

    def close(self, month: str) -> tuple[Round, str | None]:
        """Zamyka rundę: notatek już się nie zmienia, a kategorie liczą się dalej.

        Raises:
            RoundNotFound: rundy nie ma.
            RoundClosed: runda już zamknięta.
        """
        with _lock:
            record = self._open_round(month)
            record["closed_at"] = _iso(self._registry.now())
            failure = self._write(record, f"przegląd przebiegów: zamknięcie {month}")
        return record, failure

    def _open_round(self, month: str) -> Round:
        record = self.get(month)
        if record is None:
            raise RoundNotFound(f"no sample for {month} yet")
        if record.get("closed_at"):
            raise RoundClosed(f"the review of {month} is closed")
        return record

    def _write(self, record: Round, message: str) -> str | None:
        path = self.path(record["month"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(record, allow_unicode=True, sort_keys=False, width=1000), encoding="utf-8")
        return self._registry.commit([path], message)
