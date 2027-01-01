"""Podsumowanie rejestru do walidacji na sobie (dokument 14 §6): to, co da się policzyć bez notatek."""

from __future__ import annotations

import os
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from pdi import (
    agent_audit,
    agent_permissions,
    autonomy,
    di_quality,
    escalate,
    forecast,
    guardian,
    incidents,
    risk_outcomes,
    run_review,
    tenancy,
    value,
    value_store,
)
from pdi.changes import ChangeStore
from pdi.impact import ShipScopeConfig
from pdi.inbox import Inbox
from pdi.registry import GENERAL_PROJECT_DIR, Registry


def summarize(
    registry: Registry,
    *,
    shipscope: ShipScopeConfig | None = None,
    permissions: agent_permissions.Reading | None = None,
) -> dict[str, Any]:
    decisions = registry.decisions()
    weeks: Counter[str] = Counter()
    for d in decisions:
        year, week, _ = datetime.strptime(d["recorded_at"], "%Y-%m-%dT%H:%M:%SZ").isocalendar()
        weeks[f"{year}-W{week:02d}"] += 1
    return {
        "total": len(decisions),
        "per_week": dict(sorted(weeks.items())),
        "drafted_by": dict(Counter(d["drafted_by"] for d in decisions)),
        "kinds": dict(Counter(d["kind"] for d in decisions)),
        "projects": dict(Counter(d.get("project", GENERAL_PROJECT_DIR) for d in decisions)),
        "superseded": sum(1 for d in decisions if d["status"] == "superseded"),
        "with_load_bearing_assumptions": sum(
            1 for d in decisions if any(a["load_bearing"] for a in d.get("assumptions", ()))
        ),
        "forecasts": forecast.calibration(ChangeStore(registry).all(status=None)),
        "captures": _captures(registry, decisions),
        "decide_channel": decide_channel(registry),
        "guardian": guardian.report(registry, now=datetime.now(UTC)),  # jak `decide_channel`: zegar ścienny
        "value": _value(registry, shipscope),
        "incidents": incident_summary(incidents.IncidentStore(registry).all()),
        # DV8: rozwiązane sev1–sev2 z testem regresji (`@INC-n` w wyniku `passed`); zegar ścienny jak `guardian`
        "regression_tests": di_quality.regression_summary(
            incidents.IncidentStore(registry).all(), di_quality.ResultStore(registry).all(), now=datetime.now(UTC)
        ),
        "run_review": run_review.summary(run_review.RunReviewStore(registry).all()),
        # DV2 część 2, krok 1: ryzyko zmiany a wynik bramki, z pozycji bramek skrzynki
        "risk_outcomes": risk_outcomes.report(Inbox(registry).items(status=None)),
        # DV2 część 2: polityka bramek, werdykty w cieniu i przejścia reguł włączonych
        "gate_policy": Inbox(registry).gate_policy_report(),
        "agent_permissions": None
        if permissions is None
        else agent_permissions.summary(agent_audit.records(registry), permissions),
    }


def incident_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Incydenty AN2 od początku rejestru: ile otwartych, ile według ważności i reakcji, mediana godzin do
    przywrócenia (MTTR) i rozwiązane sev1–sev2 bez raportu po incydencie."""
    mttr = incidents.mttr_minutes(records)
    return {
        "total": len(records),
        "open": sum(1 for r in records if r.get("status") == "open"),
        "severity": dict(sorted(Counter(str(r.get("severity")) for r in records).items())),
        "response": dict(sorted(Counter(str(r["response"]) for r in records if r.get("response")).items())),
        "mttr_hours": None if mttr is None else round(mttr / 60, 1),
        "resolved": sum(1 for r in records if r.get("status") == "resolved"),
        "without_report": sorted(
            (
                r["id"]
                for r in records
                if r.get("status") == "resolved"
                and r.get("severity") in incidents.REPORT_REQUIRED
                and not r.get("report")
            ),
            key=incidents.number,
        ),
    }


def _incident_lines(i: dict[str, Any]) -> list[str]:
    if not i["total"]:
        return ["Incydenty (AN2): jeszcze żadnego (strona /incidents, POST /events/monitor, pdi-records incident)"]
    mttr = "—" if i["mttr_hours"] is None else f"{i['mttr_hours']} h"
    lines = [
        f"Incydenty (AN2): {i['total']}, otwarte {i['open']}, ważność {i['severity']}, "
        f"MTTR (mediana, rozwiązane {i['resolved']}) {mttr}, reakcje {i['response']}"
    ]
    if i["without_report"]:
        lines.append(f"  sev1–sev2 bez raportu po incydencie: {', '.join(i['without_report'])}")
    return lines


def _regression_lines(r: dict[str, Any]) -> list[str]:
    """DV8 (decyzja 7): odsetek rozwiązanych sev1–sev2 z testem regresji; bez takich incydentów nic."""
    if not r["required"]:
        return []
    lines = [
        f"Testy regresji po incydentach (DV8): {r['covered']} z {r['required']} rozwiązanych sev1–sev2 "
        f"({round(r['share'] * 100)}%; tag @INC-n w teście, wynik passed)"
    ]
    if r["missing"]:
        late = f", dłużej niż {di_quality.REGRESSION_GRACE_DAYS} dni: {', '.join(r['overdue'])}" if r["overdue"] else ""
        lines.append(f"  bez testu regresji: {', '.join(r['missing'])}{late}")
    return lines


def _value(registry: Registry, shipscope: ShipScopeConfig | None) -> dict[str, Any]:
    """Pomiar wartości AN3 (osiem tygodni, jak strona `/value`) i ostatni baseline organizacji."""
    baseline = value_store.latest(registry.root)
    return {
        # jak `guardian`: zegar ścienny, bo to raport „na dziś”, a nie zapis do rejestru
        "report": Inbox(registry, shipscope=shipscope).value_report(now=datetime.now(UTC)),
        "baseline": None if baseline is None else {k: baseline.get(k) for k in ("baseline", "decision", "window")},
    }


def _value_lines(v: dict[str, Any]) -> list[str]:
    r, b = v["report"], v["baseline"]
    lines = [f"Wartość (AN3): {value.describe(r)}"]
    if r["shipscope"]["error"]:
        lines.append(f"  bez danych ShipScope (M7, M8): {r['shipscope']['error']}")
    elif not r["shipscope"]["on"]:
        lines.append("  bez ShipScope (M7, M8): nie ustawiony (PDI_SHIPSCOPE_URL, PDI_SHIPSCOPE_TOKEN)")
    if b is None:
        lines.append("  baseline: jeszcze nie zamrożony (strona /value albo narzędzie MCP propose_value_baseline)")
    else:
        w = b.get("window") or {}
        lines.append(f"  baseline: {b['baseline']} (okno {w.get('from')}–{w.get('to')}, decyzja {b['decision']})")
    return lines


CLEANLINESS_DAYS = 30
# Wartość wyjściowa do potwierdzenia po danych (jak inne wartości operating modelu): powyżej — routing jest zły.
CLEANLINESS_WARN_SHARE = 0.20


def decide_channel(registry: Registry, *, now: datetime | None = None, days: int = CLEANLINESS_DAYS) -> dict[str, Any]:
    """Czystość kanału „decydujesz” (N5, plan budowy suity §3b zasada 4): ze spraw wysłanych do zatwierdzającego
    w ostatnich `days` dniach i już zamkniętych — ile zamknięto bez jego decyzji: eskalowane do kogoś innego,
    zastąpione przez nadawcę, odrzucone jako „to nie była decyzja” albo doszłe do etapu „do przeglądu”.
    `warn`: odsetek powyżej `CLEANLINESS_WARN_SHARE`."""
    moment = (now or datetime.now(UTC)).astimezone(UTC)
    since = (moment - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    escalations = escalate.Escalations(registry.root, now=lambda: moment)
    sent = [i for i in Inbox(registry).items(status=None) if str(i.get("received_at") or "") >= since]
    closed = [i for i in sent if i.get("status") != "open"]
    reasons: Counter[str] = Counter()
    for i in closed:
        if escalations.view(i["id"]) is not None:
            reasons["escalated"] += 1
        elif i.get("status") == "superseded":
            reasons["superseded"] += 1
        elif i.get("decision") is None and i.get("outcome") == "rejected":
            reasons["not_a_decision"] += 1
        elif i.get("needs_review"):
            reasons["review"] += 1
    without = sum(reasons.values())
    share = round(without / len(closed), 3) if closed else None
    return {
        "days": days,
        "sent": len(sent),
        "closed": len(closed),
        "without_decision": without,
        "reasons": dict(reasons),
        "share": share,
        "warn": share is not None and share > CLEANLINESS_WARN_SHARE,
    }


def _pct(share: float | None) -> str:
    return "—" if share is None else f"{share:.0%}"


def _guardian_lines(g: dict[str, Any]) -> list[str]:
    """Strażnik założeń (plan §Miary, DM9): trafność, szum, „już wiedziałem”, obciążenie i sygnały z kandydatami."""
    t, load, sig = g["targets"], g["load"], g["signals"]
    heavy = f" — powyżej {t['load']}: budżet do sprawdzenia" if load["warn"] else ""
    lines = [
        f"Strażnik założeń (ostatnie {g['rated']} z {g['window']} ocenionych, zamknięte {g['closed_total']}, "
        f"otwarte {g['open']}): trafność {_pct(g['accuracy'])} (cel ≥ {t['accuracy']:.0%}), "
        f"szum {_pct(g['noise'])} (cel ≤ {t['noise']:.0%}), już wiedziałem {_pct(g['already_known'])}",
        f"  obciążenie ({load['days']} dni): najwięcej {load['max']} na decydenta {load['per_decider']}{heavy}",
        f"  sygnały z kandydatami: {sig['with_candidates']} z {sig['with_candidates'] + sig['without_candidates']} "
        f"({_pct(sig['share'])})",
    ]
    if g["stopped"]:
        lines.append(f"  ZATRZYMANY: {g['stopped']} (wznowienie: pdi-records guardian resume --reason …)")
    return lines


def _captures(registry: Registry, decisions: list[dict[str, Any]]) -> dict[str, int]:
    """Szkice decyzji z rozmów (A5): ile wystawiono, zatwierdzono, poprawiono przed zapisem i odrzucono."""
    items = [i for i in Inbox(registry).items(status=None) if i["kind"] == "capture"]
    ids = {i.get("decision") for i in items if i.get("decision")}
    approved = [d for d in decisions if d["id"] in ids]
    return {
        "proposed": len(items),
        "open": sum(1 for i in items if i["status"] == "open"),
        "approved": len(approved),
        "edited": sum(1 for d in approved if d.get("draft_edited")),
        "rejected": sum(1 for i in items if i.get("outcome") == "rejected"),
    }


def _run_review_lines(r: dict[str, Any]) -> list[str]:
    if not r["rounds"]:
        return ["Przegląd przebiegów (AN9): jeszcze żadnej rundy (strona /run-review, Prepare sample)"]
    return [
        f"Przegląd przebiegów (AN9): rundy {r['rounds']}, zmiany w próbkach {r['changes']}, notatki {r['notes']}, "
        f"kategorie {r['categories']} (w kilku zespołach {r['across_teams']}), "
        f"brakujące pytania na bramkach {r.get('missed_questions', 0)}"
    ]


_LEVEL_WORD = {"low": "niskie", "medium": "średnie", "high": "wysokie", "none": "bez oceny"}


def _risk_outcome_lines(r: dict[str, Any]) -> list[str]:
    """DV2 część 2, krok 1: na bramkę decyzje i zatrzymania per poziom ryzyka; dane do polityki, nie reguła."""
    if not r["gates"]:
        return ["Ryzyko a wynik bramki (DV2): jeszcze żadnej pozycji bramki w skrzynce"]
    since = f"oceny ryzyka od {r['since'][:10]}" if r["since"] else "bez ocen ryzyka"
    lines = [f"Ryzyko a wynik bramki (DV2, {since}; zatrzymała = changes_requested + rejected):"]
    for g in r["gates"]:
        parts = []
        for row in g["rows"]:
            stopped = row["changes_requested"] + row["rejected"]
            ready = " (progi obniżenia spełnione)" if row["meets_lower_when"] and g["in_policy_scope"] else ""
            parts.append(f"{_LEVEL_WORD[row['level']]} {row['decided']}, zatrzymała {stopped}{ready}")
        scope = "" if g["in_policy_scope"] else " [zawsze człowiek]"
        lines.append(f"  {g['gate']}{scope}: {'; '.join(parts)}")
    return lines


def _gate_policy_lines(r: dict[str, Any]) -> list[str]:
    """DV2 część 2: reguły polityki bramek, pomiar w cieniu (krok 3) i przejścia reguł włączonych (krok 4)."""
    if r.get("error"):
        return [f"Polityka bramek (DV2): plik niepoprawny — {r['error']}"]
    if r["version"] is None:
        return ["Polityka bramek (DV2): brak pliku, każda bramka idzie do człowieka"]
    lines = [f"Polityka bramek (DV2, wersja {r['version'][:12]}, {r['decision']}):"]
    for row in r["rules"]:
        state = "włączona" if row["mode"] == "active" else "gotowa do włączenia" if row["ready_to_activate"] else "cień"
        lines.append(
            f"  {row['id']} ({', '.join(row['gates'])}; {', '.join(row['levels'])}): przepuściłaby "
            f"{row['shadow_passes']}, z ostatnich {row['measured']} rozstrzygniętych zatwierdzono {row['approved']}, "
            f"odrzucono {row['rejected']} — {state}"
        )
        if row["mode"] == "active":
            lines.append(
                f"    przepuściła {row['passed']}, weta {row['vetoed']}, w oknie weta {len(row['pending'])}, "
                f"odwołane {row['dropped']}, zawieszenia {len(row['suspensions'])}"
            )
    return lines


def _permissions_lines(p: dict[str, Any] | None) -> list[str]:
    if p is None:
        return ["Uprawnienia agentów (AN16): nie liczone (bez logowania przez suitę, PDI_SUITE_*)"]
    if p["matrix"] == "none":
        return ["Uprawnienia agentów (AN16): organizacja nie ma macierzy, nic nie jest oznaczane"]
    if p["matrix"] != "set":
        return [f"Uprawnienia agentów (AN16): macierzy nie da się teraz odczytać ({p['reason']})"]
    lines = [
        f"Uprawnienia agentów (AN16, macierz z {p['updated_at']}): powyżej poziomu agenta {p['above']} "
        f"z {p['judged']} ocenionych wpisów dziennika"
    ]
    if p["above"]:
        lines.append(f"  według agenta {p['agents']}, według systemu {p['systems']}")
    return lines


def _permissions(registry: Registry) -> agent_permissions.Reading | None:
    """Macierz organizacji rejestru z usługi tożsamości; None bez logowania przez suitę albo przy złych ustawieniach."""
    try:
        client = agent_permissions.from_env(os.environ)
    except ValueError:
        return None
    return None if client is None else client.for_organization(registry.organization)


def main(argv: list[str] | None = None) -> None:
    registry = tenancy.command("pdi-stats", argv=argv)
    s = summarize(registry, shipscope=tenancy.connections(registry).shipscope, permissions=_permissions(registry))
    print(f"Razem: {s['total']} (zastąpione: {s['superseded']})")
    print("Zapisy w tygodniu (W1: cel ≥ 5):")
    for week, n in s["per_week"].items():
        print(f"  {week}: {n}")
    print(f"Szkic przygotował: {s['drafted_by']}")
    print(f"Rodzaje: {s['kinds']}")
    print(f"Projekty: {s['projects']}")
    print(f"Z założeniem nośnym: {s['with_load_bearing_assumptions']}")
    f = s["forecasts"]
    print(
        f"Prognozy (G3): {len(f['changes'])}, z wynikiem {f['count']}, mediana rzeczywiste/prognoza "
        f"{f['ratio_median']}, w przedziale {f['within_range_share']}"
    )
    c = s["captures"]
    print(
        f"Szkice z rozmów (A5): wystawione {c['proposed']}, otwarte {c['open']}, zatwierdzone {c['approved']} "
        f"(z poprawką {c['edited']}), odrzucone {c['rejected']}"
    )
    d = s["decide_channel"]
    share = "—" if d["share"] is None else f"{d['share']:.0%}"
    warn = f" — powyżej {CLEANLINESS_WARN_SHARE:.0%}: routing do sprawdzenia" if d["warn"] else ""
    print(
        f"Kanał „decydujesz” ({d['days']} dni, N5): wysłane {d['sent']}, zamknięte {d['closed']}, "
        f"bez decyzji zatwierdzającego {d['without_decision']} ({share}) {d['reasons']}{warn}"
    )
    for line in _guardian_lines(s["guardian"]):
        print(line)
    for line in _value_lines(s["value"]):
        print(line)
    for line in _incident_lines(s["incidents"]):
        print(line)
    for line in _regression_lines(s["regression_tests"]):
        print(line)
    for line in _run_review_lines(s["run_review"]):
        print(line)
    for line in _risk_outcome_lines(s["risk_outcomes"]):
        print(line)
    for line in _gate_policy_lines(s["gate_policy"]):
        print(line)
    for line in _permissions_lines(s["agent_permissions"]):
        print(line)
    print("Autonomia (szkice AI bez poprawek w oknie):")
    for row in autonomy.report(registry):
        rec = row["recommendation"]
        print(
            f"  {row['decision_type']}: poziom {row['level']}, {row['unedited']}/{row['measured']} "
            f"(okno {row['window']}), automat cofnięty {row['withdrawn']}/{row['automated']} — "
            f"{rec['action']}: {rec['reason']}"
        )


if __name__ == "__main__":
    main()
