"""Strona „AI inventory” konsoli (AN15, kontrakt 0.39.0): inwentarz systemów AI i dziennik działań agentów.

Inwentarz to plik `ai-inventory.yaml` w rejestrze (`pdi.ai_inventory`), dziennik to wpisy w `agent-audit/`
(`pdi.agent_audit`). Widzi je każda rola organizacji, jak dziennik decyzji. Zmienia inwentarz tylko admin
organizacji zalogowany przez suitę (decyzja DO4, docs/plan-an15-edycja-inwentarza.md): formularz wpisu
(`system_form_html`, `system_from_form`) i zakładka „Changes” z historią zmian dla każdej roli. Plik spod
`PDI_AI_INVENTORY` i zły plik konsola tylko pokazuje.

„System AI” znaczy tu wpis `ai-system` kontraktu: funkcja produktu z modelem, agent, skill, prompt albo model
organizacji (słowo z Aktu o AI). Wartości z pliku i z wpisów dziennika idą na stronę wyłącznie przez escape.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import urlencode

from pdi import agent_audit, agent_permissions, ai_inventory, console_assets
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
SYSTEM_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
KINDS = tuple(KIND_LABEL)
ROLES = ("provider", "deployer")
DATA_CLASSES = tuple(DATA_LABEL)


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
    for key, path, label in (
        ("inventory", "/ai", "Inventory"),
        ("log", "/ai/log", "Agent log"),
        ("changes", "/ai/changes", "Changes"),
    ):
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


def _system_row(
    system: Mapping[str, Any], token: str, today: date, logged: Mapping[str, int], *, edit: bool = False
) -> str:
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
        f"<td>{log}</td>" + (f'<td><a href="/ai/systems/{_e(sid)}">Edit</a></td>' if edit else "") + "</tr>"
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


def inventory_html(registry: Registry, token: str, today: date, *, admin: bool = False, notice: str = "") -> str:
    """Zakładka „Inventory”: liczby, systemy z etapem i klasą ryzyka, systemy z dziennika spoza inwentarza.

    `admin` (admin organizacji w trybie suity) dostaje „Add AI system” i „Edit”, gdy plik jest w rejestrze i da się go
    przeczytać; `notice` to komunikat po zapisie (np. nieudany commit)."""
    edit = admin and ai_inventory.editable(registry)
    banner = (
        f'<div class="dis-banner dis-banner--waiting"><div class="dis-banner__text">{_e(notice)}</div></div>'
        if notice
        else ""
    )
    add = '<p><a class="dis-btn dis-btn--primary" href="/ai/systems/new">Add AI system</a></p>' if edit else ""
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
        lead = "Where the organization uses AI, and how each use is classified."
        note = "" if edit else f"<p><small>{_read_only_note(registry, edit)}</small></p>"
        return _head("inventory", token, lead) + banner + (_NO_FILE_ADMIN if edit else _NO_FILE) + add + note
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
        _system_row(s, token, today, logged, edit=edit)
        for s in sorted(systems, key=lambda s: (STATUSES.index(s["status"]) if s["status"] in STATUSES else 9, s["id"]))
    )
    table = (
        "<table><thead><tr><th>System</th><th>Kind</th><th>Stage</th><th>Risk class</th><th>Data</th>"
        "<th>Owner</th><th>Runs in</th><th>Models</th><th>Log entries</th>"
        + ("<th></th>" if edit else "")  # jak w operating modelu; ukryty tekst wyszedłby poza przewijaną tabelę
        + "</tr></thead>"
        f"<tbody>{rows or '<tr><td colspan=10><small>the inventory lists no system</small></td></tr>'}</tbody></table>"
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
        + banner
        + stats
        + add
        + table
        + unknown_html
        + f"<p><small>{_read_only_note(registry, edit)}</small></p>"
    )


def _read_only_note(registry: Registry, edit: bool) -> str:
    if edit:
        return (
            "You are an admin of the organization, so you change the inventory here; every change is kept on the "
            "Changes tab. Systems are retired, never removed: the agent log points to them."
        )
    if not ai_inventory.editable(registry):
        return (
            f"Read only: the inventory comes from <code>{ai_inventory.ENV_PATH}</code> and changes where that file "
            "is managed."
        )
    return "Only an admin of the organization changes the inventory; every change is kept on the Changes tab."


_NO_FILE_ADMIN = (
    "<p>There is no AI inventory yet. Add the first AI system below; the inventory is kept as "
    "<code>ai-inventory.yaml</code> in the registry, in the shape of "
    "<code>contract/ai-inventory.schema.json</code>.</p>"
)


# --- Formularz wpisu (tylko admin, DO4) -------------------------------------------------------------------------------

People = Sequence[tuple[str, str]]  # (sub, nazwa) osób, które konsola zna


def _lines(value: Any) -> str:
    return "\n".join(str(v) for v in value or [])


def _field(label: str, control: str, hint: str = "") -> str:
    tail = f'<span class="dis-hint">{hint}</span>' if hint else ""
    return f'<label class="dis-field"><span class="dis-label">{label}</span>{control}{tail}</label>'


def _text(name: str, value: Any, *, limit: int, required: bool = False, pattern: str = "", kind: str = "text") -> str:
    extra = (" required" if required else "") + (f' pattern="{_e(pattern)}"' if pattern else "")
    return f'<input type="{kind}" name="{name}" value="{_e(value)}" maxlength="{limit}"{extra}>'


def _area(name: str, value: Any, limit: int) -> str:
    return f'<textarea name="{name}" maxlength="{limit}">{_e(value)}</textarea>'


def _select(name: str, chosen: Any, options: Iterable[tuple[str, str]]) -> str:
    opts = "".join(
        f'<option value="{_e(v)}"{" selected" if v == (chosen or "") else ""}>{_e(label)}</option>'
        for v, label in options
    )
    return f'<select name="{name}">{opts}</select>'


def _people_options(people: People, *chosen: Any) -> list[tuple[str, str]]:
    known = dict(people)
    for person in chosen:  # osoba z pliku, która nie logowała się do tej konsoli, zostaje do wyboru
        if isinstance(person, dict) and person.get("id"):
            known.setdefault(str(person["id"]), str(person.get("name") or person["id"]))
    return sorted(known.items(), key=lambda kv: kv[1].lower())


def system_form_html(system: Mapping[str, Any] | None, *, people: People, base: str, new: bool, error: str = "") -> str:
    """Formularz wpisu `ai-system` (dodanie albo zmiana); `system` to wpis z pliku albo z odesłanego formularza.

    `base` to `updated_at` inwentarza, który admin widzi; wartości tylko przez escape; listy po jednej w linii."""
    s: Mapping[str, Any] = system or {}
    sid = str(s.get("id") or "")
    risk = s.get("risk") or {}
    data = s.get("data") or {}
    where = s.get("runs_in") or {}
    dpia = s.get("dpia") or {}
    owner, deputy = s.get("owner") or {}, s.get("deputy") or {}
    banner = (
        '<div class="dis-banner dis-banner--problem"><div class="dis-banner__text">'
        f'<span class="dis-banner__title">Not saved.</span> {_e(error)}</div></div>'
        if error
        else ""
    )
    action = "/ai/systems" if new else f"/ai/systems/{sid}"
    ident = (
        _field(
            "Identifier",
            _text("id", sid, limit=64, required=True, pattern=SYSTEM_ID.pattern),
            "Lower-case letters, digits and hyphens. It cannot change later: the agent log points to it.",
        )
        if new
        else f'<p>Identifier <span class="dis-mono">{_e(sid)}</span></p>'
    )
    person_opts = _people_options(people, owner, deputy)
    checks = "".join(
        f'<label><input type="checkbox" name="data_classes" value="{c}"'
        f"{' checked' if c in (data.get('classes') or []) else ''}> {_e(label)}</label><br>"
        for c, label in DATA_LABEL.items()
    )
    sources = s.get("sources") or []
    kept = (
        f"<p><small>The knowledge sources recorded for this system ({len(sources)}) stay as they are; they "
        "change in <code>ai-inventory.yaml</code>.</small></p>"
        if sources
        else ""
    )
    title = "Add AI system" if new else f"Edit {_e(s.get('name') or sid)}"
    return (
        f'<div class="dd-head"><div><h1>{title}</h1><p class="dis-lead">An entry of the AI inventory '
        "(<code>ai-system</code>, contract 0.40.1). Only an admin of the organization changes it.</p></div></div>"
        + banner
        + f'<form method="post" action="{_e(action)}"><input type="hidden" name="base" value="{_e(base)}">'
        + '<fieldset class="dis-fieldset"><legend>System</legend>'
        + ident
        + _field("Name", _text("name", s.get("name"), limit=120, required=True))
        + _field("Description", _area("description", s.get("description"), 1000))
        + _field("Kind", _select("kind", s.get("kind") or "feature", ((k, KIND_LABEL[k]) for k in KINDS)))
        + _field("Version", _text("version", s.get("version"), limit=64))
        + _field(
            "Agent id",
            _text("agent_id", s.get("agent_id"), limit=255),
            "The agent's subject in DI Identity; required for the kind Agent.",
        )
        + _field(
            "Stage",
            _select("status", s.get("status") or "planned", ((k, STATUS_PILL[k][1]) for k in STATUSES)),
            "Retire a system you no longer use; it stays in the inventory.",
        )
        + "</fieldset>"
        + '<fieldset class="dis-fieldset"><legend>Responsibility</legend>'
        + _field("Owner", _select("owner", owner.get("id"), [("", "— choose a person —"), *person_opts]))
        + _field("Deputy", _select("deputy", deputy.get("id"), [("", "none"), *person_opts]))
        + "<p><small>A person who has signed in to this console. A human answers for the system, never an agent."
        "</small></p></fieldset>"
        + '<fieldset class="dis-fieldset"><legend>Where it runs</legend>'
        + _field("Applications", _area("applications", _lines(where.get("applications")), 2000), "One per line.")
        + _field("Services", _area("services", _lines(where.get("services")), 4000), "From the service catalog.")
        + _field("Repositories", _area("repos", _lines(where.get("repos")), 6000), "owner/name, one per line.")
        + _field("Models", _area("models", _lines(s.get("models")), 2000), "One per line.")
        + "</fieldset>"
        + '<fieldset class="dis-fieldset"><legend>Risk (AI Act)</legend>'
        + _field(
            "Risk class",
            _select("risk_class", risk.get("class") or "unclassified", ((k, RISK_PILL[k][1]) for k in RISK_CLASSES)),
            "A system in pilot or production needs a class, and a prohibited one cannot be in use.",
        )
        + _field("Role", _select("risk_role", risk.get("role"), [("", "—"), *((r, r) for r in ROLES)]))
        + _field(
            "Basis",
            _area("risk_basis", risk.get("basis"), 1000),
            "Why this class. Needed whenever the class changes.",
        )
        + _field(
            "Assessed on",
            _text("risk_assessed_at", risk.get("assessed_at"), limit=10, kind="date"),
            "Left empty, a changed class is dated today.",
        )
        + _field("Review by", _text("risk_review_by", risk.get("review_by"), limit=10, kind="date"))
        + _field("Decision", _text("risk_decision", risk.get("decision"), limit=20), "e.g. DEC-41")
        + ("<p><small>A high-risk system usually needs a DPIA.</small></p>" if risk.get("class") == "high" else "")
        + "</fieldset>"
        + '<fieldset class="dis-fieldset"><legend>Data</legend>'
        + f'<fieldset class="dis-fieldset"><legend>Data classes</legend>{checks}</fieldset>'
        + _field("Note", _area("data_note", data.get("note"), 1000))
        + _field("DPIA reference", _text("dpia_ref", dpia.get("ref"), limit=500))
        + _field("DPIA review by", _text("dpia_review_by", dpia.get("review_by"), limit=10, kind="date"))
        + _field("Decisions", _area("decisions", _lines(s.get("decisions")), 1200), "Decision ids, one per line.")
        + kept
        + "</fieldset>"
        + '<p class="dd-actions"><button class="dis-btn--primary" type="submit">Save</button> '
        + '<a class="dis-btn" href="/ai">Cancel</a></p></form>'
    )


def _split(value: str) -> list[str]:
    return [line.strip() for line in value.replace("\r", "").split("\n") if line.strip()]


def system_from_form(
    one: Callable[[str], str],
    many: Callable[[str], list[str]],
    *,
    old: Mapping[str, Any] | None,
    people: People,
) -> tuple[dict[str, Any], list[str]]:
    """Wpis z formularza; puste pole opcjonalne nie trafia do wpisu, `sources` zostaje z pliku, identyfikator
    zmienianego wpisu z pliku. Kształt sprawdza dopiero schemat przy zapisie (`ai_inventory.save`). Zwraca też
    problemy, których schemat nie nazwie po ludzku (osoba spoza listy, brak właściciela); wpis i tak wraca, żeby
    formularz pokazał wpisane wartości.
    """
    problems: list[str] = []
    known = dict(_people_options(people, (old or {}).get("owner"), (old or {}).get("deputy")))

    def person(field: str) -> dict[str, str] | None:
        sub = one(field).strip()
        if not sub:
            return None
        if sub not in known:
            problems.append(f"{field}: choose a person from the list")
            return None
        return {"name": known[sub], "id": sub}

    def put(target: dict[str, Any], key: str, value: Any) -> None:
        if value is not None and value != "" and not (isinstance(value, (list, dict)) and not value):
            target[key] = value

    system: dict[str, Any] = {"id": (old or {}).get("id") or one("id").strip()}
    put(system, "name", one("name").strip())
    put(system, "description", one("description").strip())
    system["kind"] = one("kind").strip()
    put(system, "version", one("version").strip())
    owner = person("owner")
    if owner is None and not one("owner").strip():
        problems.append("owner: choose the person who answers for the system")
    elif owner is not None:
        system["owner"] = owner
    put(system, "deputy", person("deputy"))
    put(system, "agent_id", one("agent_id").strip())
    system["status"] = one("status").strip()
    runs_in: dict[str, Any] = {}
    for key in ("applications", "services", "repos"):
        put(runs_in, key, _split(one(key)))
    put(system, "runs_in", runs_in)
    put(system, "models", _split(one("models")))
    risk: dict[str, Any] = {"class": one("risk_class").strip()}
    put(risk, "role", one("risk_role").strip())
    put(risk, "basis", one("risk_basis").strip())
    put(risk, "assessed_at", one("risk_assessed_at").strip())
    put(risk, "decision", one("risk_decision").strip())
    put(risk, "review_by", one("risk_review_by").strip())
    system["risk"] = risk
    data: dict[str, Any] = {"classes": [c for c in DATA_CLASSES if c in set(many("data_classes"))]}
    put(data, "note", one("data_note").strip())
    system["data"] = data
    put(system, "sources", (old or {}).get("sources"))
    dpia: dict[str, Any] = {}
    put(dpia, "ref", one("dpia_ref").strip())
    put(dpia, "review_by", one("dpia_review_by").strip())
    put(system, "dpia", dpia)
    put(system, "decisions", _split(one("decisions")))
    return system, problems


def describe_change(old: Mapping[str, Any] | None, new: Mapping[str, Any]) -> str:
    """Opis zmiany do historii: dodanie albo lista zmienionych pól; bez wartości (mogą być długie)."""
    if old is None:
        return f"added {new.get('id')}"
    keys = sorted({*old, *new} - {"id"})
    changed = [k for k in keys if old.get(k) != new.get(k)]
    if not changed:
        return f"saved {new.get('id')} without changes"
    what = ", ".join(changed)
    if old.get("status") != new.get("status"):
        what += f" (stage {old.get('status')} → {new.get('status')})"
    if (old.get("risk") or {}).get("class") != (new.get("risk") or {}).get("class"):
        what += f" (risk class {(old.get('risk') or {}).get('class')} → {(new.get('risk') or {}).get('class')})"
    return f"changed {new.get('id')}: {what}"


def changes_html(registry: Registry, token: str) -> str:
    """Zakładka „Changes”: kto, kiedy i co zmienił w inwentarzu z konsoli (bez treści pliku), każda rola."""
    entries = ai_inventory.history(registry)
    lead = "Who changed the AI inventory in this console, and when."
    if not entries:
        return _head("changes", token, lead) + "<p>No change has been made in the console yet.</p>"
    rows = "".join(
        f"<tr><td>{_e(str(e.get('at') or '').replace('T', ' ').removesuffix('Z'))}</td>"
        f"<td>{_person(e.get('by'))}</td><td>{_e(e.get('what'))}</td></tr>"
        for e in entries
    )
    return (
        _head("changes", token, lead) + "<table><thead><tr><th>When (UTC)</th><th>Who</th><th>What</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
        f"<p><small>The newest {ai_inventory.HISTORY_SHOWN} changes; the registry keeps the file before and after "
        f"each one in <code>{ai_inventory.HISTORY_FILE}</code>.</small></p>"
    )


@dataclass(frozen=True)
class LogFilters:
    agent: str = ""
    system: str = ""
    change: str = ""
    month: str = ""
    outcome: str = ""
    above: str = ""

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
        above="1" if text("above", 1) == "1" else "",
    )


def _filter_form(f: LogFilters, token: str, agents: list[str], systems: list[str], *, matrix: bool = False) -> str:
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
        + (
            '<label class="dis-field"><span class="dis-label">Permissions</span><select name="above">'
            f'<option value=""{"" if f.above else " selected"}>any</option>'
            f'<option value="1"{" selected" if f.above else ""}>above the agent\'s level</option></select></label>'
            if matrix
            else ""
        )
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


def _above(found: Mapping[str, Any] | None) -> str:
    """Znacznik wpisu powyżej poziomu agenta (AN16): rodzaj działania, poziom w systemie i wiersz macierzy."""
    if found is None:
        return ""
    return (
        '<br><span class="dis-pill dis-pill--problem">Above level</span> '
        f'<small>{_e(found["kind"])} in <span class="dis-mono">{_e(found["system"])}</span>, allowed '
        f'<span class="dis-mono">{_e(found["level"])}</span> by {_e(agent_permissions.row_text(found))}</small>'
    )


def _log_row(
    record: Mapping[str, Any], token: str, known: set[str] | None, matrix: Mapping[str, Any] | None = None
) -> str:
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
    above = _above(agent_permissions.overstep(record, matrix)) if matrix is not None else ""
    return (
        f"<tr><td>{_e(str(record.get('at') or '').replace('T', ' ').removesuffix('Z'))}</td>"
        f"<td>{_e(agent.get('name'))}<br><small>for {_person(agent.get('owner'))}</small></td>"
        f"<td>{system}</td><td>{_model(record) or '<small>—</small>'}</td>"
        f'<td><span class="dis-tag">{_e(action.get("kind"))}</span> '
        f'<span class="dis-mono dd-break">{_e(action.get("tool"))}</span>{summary}</td>'
        f"<td>{_target(action)}</td><td>{_pill(OUTCOME_PILL, record.get('outcome'))}{above}</td>"
        f"<td>{_approval(record)}</td><td>{change_cell}</td></tr>"
    )


def _permissions_note(reading: agent_permissions.Reading | None, above: int) -> str:
    """Zdanie o macierzy uprawnień organizacji nad tabelą (AN16); bez logowania przez suitę — nic."""
    if reading is None:
        return ""
    if reading.state == "none":
        return (
            "<p><small>The organization has no agent permissions, so no action is marked. An admin sets them on the "
            "<strong>Agents</strong> page of the Admin Console.</small></p>"
        )
    if reading.state != "set" or reading.matrix is None:
        return "<p><small>The agent permissions could not be read now, so no action is marked.</small></p>"
    m = reading.matrix
    when = str(m.get("updated_at") or "").replace("T", " ").removesuffix("Z")
    return (
        f"<p><small>Marked against the organization's agent permissions as they are now (changed {_e(when)} UTC by "
        f"{_person(m.get('updated_by'))}), not as they were at the time of each action: {above} "
        f"action{'' if above == 1 else 's'} above the agent's level. The factory blocks such actions with its "
        "permissions hook; a marked one ran without the hook or before the factory fetched its copy.</small></p>"
    )


def log_html(
    registry: Registry, token: str, f: LogFilters, permissions: agent_permissions.Reading | None = None
) -> str:
    """Zakładka „Agent log”: filtry i najnowsze wpisy, z liczbą działań `execute` bez zatwierdzenia, a z macierzą
    uprawnień organizacji (AN16) — ze znacznikiem i liczbą działań powyżej poziomu agenta."""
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
    matrix = permissions.matrix if permissions is not None and permissions.state == "set" else None
    above = 0 if matrix is None else sum(1 for r in found if agent_permissions.overstep(r, matrix) is not None)
    if matrix is not None and f.above:
        found = [r for r in found if agent_permissions.overstep(r, matrix) is not None]
    known = ai_inventory.system_ids(registry)
    unapproved = sum(
        1 for r in found if (r.get("action") or {}).get("kind") == "execute" and not isinstance(r.get("approval"), dict)
    )
    lead = (
        f"{len(found)} action{'' if len(found) == 1 else 's'} · {unapproved} executed without an approval"
        + (f" · {above} above the agent's level" if matrix is not None else "")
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
    rows = "".join(_log_row(r, token, known, matrix) for r in shown)
    clear = f' <a href="{_e(_link("/ai/log", token))}">Clear the filters</a>' if f.query() else ""
    return (
        _head("log", token, lead)
        + _filter_form(f, token, agents, systems, matrix=matrix is not None)
        + _permissions_note(permissions, above)
        + more
        + "<table><thead><tr><th>When (UTC)</th><th>Agent</th><th>AI system</th><th>Model</th><th>Action</th>"
        "<th>Target</th><th>Outcome</th><th>Approved by</th><th>Change</th></tr></thead>"
        f"<tbody>{rows or f'<tr><td colspan=9><small>no action matches these filters.</small>{clear}</td></tr>'}"
        "</tbody></table>"
        + "<p><small>Each entry is one action of an agent, without the prompt or the answer. The log is appended "
        "to and never rewritten.</small></p>"
    )
