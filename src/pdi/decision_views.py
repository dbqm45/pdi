"""Rejestr decyzji dla człowieka i innych aplikacji suity (P1, docs/plan-przegladanie-decyzji.md).

Filtry (projekt, rodzaj, typ, status, okres, słowa), grupowanie po obszarze (projekt → komponent z `applies_to`, typ
decyzji albo rodzaj), oś czasu po miesiącach i łańcuch zastąpień. Konsola (`/decisions`, `/decisions/DEC-n`) i
`read_api` (`GET /api/v1/decisions`, `/api/v1/decisions/{id}`) tylko to podpinają — widoki nie rosną w `console.py`.
Tylko odczyt: zmiana kursu to zawsze nowa decyzja z `supersedes`.
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from pdi import review, topics
from pdi.registry import (
    DecisionNotFound,
    Registry,
    project_slug,
    searchable_text,
    source_label,
    summary,
)

KINDS = ("product", "technical", "process", "triage", "intent", "gate", "other")
STATUSES = ("recorded", "superseded")
VIEWS = ("list", "area", "time", "topic")
GENERAL = "General"
MAX_VALUE = 300
_PERIOD = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")
_TYPE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")
_ID = re.compile(r"^DEC-[0-9]{1,9}$")
_WORD = re.compile(r"\w{2,}")


class BadFilter(ValueError):
    pass


@dataclass(frozen=True)
class Filters:
    project: str = ""
    kind: str = ""
    type: str = ""
    status: str = ""
    since: str = ""  # „from”: RRRR, RRRR-MM albo RRRR-MM-DD, włącznie
    to: str = ""
    q: str = ""
    view: str = "list"
    topic: str = ""  # P6: temat (tag, małe litery)

    @classmethod
    def parse(cls, raw: Mapping[str, str]) -> Filters:
        """Z parametrów adresu; nieznane klucze (np. token `t`) pomija, złe wartości odrzuca z powodem."""
        got = {
            k: str(raw.get(k) or "").strip()
            for k in ("project", "kind", "type", "status", "from", "to", "q", "view", "topic")
        }
        for name, value in got.items():
            if len(value) > MAX_VALUE:
                raise BadFilter(f"{name}: at most {MAX_VALUE} characters")
        if got["kind"] and got["kind"] not in KINDS:
            raise BadFilter(f"kind: one of {', '.join(KINDS)}")
        if got["status"] and got["status"] not in STATUSES:
            raise BadFilter(f"status: one of {', '.join(STATUSES)}")
        if got["type"] and not _TYPE.match(got["type"]):
            raise BadFilter("type: a decision type key, e.g. pricing.threshold")
        for name in ("from", "to"):
            if got[name] and not _PERIOD.match(got[name]):
                raise BadFilter(f"{name}: YYYY, YYYY-MM or YYYY-MM-DD")
        if got["view"] and got["view"] not in VIEWS:
            raise BadFilter(f"view: one of {', '.join(VIEWS)}")
        try:
            topic = topics.normalize(got["topic"]) if got["topic"] else ""
        except topics.TopicRefused as e:
            raise BadFilter(f"topic: {e}") from e
        return cls(
            project=project_slug(got["project"]) if got["project"] else "",
            kind=got["kind"],
            type=got["type"],
            status=got["status"],
            since=got["from"],
            to=got["to"],
            q=got["q"],
            view=got["view"] or "list",
            topic=topic,
        )

    def query(self, **change: str) -> str:
        """Parametry adresu tych filtrów (z podmianą), bez pustych."""
        values = {
            "project": self.project,
            "kind": self.kind,
            "type": self.type,
            "status": self.status,
            "from": self.since,
            "to": self.to,
            "q": self.q,
            "view": self.view if self.view != "list" else "",
            "topic": self.topic,
            **change,
        }
        return urlencode({k: v for k, v in values.items() if v})


def _newest_first(d: Mapping[str, Any]) -> tuple[str, int]:
    return (str(d.get("decided_at") or ""), int(str(d["id"]).split("-")[1]))


def select(
    decisions: Iterable[dict[str, Any]], f: Filters, topics_of: Mapping[str, list[str]] | None = None
) -> list[dict[str, Any]]:
    """Decyzje spełniające wszystkie filtry, najnowsze najpierw; słowa `q` — wszystkie, także fragmenty słów."""
    words = [w.lower() for w in _WORD.findall(f.q)]
    out = []
    for d in decisions:
        if f.topic and f.topic not in (topics_of or {}).get(d["id"], ()):
            continue
        day = str(d.get("decided_at") or "")
        if f.project and d.get("project") != f.project:
            continue
        if f.kind and d.get("kind") != f.kind:
            continue
        if f.type and d.get("decision_type") != f.type:
            continue
        if f.status and d.get("status") != f.status:
            continue
        if f.since and day[: len(f.since)] < f.since:
            continue
        if f.to and day[: len(f.to)] > f.to:
            continue
        if words:
            haystack = searchable_text(d)
            if not all(w in haystack for w in words):
                continue
        out.append(d)
    return sorted(out, key=_newest_first, reverse=True)


def area_of(d: Mapping[str, Any]) -> list[str]:
    """Obszar w projekcie: komponenty z `applies_to`, inaczej typ decyzji, inaczej rodzaj."""
    components = [str(c) for c in ((d.get("applies_to") or {}).get("components") or ())]
    return components or [str(d.get("decision_type") or d.get("kind") or "other")]


def by_area(rows: list[dict[str, Any]]) -> list[tuple[str, list[tuple[str, list[dict[str, Any]]]]]]:
    """Projekt → obszar → decyzje; decyzje ogólne (bez projektu) jako „General”, na początku."""
    tree: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for d in rows:
        for area in area_of(d):
            tree.setdefault(str(d.get("project") or GENERAL), {}).setdefault(area, []).append(d)
    order = sorted(tree, key=lambda p: (p != GENERAL, p))
    return [(p, sorted(tree[p].items())) for p in order]


def by_topic(rows: list[dict[str, Any]], topics_of: Mapping[str, list[str]]) -> list[tuple[str, list[dict[str, Any]]]]:
    """Temat → decyzje (decyzja z kilkoma tematami w każdym); bez tematu na końcu."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for d in rows:
        for topic in topics_of.get(d["id"]) or [topics.NO_TOPIC]:
            groups.setdefault(topic, []).append(d)
    return sorted(groups.items(), key=lambda kv: (kv[0] == topics.NO_TOPIC, kv[0]))


def by_month(rows: list[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
    months: dict[str, list[dict[str, Any]]] = {}
    for d in rows:
        months.setdefault(str(d.get("decided_at") or "")[:7], []).append(d)
    return sorted(months.items(), reverse=True)


def chain(registry: Registry, decision_id: str) -> dict[str, list[str]]:
    """Co ta decyzja zastąpiła (od najstarszej) i co zastąpiło ją (po kolei)."""
    every = {d["id"]: d for d in registry.decisions()}
    earlier: list[str] = []
    seen = {decision_id}
    current = every.get(decision_id, {}).get("supersedes")
    while current and current in every and current not in seen:
        earlier.insert(0, current)
        seen.add(current)
        current = every[current].get("supersedes")
    later: list[str] = []
    current = every.get(decision_id, {}).get("superseded_by")
    while current and current in every and current not in seen:
        later.append(current)
        seen.add(current)
        current = every[current].get("superseded_by")
    return {"replaces": earlier, "replaced_by": later}


def facets(
    decisions: Iterable[Mapping[str, Any]], topics_of: Mapping[str, list[str]] | None = None
) -> dict[str, list[str]]:
    rows = list(decisions)
    return {
        "projects": sorted({str(d["project"]) for d in rows if d.get("project")}),
        "kinds": sorted({str(d["kind"]) for d in rows if d.get("kind")}),
        "types": sorted({str(d["decision_type"]) for d in rows if d.get("decision_type")}),
        "topics": sorted({t for found in (topics_of or {}).values() for t in found}),
    }


def listing(registry: Registry, f: Filters, *, limit: int = 200) -> dict[str, Any]:
    """Odpowiedź `GET /api/v1/decisions`: skróty decyzji (jak `find_decisions`), liczba, cięcie i wartości filtrów."""
    every = registry.decisions()
    topics_of = topics.of_all(registry)
    rows = select(every, f, topics_of)
    return {
        "decisions": [{**summary(d), "topics": topics_of.get(d["id"], [])} for d in rows[:limit]],
        "count": len(rows),
        "truncated": len(rows) > limit,
        "facets": facets(every, topics_of),
    }


def one(registry: Registry, decision_id: str) -> dict[str, Any] | None:
    """Pełna decyzja z łańcuchem zastąpień albo None."""
    if not _ID.match(decision_id):
        return None
    try:
        d = registry.get(decision_id)
    except DecisionNotFound:
        return None
    return {**d, "chain": chain(registry, decision_id)}


# --- HTML konsoli -----------------------------------------------------------------------------------------------


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _short(text: Any, limit: int = 160) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _with_token(path: str, token: str, query: str = "") -> str:
    parts = [p for p in (query, f"t={token}" if token else "") if p]
    return path + ("?" + "&".join(parts) if parts else "")


def _select(name: str, label: str, chosen: str, values: Iterable[str]) -> str:
    opts = [f'<option value=""{" selected" if not chosen else ""}>any</option>']
    opts += [f'<option value="{_e(v)}"{" selected" if v == chosen else ""}>{_e(v)}</option>' for v in values]
    field = f'<select name="{name}">{"".join(opts)}</select>'
    return f'<label class="dis-field"><span class="dis-label">{label}</span>{field}</label>'


def filters_form(f: Filters, found: Mapping[str, list[str]], token: str) -> str:
    hidden = f'<input type="hidden" name="t" value="{_e(token)}">' if token else ""
    return (
        f'<form method="get" action="/decisions">{hidden}'
        f'<label class="dis-field"><span class="dis-label">Words</span><input name="q" value="{_e(f.q)}"></label>'
        + _select("project", "Project", f.project, found["projects"])
        + _select("kind", "Kind", f.kind, KINDS)
        + _select("type", "Type", f.type, found["types"])
        + _select("status", "Status", f.status, STATUSES)
        + _select("topic", "Topic", f.topic, found["topics"])
        + f'<label class="dis-field"><span class="dis-label">From</span><input name="from" value="{_e(f.since)}" '
        'placeholder="YYYY-MM"></label>'
        f'<label class="dis-field"><span class="dis-label">To</span><input name="to" value="{_e(f.to)}" '
        'placeholder="YYYY-MM"></label>'
        + _select("view", "View", f.view if f.view != "list" else "", ("area", "time", "topic"))
        + '<button class="dis-btn dis-btn--sm">Show</button></form>'
    )


def _rows(rows: list[dict[str, Any]], token: str) -> str:
    body = []
    for d in rows:
        href = _with_token(f"/decisions/{d['id']}", token)
        state = "" if d.get("status") == "recorded" else f" <small>({_e(d.get('status'))})</small>"
        body.append(
            f'<tr><td><a class="dis-tag" href="{_e(href)}">{_e(d["id"])}</a>{state}</td>'
            f"<td>{_e(d.get('project') or GENERAL)}</td><td>{_e(d.get('decision_type') or d.get('kind'))}</td>"
            f"<td>{_e(_short(d.get('statement')))}</td><td>{_e((d.get('links') or {}).get('chg'))}</td>"
            f"<td>{_e(d.get('decided_at'))}</td></tr>"
        )
    return (
        "<table><thead><tr><th>ID</th><th>Project</th><th>Type</th><th>Statement</th><th>Change</th><th>Day</th>"
        f"</tr></thead><tbody>{''.join(body)}</tbody></table>"
    )


def register_html(registry: Registry, f: Filters, token: str, *, limit: int = 200) -> str:
    """Treść `/decisions` pod polem „Before you decide”: filtry i lista, obszary albo oś czasu."""
    every = registry.decisions()
    topics_of = topics.of_all(registry)
    rows = select(every, f, topics_of)
    shown = rows[:limit]
    more = (
        f"<p><small>Showing {len(shown)} of {len(rows)} — narrow the filters.</small></p>" if len(rows) > limit else ""
    )
    if not rows:
        result = "<p>No decisions match these filters.</p>"
    elif f.view == "area":
        parts = []
        for project, areas in by_area(shown):
            parts.append(f"<h2>{_e(project)}</h2>")
            parts += [
                f"<h3>{_e(area)} <small>({len(items)})</small></h3>{_rows(items, token)}" for area, items in areas
            ]
        result = "".join(parts)
    elif f.view == "topic":
        result = "".join(
            f"<h2>{_e(topic)} <small>({len(items)})</small></h2>{_rows(items, token)}"
            for topic, items in by_topic(shown, topics_of)
        )
    elif f.view == "time":
        result = "".join(
            f"<h2>{_e(month)} <small>({len(items)})</small></h2>{_rows(items, token)}"
            for month, items in by_month(shown)
        )
    else:
        result = _rows(shown, token)
    waiting = len(topics.proposals(registry))
    pending = (
        f'<p><small><a href="{_e(_with_token("/decisions/topics", token))}">{waiting} topic proposals</a> '
        "wait for a person.</small></p>"
        if waiting
        else ""
    )
    form = filters_form(f, facets(every, topics_of), token)
    return f"{form}{pending}<p><small>{len(rows)} decisions</small></p>{result}{more}"


def _items(title: str, entries: list[str]) -> str:
    return f"<h2>{title}</h2><ul>{''.join(entries)}</ul>" if entries else ""


def _reviews_html(registry: Registry, decision_id: str) -> str:
    """Historia przeglądów (P5): „nadal obowiązuje” z datą, osobą i notatką; treść decyzji się nie zmienia."""
    rows = [
        f"<li>Still in force — {_e((r.get('by') or {}).get('name'))}, {_e(str(r.get('at') or '')[:10])}"
        + (f" <small>— {_e(r['note'])}</small>" if r.get("note") else "")
        + "</li>"
        for r in review.history(registry, decision_id)
    ]
    return _items("Reviews", rows)


def decision_html(registry: Registry, decision_id: str, token: str) -> str | None:
    """Strona jednej decyzji: pełna treść, opcje, założenia, dowody, skutki, źródło i łańcuch zastąpień."""
    d = one(registry, decision_id)
    if d is None:
        return None

    def link(ref: str) -> str:
        return f'<a href="{_e(_with_token(f"/decisions/{ref}", token))}">{_e(ref)}</a>'

    meta = " · ".join(
        _e(x)
        for x in (
            d.get("kind"),
            d.get("decision_type"),
            d.get("status"),
            d.get("decided_at"),
            d.get("decided_by"),
            d.get("project") or GENERAL,
        )
        if x
    )
    chained = d["chain"]
    history = ""
    if chained["replaces"] or chained["replaced_by"]:
        history = "<h2>Change of course</h2>"
        if chained["replaces"]:
            history += f"<p>Replaces: {' → '.join(link(r) for r in chained['replaces'])}</p>"
        if chained["replaced_by"]:
            history += f"<p>Replaced by: {' → '.join(link(r) for r in chained['replaced_by'])}</p>"
    options = [
        f"<li>{'<strong>chosen:</strong> ' if o.get('chosen') else ''}{_e(o.get('option'))}"
        + (f" <small>— {_e(o['note'])}</small>" if o.get("note") else "")
        + "</li>"
        for o in d.get("options") or ()
    ]
    assumptions = [
        f"<li>{_e(a.get('statement'))}{' <small>(load-bearing)</small>' if a.get('load_bearing') else ''}"
        + (f" <small>— invalidated if: {_e(a['invalidated_if'])}</small>" if a.get("invalidated_if") else "")
        + "</li>"
        for a in d.get("assumptions") or ()
    ]
    evidence = [
        f"<li>{_e(e.get('text'))} <small>({_e(e.get('epistemic_status'))})</small></li>"
        for e in d.get("evidence") or ()
    ]
    consequences = [
        f"<li>{_e(c.get('text'))} <small>({_e(c.get('effect'))})</small></li>" for c in d.get("consequences") or ()
    ]
    scope = d.get("applies_to") or {}
    applies = [f"<li>{_e(x)}</li>" for x in [*(scope.get("components") or ()), *(scope.get("paths") or ())]]
    source = d.get("source") or {}
    origin = f"<p><small>Source: {_e(source_label(source))}"
    if source.get("excerpt"):
        origin += f" — „{_e(_short(source['excerpt'], 300))}”"
    origin += "</small></p>"
    links = d.get("links") or {}
    linked = ", ".join(f"{_e(k)}: {_e(v)}" for k, v in sorted(links.items()))
    tags = ", ".join(_e(t) for t in topics.of_one(registry, d))
    return (
        f"<h1>{_e(d['id'])}</h1><p><strong>{_e(d.get('statement'))}</strong></p><p>{_e(d.get('why'))}</p>"
        f"<p><small>{meta}</small></p>{history}"
        + _items("Options", options)
        + _items("Assumptions", assumptions)
        + _items("Evidence", evidence)
        + _items("Consequences", consequences)
        + _items("Applies to", applies)
        + (f"<p><small>Confirmation: {_e(d['confirmation'].get('how'))}</small></p>" if d.get("confirmation") else "")
        + (f"<p><small>Review by: {_e(d['review_by'])}</small></p>" if d.get("review_by") else "")
        + _reviews_html(registry, d["id"])
        + (f"<p><small>Links: {linked}</small></p>" if linked else "")
        + (f"<p><small>Topics: {tags}</small></p>" if tags else "")
        + origin
        + f'<p><a href="{_e(_with_token("/decisions", token))}">Decision log</a></p>'
    )
