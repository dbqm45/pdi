"""Strażnik założeń, krok 1: parowanie sygnałów z decyzjami (docs/plan-straznik-zalozen.md §1 p. 1; D-Z1, DM8–DM10).

Nowa informacja z suity (sygnał) może spełnić warunek `invalidated_if` założenia nośnego obowiązującej decyzji.
O tym, czy warunek jest spełniony, rozstrzyga model w sesji agenta (krok 2 planu); pdi modelu nie wywołuje. Tutaj
pdi tylko wybiera decyzje-kandydatów, żeby model oceniał kilka par, a nie cały rejestr:

- **sygnał** — `metric.breached` (tf), `tests.completed` z wynikiem innym niż `passed` (DI Quality) i nowe zgłoszenie
  (PRB, każda droga przez `ProblemStore.record`), sprowadzone do jednego kształtu (`signal_from_event`,
  `signal_from_problem`);
- **kandydat** — decyzja obowiązująca (`status: recorded`) z co najmniej jednym założeniem nośnym, powiązana z
  sygnałem: ta sama zmiana (`links.chg`), usługa (nazwana w sygnale albo z katalogu usług po repozytorium sygnału lub
  zmiany) w `dependencies` albo `applies_to.components`, metryka (`success_metric.metric` albo nazwa w tekście
  założenia nośnego), ścieżka pasująca do `applies_to.paths`, a dla zgłoszeń także ten sam `project`;
- **kolejka** — `guardian/pending/<sygnał>.json` z sygnałem i kandydatami; sygnał bez kandydatów nie trafia nigdzie.
  Wpis jest załatwiony (`done`), gdy model ocenił każdego kandydata (propozycja albo odrzucenie); zostaje w tym samym
  pliku, a `pending` go pomija. Każda ocena modelu trafia też do `guardian/log.jsonl` (miary, krok 6 planu).

Kolejność kandydatów: najsilniejsze powiązanie (zmiana, usługa, metryka, ścieżka, projekt), potem nowsza decyzja;
najwyżej `MAX_CANDIDATES`. Plik kolejki zapisuje się bez commita — commit robi ten, kto przyjął sygnał, razem ze
swoim plikiem.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, TypeAlias

from pdi import applies_to, capture, service_catalog
from pdi.registry import Registry

Signal: TypeAlias = dict[str, Any]
Candidate: TypeAlias = dict[str, Any]

PENDING_DIR = Path("guardian") / "pending"
LOG_FILE = Path("guardian") / "log.jsonl"
KIND = "basis_invalidated"  # rodzaj pozycji skrzynki
DECISION_TYPE = "decision.basis_review"
OUTCOMES = ("holds", "reconsider")
# Ocena trafności przy zamknięciu (dokument 12 §4.3): trafne, nietrafne, już wiedziałem, bez znaczenia.
ACCURACY = ("accurate", "inaccurate", "already_known", "irrelevant")
REPORTER = "pdi-guardian"
WEEK_DAYS = 7
# Wartości startowe (DM9): w kodzie, zmieniane po danych, docelowo w operating modelu.
DEVIATION_THRESHOLD = 0.20
WEEKLY_BUDGET = 3
MAX_SIGNAL = 300
MAX_REASONING = 1000
LEVELS = (0, 1, 2, 3)
ROUTES = {0: "log", 1: "digest", 2: "inbox", 3: "inbox"}
MAX_CANDIDATES = 10
# Miary i kryterium zatrzymania (plan §Miary, DM9) — zapisane przed pierwszym uruchomieniem, nie zmieniane po fakcie.
WINDOW = 30  # trafność i szum z ostatnich 30 ocenionych pozycji
TARGET_ACCURACY = 0.60
TARGET_NOISE = 0.25
STOP_AFTER = 30
STOP_ACCURACY = 0.40
STOP_NOISE = 0.40
NOISE = ("inaccurate", "irrelevant")
SIGNAL_EVENTS = ("metric.breached", "tests.completed")
PASSED = "passed"
# Siła powiązania: mniejsza liczba — silniejsze.
_RANK = {"change": 0, "service": 1, "metric": 2, "path": 3, "project": 4}
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")
_ID_NUMBER = re.compile(r"-(\d+)$")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


# --- sygnały ---


def _signal(**fields: Any) -> Signal:
    base: Signal = {
        "change": None,
        "repos": [],
        "services": [],
        "metric": None,
        "paths": [],
        "project": None,
        "ref": None,
    }
    return {**base, **fields}


def signal_from_event(event: dict[str, Any]) -> Signal | None:
    """Sygnał ze zdarzenia kontraktu; None, gdy zdarzenie nie jest sygnałem dla strażnika."""
    p = event["payload"]
    common = {"id": event["id"], "type": event["type"], "source": event["source"], "at": event["occurred_at"]}
    if event["type"] == "metric.breached":
        where = f" ({p['service']})" if p.get("service") else ""
        window = f", okno {p['window']}" if p.get("window") else ""
        text = f"Metryka {p['metric']}{where}: {p['value']} wobec progu {p['threshold']}{window}."
        if p.get("diagnosis"):
            text += f" {p['diagnosis']}"
        return _signal(
            **common,
            text=text,
            change=p.get("change"),
            services=[p["service"]] if p.get("service") else [],
            metric=p["metric"],
        )
    if event["type"] == "tests.completed" and p["outcome"] != PASSED:
        subject, counts = p["subject"], p["counts"]
        where = ", ".join(x for x in (f"{subject['repo']}@{subject['commit'][:12]}", subject.get("environment")) if x)
        errored = f", {counts['errored']} z błędem" if counts.get("errored") else ""
        lines = [f"Testy: {p['outcome']} ({where}): {counts['failed']} nie przeszło{errored}, z {counts['total']}."]
        lines += [
            f"{f['test']}{' (znany jako niestabilny)' if f.get('flaky') is True else ''}: {f['message']}"
            for f in p.get("failures", [])
            if f.get("message")
        ]
        return _signal(
            **common,
            text="\n".join(lines),
            change=p.get("change"),
            repos=[subject["repo"]],
            ref=p.get("report_url"),
        )
    return None


def signal_from_problem(problem: dict[str, Any]) -> Signal:
    """Sygnał z nowego zgłoszenia (PRB)."""
    labels = (
        ("title", ""),
        ("who", "Kto: "),
        ("cannot", "Nie może: "),
        ("impact", "Skutek: "),
        ("frequency", "Jak często: "),
        ("workaround", "Obejście: "),
        ("proposed_solution", "Propozycja: "),
    )
    text = "\n".join(f"{label}{problem[key]}" for key, label in labels if problem.get(key))
    return _signal(
        id=problem["id"],
        type="problem",
        source=problem.get("channel") or "pdi",
        at=problem.get("reported_at"),
        text=text,
        change=problem.get("change"),
        project=problem.get("project"),
        ref=problem.get("source_url"),
    )


# --- kandydaci ---


def _fold(values: Iterable[Any]) -> set[str]:
    return {str(v).casefold() for v in values if v}


def _catalog_services(catalog: dict[str, Any] | None, repos: Iterable[str]) -> set[str]:
    if not catalog or not repos:
        return set()
    return _fold(row["service"] for row in service_catalog.owners_for_repos(catalog, list(repos)))


def _load_bearing(decision: dict[str, Any]) -> list[dict[str, Any]]:
    return [a for a in decision.get("assumptions") or () if a.get("load_bearing") is True]


def _names_metric(metric: str, text: str) -> bool:
    return re.search(rf"(?<![\w]){re.escape(metric.casefold())}(?![\w])", text.casefold()) is not None


def _links(signal: Signal, decision: dict[str, Any], services: set[str]) -> list[str]:
    via: list[str] = []
    if signal.get("change") and (decision.get("links") or {}).get("chg") == signal["change"]:
        via.append("change")
    scope = decision.get("applies_to") or {}
    theirs = _fold([*(decision.get("dependencies") or ()), *(scope.get("components") or ())])
    via += [f"service:{s}" for s in sorted(services & theirs)]
    metric = signal.get("metric")
    if metric:
        success = (decision.get("success_metric") or {}).get("metric")
        texts = (f"{a['statement']} {a['invalidated_if']}" for a in _load_bearing(decision))
        if (success and str(success).casefold() == metric.casefold()) or any(_names_metric(metric, t) for t in texts):
            via.append("metric")
    hit = applies_to.matched(decision, signal.get("paths") or (), ())
    if hit:
        via += [f"path:{p}" for p in hit["paths"]]
    if signal["type"] == "problem" and signal.get("project") and decision.get("project") == signal["project"]:
        via.append("project")
    return via


def _number(decision_id: str) -> int:
    found = _ID_NUMBER.search(decision_id)
    return int(found.group(1)) if found else 0


def candidates(
    signal: Signal, decisions: Iterable[dict[str, Any]], *, catalog: dict[str, Any] | None = None
) -> list[Candidate]:
    """Decyzje-kandydaci dla sygnału, najsilniej powiązane pierwsze; `via` nazywa każde powiązanie."""
    services = _fold(signal.get("services") or ()) | _catalog_services(catalog, signal.get("repos") or ())
    found: list[tuple[int, Candidate]] = []
    for d in decisions:
        assumptions = _load_bearing(d)
        if d.get("status") != "recorded" or not assumptions:
            continue
        via = _links(signal, d, services)
        if not via:
            continue
        candidate: Candidate = {
            "decision": d["id"],
            "statement": d.get("statement"),
            "decided_at": d.get("decided_at"),
            "via": via,
            "assumptions": [{"statement": a["statement"], "invalidated_if": a["invalidated_if"]} for a in assumptions],
        }
        found.append((min(_RANK[v.split(":", 1)[0]] for v in via), candidate))
    found.sort(key=lambda rc: (str(rc[1]["decided_at"] or ""), _number(rc[1]["decision"])), reverse=True)
    found.sort(key=lambda rc: rc[0])
    return [c for _, c in found[:MAX_CANDIDATES]]


# --- kolejka ---


def _file_name(signal_id: str) -> str:
    safe = _UNSAFE.sub("_", signal_id).lstrip(".") or "signal"
    if safe != signal_id:
        safe += "-" + hashlib.sha256(signal_id.encode()).hexdigest()[:8]
    return f"{safe}.json"


def _with_change_repos(registry: Registry, signal: Signal) -> Signal:
    if not signal.get("change"):
        return signal
    repos = [*signal.get("repos", [])]
    repos += [r for r in service_catalog.change_repos(registry, signal["change"]) if r not in repos]
    return {**signal, "repos": repos}


def _catalog(registry: Registry) -> dict[str, Any] | None:
    try:
        return service_catalog.load(registry)
    except service_catalog.InvalidCatalog:
        return None  # zły katalog nie zatrzymuje strażnika; usług po repozytorium wtedy nie ma


def watch(registry: Registry, signal: Signal) -> Path | None:
    """Zapisuje sygnał z kandydatami w kolejce (bez commita); None, gdy nie ma kandydatów albo sygnał już był."""
    path = registry.root / PENDING_DIR / _file_name(str(signal["id"]))
    if path.exists():
        return None
    signal = _with_change_repos(registry, signal)
    found = candidates(signal, registry.decisions(), catalog=_catalog(registry))
    if not found:  # do miary „odsetek sygnałów z kandydatami”: sam wpis w logu, bez kolejki
        return append_log(
            registry, {"at": _stamp(registry.now()), "signal_source": signal["id"], "route": "no_candidates"}
        )
    entry = {"signal": signal, "candidates": found, "queued_at": _stamp(registry.now())}
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as f:
            json.dump(entry, f, ensure_ascii=False, indent=2)
            f.write("\n")
    except FileExistsError:
        return None
    return path


def _stamp(at: datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def pending(registry: Registry) -> list[dict[str, Any]]:
    """Sygnały czekające na ocenę, od najstarszego."""
    folder = registry.root / PENDING_DIR
    if not folder.is_dir():
        return []
    entries = [json.loads(p.read_text(encoding="utf-8")) for p in folder.glob("*.json")]
    entries = [e for e in entries if not e.get("done")]
    return sorted(entries, key=lambda e: (e["queued_at"], str(e["signal"]["id"])))


def pending_report(registry: Registry) -> dict[str, Any]:
    """Kolejka dla modelu (`guardian_pending`, `pdi-records guardian pending`): sygnały od najstarszego."""
    signals = [{**e, "handled": e.get("handled", {})} for e in pending(registry)]
    return {
        "count": len(signals),
        "oldest_queued_at": signals[0]["queued_at"] if signals else None,
        "stopped": stop_reason(items(registry), read_log(registry)),
        "signals": signals,
    }


# --- miary i kryterium zatrzymania (krok 6; plan §Miary, DM9) ---


def items(registry: Registry) -> list[dict[str, Any]]:
    """Wszystkie pozycje strażnika w skrzynce (otwarte i zamknięte)."""
    from pdi.inbox import Inbox  # skrzynka importuje ten moduł

    return [i for i in Inbox(registry).items(status=None) if i.get("kind") == KIND]


def _share(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def _rated(found: list[dict[str, Any]], since: str = "") -> list[dict[str, Any]]:
    """Zamknięte pozycje strażnika z oceną trafności, od najstarszego zamknięcia."""
    rated = [
        i
        for i in found
        if i.get("kind") == KIND and i.get("accuracy") in ACCURACY and str(i.get("decided_at") or "") > since
    ]
    return sorted(rated, key=lambda i: (str(i.get("decided_at")), str(i["id"])))


def _resumed_at(log: list[dict[str, Any]]) -> str:
    return max((str(line.get("at") or "") for line in log if line.get("route") == "resumed"), default="")


def stop_reason(found: list[dict[str, Any]], log: list[dict[str, Any]]) -> str | None:
    """Kryterium zatrzymania (DM9): po 30 ocenionych pozycjach od ostatniego wznowienia trafność poniżej 40% albo szum
    powyżej 40% → tryb tylko-log; powód albo None. Wznowienie (`resumed` w logu) zaczyna liczenie od nowa."""
    rated = _rated(found, _resumed_at(log))
    if len(rated) < STOP_AFTER:
        return None
    last = Counter(str(i["accuracy"]) for i in rated[-STOP_AFTER:])
    accuracy = last["accurate"] / STOP_AFTER
    noise = sum(last[a] for a in NOISE) / STOP_AFTER
    broken = []
    if accuracy < STOP_ACCURACY:
        broken.append(f"trafność {accuracy:.0%} < {STOP_ACCURACY:.0%}")
    if noise > STOP_NOISE:
        broken.append(f"szum {noise:.0%} > {STOP_NOISE:.0%}")
    if not broken:
        return None
    return f"po {STOP_AFTER} ocenionych pozycjach: " + ", ".join(broken) + " — tryb tylko-log do przeglądu metody"


def measures(found: list[dict[str, Any]], log: list[dict[str, Any]], *, now: datetime, queued: int) -> dict[str, Any]:
    """Miary strażnika (plan §Miary): trafność, szum i „już wiedziałem” z ostatnich `WINDOW` ocenionych pozycji;
    obciążenie — pozycje na decydenta z ostatnich 7 dni; odsetek sygnałów z kandydatami; stan zatrzymania."""
    mine = [i for i in found if i.get("kind") == KIND]
    window = _rated(mine)[-WINDOW:]
    counts = Counter(str(i["accuracy"]) for i in window)
    since = _stamp(now - timedelta(days=WEEK_DAYS))
    load = Counter(str(i.get("decider") or "?") for i in mine if str(i.get("received_at") or "") >= since)
    heaviest = max(load.values(), default=0)
    without = sum(1 for line in log if line.get("route") == "no_candidates")
    return {
        "window": WINDOW,
        "rated": len(window),
        "closed_total": sum(1 for i in mine if i.get("status") != "open"),
        "open": sum(1 for i in mine if i.get("status") == "open"),
        "counts": {a: counts[a] for a in ACCURACY},
        "accuracy": _share(counts["accurate"], len(window)),
        "noise": _share(sum(counts[a] for a in NOISE), len(window)),
        "already_known": _share(counts["already_known"], counts["accurate"] + counts["already_known"]),
        "load": {"days": WEEK_DAYS, "per_decider": dict(load), "max": heaviest, "warn": heaviest > WEEKLY_BUDGET},
        "signals": {
            "with_candidates": queued,
            "without_candidates": without,
            "share": _share(queued, queued + without),
        },
        "targets": {"accuracy": TARGET_ACCURACY, "noise": TARGET_NOISE, "load": WEEKLY_BUDGET},
        "stopped": stop_reason(mine, log),
    }


def report(registry: Registry, *, now: datetime) -> dict[str, Any]:
    """`measures` z rejestru: pozycje skrzynki, log strażnika i liczba sygnałów, które trafiły do kolejki."""
    folder = registry.root / PENDING_DIR
    queued = sum(1 for _ in folder.glob("*.json")) if folder.is_dir() else 0
    return measures(items(registry), read_log(registry), now=now, queued=queued)


NEXT_STEP = {
    "inbox": "Pozycja czeka na decydenta w konsoli pdi (Skrzynka); nie zamykaj jej sam.",
    "attach": "Sygnał dopisany jako dowód do otwartej pozycji w konsoli pdi (Skrzynka).",
    "digest": "Bez pozycji w Skrzynce: trafi do dziennego skrótu (poziom 1 albo wyczerpany budżet tygodnia).",
    "log": "Tylko w logu strażnika (poziom 0).",
}


def entry(registry: Registry, signal_id: str) -> dict[str, Any] | None:
    """Wpis kolejki dla sygnału, także załatwiony; None, gdy sygnału nie było."""
    path = registry.root / PENDING_DIR / _file_name(signal_id)
    if not signal_id or not path.is_file():
        return None
    found: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return found


def mark_handled(registry: Registry, signal_id: str, decision: str, route: str, *, at: str) -> Path:
    """Zapisuje ocenę kandydata; gdy każdy kandydat jest oceniony, wpis dostaje `done` i znika z `pending`."""
    path = registry.root / PENDING_DIR / _file_name(signal_id)
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("handled", {})[decision] = route
    if not data.get("done") and all(c["decision"] in data["handled"] for c in data["candidates"]):
        data["done"] = at
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def append_log(registry: Registry, line: dict[str, Any]) -> Path:
    path = registry.root / LOG_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    return path


def read_log(registry: Registry) -> list[dict[str, Any]]:
    path = registry.root / LOG_FILE
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# --- sprawdzenie propozycji modelu (krok 2; plan §1 p. 3 i §2) ---


class ProposalRefused(ValueError):
    """Propozycja modelu nie przeszła sprawdzenia; treść wymienia wszystkie powody."""


def _field_problems(proposal: dict[str, Any]) -> list[str]:
    problems = [
        f"brak {name}"
        for name in ("decision", "assumption", "signal_source", "signal", "quote", "reasoning")
        if not isinstance(proposal.get(name), str) or not proposal[name].strip()
    ]
    if isinstance(proposal.get("signal"), str) and len(proposal["signal"]) > MAX_SIGNAL:
        problems.append(f"signal: najwyżej {MAX_SIGNAL} znaków — jedno zdanie o tym, co się stało")
    if isinstance(proposal.get("reasoning"), str) and len(proposal["reasoning"]) > MAX_REASONING:
        problems.append(f"reasoning: najwyżej {MAX_REASONING} znaków")
    level = proposal.get("attention_level")
    if isinstance(level, bool) or level not in LEVELS:
        problems.append("attention_level: liczba 0, 1, 2 albo 3")
    return problems


def _numbers(text: str) -> list[float]:
    return [float(n.replace(",", ".")) for n in _NUMBER.findall(text)]


def _has_number(value: float, text: str) -> bool:
    return any(abs(n - value) <= 1e-9 * max(1.0, abs(value)) for n in _numbers(text))


def _ratio(assumed: float, observed: float) -> float:
    """Względne odchylenie; od zera każde odchylenie jest nieskończenie duże."""
    if not assumed:
        return 0.0 if observed == assumed else float("inf")
    return abs(observed - assumed) / abs(assumed)


def _deviation(raw: Any, assumption: dict[str, Any], signal_text: str) -> tuple[dict[str, Any] | None, list[str]]:
    """Odchylenie od wartości z założenia; obie liczby muszą stać w tekstach, z których pochodzą."""
    if raw is None:
        return None, []
    numeric = isinstance(raw, dict) and all(
        isinstance(raw.get(k), int | float) and not isinstance(raw.get(k), bool) for k in ("assumed", "observed")
    )
    if not numeric:
        return None, ["deviation: {assumed: liczba z założenia, observed: liczba z sygnału}"]
    assumed, observed = float(raw["assumed"]), float(raw["observed"])
    problems = []
    if not _has_number(assumed, f"{assumption['statement']} {assumption['invalidated_if']}"):
        problems.append(f"deviation.assumed: liczby {raw['assumed']} nie ma w założeniu ani w jego warunku")
    if not _has_number(observed, signal_text):
        problems.append(f"deviation.observed: liczby {raw['observed']} nie ma w treści sygnału")
    ratio = _ratio(assumed, observed)
    return {"assumed": assumed, "observed": observed, "ratio": ratio}, problems


def check_proposal(
    proposal: dict[str, Any],
    *,
    entry: dict[str, Any] | None,
    decision: dict[str, Any] | None,
    open_pairs: dict[tuple[str, str], str] | None = None,
    recent_for_decider: int = 0,
    stopped: str | None = None,
) -> dict[str, Any]:
    """Sprawdza propozycję „podstawa decyzji unieważniona” i wyznacza jej drogę.

    `entry` — wpis kolejki dla `signal_source` (None, gdy go nie ma); `decision` — aktualny wpis rejestru (None,
    gdy decyzji nie ma);
    `open_pairs` — otwarte pozycje strażnika (decyzja, założenie) → ID pozycji; `recent_for_decider` — ile pozycji
    poziomu 2–3 strażnik wysłał decydentowi w ostatnim tygodniu; `stopped` — powód trybu tylko-log (DM9), wtedy
    każda propozycja idzie do logu z poziomem 0. Droga: `inbox` (poziom 2–3), `digest` (poziom 1
    albo wyczerpany budżet), `log` (poziom 0), `attach` (para już otwarta — sygnał dochodzi jako dowód).
    """
    problems = _field_problems(proposal)
    if problems:
        raise ProposalRefused("; ".join(problems))
    if entry is None:
        raise ProposalRefused(f"sygnału {proposal['signal_source']} nie ma w kolejce strażnika (guardian_pending)")
    signal = entry["signal"]
    if proposal["signal_source"] != signal["id"]:
        raise ProposalRefused(
            f"signal_source {proposal['signal_source']} nie zgadza się z sygnałem z kolejki {signal['id']}"
        )
    if decision is None:
        raise ProposalRefused(f"w rejestrze nie ma decyzji {proposal['decision']}")
    if proposal["decision"] != decision["id"]:
        raise ProposalRefused(f"decision {proposal['decision']} nie zgadza się z wpisem rejestru {decision['id']}")
    if decision["id"] not in {c["decision"] for c in entry["candidates"]}:
        raise ProposalRefused(f"{decision['id']} nie jest kandydatem sygnału {signal['id']}")
    if decision.get("status") != "recorded":
        later = f" (zastąpiona przez {decision['superseded_by']})" if decision.get("superseded_by") else ""
        raise ProposalRefused(f"{decision['id']} już nie obowiązuje{later}")

    wanted = capture.normalize(proposal["assumption"])
    same = [a for a in decision.get("assumptions") or () if capture.normalize(a["statement"]) == wanted]
    if not same:
        raise ProposalRefused(f"w {decision['id']} nie ma założenia „{proposal['assumption'].strip()}” (dosłownie)")
    assumption = same[0]
    if assumption.get("load_bearing") is not True:
        raise ProposalRefused(f"założenie „{assumption['statement']}” nie jest nośne — strażnik pilnuje tylko nośnych")

    problem = capture.quote_problem(proposal["quote"], signal["text"])
    if problem:
        raise ProposalRefused(problem.replace("w tekście rozmowy", "w treści sygnału"))
    deviation, problems = _deviation(proposal.get("deviation"), assumption, signal["text"])
    if problems:
        raise ProposalRefused("; ".join(problems))

    requested = int(proposal["attention_level"])
    level, notes = requested, []
    if deviation is not None and deviation["ratio"] < DEVIATION_THRESHOLD and level > 1:
        level = 1
        notes.append(
            f"odchylenie {deviation['ratio']:.0%} od wartości z założenia jest mniejsze niż "
            f"{DEVIATION_THRESHOLD:.0%} — najwyżej poziom 1"
        )
    route = ROUTES[level]
    if route == "inbox" and recent_for_decider >= WEEKLY_BUDGET:
        route = "digest"
        notes.append(f"budżet {WEEKLY_BUDGET} pozycji strażnika na decydenta na tydzień wyczerpany — w skrócie")
    checked: dict[str, Any] = {
        "decision": decision["id"],
        "assumption": {"statement": assumption["statement"], "invalidated_if": assumption["invalidated_if"]},
        "signal_source": signal["id"],
        "signal": proposal["signal"].strip(),
        "signal_text": signal["text"],
        "quote": proposal["quote"].strip(),
        "reasoning": proposal["reasoning"].strip(),
        "requested_level": requested,
        "attention_level": level,
        "route": route,
        "notes": notes,
    }
    if deviation is not None:
        checked["deviation"] = deviation
    pair = (decision["id"], assumption["statement"])
    if stopped:
        checked["route"], checked["attention_level"] = "log", 0
        notes.append(f"strażnik w trybie tylko-log: {stopped}")
    elif open_pairs and pair in open_pairs and level >= 1:
        checked["route"], checked["attach_to"] = "attach", open_pairs[pair]
    return checked


def check_dismissal(entry: dict[str, Any] | None, signal_id: str, decision: str, reason: str) -> None:
    """Model odrzuca parę sygnał–decyzja: sygnał musi być w kolejce, decyzja jego kandydatem, a powód podany."""
    if not str(reason or "").strip():
        raise ProposalRefused("brak reason — krótki powód, dlaczego sygnał nie dotyczy założeń tej decyzji")
    if len(reason) > MAX_REASONING:
        raise ProposalRefused(f"reason: najwyżej {MAX_REASONING} znaków")
    if entry is None:
        raise ProposalRefused(f"sygnału {signal_id} nie ma w kolejce strażnika (guardian_pending)")
    if decision not in {c["decision"] for c in entry["candidates"]}:
        raise ProposalRefused(f"{decision} nie jest kandydatem sygnału {signal_id}")


# --- pozycja w skrzynce i decyzja (krok 3; plan §3) ---


def _short(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:8]


def item_id(decision: str, assumption: str, signal_id: str) -> str:
    return f"guardian-{decision}-{_short(capture.normalize(assumption))}-{_short(signal_id)}"


def signal_record(checked: dict[str, Any], entry: dict[str, Any], *, at: str) -> dict[str, Any]:
    """Sygnał przy pozycji: co się stało, cytat, ocena modelu i jej poziom."""
    signal = entry["signal"]
    out: dict[str, Any] = {
        "source": signal["id"],
        "type": signal["type"],
        "text": signal["text"],
        "ref": signal.get("ref"),
        "signal": checked["signal"],
        "quote": checked["quote"],
        "reasoning": checked["reasoning"],
        "attention_level": checked["attention_level"],
        "requested_level": checked["requested_level"],
        "notes": checked["notes"],
        "at": at,
    }
    if "deviation" in checked:
        out["deviation"] = checked["deviation"]
    return out


def new_item(checked: dict[str, Any], decision: dict[str, Any], signal: dict[str, Any], *, at: str) -> dict[str, Any]:
    statement = checked["assumption"]["statement"]
    # adresaci (N1): typ przeglądanej decyzji wybiera decydenta z operating modelu, a bez niego — autor decyzji
    who = {
        k: decision[s]
        for k, s in (("reviewed_type", "decision_type"), ("decider_id", "decided_by_id"))
        if decision.get(s)
    }
    return {
        "id": item_id(decision["id"], statement, checked["signal_source"]),
        "kind": KIND,
        "status": "open",
        "change": (decision.get("links") or {}).get("chg"),
        "source": "pdi",
        "release": None,
        "received_at": at,
        "summary": (
            f"{decision['id']}: założenie „{statement}” może już nie obowiązywać — {checked['signal']} "
            f"(poziom {checked['attention_level']})."
        ),
        "decision": decision["id"],
        "decision_statement": decision.get("statement"),
        "decision_kind": decision.get("kind"),
        "project": decision.get("project"),
        "decider": str(decision.get("decided_by") or ""),
        "assumption": checked["assumption"],
        "attention_level": checked["attention_level"],
        "signals": [signal],
        **who,
    }


def attach(item: dict[str, Any], signal: dict[str, Any]) -> dict[str, Any]:
    """Kolejny sygnał dla otwartej pary decyzja–założenie: dowód więcej, poziom najwyższy z sygnałów."""
    signals = [*item["signals"], signal]
    return {**item, "signals": signals, "attention_level": max(s["attention_level"] for s in signals)}


def basis_invalidated_event(item: dict[str, Any], *, at: str, version: str) -> dict[str, Any]:
    """Zdarzenie kontraktu `decision.basis_invalidated` (D-Z1) dla pierwszego sygnału pozycji."""
    first = item["signals"][0]
    return {
        "id": f"decision.basis_invalidated-{item['id']}",
        "type": "decision.basis_invalidated",
        "occurred_at": at,
        "source": "pdi",
        "contract_version": version,
        "payload": {
            "decision": item["decision"],
            "assumption": item["assumption"]["statement"],
            "signal": first["signal"],
            "signal_source": first["source"],
            "attention_level": item["attention_level"],
        },
    }


def decision_fields(item: dict[str, Any], draft: dict[str, Any]) -> dict[str, Any]:
    """Pola decyzji przeglądu podstawy: rodzaj jak decyzja przeglądana, zależność od niej, sygnały i ocena modelu."""
    evidence = list(draft.get("evidence") or [])
    for s in item["signals"]:
        seen: dict[str, Any] = {"text": s["text"], "epistemic_status": "observation"}
        if s.get("ref"):
            seen["source_url"] = s["ref"]
        evidence += [seen, {"text": s["reasoning"], "epistemic_status": "ai_inference"}]
    deps = list(draft.get("dependencies") or [])
    return {
        "kind": item.get("decision_kind") or "other",
        "dependencies": deps if item["decision"] in deps else [*deps, item["decision"]],
        "evidence": evidence,
    }


def problem_draft(item: dict[str, Any], review: str) -> dict[str, Any]:
    """Zgłoszenie „ponownie rozważyć DEC-n” po wyniku `reconsider` (DM10)."""
    dec, statement = item["decision"], item["assumption"]["statement"]
    last = item["signals"][-1]
    evidence = [{"text": f"{review}: podstawa {dec} do ponownego rozważenia.", "epistemic_status": "observation"}]
    for s in item["signals"]:
        seen: dict[str, Any] = {"text": f"{s['source']}: {s['quote']}", "epistemic_status": "observation"}
        if s.get("ref"):
            seen["source_url"] = s["ref"]
        evidence.append(seen)
    draft: dict[str, Any] = {
        "kind": "problem",
        "category": "enhancement",
        "title": f"Ponownie rozważyć {dec}: {item.get('decision_statement') or statement}"[:200],
        "who": f"Decydent {dec}" + (f" ({item['decider']})" if item.get("decider") else ""),
        "cannot": f"Polegać na założeniu „{statement}”",
        "impact": f"Decyzja {dec} może nie mieć już podstaw: {last['signal']}",
        "reporter": REPORTER,
        "channel": "operate",
        "evidence": evidence,
    }
    if item.get("project"):
        draft["project"] = item["project"]
    return draft
