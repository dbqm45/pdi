"""Strona „Value” konsoli (AN3, docs/plan-an3-pomiar-wartosci.md, krok 3): miary M1–M11 obok ostatniego baseline'u.

Strona tylko czyta: liczby z `pdi.value.report` (przez `Inbox.value_report`) i ostatni plik `value/baseline-*.yaml`
(`pdi.value_store.latest`). Widzi ją każda rola organizacji. Przycisk „Propose baseline” dostają tylko role, które
decydują; tworzy on pozycję w skrzynce, a baseline zapisuje dopiero decyzja człowieka w skrzynce (DW2). Liczby są dla
systemu, nie dla ludzi: strona nie pokazuje nazwisk, loginów ani treści decyzji.
"""

from __future__ import annotations

import html
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlencode

from pdi import console_assets, value

PROJECT = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
DASH = "—"

# (klucz miary, etykieta, rodzaj): share = udział z podstawą, median = mediana z podstawą, count = liczba,
# usd = kwota bez podstawy.
ROWS: tuple[tuple[str, str, str], ...] = (
    ("decisions", "Decisions", "count"),
    ("autonomy", "M1 Autonomy", "share"),
    ("intervention", "M2 Overturned by a person", "share"),
    ("drafts_unedited", "M3 AI drafts approved unedited", "share"),
    ("not_met", "M4 Impact not met", "share"),
    ("outcome_unknown", "Impact unknown", "count"),
    ("needs_human", "M5 PRs handed to a person", "share"),
    ("cost_per_change", "M6 Median cost per change (USD)", "median"),
    ("cost_without_change", "Cost of runs without a change (USD)", "usd"),
    ("flow_days", "M7 Median flow time (days)", "median"),
    ("cfr", "M8 Change failure rate", "share"),
    ("incidents", "Incidents opened", "count"),
    ("mttr_hours", "M10 Median time to restore (hours)", "median"),
    ("stamped", "M11 Approvals faster than reading", "share"),
)


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _link(path: str, token: str, query: Mapping[str, str] | None = None) -> str:
    parts = dict(query or {})
    if token:
        parts["t"] = token
    return path + ("?" + urlencode(parts) if parts else "")


def project_of(raw: str) -> str | None:
    """Filtr projektu z adresu: nazwa jak w decyzjach (małe litery, cyfry, myślniki) albo None (cała organizacja)."""
    raw = raw.strip()
    return raw if PROJECT.match(raw) and len(raw) <= 100 else None


def cell(measure: Any, kind: str, *, inline: bool = False) -> str:
    """Komórka tabeli: wartość i jej podstawa; „—”, gdy danych nie ma (nigdy 0%)."""
    if kind == "count":
        return DASH if measure is None else _e(measure)
    if kind == "usd":
        return DASH if measure is None else f"{measure:.2f}"
    if not isinstance(measure, dict):
        return DASH
    value, basis = measure.get("value"), measure.get("basis", 0)
    if value is None:
        shown = DASH
    elif kind == "share":
        shown = f"{round(100 * value)}%"
    else:
        shown = f"{value:g}" if isinstance(value, float) else _e(value)
    return f'{shown}{" " if inline else "<br>"}<small class="dis-muted">of {_e(basis)}</small>'


def _measures_table(measured: dict[str, Any], baseline: dict[str, Any] | None, *, compare: bool = True) -> str:
    weeks = measured["weeks"]
    head = "".join(
        f'<th scope="col"><abbr title="{_e(w["week"])}">{_e(str(w["week"]).split("-")[-1])}</abbr>'
        f"{'<br><small>current</small>' if w.get('current') else ''}</th>"
        for w in weeks
    )
    head += '<th scope="col">8 weeks</th>' + ('<th scope="col">Baseline</th>' if compare else "")
    base_total = (baseline or {}).get("total") or {}
    rows = []
    for key, label, kind in ROWS:
        cells = "".join(f"<td>{cell(w.get(key), kind)}</td>" for w in weeks)
        cells += f"<td><strong>{cell(measured['total'].get(key), kind)}</strong></td>"
        if compare:
            cells += f"<td>{cell(base_total.get(key), kind) if baseline else DASH}</td>"
        rows.append(f'<tr><th scope="row">{_e(label)}</th>{cells}</tr>')
    return f'<table><thead><tr><th scope="col">Measure</th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table>'


def _by_type_table(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "<p><small>No decisions in these 8 weeks.</small></p>"
    body = "".join(
        f"<tr><td>{_e(r['decision_type'])}</td><td>{_e(r['decisions'])}</td><td>{_e(r['automated'])}</td>"
        f"<td>{round(100 * r['autonomy'])}%</td></tr>"
        for r in rows
    )
    return (
        '<table><thead><tr><th scope="col">Decision type</th><th scope="col">Decisions</th>'
        '<th scope="col">By automation</th><th scope="col">Autonomy</th></tr></thead>'
        f"<tbody>{body}</tbody></table>"
    )


def _multi_repo_table(m9: dict[str, Any]) -> str:
    def row(label: str, g: dict[str, Any]) -> str:
        enough = "" if g["enough"] else " " + console_assets.pill("waiting", "Too few data")
        cost = DASH if g["median_cost_usd"] is None else f"{g['median_cost_usd']:.2f}"
        return (
            f'<tr><th scope="row">{_e(label)}{enough}</th><td>{_e(g["changes"])}</td>'
            f"<td>{cell(g['not_met'], 'share')}</td><td>{cell(g['needs_human'], 'share')}</td><td>{cost}</td></tr>"
        )

    return (
        f"<p>Changes across several repositories: {cell(m9['share'], 'share', inline=True)}</p>"
        '<table><thead><tr><th scope="col">Changes</th><th scope="col">Count</th><th scope="col">Impact not met</th>'
        '<th scope="col">PRs handed to a person</th><th scope="col">Median cost (USD)</th></tr></thead>'
        f"<tbody>{row('One repository', m9['single'])}{row('Several repositories', m9['multi'])}</tbody></table>"
    )


def _baseline_card(
    baseline: dict[str, Any] | None,
    open_item: dict[str, Any] | None,
    *,
    decides: bool,
    token: str,
    project: str | None,
    today: str,
) -> str:
    if baseline is not None:
        window = baseline.get("window") or {}
        state = console_assets.pill("ok", f"Baseline {baseline.get('baseline')}")
        text = (
            f"Frozen from {_e(window.get('from'))} to {_e(window.get('to'))} by decision "
            f"{_e(baseline.get('decision'))}, pdi {_e(baseline.get('pdi_version'))}. The Baseline column compares "
            "with it; a new baseline is a new file, this one never changes."
        )
    else:
        state = console_assets.pill("waiting", "No baseline yet")
        text = (
            "There is nothing to compare with yet. Propose a baseline: it goes to the gate inbox with these "
            "measures, and a person approves it there."
        )
    if open_item is not None:
        action = (
            f'<p><a class="dis-btn dis-btn--sm" href="{_e(_link("/gate/" + str(open_item["id"]), token))}">'
            "Open the proposed baseline</a></p>"
        )
    elif baseline is not None and baseline.get("baseline") == today:
        # jeden baseline na dzień (plik `baseline-<data>.yaml` się nie zmienia): przycisk dziś nic by nie dał
        action = "<p><small>Today's baseline is frozen. The next one can be proposed tomorrow.</small></p>"
    elif decides:
        hidden = f'<input type="hidden" name="t" value="{_e(token)}">' if token else ""
        if project:
            hidden += f'<input type="hidden" name="project" value="{_e(project)}">'
        action = (
            f'<form method="post" action="{_e(_link("/value/baseline", token))}">{hidden}'
            '<button class="dis-btn dis-btn--sm" type="submit">Propose baseline</button></form>'
        )
    else:
        action = ""
    return f'<section class="dis-card"><p>{state}</p><p>{text}</p>{action}</section>'


def _shipscope_note(shipscope: Mapping[str, Any]) -> str:
    if shipscope.get("error"):
        return (
            f"<p>{console_assets.pill('problem', 'No data from ShipScope')} "
            f"<small>{_e(str(shipscope['error']).rstrip('.'))}. M7 and M8 stay empty.</small></p>"
        )
    if not shipscope.get("on"):
        return f"<p>{console_assets.pill('neutral', 'ShipScope not set')} <small>M7 and M8 stay empty.</small></p>"
    return f"<p>{console_assets.pill('ok', 'ShipScope connected')}</p>"


def page_html(
    measured: dict[str, Any],
    baseline: dict[str, Any] | None,
    open_item: dict[str, Any] | None,
    *,
    decides: bool,
    token: str,
    today: str,
) -> str:
    """Treść strony `/value`: stan baseline'u, tabela miar (8 tygodni, całe okno, baseline), M1 per typ i M9."""
    project = measured.get("project")
    weeks = measured["weeks"]
    span = f"{_e(weeks[0]['week'])} to {_e(weeks[-1]['week'])}"
    scope = f", project {_e(project)}" if project else ""
    hidden = f'<input type="hidden" name="t" value="{_e(token)}">' if token else ""
    filter_form = (
        f'<form method="get" action="/value">{hidden}<label>Project '
        f'<input class="dis-input" name="project" value="{_e(project or "")}" maxlength="100" '
        'placeholder="whole organization"></label> <button class="dis-btn dis-btn--sm" type="submit">Show</button>'
        "</form>"
    )
    return (
        f'<div class="dd-head"><div><h1>Value</h1><p class="dis-lead">Measures of the system, week by week ({span}, '
        f"ISO weeks in UTC{scope}): how much the agents decide, how often a person corrects them, what a change "
        "costs, how it lands, how fast an incident is restored and how many gate approvals came faster than the "
        "gate's document can be read (M11, for the whole organization). Each number shows its basis; “—” means no "
        "data, never zero. No names, only the system.</p></div></div>"
        f"{_baseline_card(baseline, open_item, decides=decides, token=token, project=project, today=today)}"
        f"{filter_form}"
        "<h2>Measures</h2>"
        f"{_shipscope_note(measured['shipscope'])}"
        f"{_measures_table(measured, baseline)}"
        "<h2>Autonomy by decision type</h2>"
        f"{_by_type_table(measured['by_type'])}"
        "<h2>Changes across repositories (M9)</h2>"
        f"{_multi_repo_table(measured['multi_repo'])}"
    )


def evidence_html(measured: dict[str, Any]) -> str:
    """Pomiar z pozycji „zamrozić baseline?” jako dowód na stronie bramki: te same miary co na `/value`, bez
    kolumny baseline'u (to on jest zatwierdzany), i stan ShipScope z chwili pomiaru."""
    scope = f", project {_e(measured['project'])}" if measured.get("project") else ""
    # okno baseline'u to pełne tygodnie przed dniem propozycji: żaden nie jest „bieżący” (jak w pliku baseline'u)
    frozen = {**measured, "weeks": [{k: v for k, v in w.items() if k != "current"} for w in measured["weeks"]]}
    return (
        f"<h3>Measures to freeze ({_e(value.span(measured))}{scope})</h3>"
        f"{_shipscope_note(measured.get('shipscope') or {})}{_measures_table(frozen, None, compare=False)}"
    )
