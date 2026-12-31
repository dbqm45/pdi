"""Strona „Incidents” konsoli (AN2, docs/plan-an2-incydenty.md, krok 3): otwarte i rozwiązane incydenty.

Incydent zgłasza każda rola (decyzja 5 planu: zgłosić awarię ma być łatwo): formularz na `/incidents`. Rozwiązuje go
i łączy z wdrożeniem i zmianą `editor` albo `admin` (`manages`): strona `/incidents/INC-n`. Reakcję (rollback, naprawa
do przodu, wyłączenie flagi, nic) wybiera decyzja w skrzynce (`incident.response`), nie ta strona; strona tylko
prowadzi do pozycji. Wartości z rekordów i formularzy idą na stronę wyłącznie przez escape.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode

from pdi import console_assets, incidents

SEVERITY_LABEL = {
    "sev1": "the product does not work for anyone",
    "sev2": "an important feature, or some customers",
    "sev3": "a workaround exists",
    "sev4": "cosmetic",
}
SEVERITY_PILL = {"sev1": "problem", "sev2": "problem", "sev3": "waiting", "sev4": "neutral"}
RESPONSE_LABEL = {
    "rollback": "Roll back",
    "fix_forward": "Fix forward",
    "flag_off": "Turn the flag off",
    "none": "No action",
}
RESOLVED_SHOWN = 50
_SERVICE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_CHANGE = re.compile(r"^[A-Z][A-Z0-9]+-[0-9]+$")
_MOMENT = re.compile(r"^([0-9]{4}-[0-9]{2}-[0-9]{2})[ T]([0-9]{2}:[0-9]{2})(?::[0-9]{2})?Z?$")
DASH = "—"


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _link(path: str, token: str) -> str:
    return path + ("?" + urlencode({"t": token}) if token else "")


def _href(prefix: str, ident: Any, token: str) -> str:
    """Adres strony rekordu (`/incidents/INC-n`, `/decisions/DEC-n`) po escapie, z tokenem trybu lokalnego."""
    return _e(_link(f"{prefix}/{ident}", token))


def _hidden(token: str) -> str:
    return f'<input type="hidden" name="t" value="{_e(token)}">' if token else ""


def _field(label: str, control: str, hint: str = "") -> str:
    tail = f'<span class="dis-hint">{hint}</span>' if hint else ""
    return f'<label class="dis-field"><span class="dis-label">{label}</span>{control}{tail}</label>'


def _text(name: str, value: Any, *, limit: int, required: bool = False, pattern: str = "", hint: str = "") -> str:
    extra = (" required" if required else "") + (f' pattern="{_e(pattern)}"' if pattern else "")
    extra += f' placeholder="{_e(hint)}"' if hint else ""
    return f'<input type="text" name="{name}" value="{_e(value)}" maxlength="{limit}"{extra}>'


def _select(name: str, chosen: Any, options: Iterable[tuple[str, str]]) -> str:
    opts = "".join(
        f'<option value="{_e(v)}"{" selected" if v == (chosen or "") else ""}>{_e(label)}</option>'
        for v, label in options
    )
    return f'<select name="{name}">{opts}</select>'


def stamp(value: Any) -> str:
    """`2026-12-20T10:00:00Z` jako „2026-12-20 10:00 UTC”; brak wartości jako „—”."""
    if not value:
        return DASH
    try:
        moment = datetime.strptime(str(value), "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return _e(value)
    return moment.strftime("%Y-%m-%d %H:%M UTC")


def duration(minutes: float | None) -> str:
    """Czas przywrócenia: „45 min”, „3 h 05 min”, „2 d 4 h”; „—”, gdy incydent jest otwarty."""
    if minutes is None:
        return DASH
    whole = int(round(minutes))
    if whole < 60:
        return f"{whole} min"
    hours, rest = divmod(whole, 60)
    if hours < 48:
        return f"{hours} h {rest:02d} min"
    days, hours = divmod(hours, 24)
    return f"{days} d {hours} h"


def severity_pill(severity: Any) -> str:
    sev = str(severity or "")
    return console_assets.pill(SEVERITY_PILL.get(sev, "neutral"), sev or "?")


def detected_text(record: Mapping[str, Any]) -> str:
    by = record.get("detected_by") or {}
    kind = str(by.get("kind") or "")
    who = by.get("tool") if kind == "monitor" else by.get("name") or by.get("id")
    return f"{kind} {who}".strip() if who else kind or DASH


def deployment_text(record: Mapping[str, Any]) -> str:
    d = record.get("deployment")
    if not isinstance(d, dict):
        return DASH
    what = d.get("version") or d.get("ref") or "?"
    at = f" ({stamp(d['deployed_at'])})" if d.get("deployed_at") else ""
    return f"{d.get('service')} {what}{at}"


def moment(text: str, now: datetime) -> str | None:
    """Czas z formularza (`YYYY-MM-DD HH:MM`, UTC) jako `…Z`; pusto = teraz; None, gdy nie da się odczytać albo jest
    w przyszłości."""
    text = text.strip()
    if not text:
        return now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    found = _MOMENT.match(text)
    if not found:
        return None
    try:
        at = datetime.strptime(f"{found.group(1)} {found.group(2)}", "%Y-%m-%d %H:%M").replace(tzinfo=UTC)
    except ValueError:
        return None
    if at > now.astimezone(UTC):
        return None
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def _services_of(text: str, chosen: Sequence[str]) -> tuple[list[str], list[str]]:
    """Usługi z pól wyboru albo z pola tekstowego (po przecinkach albo spacjach); drugi wynik to błędne nazwy."""
    names = [*chosen, *re.split(r"[\s,]+", text.strip())]
    names = [n.strip() for n in names if n.strip()]
    bad = [n for n in names if not _SERVICE.match(n) or len(n) > 64]
    return list(dict.fromkeys(n for n in names if n not in bad))[:20], bad


def draft_from_form(
    one: Callable[[str], str], many: Callable[[str], list[str]], *, person: dict[str, str], now: datetime
) -> tuple[dict[str, Any], list[str]]:
    """Szkic incydentu z formularza zgłoszenia (`Inbox.open_incident`) i lista problemów do pokazania."""
    problems: list[str] = []
    title = " ".join(one("title").split())[:200]
    if not title:
        problems.append("Say in a few words what does not work.")
    severity = one("severity")
    if severity not in incidents.SEVERITIES:
        problems.append("Choose a severity.")
    services, bad = _services_of(one("services_text"), many("services"))
    if bad:
        problems.append(f"Not a service name: {', '.join(bad[:5])} (lower-case letters, digits and hyphens).")
    change = one("change").strip().upper()
    if change and not _CHANGE.match(change):
        problems.append("A change is written like CHG-12.")
    url = one("url").strip()
    environment = one("environment").strip().lower() or "prod"
    detected_by: dict[str, str] = {"kind": "person", "name": person["name"][:120]}
    if person.get("id"):
        detected_by["id"] = person["id"][:255]
    draft: dict[str, Any] = {
        "title": title,
        "severity": severity,
        "opened_at": now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "detected_by": detected_by,
        "environment": environment,
    }
    for key, value in (("services", services), ("change", change), ("url", url)):
        if value:
            draft[key] = value
    return draft, problems


def links_from_form(one: Callable[[str], str], many: Callable[[str], list[str]]) -> tuple[dict[str, Any], list[str]]:
    """Powiązania z formularza strony incydentu (`IncidentStore.link`): puste pole usuwa wartość."""
    problems: list[str] = []
    services, bad = _services_of(one("services_text"), many("services"))
    if bad:
        problems.append(f"Not a service name: {', '.join(bad[:5])}.")
    change = one("change").strip().upper()
    if change and not _CHANGE.match(change):
        problems.append("A change is written like CHG-12.")
    environment = one("environment").strip().lower()
    deployment: dict[str, str] | None = None
    service, version = one("deployment_service").strip(), one("deployment_version").strip()
    if service or version:
        if not service or not version:
            problems.append("A deployment needs both the service and the version or ref.")
        else:
            deployment = {"service": service, "version": version[:64]}
            deployed = one("deployed_at").strip()
            if deployed:
                found = _MOMENT.match(deployed)
                if not found:
                    problems.append("The deployment time is YYYY-MM-DD HH:MM (UTC).")
                else:
                    deployment["deployed_at"] = f"{found.group(1)}T{found.group(2)}:00Z"
    fields: dict[str, Any] = {
        "services": services or None,
        "environment": environment or None,
        "change": change or None,
        "deployment": deployment,
    }
    return fields, problems


def _banner(kind: str, title: str, text: str) -> str:
    return (
        f'<div class="dis-banner dis-banner--{kind}"><div class="dis-banner__text">'
        f'<span class="dis-banner__title">{_e(title)}</span> {_e(text)}</div></div>'
    )


def _services_control(known: Sequence[str], chosen: Sequence[str]) -> str:
    """Pola wyboru usług z katalogu; bez katalogu pole tekstowe."""
    if not known:
        return _field(
            "Services",
            _text("services_text", ", ".join(chosen), limit=600, hint="checkout, payments"),
            "Names from the service catalog, separated by commas.",
        )
    boxes = "".join(
        f'<label><input type="checkbox" name="services" value="{_e(name)}"'
        f"{' checked' if name in chosen else ''}> {_e(name)}</label><br>"
        for name in known
    )
    return f'<fieldset class="dis-fieldset"><legend>Services</legend>{boxes}</fieldset>'


def _open_form(known: Sequence[str], token: str, draft: Mapping[str, Any] | None) -> str:
    d = draft or {}
    severities = (("", "— choose —"), *((s, f"{s}: {label}") for s, label in SEVERITY_LABEL.items()))
    return (
        '<section class="dis-card" aria-labelledby="report-incident"><h2 id="report-incident">Report an incident</h2>'
        "<p><small>Every role can report one. sev1 and sev2 open a decision in the gate inbox: roll back, fix "
        "forward, turn a flag off or do nothing. No alert text, logs or personal data here.</small></p>"
        f'<form method="post" action="{_e(_link("/incidents", token))}">{_hidden(token)}'
        + _field("What does not work", _text("title", d.get("title"), limit=200, required=True))
        + _field("Severity", _select("severity", d.get("severity"), severities))
        + _services_control(known, list(d.get("services") or []))
        + _field("Environment", _text("environment", d.get("environment") or "prod", limit=32))
        + _field(
            "Change", _text("change", d.get("change"), limit=40, hint="CHG-12"), "Optional: the change you suspect."
        )
        + _field("Link", _text("url", d.get("url"), limit=500, hint="https://"), "Optional: the alert or status page.")
        + '<button class="dis-btn dis-btn--primary" type="submit">Report incident</button></form></section>'
    )


def _gate_cell(item: Mapping[str, Any] | None, token: str) -> str:
    if item is None:
        return DASH
    href = _e(_link(f"/gate/{item['id']}", token))
    if item.get("status") == "open":
        return f'<a href="{href}">{console_assets.pill("waiting", "Waiting for a decision")}</a>'
    outcome = str(item.get("outcome") or "")
    return f'<a href="{href}">{_e(RESPONSE_LABEL.get(outcome, outcome or "closed"))}</a>'


def _change_cell(record: Mapping[str, Any], token: str) -> str:
    change = record.get("change")
    return f'<a href="{_e(_link(f"/trace/{change}", token))}">{_e(change)}</a>' if change else DASH


def _open_table(records: Sequence[Mapping[str, Any]], items: Mapping[str, Mapping[str, Any]], token: str) -> str:
    if not records:
        return "<p><small>No open incidents.</small></p>"
    rows = "".join(
        f'<tr><th scope="row"><a href="{_href("/incidents", r["id"], token)}">{_e(r["id"])}</a></th>'
        f"<td>{_e(r['title'])}</td><td>{severity_pill(r['severity'])}</td>"
        f"<td>{_e(', '.join(incidents.named_services(dict(r))) or DASH)}</td>"
        f"<td>{stamp(r['opened_at'])}</td><td>{_e(detected_text(r))}</td><td>{_change_cell(r, token)}</td>"
        f"<td>{_gate_cell(items.get(r['id']), token)}</td></tr>"
        for r in records
    )
    return (
        '<table><thead><tr><th scope="col">Incident</th><th scope="col">What</th><th scope="col">Severity</th>'
        '<th scope="col">Services</th><th scope="col">Opened</th><th scope="col">Reported by</th>'
        '<th scope="col">Change</th><th scope="col">Response</th></tr></thead>'
        f"<tbody>{rows}</tbody></table>"
    )


def regression_html(status: Mapping[str, Any] | None, incident_id: Any) -> str:
    """DV8 (decyzja 7): stan testu regresji incydentu: wynik `passed` z tagiem `@INC-n`, brak, otwarty albo
    niepotrzebny; bez stanu (nie liczono) kreska."""
    if not status:
        return DASH
    state = status.get("state")
    if state == "covered":
        run = status.get("result") or {}
        when = stamp(run.get("finished_at") or run.get("occurred_at"))
        return f"{console_assets.pill('ok', 'Passed')} <small>run {_e(run.get('execution_id'))}, {when}</small>"
    if state == "missing":
        late = " (more than 7 days)" if status.get("overdue") else ""
        return (
            f"{console_assets.pill('waiting', 'No regression test yet')} <small>tag a test "
            f"<code>@{_e(incident_id)}</code>; it counts once a run with it passes{_e(late)}</small>"
        )
    if state == "pending":
        return f"<small>after the fix: a test tagged <code>@{_e(incident_id)}</code></small>"
    return "<small>not needed (sev3–sev4 or no code change)</small>"


def _resolved_table(
    records: Sequence[Mapping[str, Any]],
    items: Mapping[str, Mapping[str, Any]],
    token: str,
    regression: Mapping[str, Mapping[str, Any]],
) -> str:
    if not records:
        return "<p><small>No resolved incidents yet.</small></p>"
    rows = "".join(
        f'<tr><th scope="row"><a href="{_href("/incidents", r["id"], token)}">{_e(r["id"])}</a></th>'
        f"<td>{_e(r['title'])}</td><td>{severity_pill(r['severity'])}</td><td>{stamp(r['opened_at'])}</td>"
        f"<td>{stamp(r.get('resolved_at'))}</td><td>{duration(incidents.restore_minutes(dict(r)))}</td>"
        f"<td>{_e(RESPONSE_LABEL.get(str(r.get('response') or ''), DASH))}</td>"
        f"<td>{_regression_cell(regression.get(str(r['id'])))}</td></tr>"
        for r in records[:RESOLVED_SHOWN]
    )
    more = (
        f"<p><small>The newest {RESOLVED_SHOWN} of {len(records)}; all of them: "
        "<code>pdi-records incident list</code>.</small></p>"
        if len(records) > RESOLVED_SHOWN
        else ""
    )
    return (
        '<table><thead><tr><th scope="col">Incident</th><th scope="col">What</th><th scope="col">Severity</th>'
        '<th scope="col">Opened</th><th scope="col">Resolved</th><th scope="col">Time to restore</th>'
        f'<th scope="col">Response</th><th scope="col">Regression test</th></tr></thead><tbody>{rows}</tbody>'
        f"</table>{more}"
    )


def _regression_cell(status: Mapping[str, Any] | None) -> str:
    state = (status or {}).get("state")
    if state == "covered":
        return console_assets.pill("ok", "Passed")
    if state == "missing":
        return console_assets.pill("waiting", "Missing")
    return DASH


def page_html(
    records: Sequence[Mapping[str, Any]],
    items: Mapping[str, Mapping[str, Any]],
    *,
    known_services: Sequence[str],
    token: str,
    draft: Mapping[str, Any] | None = None,
    error: str = "",
    regression: Mapping[str, Mapping[str, Any]] | None = None,
) -> str:
    """Treść `/incidents`: formularz zgłoszenia, otwarte incydenty z pozycją decyzji i rozwiązane z czasem
    przywrócenia i stanem testu regresji (DV8). `items` to pozycje skrzynki, a `regression` stany testu regresji
    (`di_quality.regression_status`), oba po numerze incydentu."""
    opened = [r for r in records if r.get("status") == "open"]
    resolved = [r for r in records if r.get("status") == "resolved"]
    mttr = incidents.mttr_minutes([dict(r) for r in resolved])
    banner = _banner("problem", "Not reported.", error) if error else ""
    return (
        '<div class="dd-head"><div><h1>Incidents</h1><p class="dis-lead">Production incidents of the organization: '
        "reported here, by a monitoring webhook or by an agent. Time to restore counts from opening to resolving. "
        "pdi rolls nothing back by itself: a person does it in DI Release or DI Release Control.</p></div></div>"
        f"{banner}"
        f'<h2>Open <span class="dis-count">{len(opened)}</span></h2>{_open_table(opened, items, token)}'
        f"{_open_form(known_services, token, draft)}"
        f'<h2>Resolved <span class="dis-count">{len(resolved)}</span></h2>'
        f"<p>Median time to restore: <strong>{duration(mttr)}</strong></p>"
        f"{_resolved_table(resolved, items, token, regression or {})}"
    )


def _facts(
    record: Mapping[str, Any], item: Mapping[str, Any] | None, token: str, regression: Mapping[str, Any] | None = None
) -> str:
    url = record.get("url")
    rows = [
        ("Severity", f"{severity_pill(record['severity'])} {_e(SEVERITY_LABEL.get(str(record['severity']), ''))}"),
        ("State", console_assets.pill("ok", "Resolved") if record.get("status") == "resolved"
         else console_assets.pill("problem", "Open")),
        ("Services", _e(", ".join(record.get("services") or []) or DASH)),
        ("Environment", _e(record.get("environment") or DASH)),
        ("Opened", stamp(record.get("opened_at"))),
    ]  # fmt: skip
    if record.get("detected_at"):
        rows.append(("Detected", stamp(record["detected_at"])))
    if record.get("resolved_at"):
        rows.append(("Resolved", stamp(record["resolved_at"])))
        rows.append(("Time to restore", duration(incidents.restore_minutes(dict(record)))))
    rows += [
        ("Reported by", _e(detected_text(record))),
        ("Deployment", _e(deployment_text(record))),
        ("Change", _change_cell(record, token)),
        ("Response", _gate_cell(item, token)),
    ]
    if regression is not None:
        rows.append(("Regression test", regression_html(regression, record["id"])))
    if record.get("decision"):
        rows.append(("Decision", f'<a href="{_href("/decisions", record["decision"], token)}">'
                                 f"{_e(record['decision'])}</a>"))  # fmt: skip
    if isinstance(url, str) and url.startswith("https://"):
        rows.append(("Link", f'<a href="{_e(url)}" rel="noopener noreferrer">{_e(url)}</a>'))
    body = "".join(f"<dt>{label}</dt><dd>{value}</dd>" for label, value in rows)
    return f'<dl class="dd-rows">{body}</dl>'


def _resolve_form(record: Mapping[str, Any], token: str) -> str:
    action = _e(_link(f"/incidents/{record['id']}/resolve", token))
    return (
        '<section class="dis-card" aria-labelledby="resolve"><h2 id="resolve">Resolve</h2>'
        f'<form method="post" action="{action}">{_hidden(token)}'
        + _field(
            "Resolved at (UTC)",
            _text("resolved_at", "", limit=20, hint="YYYY-MM-DD HH:MM"),
            "Leave empty for now. Time to restore ends here.",
        )
        + '<button class="dis-btn dis-btn--primary" type="submit">Mark resolved</button></form></section>'
    )


def _links_form(record: Mapping[str, Any], known: Sequence[str], token: str) -> str:
    action = _e(_link(f"/incidents/{record['id']}/links", token))
    raw = record.get("deployment")
    d: Mapping[str, Any] = raw if isinstance(raw, dict) else {}
    deployed = str(d.get("deployed_at") or "").replace("T", " ")[:16]
    return (
        '<section class="dis-card" aria-labelledby="links"><h2 id="links">Links</h2>'
        "<p><small>Which deployment and change led to it, as far as you know. An empty field removes the link."
        "</small></p>"
        f'<form method="post" action="{action}">{_hidden(token)}'
        + _services_control(known, list(record.get("services") or []))
        + _field("Environment", _text("environment", record.get("environment"), limit=32))
        + _field("Change", _text("change", record.get("change"), limit=40, hint="CHG-12"))
        + _field("Deployment: service", _text("deployment_service", d.get("service"), limit=64))
        + _field("Deployment: version or ref", _text("deployment_version", d.get("version") or d.get("ref"), limit=64))
        + _field("Deployed at (UTC)", _text("deployed_at", deployed, limit=20, hint="YYYY-MM-DD HH:MM"))
        + '<button class="dis-btn" type="submit">Save links</button></form></section>'
    )


def _report_section(
    record: Mapping[str, Any],
    report: str | None,
    problems: Mapping[str, str],
    *,
    manages: bool,
    token: str,
    draft: str | None = None,
    regression: Mapping[str, Any] | None = None,
) -> str:
    """Raport po incydencie (decyzja 8 planu): treść, działania (każde można zamienić w PRB) i, dla editor i admin,
    formularz zapisu z szablonem."""
    parts = []
    base = f"/incidents/{record['id']}"
    if report:
        parts.append(f'<pre class="dd-report">{_e(report)}</pre>')
        actions = incidents.report_actions(report)
        if actions:
            rows = []
            for n, action in enumerate(actions, start=1):
                known = problems.get(action)
                if known:
                    tail = f' <a href="{_e(_link("/problems", token))}">{_e(known)}</a>'
                elif manages:
                    tail = (
                        f'<form class="dd-inline" method="post" action="{_e(_link(base + "/action", token))}">'
                        f'{_hidden(token)}<input type="hidden" name="action" value="{n}">'
                        '<button class="dis-btn dis-btn--sm" type="submit">Report as a problem</button></form>'
                    )
                else:
                    tail = ""
                rows.append(f"<li>{_e(action)}{tail}</li>")
            parts.append(
                "<h3>Actions</h3><p><small>Each action can become a problem report (PRB) that goes through triage."
                f"</small></p><ul>{''.join(rows)}</ul>"
            )
    elif record.get("severity") in incidents.REPORT_REQUIRED and record.get("status") == "resolved":
        parts.append(
            f"<p>{console_assets.pill('waiting', 'Report needed')} <small>sev1 and sev2 get a report.</small></p>"
        )
    else:
        parts.append("<p><small>No report yet.</small></p>")
    if (regression or {}).get("state") == "missing":
        parts.append(f"<p>{regression_html(regression, record['id'])}</p>")
    if manages:
        text = draft if draft is not None else report or incidents.report_template(dict(record))
        parts.append(
            f'<form method="post" action="{_e(_link(base + "/report", token))}">{_hidden(token)}'
            + _field(
                "Report (Markdown)",
                f'<textarea class="dd-wide" name="report" rows="18" maxlength="{incidents.REPORT_LIMIT}">'
                f"{_e(text)}</textarea>",
                "Saved as " + _e(incidents.report_name(str(record["id"]))) + " in the registry, with a commit.",
            )
            + '<button class="dis-btn" type="submit">Save report</button></form>'
        )
    else:
        parts.append("<p><small>An editor or admin writes the report.</small></p>")
    return (
        '<section class="dis-card" aria-labelledby="report"><h2 id="report">Post-incident report</h2>'
        f"{''.join(parts)}</section>"
    )


def incident_html(
    record: Mapping[str, Any],
    item: Mapping[str, Any] | None,
    *,
    known_services: Sequence[str],
    manages: bool,
    token: str,
    error: str = "",
    report: str | None = None,
    problems: Mapping[str, str] | None = None,
    report_draft: str | None = None,
    regression: Mapping[str, Any] | None = None,
) -> str:
    """Strona jednego incydentu: fakty, pozycja decyzji o reakcji, raport po incydencie, a dla editor i admin
    rozwiązanie, powiązania i zapis raportu. `problems`: działanie raportu → PRB już z niego założony."""
    banner = _banner("problem", "Not saved.", error) if error else ""
    forms = ""
    if manages:
        if record.get("status") == "open":
            forms += _resolve_form(record, token)
        forms += _links_form(record, known_services, token)
    else:
        forms = (
            "<p><small>An editor or admin resolves the incident and links it to a deployment and a change.</small></p>"
        )
    return (
        f'<div class="dd-head"><div><p class="dd-head__meta"><a href="{_e(_link("/incidents", token))}">Incidents</a>'
        f"</p><h1>{_e(record['id'])} · {_e(record['title'])}</h1></div></div>{banner}"
        f'<div class="dd-split"><div>{_facts(record, item, token, regression)}</div><div>{forms}</div></div>'
        + _report_section(
            record, report, problems or {}, manages=manages, token=token, draft=report_draft, regression=regression
        )
    )


def evidence_html(item: Mapping[str, Any], record: Mapping[str, Any] | None, token: str) -> str:
    """Dowody na stronie bramki „Rollback czy naprawa do przodu?”: incydent, właściciele usług i stan flag
    z ShipScope z chwili otwarcia."""
    if record is None:
        return f"<p><small>Incident {_e(item.get('incident'))} is not in the registry.</small></p>"
    head = (
        f'<h3>Incident <a href="{_href("/incidents", record["id"], token)}">{_e(record["id"])}</a></h3>'
        f"{_facts(record, None, token)}"
    )
    owners = [o for o in item.get("owners") or [] if isinstance(o, dict)]
    owner_rows = "".join(
        f"<li>{_e(o.get('service'))}: {_e((o.get('owner') or {}).get('name'))}"
        + (f" (deputy: {_e((o.get('deputy') or {}).get('name'))})" if o.get("deputy") else "")
        + "</li>"
        for o in owners[:10]
    )
    owners_html = f"<h3>Service owners (service catalog)</h3><ul>{owner_rows}</ul>" if owner_rows else ""
    flags = [f for f in item.get("flags") or [] if isinstance(f, dict)]
    if flags:
        rows = "".join(
            f'<tr><th scope="row" class="dis-mono">{_e(f.get("key"))}</th>'
            f"<td>{_e(', '.join(f.get('services') or []) or DASH)}</td><td>{_flag_state(f.get('prod'))}</td></tr>"
            for f in flags
        )
        flags_html = (
            "<h3>Flags when the incident opened (DI Release)</h3>"
            '<table><thead><tr><th scope="col">Flag</th><th scope="col">Services</th>'
            f'<th scope="col">PROD</th></tr></thead><tbody>{rows}</tbody></table>'
        )
    elif item.get("flags_error"):
        flags_html = (
            f"<p>{console_assets.pill('problem', 'No flags from DI Release')} "
            f"<small>{_e(str(item['flags_error']).rstrip('.'))}.</small></p>"
        )
    elif "flags" in item:
        flags_html = "<p><small>No flag in DI Release covers these services or this change.</small></p>"
    else:
        flags_html = "<p><small>DI Release is not connected, so there is no flag state.</small></p>"
    return f'<section class="dd-incident">{head}{owners_html}{flags_html}</section>'


def _flag_state(prod: Any) -> str:
    if not isinstance(prod, dict):
        return DASH
    state = str(prod.get("state") or "")
    percent = prod.get("percent")
    kind = {"on": "ok", "off": "neutral", "partial": "waiting"}.get(state, "neutral")
    text = f"{state} {percent:g}%" if state == "partial" and isinstance(percent, (int, float)) else state or "?"
    return console_assets.pill(kind, text)
