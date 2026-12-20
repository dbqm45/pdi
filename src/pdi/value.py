"""AN3: pomiar wartości — autonomia obok jakości, kosztu i przepływu, tydzień po tygodniu.

Plan: docs/plan-an3-pomiar-wartosci.md.

M11 (AN8, docs/plan-an8-zmeczenie-zatwierdzaniem.md): udział zmierzonych zatwierdzeń na bramkach szybszych, niż da się
przeczytać artefakt (`pdi.process.is_stamp`), z wpisów `gate.decided` historii zmian.

Czyste reguły, bez plików i sieci: wywołujący podaje decyzje z rejestru, stany zmian, przebiegi agentów oraz, gdy
ShipScope jest ustawiony, odpowiedzi `/flow` i dni z `/metrics`. Każda miara ma podstawę (`basis`, mianownik); bez
danych wartość to None, nigdy 0%. Miary dla systemu, nigdy dla osoby: wynik nie zawiera nazwisk, loginów ani treści
decyzji. Tygodnie ISO (poniedziałek–niedziela, UTC), osiem jak w G7 (decyzja V1).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from statistics import median
from typing import Any

from pdi import delays, process, quality
from pdi import incidents as incident_rules

WEEKS = quality.WEEKS
MIN_GROUP = 5  # tyle zmian w grupie M9, by porównanie miało sens
OUTCOMES_KNOWN = ("met", "not_met")


def window(now: datetime) -> tuple[str, str]:
    """Zakres dni (od, do włącznie) ośmiu tygodni widoku — o tyle pytać ShipScope."""
    return quality.window(now)


def _share(hits: int, basis: int) -> dict[str, Any]:
    return {"value": round(hits / basis, 2) if basis else None, "basis": basis}


def _median(values: Sequence[float]) -> dict[str, Any]:
    return {"value": round(float(median(values)), 2) if values else None, "basis": len(values)}


def _weeks(now: datetime) -> list[tuple[datetime, datetime]]:
    start, _ = window(now)
    first = datetime.fromisoformat(start).replace(tzinfo=UTC)
    return [(first + timedelta(weeks=i), first + timedelta(weeks=i + 1)) for i in range(WEEKS)]


def _in(at: datetime | None, start: datetime, end: datetime) -> bool:
    return at is not None and start <= at < end


def _impact_outcomes(states: Sequence[dict[str, Any]]) -> list[tuple[str, datetime | None, str]]:
    """(zmiana, chwila, wynik) ostatniej potwierdzonej oceny skutku każdej zmiany."""
    out = []
    for s in states:
        entries = [h for h in s.get("history") or [] if h.get("what") == "impact.reviewed" and h.get("outcome")]
        if entries:
            last = entries[-1]
            out.append((str(s.get("change")), delays.parse_at(last.get("at")), str(last["outcome"])))
    return out


def _changes(runs: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Zakończone przebiegi zebrane po zmianie: koszt, repozytoria, przekazanie człowiekowi, koniec ostatniego."""
    out: dict[str, dict[str, Any]] = {}
    for r in runs:
        at = delays.parse_at(r.get("finished_at"))
        if at is None or not r.get("change"):
            continue
        c = out.setdefault(
            str(r["change"]), {"cost": 0.0, "repos": set(), "reviewed": False, "needs_human": False, "end": at}
        )
        c["cost"] += _cost(r)
        if r.get("repo"):
            c["repos"].add(str(r["repo"]))
        review = r.get("review")
        if isinstance(review, dict):
            c["reviewed"] = True
            c["needs_human"] = c["needs_human"] or review.get("status") == "needs_human"
        c["end"] = max(c["end"], at)
    return out


def _measured_approvals(states: Sequence[dict[str, Any]]) -> list[tuple[datetime | None, bool]]:
    """M11: (chwila, pieczątka?) każdego zatwierdzenia na bramce z pomiarem czasu (`read`, AN8); decyzje bez pomiaru
    (ze spotkania, sprzed pomiaru) są poza podstawą."""
    out = []
    for s in states:
        for h in s.get("history") or []:
            read = h.get("read")
            if h.get("what") != "gate.decided" or h.get("outcome") != "approved" or not isinstance(read, dict):
                continue
            if isinstance(read.get("seconds"), int):
                out.append((delays.parse_at(h.get("at")), process.is_stamp(h)))
    return out


def _overturned_by_human(d: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> bool:
    """M2: decyzję automatu zastąpiła decyzja człowieka (bez `automation`)."""
    later = by_id.get(str(d.get("superseded_by")))
    return d.get("status") == "superseded" and later is not None and not later.get("automation")


def _cost(r: dict[str, Any]) -> float:
    cost = r.get("cost_usd")
    return float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) and cost > 0 else 0.0


def report(
    decisions: Sequence[dict[str, Any]],
    states: Sequence[dict[str, Any]],
    runs: Sequence[dict[str, Any]],
    flow: dict[str, Any] | None,
    days: Sequence[dict[str, Any]] | None,
    *,
    now: datetime,
    project: str | None = None,
    shipscope_error: str | None = None,
    incidents: Sequence[dict[str, Any]] = (),
) -> dict[str, Any]:
    """Miary M1–M11 dla ośmiu tygodni (od najstarszego), autonomia per typ decyzji i porównanie zmian w kilku repo.

    `flow` to odpowiedź ShipScope `/flow`, `days` — dni z `/metrics`; None, gdy ShipScope nie jest ustawiony albo nie
    odpowiedział (wtedy `shipscope_error` mówi dlaczego, bez tokenu). `project` zawęża decyzje do jednego projektu.
    `incidents` to rekordy incydentów rejestru (AN2): liczba otwartych w tygodniu i M10, mediana godzin od otwarcia
    do rozwiązania incydentów rozwiązanych w tygodniu; jak CFR dotyczą całej organizacji, nie projektu. M11 (`stamped`)
    liczy zatwierdzenia na bramkach ze stanów zmian; zmiana nie ma projektu, więc też dla całej organizacji."""
    if project is not None:
        decisions = [d for d in decisions if d.get("project") == project]
    by_id = {str(d.get("id")): d for d in decisions}
    weeks_span = _weeks(now)
    whole = (weeks_span[0][0], weeks_span[-1][1])
    dated = [(d, delays.parse_at(d.get("decided_at"))) for d in decisions]
    outcomes = _impact_outcomes(states)
    changes = _changes(runs)
    finished = [(r, delays.parse_at(r.get("finished_at"))) for r in runs]
    flow_items = [
        (delays.parse_at(i.get("firstProdAt")), i.get("flowDays"))
        for i in (flow or {}).get("items") or []
        if isinstance(i, dict)
    ]
    by_day = {str(d.get("date")): d for d in days or []}
    opened = [delays.parse_at(i.get("opened_at")) for i in incidents]
    approvals = _measured_approvals(states)
    restored = [
        (delays.parse_at(i.get("resolved_at")), minutes / 60)
        for i in incidents
        if (minutes := incident_rules.restore_minutes(i)) is not None
    ]

    def period(start: datetime, end: datetime) -> dict[str, Any]:
        in_span = [d for d, at in dated if _in(at, start, end)]
        automated = [d for d in in_span if d.get("automation")]
        overturned = [d for d in automated if _overturned_by_human(d, by_id)]
        drafts = [d for d in in_span if d.get("drafted_by") == "ai" and isinstance(d.get("draft_edited"), bool)]
        span_outcomes = [o for _, at, o in outcomes if _in(at, start, end)]
        known = [o for o in span_outcomes if o in OUTCOMES_KNOWN]
        span_runs = [r for r, at in finished if _in(at, start, end)]
        reviews = [r["review"] for r in span_runs if isinstance(r.get("review"), dict)]
        span_changes = [c for c in changes.values() if _in(c["end"], start, end)]
        row: dict[str, Any] = {
            "from": start.date().isoformat(),
            "to": (end - timedelta(days=1)).date().isoformat(),
            "decisions": len(in_span),
            "autonomy": _share(len(automated), len(in_span)),
            "intervention": _share(len(overturned), len(automated)),
            "drafts_unedited": _share(sum(1 for d in drafts if d["draft_edited"] is False), len(drafts)),
            "not_met": _share(known.count("not_met"), len(known)),
            "outcome_unknown": span_outcomes.count("unknown"),
            "needs_human": _share(sum(1 for v in reviews if v.get("status") == "needs_human"), len(reviews)),
            "ai_verdicts": dict(sorted(Counter(str(v["ai_verdict"]) for v in reviews if v.get("ai_verdict")).items())),
            "cost_per_change": _median([c["cost"] for c in span_changes]),
            "cost_without_change": round(sum(_cost(r) for r in span_runs if not r.get("change")), 2),
            "flow_days": None,
            "cfr": None,
            "incidents": sum(1 for at in opened if _in(at, start, end)),
            "mttr_hours": _median([hours for at, hours in restored if _in(at, start, end)]),
            "stamped": _share(
                sum(1 for at, stamp in approvals if stamp and _in(at, start, end)),
                sum(1 for at, _ in approvals if _in(at, start, end)),
            ),
        }
        if flow is not None:
            row["flow_days"] = _median(
                [float(d) for at, d in flow_items if _in(at, start, end) and isinstance(d, (int, float))]
            )
        if days is not None:
            span = (end - start).days
            span_days = [by_day.get((start + timedelta(days=n)).date().isoformat(), {}) for n in range(span)]
            deployed = sum(int(d.get("deployments") or 0) for d in span_days)
            failed = sum(int(d.get("failedDeployments") or 0) for d in span_days)
            rollbacks = sum(int(d.get("rollbacks") or 0) for d in span_days)
            row["cfr"] = _share(failed + rollbacks, deployed + failed)  # jak G7: rollbacki wśród udanych
        return row

    weeks = []
    for start, end in weeks_span:
        iso = start.date().isocalendar()
        row = {"week": f"{iso.year}-W{iso.week:02d}", **period(start, end), "current": start <= now < end}
        weeks.append(row)

    return {
        "weeks": weeks,
        "total": period(*whole),
        "by_type": _by_type([d for d, at in dated if _in(at, *whole)]),
        "multi_repo": _multi_repo(changes, outcomes, whole),
        "project": project,
        "shipscope": {
            "on": (flow is not None or days is not None) and shipscope_error is None,
            "error": shipscope_error,
        },
    }


def _by_type(decisions: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """M1 per typ decyzji w całym oknie: ile decyzji, ile podjął automat."""
    counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for d in decisions:
        c = counts[str(d.get("decision_type") or d.get("kind") or "other")]
        c[0] += 1
        c[1] += 1 if d.get("automation") else 0
    return [
        {"decision_type": t, "decisions": n, "automated": a, "autonomy": round(a / n, 2)}
        for t, (n, a) in sorted(counts.items())
    ]


def _multi_repo(
    changes: dict[str, dict[str, Any]],
    outcomes: Sequence[tuple[str, datetime | None, str]],
    whole: tuple[datetime, datetime],
) -> dict[str, Any]:
    """M9 (decyzja V4): zmiana obejmuje kilka repo, gdy jej przebiegi mają więcej niż jedno `repo`. Porównanie grup
    w całym oknie; zmiany bez `repo` w przebiegach są poza M9."""
    last_outcome = {c: o for c, _, o in outcomes}
    groups: dict[str, list[tuple[str, dict[str, Any]]]] = {"single": [], "multi": []}
    for key, c in changes.items():
        if c["repos"] and _in(c["end"], *whole):
            groups["multi" if len(c["repos"]) > 1 else "single"].append((key, c))

    def summary(items: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
        known = [last_outcome[k] for k, _ in items if last_outcome.get(k) in OUTCOMES_KNOWN]
        reviewed = [c for _, c in items if c["reviewed"]]
        costs = [c["cost"] for _, c in items]
        return {
            "changes": len(items),
            "enough": len(items) >= MIN_GROUP,
            "not_met": _share(known.count("not_met"), len(known)),
            "needs_human": _share(sum(1 for c in reviewed if c["needs_human"]), len(reviewed)),
            "median_cost_usd": round(float(median(costs)), 2) if costs else None,
        }

    total = len(groups["single"]) + len(groups["multi"])
    return {
        "share": _share(len(groups["multi"]), total),
        "single": summary(groups["single"]),
        "multi": summary(groups["multi"]),
    }


# --- baseline (krok 2, decyzja DW2) ---

BASELINE_TYPE = "value.baseline"


def freeze_moment(now: datetime) -> datetime:
    """Chwila, z której liczy się baseline: koniec ostatniej pełnej niedzieli (DW1: 8 pełnych tygodni przed dniem
    zamrożenia, bez bieżącego)."""
    today = now.astimezone(UTC).date()
    monday = datetime.combine(today - timedelta(days=today.weekday()), datetime.min.time(), tzinfo=UTC)
    return monday - timedelta(microseconds=1)


def _fmt(measure: dict[str, Any] | None, *, percent: bool = True) -> str:
    if not measure or measure.get("value") is None:
        return f"brak danych (podstawa {measure.get('basis', 0) if measure else 0})"
    shown = f"{round(measure['value'] * 100)}%" if percent else f"{measure['value']}"
    return f"{shown} (podstawa {measure['basis']})"


def span(measured: dict[str, Any]) -> str:
    """Okno pomiaru jako „2026-W43–2026-W50”."""
    weeks = measured["weeks"]
    return f"{weeks[0]['week']}–{weeks[-1]['week']}"


def describe(measured: dict[str, Any]) -> str:
    """Najważniejsze liczby całego okna jednym zdaniem: do opisu pozycji w skrzynce i dowodu decyzji."""
    total = measured["total"]
    parts = [
        f"{span(measured)}: decyzji {total['decisions']}",
        f"autonomia {_fmt(total['autonomy'])}",
        f"interwencja {_fmt(total['intervention'])}",
        f"szkice bez poprawek {_fmt(total['drafts_unedited'])}",
        f"skutek not met {_fmt(total['not_met'])}",
        f"PR oddane człowiekowi {_fmt(total['needs_human'])}",
        f"mediana kosztu zmiany USD {_fmt(total['cost_per_change'], percent=False)}",
    ]
    if total["flow_days"] is not None:
        parts.append(f"mediana dni przepływu {_fmt(total['flow_days'], percent=False)}")
    if total["cfr"] is not None:
        parts.append(f"CFR {_fmt(total['cfr'])}")
    if total.get("incidents"):
        mttr = _fmt(total["mttr_hours"], percent=False)
        parts.append(f"incydentów {total['incidents']}, mediana godzin do przywrócenia {mttr}")
    if total.get("stamped", {}).get("basis"):
        parts.append(f"zatwierdzenia szybsze niż czytanie {_fmt(total['stamped'])}")
    return ", ".join(parts)


def evidence(measured: dict[str, Any]) -> dict[str, str]:
    """Pomiar z pozycji jako dowód decyzji o zamrożeniu baseline'u."""
    scope = f" (projekt {measured['project']})" if measured.get("project") else ""
    missing = measured["shipscope"]["error"]
    note = f" Bez danych ShipScope: {missing}." if missing else ""
    return {"text": f"pdi, pomiar wartości AN3{scope}, {describe(measured)}.{note}", "epistemic_status": "observation"}


def baseline_document(
    measured: dict[str, Any], *, frozen_on: str, decision: str, decided_at: str, version: str
) -> dict[str, Any]:
    """Treść pliku `value/baseline-<data>.yaml`: okno, wersja pdi, decyzja i miary z podstawą; tylko liczby."""
    weeks = [{k: v for k, v in w.items() if k != "current"} for w in measured["weeks"]]
    return {
        "baseline": frozen_on,
        "decision": decision,
        "decided_at": decided_at,
        "pdi_version": version,
        "window": {"from": weeks[0]["from"], "to": weeks[-1]["to"], "weeks": [w["week"] for w in weeks]},
        "project": measured.get("project"),
        "shipscope": measured["shipscope"],
        "total": measured["total"],
        "weeks": weeks,
        "by_type": measured["by_type"],
        "multi_repo": measured["multi_repo"],
    }
