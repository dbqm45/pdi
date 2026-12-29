"""Strona „Run review” konsoli (AN9, docs/plan-an9-analiza-bledow.md, kroki 2–3).

Każda rola widzi rundy, próbki, notatki i kategorie. Rundę przygotowuje, notatki pisze i rundę zamyka `editor` albo
`admin` (`manages`); wejście na stronę nic nie zapisuje. Próbka prowadzi do grafu śladu zmiany (`/trace/CHG-n`), gdzie
czyta się przebiegi. Kategoria z naprawą idzie do fabryki jako PRB w kanale `postmortem` (krok 3). Wartości z rundy i
formularzy idą na stronę wyłącznie przez escape.
"""

from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from pdi import console_assets, run_review

STEP_SUGGESTIONS = ("requirements", "design", "plan", "delivery", "review", "gate", "release", run_review.NOTHING_WRONG)
DASH = "—"


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _link(path: str, token: str, **query: str) -> str:
    params = {**query, **({"t": token} if token else {})}
    return path + ("?" + urlencode(params) if params else "")


def _hidden(token: str) -> str:
    return f'<input type="hidden" name="t" value="{_e(token)}">' if token else ""


def _field(label: str, control: str, hint: str = "") -> str:
    tail = f'<span class="dis-hint">{_e(hint)}</span>' if hint else ""
    return f'<label class="dis-field"><span class="dis-label">{_e(label)}</span>{control}{tail}</label>'


def _banner(kind: str, title: str, text: str) -> str:
    return (
        f'<div class="dis-banner dis-banner--{kind}"><div class="dis-banner__text">'
        f'<span class="dis-banner__title">{_e(title)}</span> {_e(text)}</div></div>'
    )


def month_label(month: str) -> str:
    """`2026-12` jako „December 2026”."""
    return datetime.strptime(month, "%Y-%m").strftime("%B %Y")


def previous_month(now: datetime) -> str:
    """Poprzedni pełny miesiąc: domyślna runda, bo bieżący dopiero się zbiera."""
    year, month = now.year, now.month - 1
    if month == 0:
        year, month = year - 1, 12
    return f"{year:04d}-{month:02d}"


def facts_text(facts: Mapping[str, Any]) -> str:
    """Fakty zmiany z rundy w jednej linii: zatrzymania, rundy `not_met`, incydenty, nieudane przebiegi, koszt."""
    parts = []
    for key, one, many in (
        ("gate_stops", "gate stop", "gate stops"),
        ("not_met", "impact review not met", "impact reviews not met"),
        ("incidents", "incident", "incidents"),
        ("failed_runs", "failed run", "failed runs"),
    ):
        count = int(facts.get(key) or 0)
        if count:
            parts.append(f"{count} {one if count == 1 else many}")
    cost = facts.get("cost_usd") or 0
    if cost:
        parts.append(f"${float(cost):.2f}")
    return " · ".join(parts) or DASH


def _noted(item: Mapping[str, Any]) -> bool:
    return isinstance(item.get("note"), dict)


def _rounds_list(rounds: Sequence[Mapping[str, Any]], selected: str | None, token: str) -> str:
    if not rounds:
        return "<p><small>No sample yet.</small></p>"
    rows = []
    for r in rounds:
        changes = r.get("changes") or []
        noted = sum(1 for i in changes if _noted(i))
        state = console_assets.pill("ok", "Closed") if r.get("closed_at") else console_assets.pill("waiting", "Open")
        name = _e(month_label(str(r["month"])))
        current = ' aria-current="true"' if r["month"] == selected else ""
        rows.append(
            f'<tr><th scope="row"><a href="{_e(_link("/run-review", token, month=str(r["month"])))}"{current}>'
            f"{name}</a></th><td>{state}</td><td>{noted} of {len(changes)}</td></tr>"
        )
    return (
        '<table><thead><tr><th scope="col">Month</th><th scope="col">State</th><th scope="col">Noted</th></tr>'
        f"</thead><tbody>{''.join(rows)}</tbody></table>"
    )


def _prepare_form(rounds: Sequence[Mapping[str, Any]], now: datetime, token: str) -> str:
    prepared = {str(r.get("month")) for r in rounds}
    months = [m for m in (previous_month(now), run_review.month_of(now)) if m not in prepared]
    if not months:
        return ""
    options = "".join(f'<option value="{_e(m)}">{_e(month_label(m))}</option>' for m in months)
    return (
        '<section class="dis-card" aria-labelledby="prepare"><h2 id="prepare">Prepare a sample</h2>'
        "<p><small>Picks up to 10 changes of the month: gate stops, impact reviews not met, incidents, failed runs "
        "or PRs handed to a human, the most expensive, and two at random. The same month always gives the same "
        "sample; a month is prepared once.</small></p>"
        f'<form method="post" action="{_e(_link("/run-review/prepare", token))}">{_hidden(token)}'
        + _field("Month", f'<select name="month">{options}</select>')
        + '<button class="dis-btn dis-btn--primary" type="submit">Prepare sample</button></form></section>'
    )


def _sample_table(record: Mapping[str, Any], token: str) -> str:
    changes = record.get("changes") or []
    if not changes:
        return "<p><small>No change had a run, a gate decision or an incident this month.</small></p>"
    rows = []
    for item in changes:
        change = str(item["change"])
        why = ", ".join(run_review.REASON_LABELS.get(r, r) for r in item.get("reasons") or [])
        facts = item.get("facts") or {}
        note = console_assets.pill("ok", "Noted") if _noted(item) else console_assets.pill("waiting", "To read")
        rows.append(
            f'<tr><th scope="row"><a href="{_e(_link(f"/trace/{change}", token))}">{_e(change)}</a></th>'
            f"<td>{_e(why)}</td><td>{_e(facts_text(facts))}</td>"
            f"<td>{_e(', '.join(facts.get('repos') or []) or DASH)}</td>"
            f'<td><a href="#note-{_e(change)}">{note}</a></td></tr>'
        )
    return (
        '<table><thead><tr><th scope="col">Change</th><th scope="col">Why in the sample</th>'
        '<th scope="col">Facts</th><th scope="col">Repositories</th><th scope="col">Note</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def _note_view(note: Mapping[str, Any]) -> str:
    if note.get("first_step") == run_review.NOTHING_WRONG and not note.get("what"):
        return "<p>Nothing went wrong.</p>"
    rows = [
        ("What went wrong", _e(note.get("what") or DASH)),
        ("First broken step", _e(note.get("first_step") or DASH)),
        ("Category", _e(note.get("category") or DASH)),
    ]
    if note.get("fix"):
        rows.append(("Fix", _e(note["fix"])))
    if note.get("missed_question"):
        rows.append(("Missed question", "The agent decided alone and should have asked"))
    return '<dl class="dd-rows">' + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in rows) + "</dl>"


def _datalists(categories: Sequence[str]) -> str:
    steps = "".join(f'<option value="{_e(s)}"></option>' for s in STEP_SUGGESTIONS)
    cats = "".join(f'<option value="{_e(c)}"></option>' for c in categories)
    return f'<datalist id="rr-steps">{steps}</datalist><datalist id="rr-categories">{cats}</datalist>'


def _missed_field(item: Mapping[str, Any], note: Mapping[str, Any]) -> str:
    """AN10: zaznaczenie „agent powinien był zapytać” tylko przy zmianie, która może je mieć."""
    gates = run_review.missed_question_gates(dict(item))
    if not gates:
        return ""
    on = note.get("missed_question") is True or str(note.get("missed_question") or "").lower() in run_review.YES
    return (
        f'<label><input type="checkbox" name="missed_question" value="1"{" checked" if on else ""}> '
        "The agent decided alone and should have asked</label>"
        f'<span class="dis-hint">Stopped at {_e(", ".join(gates))} with no questions in the request. Counted per '
        "gate and repository, so the factory can add the question to its template or skill.</span>"
    )


def _note_form(month: str, item: Mapping[str, Any], draft: Mapping[str, Any] | None, token: str) -> str:
    change = str(item["change"])
    note: Mapping[str, Any] = draft if draft is not None else (item.get("note") or {})
    action = _e(_link(f"/run-review/{month}/note", token))
    return (
        f'<form method="post" action="{action}">{_hidden(token)}'
        f'<input type="hidden" name="change" value="{_e(change)}">'
        + _field(
            "First broken step",
            f'<input type="text" name="first_step" value="{_e(note.get("first_step"))}" '
            f'maxlength="{run_review.STEP_MAX}" list="rr-steps" required>',
            "A phase or a step of the trace; none when nothing went wrong.",
        )
        + _field(
            "What went wrong",
            f'<textarea name="what" maxlength="{run_review.WHAT_MAX}">{_e(note.get("what"))}</textarea>',
            "Describe what happened and under which conditions, not who did it.",
        )
        + _field(
            "Category",
            f'<input type="text" name="category" value="{_e(note.get("category"))}" '
            f'maxlength="{run_review.CATEGORY_MAX}" list="rr-categories">',
            "Reuse a category when it fits, so they can be counted.",
        )
        + _field(
            "Fix (optional)",
            f'<textarea name="fix" maxlength="{run_review.FIX_MAX}">{_e(note.get("fix"))}</textarea>',
            "What to change in the factory, a skill, a template or a gate.",
        )
        + _missed_field(item, note)
        + '<button class="dis-btn dis-btn--primary" type="submit">Save note</button></form>'
    )


def _notes(
    record: Mapping[str, Any],
    *,
    manages: bool,
    token: str,
    drafts: Mapping[str, Mapping[str, Any]],
) -> str:
    month = str(record["month"])
    editable = manages and not record.get("closed_at")
    out = []
    for item in record.get("changes") or []:
        change = str(item["change"])
        note = item.get("note")
        if editable:
            body = _note_form(month, item, drafts.get(change), token)
        elif isinstance(note, dict):
            body = _note_view(note)
        else:
            body = "<p><small>No note yet.</small></p>"
        out.append(
            f'<section class="dis-card" id="note-{_e(change)}" aria-labelledby="note-h-{_e(change)}">'
            f'<h3 id="note-h-{_e(change)}">{_e(change)}</h3>{body}</section>'
        )
    return "".join(out)


def _close_form(record: Mapping[str, Any], token: str) -> str:
    month = str(record["month"])
    return (
        f'<form method="post" action="{_e(_link(f"/run-review/{month}/close", token))}">{_hidden(token)}'
        "<p><small>Closing keeps the notes as they are; categories keep counting them.</small></p>"
        f'<button class="dis-btn" type="submit">Close the review of {_e(month_label(month))}</button></form>'
    )


def _factory_cell(
    category: Mapping[str, Any], reported: Mapping[str, str], *, manages: bool, token: str, month: str | None
) -> str:
    known = reported.get(str(category["category"]))
    if known:
        return f'<a href="{_e(_link("/problems", token))}">{_e(known)}</a>'
    if not category["fixes"]:
        return DASH
    if not manages:
        return "<small>Not reported yet</small>"
    return (
        f'<form class="dd-inline" method="post" action="{_e(_link("/run-review/factory", token))}">{_hidden(token)}'
        f'<input type="hidden" name="category" value="{_e(category["category"])}">'
        f'<input type="hidden" name="month" value="{_e(month or "")}">'
        f'<button class="dis-btn dis-btn--sm" type="submit" aria-label="Report to the factory: '
        f'{_e(category["category"])}">Report to the factory</button></form>'
    )


def _missed_table(rounds: Sequence[Mapping[str, Any]]) -> str:
    """AN10: brakujące pytania per bramka i repozytorium ze wszystkich rund."""
    found = run_review.missed_questions([dict(r) for r in rounds])
    if not found:
        return (
            "<p><small>No missed questions yet: they come from notes on changes stopped at a gate without "
            "questions.</small></p>"
        )
    rows = "".join(
        f'<tr><th scope="row">{_e(m["gate"])}</th><td>{_e(m["repo"] or DASH)}</td><td>{m["count"]}</td>'
        f"<td>{_e(', '.join(c['change'] for c in m['changes']))}</td></tr>"
        for m in found
    )
    return (
        "<p><small>Changes where the agent decided alone and should have asked. Autonomy levels do not change "
        "here: a person decides every gate; the factory adds the question.</small></p>"
        '<table><thead><tr><th scope="col">Gate</th><th scope="col">Repository</th><th scope="col">Changes</th>'
        f'<th scope="col">Which</th></tr></thead><tbody>{rows}</tbody></table>'
    )


def _categories_table(
    categories: Sequence[Mapping[str, Any]],
    reported: Mapping[str, str],
    *,
    manages: bool,
    token: str,
    month: str | None,
) -> str:
    if not categories:
        return "<p><small>No categories yet: they come from the notes.</small></p>"
    rows = []
    for c in categories:
        teams = console_assets.pill("problem", "Several teams") if c["across_teams"] else ""
        fix = console_assets.pill("ok", "Has a fix") if c["fixes"] else DASH
        factory = _factory_cell(c, reported, manages=manages, token=token, month=month)
        rows.append(
            f'<tr><th scope="row">{_e(c["category"])} {teams}</th><td>{c["notes"]}</td><td>{c["rounds"]}</td>'
            f"<td>{len(c['repos'])}</td><td>{fix}</td><td>{factory}</td></tr>"
        )
    return (
        "<p><small>A category with a fix can go to the factory as a problem report (PRB, channel postmortem) with "
        "its changes and run links, so the factory can turn it into a regression scenario.</small></p>"
        '<table><thead><tr><th scope="col">Category</th><th scope="col">Notes</th><th scope="col">Rounds</th>'
        '<th scope="col">Repositories</th><th scope="col">Fix</th><th scope="col">Factory</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def page_html(
    rounds: Sequence[Mapping[str, Any]],
    *,
    selected: str | None,
    now: datetime,
    token: str,
    manages: bool,
    error: str = "",
    drafts: Mapping[str, Mapping[str, Any]] | None = None,
    reported: Mapping[str, str] | None = None,
) -> str:
    """Treść `/run-review`: rundy, formularz przygotowania (tylko `manages`), wybrana runda z próbką i notatkami,
    kategorie ze wszystkich rund. `selected` to miesiąc wybranej rundy (None — najnowsza); `drafts` to notatka
    z formularza po błędzie, po zmianie; `reported` to kategoria → PRB już zgłoszony do fabryki."""
    record = next((r for r in rounds if r.get("month") == selected), rounds[0] if rounds else None)
    chosen = str(record["month"]) if record else None
    categories = run_review.categories([dict(r) for r in rounds])
    banner = _banner("problem", "Not saved.", error) if error else ""
    head = (
        '<div class="dd-head"><div><h1>Run review</h1><p class="dis-lead">Once a month, read a small sample of '
        "changes that went wrong, and a few at random, on their change trace. Write a short note for each, then "
        "count the categories across teams. Notes describe the run and the team, never a person.</p></div></div>"
    )
    parts = [head, banner, f'<h2>Rounds <span class="dis-count">{len(rounds)}</span></h2>']
    parts.append(_rounds_list(rounds, chosen, token))
    if manages:
        parts.append(_prepare_form(rounds, now, token))
    if record is not None:
        state = (
            console_assets.pill("ok", "Closed") if record.get("closed_at") else console_assets.pill("waiting", "Open")
        )
        parts.append(f"<h2>Sample for {_e(month_label(str(record['month'])))} {state}</h2>")
        parts.append(_sample_table(record, token))
        if record.get("changes"):
            if manages and not record.get("closed_at"):
                parts.append(_datalists(run_review.suggestions([dict(r) for r in rounds])))
            parts.append(_notes(record, manages=manages, token=token, drafts=drafts or {}))
        if manages and not record.get("closed_at"):
            parts.append(_close_form(record, token))
    parts.append(f'<h2 id="categories">Categories <span class="dis-count">{len(categories)}</span></h2>')
    parts.append(_categories_table(categories, reported or {}, manages=manages, token=token, month=chosen))
    missed = run_review.missed_questions([dict(r) for r in rounds])
    parts.append(f'<h2 id="missed-questions">Missed questions <span class="dis-count">{len(missed)}</span></h2>')
    parts.append(_missed_table(rounds))
    return "".join(parts)
