"""Strona „AI inventory” konsoli (AN15, kontrakt 0.39.0): inwentarz systemów AI i dziennik działań agentów.

Obie zakładki tylko czytają: inwentarz to plik `ai-inventory.yaml` w rejestrze (`pdi.ai_inventory`), dziennik to
wpisy w `agent-audit/` (`pdi.agent_audit`). Widzi je każda rola organizacji, jak dziennik decyzji; zmiana inwentarza
idzie przez plik w rejestrze, a klasa ryzyka przez decyzję (`risk.decision`), nie przez formularz konsoli.

„System AI” znaczy tu wpis `ai-system` kontraktu: funkcja produktu z modelem, agent, skill, prompt albo model
organizacji (słowo z Aktu o AI). Wartości z pliku i z wpisów dziennika idą na stronę wyłącznie przez escape.
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import urlencode

from pdi import agent_audit, ai_inventory, console_assets
from pdi.registry import Registry

LOG_LIMIT = agent_audit.SHOW_LIMIT
STATUSES = ("planned", "pilot", "production", "retired")
RISK_CLASSES = ("unclassified", "minimal", "limited", "high", "prohibited")
OUTCOMES = ("done", "failed", "denied")
KIND_LABEL = {"feature": "Feature", "agent": "Agent", "skill": "Skill", "prompt": "Prompt", "model": "Model"}
STATUS_PILL = {
    "planned": ("neutral", "Planned"),
    "pilot": ("progress", "Pilot"),
    "production": ("ok", "Production"),
    "retired": ("neutral", "Retired"),
}
RISK_PILL = {
    "unclassified": ("waiting", "Not classified"),
    "minimal": ("ok", "Minimal"),
    "limited": ("waiting", "Limited"),
    "high": ("problem", "High"),
    "prohibited": ("problem", "Prohibited"),
}
OUTCOME_PILL = {"done": ("ok", "Done"), "failed": ("problem", "Failed"), "denied": ("waiting", "Denied")}
DATA_LABEL = {
    "public": "public",
    "internal": "internal",
    "confidential": "confidential",
    "personal": "personal data",
    "special_personal": "special personal data",
}
VIA_LABEL = {"gate": "gate", "review": "review", "decision": "decision", "prompt": "prompt"}
_MONTH = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")
_CHANGE = re.compile(r"^CHG-[0-9]{1,9}$")
_DECISION = re.compile(r"^DEC-[0-9]{1,9}$")


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _link(path: str, token: str, query: Mapping[str, str] | None = None) -> str:
    parts = dict(query or {})
    if token:
        parts["t"] = token
    return path + ("?" + urlencode(parts) if parts else "")


def _pill(table: Mapping[str, tuple[str, str]], value: Any) -> str:
    state, word = table.get(str(value), ("neutral", str(value or "—")))
    return console_assets.pill(state, word)


def _tabs(active: str, token: str) -> str:
    links = []
    for key, path, label in (("inventory", "/ai", "Inventory"), ("log", "/ai/log", "Agent log")):
        on = ' is-active" aria-current="page' if key == active else ""
        links.append(f'<a class="dis-tab{on}" href="{_e(_link(path, token))}">{label}</a>')
    return f'<nav class="dis-tabs dd-head__actions" aria-label="AI inventory">{"".join(links)}</nav>'


def _head(active: str, token: str, lead: str) -> str:
    return (
        f'<div class="dd-head"><div><h1>AI inventory</h1><p class="dis-lead">{lead}</p></div>'
        f"{_tabs(active, token)}</div>"
    )


def _stat(label: str, value: Any, note: str = "") -> str:
    tail = f'<span class="dis-stat__note">{_e(note)}</span>' if note else ""
    return (
        f'<div class="dis-card"><div class="dis-stat"><span class="dis-stat__label">{_e(label)}</span>'
        f'<span class="dis-stat__value">{_e(value)}</span>{tail}</div></div>'
    )


def _counts(values: Iterable[str], order: tuple[str, ...]) -> str:
    seen: dict[str, int] = {}
    for v in values:
        seen[v] = seen.get(v, 0) + 1
    return " · ".join(f"{seen[k]} {k}" for k in order if seen.get(k)) or "none"


def _person(value: Any) -> str:
    return _e(value.get("name")) if isinstance(value, dict) and value.get("name") else "<small>—</small>"


def _runs_in(system: Mapping[str, Any]) -> str:
    where = system.get("runs_in") or {}
    parts = [str(x) for key in ("applications", "services", "repos") for x in where.get(key) or []]
    return "<br>".join(_e(p) for p in parts) or "<small>—</small>"


def _review_due(risk: Mapping[str, Any], today: date) -> bool:
    try:
        return date.fromisoformat(str(risk.get("review_by"))) < today
    except ValueError:
        return False


def _risk_cell(system: Mapping[str, Any], token: str, today: date) -> str:
    risk = system.get("risk") or {}
    cell = _pill(RISK_PILL, risk.get("class"))
    decision = str(risk.get("decision") or "")
    if _DECISION.fullmatch(decision):
        cell += f' <a class="dis-tag" href="{_e(_link(f"/decisions/{decision}", token))}">{_e(decision)}</a>'
    elif decision:
        cell += f" <small>{_e(decision)}</small>"
    if _review_due(risk, today):
        cell += f"<br>{console_assets.pill('waiting', 'Review due')} <small>since {_e(risk.get('review_by'))}</small>"
    elif risk.get("review_by"):
        cell += f"<br><small>review by {_e(risk.get('review_by'))}</small>"
    return cell


def _data_cell(system: Mapping[str, Any]) -> str:
    classes = (system.get("data") or {}).get("classes") or []
    return " ".join(f'<span class="dis-tag">{_e(DATA_LABEL.get(c, c))}</span>' for c in classes) or "<small>—</small>"


def _system_row(system: Mapping[str, Any], token: str, today: date, logged: Mapping[str, int]) -> str:
    sid = str(system.get("id") or "")
    version = f" <small>{_e(system.get('version'))}</small>" if system.get("version") else ""
    description = f"<br><small>{_e(system.get('description'))}</small>" if system.get("description") else ""
    models = "<br>".join(_e(m) for m in system.get("models") or []) or "<small>—</small>"
    deputy = f"<br><small>deputy {_person(system.get('deputy'))}</small>" if system.get("deputy") else ""
    count = logged.get(sid, 0)
    log = f'<a href="{_e(_link("/ai/log", token, {"system": sid}))}">{count}</a>' if count else "<small>none</small>"
    return (
        f'<tr id="system-{_e(sid)}"><td><strong>{_e(system.get("name"))}</strong>{version}'
        f'<br><span class="dis-mono">{_e(sid)}</span>{description}</td>'
        f"<td>{_e(KIND_LABEL.get(str(system.get('kind')), system.get('kind')))}</td>"
        f"<td>{_pill(STATUS_PILL, system.get('status'))}</td>"
        f"<td>{_risk_cell(system, token, today)}</td><td>{_data_cell(system)}</td>"
        f"<td>{_person(system.get('owner'))}{deputy}</td><td>{_runs_in(system)}</td><td>{models}</td>"
        f"<td>{log}</td></tr>"
    )


def _logged_systems(registry: Registry) -> dict[str, int]:
    found: dict[str, int] = {}
    for record in agent_audit.records(registry):
        sid = record.get("ai_system")
        if isinstance(sid, str) and sid:
            found[sid] = found.get(sid, 0) + 1
    return found


_NO_FILE = (
    "<p>There is no AI inventory yet. The organization keeps it as <code>ai-inventory.yaml</code> in the "
    "registry directory (or in the file named by <code>PDI_AI_INVENTORY</code>), in the shape of "
    "<code>contract/ai-inventory.schema.json</code>; <code>pdi-records inventory check</code> checks it.</p>"
)


def inventory_html(registry: Registry, token: str, today: date) -> str:
    """Zakładka „Inventory”: liczby, systemy z etapem i klasą ryzyka, systemy z dziennika spoza inwentarza."""
    logged = _logged_systems(registry)
    try:
        inventory = ai_inventory.load(registry)
    except ai_inventory.InvalidInventory as e:
        return (
            _head("inventory", token, "Where the organization uses AI, and how each use is classified.")
            + '<div class="dis-banner dis-banner--problem"><div class="dis-banner__text">'
            f'<span class="dis-banner__title">The inventory file cannot be read.</span> {_e(e)}</div></div>'
        )
    if inventory is None:
        return _head("inventory", token, "Where the organization uses AI, and how each use is classified.") + _NO_FILE
    systems = list(inventory["systems"])
    known = {str(s["id"]) for s in systems}
    due = sum(1 for s in systems if _review_due(s.get("risk") or {}, today))
    active = [s for s in systems if s.get("status") in ("pilot", "production")]
    sensitive = {"personal", "special_personal"}
    personal = sum(1 for s in systems if sensitive & set((s.get("data") or {}).get("classes") or []))
    stats = (
        '<div class="dis-cards">'
        + _stat("AI systems", len(systems), _counts((str(s.get("status")) for s in systems), STATUSES))
        + _stat("Pilot or production", len(active), "used on live data")
        + _stat(
            "Not classified",
            sum(1 for s in systems if s["risk"]["class"] == "unclassified"),
            "AI Act: "
            + _counts((str(s["risk"]["class"]) for s in systems if s["risk"]["class"] != "unclassified"), RISK_CLASSES),
        )
        + _stat("Review due", due, "classification past its review date")
        + _stat("Personal data", personal, "systems that receive personal data")
        + "</div>"
    )
    rows = "".join(
        _system_row(s, token, today, logged)
        for s in sorted(systems, key=lambda s: (STATUSES.index(s["status"]) if s["status"] in STATUSES else 9, s["id"]))
    )
    table = (
        "<table><thead><tr><th>System</th><th>Kind</th><th>Stage</th><th>Risk class</th><th>Data</th>"
        "<th>Owner</th><th>Runs in</th><th>Models</th><th>Log entries</th></tr></thead>"
        f"<tbody>{rows or '<tr><td colspan=9><small>the inventory lists no system</small></td></tr>'}</tbody></table>"
    )
    unknown = sorted((sid, n) for sid, n in logged.items() if sid not in known)
    unknown_html = ""
    if unknown:
        items = "".join(
            f'<li><a href="{_e(_link("/ai/log", token, {"system": sid}))}"><span class="dis-mono">{_e(sid)}</span>'
            f"</a> <small>{n} log entr{'y' if n == 1 else 'ies'}</small></li>"
            for sid, n in unknown
        )
        unknown_html = (
            "<h2>In the agent log, not in the inventory</h2>"
            "<p><small>The log records what happened, so it keeps these entries; add the systems to the inventory "
            f"or correct the agents' <code>TF_AI_SYSTEM</code>.</small></p><ul>{items}</ul>"
        )
    stamp = str(inventory.get("updated_at") or "")
    updated = f" Updated {_e(stamp[:16].replace('T', ' '))} UTC." if stamp else ""
    return (
        _head("inventory", token, f"Where the organization uses AI, and how each use is classified.{updated}")
        + stats
        + table
        + unknown_html
        + "<p><small>Read only: the inventory changes in <code>ai-inventory.yaml</code> in the registry, and a risk "
        "class is a human decision recorded in the decision log.</small></p>"
    )


@dataclass(frozen=True)
class LogFilters:
    agent: str = ""
    system: str = ""
    change: str = ""
    month: str = ""
    outcome: str = ""

    def query(self) -> dict[str, str]:
        return {k: v for k, v in vars(self).items() if v}


def log_filters(params: Mapping[str, str]) -> LogFilters:
    """Filtry z adresu; wartość spoza dopuszczalnego kształtu jest pomijana, nie zgłaszana."""

    def text(name: str, limit: int) -> str:
        value = str(params.get(name) or "").strip()
        return value if 0 < len(value) <= limit and value.isprintable() else ""

    month = text("month", 7)
    change = text("change", 13)
    outcome = text("outcome", 6)
    return LogFilters(
        agent=text("agent", 255),
        system=text("system", 64),
        change=change if _CHANGE.fullmatch(change) else "",
        month=month if _MONTH.fullmatch(month) else "",
        outcome=outcome if outcome in OUTCOMES else "",
    )


def _filter_form(f: LogFilters, token: str, agents: list[str], systems: list[str]) -> str:
    def select(name: str, label: str, chosen: str, values: Iterable[str]) -> str:
        opts = [f'<option value=""{" selected" if not chosen else ""}>any</option>']
        opts += [f'<option value="{_e(v)}"{" selected" if v == chosen else ""}>{_e(v)}</option>' for v in values]
        return (
            f'<label class="dis-field"><span class="dis-label">{label}</span>'
            f'<select name="{name}">{"".join(opts)}</select></label>'
        )

    hidden = f'<input type="hidden" name="t" value="{_e(token)}">' if token else ""
    return (
        f'<form class="dd-filters" method="get" action="/ai/log">{hidden}'
        + select("agent", "Agent", f.agent, agents)
        + select("system", "AI system", f.system, systems)
        + f'<label class="dis-field"><span class="dis-label">Change</span><input name="change" value="{_e(f.change)}" '
        'placeholder="CHG-1"></label>'
        f'<label class="dis-field"><span class="dis-label">Month</span><input name="month" value="{_e(f.month)}" '
        'placeholder="YYYY-MM"></label>'
        + select("outcome", "Outcome", f.outcome, OUTCOMES)
        + '<button class="dis-btn dis-btn--sm">Show</button></form>'
    )


def _target(action: Mapping[str, Any]) -> str:
    target = action.get("target") or {}
    if not isinstance(target, dict) or not target:
        return "<small>—</small>"
    where = target.get("repo") or target.get("system") or ""
    files = target.get("files")
    count = f" · {int(files)} file{'' if files == 1 else 's'}" if isinstance(files, int) else ""
    return f"{_e(where)}{count}" or "<small>—</small>"


def _approval(record: Mapping[str, Any]) -> str:
    approval = record.get("approval")
    if isinstance(approval, dict):
        via = VIA_LABEL.get(str(approval.get("via")), approval.get("via"))
        ref = f" <small>{_e(approval.get('ref'))}</small>" if approval.get("ref") else ""
        return f"{_person(approval.get('by'))} <small>by {_e(via)}</small>{ref}"
    level = (record.get("autonomy") or {}).get("level")
    if isinstance(level, int):
        return f"<small>none · autonomy level {level}</small>"
    return "<small>none</small>"


def _model(record: Mapping[str, Any]) -> str:
    model = record.get("model") or {}
    return _e(model.get("answered") or model.get("requested")) if isinstance(model, dict) else ""


def _log_row(record: Mapping[str, Any], token: str, known: set[str] | None) -> str:
    agent = record.get("agent") or {}
    action = record.get("action") or {}
    sid = str(record.get("ai_system") or "")
    if not sid:
        system = "<small>—</small>"
    elif known is not None and sid not in known:
        system = f'<span class="dis-mono">{_e(sid)}</span><br><small>not in the inventory</small>'
    else:
        system = f'<a class="dis-mono" href="{_e(_link("/ai", token))}#system-{_e(sid)}">{_e(sid)}</a>'
    change = str(record.get("change") or "")
    change_cell = (
        f'<a class="dis-tag" href="{_e(_link(f"/trace/{change}", token))}">{_e(change)}</a>'
        if _CHANGE.fullmatch(change)
        else (_e(change) or "<small>—</small>")
    )
    summary = f"<br><small>{_e(action.get('summary'))}</small>" if action.get("summary") else ""
    return (
        f"<tr><td>{_e(str(record.get('at') or '').replace('T', ' ').removesuffix('Z'))}</td>"
        f"<td>{_e(agent.get('name'))}<br><small>for {_person(agent.get('owner'))}</small></td>"
        f"<td>{system}</td><td>{_model(record) or '<small>—</small>'}</td>"
        f'<td><span class="dis-tag">{_e(action.get("kind"))}</span> '
        f'<span class="dis-mono dd-break">{_e(action.get("tool"))}</span>{summary}</td>'
        f"<td>{_target(action)}</td><td>{_pill(OUTCOME_PILL, record.get('outcome'))}</td>"
        f"<td>{_approval(record)}</td><td>{change_cell}</td></tr>"
    )


def log_html(registry: Registry, token: str, f: LogFilters) -> str:
    """Zakładka „Agent log”: filtry i najnowsze wpisy, z liczbą działań `execute` bez zatwierdzenia."""
    every = list(agent_audit.records(registry))
    agents = sorted({str(r["agent"].get("name")) for r in every if isinstance(r.get("agent"), dict)})
    systems = sorted({str(r["ai_system"]) for r in every if r.get("ai_system")})
    found = [
        r
        for r in agent_audit.show(
            registry,
            agent=f.agent or None,
            change=f.change or None,
            month=f.month or None,
            limit=len(every),
        )
        if (not f.system or r.get("ai_system") == f.system) and (not f.outcome or r.get("outcome") == f.outcome)
    ]
    known = ai_inventory.system_ids(registry)
    unapproved = sum(
        1 for r in found if (r.get("action") or {}).get("kind") == "execute" and not isinstance(r.get("approval"), dict)
    )
    lead = (
        f"{len(found)} action{'' if len(found) == 1 else 's'} · {unapproved} executed without an approval"
        if every
        else "What the agents did, for whom, with which model, and who approved it."
    )
    if not every:
        return _head("log", token, lead) + (
            "<p>The agent log is empty. The factory (tf) sends it from the mode-pdi hook to "
            "<code>POST /audit/tf</code> once <code>PDI_SUITE_ORGANIZATION</code> is set; an export is read with "
            "<code>pdi-records audit import</code>.</p>"
        )
    shown = found[:LOG_LIMIT]
    more = (
        f"<p><small>Showing the newest {len(shown)} of {len(found)}; narrow the filters.</small></p>"
        if len(found) > LOG_LIMIT
        else ""
    )
    rows = "".join(_log_row(r, token, known) for r in shown)
    clear = f' <a href="{_e(_link("/ai/log", token))}">Clear the filters</a>' if f.query() else ""
    return (
        _head("log", token, lead)
        + _filter_form(f, token, agents, systems)
        + more
        + "<table><thead><tr><th>When (UTC)</th><th>Agent</th><th>AI system</th><th>Model</th><th>Action</th>"
        "<th>Target</th><th>Outcome</th><th>Approved by</th><th>Change</th></tr></thead>"
        f"<tbody>{rows or f'<tr><td colspan=9><small>no action matches these filters.</small>{clear}</td></tr>'}"
        "</tbody></table>"
        + "<p><small>Each entry is one action of an agent, without the prompt or the answer. The log is appended "
        "to and never rewritten.</small></p>"
    )
