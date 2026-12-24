"""Decyzje w Jirze i Confluence (P9, DP6): co aplikacja Forge DI Suite czyta i zapisuje w pdi.

Aplikacja Forge (repo di-atlassian) działa w chmurze Atlassiana i woła `read_api` tokenem osobistym `pdi_pat_…`
wydanym w konsoli (zakres: odczyt albo odczyt i szkic):

- `related` — panel w zadaniu Jiry i makro na stronie Confluence: obowiązujące decyzje i czekające szkice, których
  źródło (`source.url`) wskazuje to zadanie albo tę stronę, a dla Jiry także te, które wymieniają klucz zadania
  w treści;
- `draft` — „Record decision” z komentarza w Jirze albo z zaznaczonego tekstu w Confluence: szkic do zatwierdzenia
  w konsoli (nigdy decyzja od razu), `source.kind` `jira` albo `confluence` z adresem i cytatem; podpisany osobą
  z tokenu.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from pdi import overlap
from pdi.drafts import DecisionDrafts
from pdi.hints import _console
from pdi.registry import Registry, searchable_text, summary

ISSUE = re.compile(r"^[A-Z][A-Z0-9_]{1,9}-[1-9][0-9]{0,8}$")
PAGE = re.compile(r"^[1-9][0-9]{0,18}$")
KINDS = ("product", "technical", "process", "intent", "other")
SOURCES = ("jira", "confluence")
LIMITS = {"statement": 500, "why": 2000, "excerpt": 1000, "url": 500, "project": 80}
MAX_TAGS = 5


class BadRef(ValueError):
    """Zły klucz zadania, numer strony albo treść szkicu; komunikat po angielsku, jak w API."""


def _issue_in_url(issue: str) -> re.Pattern[str]:
    # /browse/PAY-12, ?selectedIssue=PAY-12 — ale nie PAY-123
    return re.compile(rf"(?:/browse/|[?&]selectedIssue=){re.escape(issue)}(?![0-9])")


def _page_in_url(page: str) -> re.Pattern[str]:
    # /wiki/spaces/X/pages/123/Tytul, ?pageId=123 — ale nie 1234
    return re.compile(rf"(?:/pages/|[?&]pageId=){page}(?![0-9])")


def _points_to(d: Mapping[str, Any], issue: str | None, page: str | None) -> bool:
    url = str((d.get("source") or {}).get("url") or "")
    if issue:
        if _issue_in_url(issue).search(url):
            return True
        return (
            re.search(rf"(?<![A-Za-z0-9_-]){re.escape(issue.lower())}(?![0-9])", searchable_text(dict(d))) is not None
        )
    return bool(page) and _page_in_url(str(page)).search(url) is not None


def related(
    registry: Registry, *, issue: str | None = None, page: str | None = None, limit: int = 20
) -> dict[str, Any]:
    """Obowiązujące decyzje i czekające szkice powiązane z zadaniem Jiry albo stroną Confluence."""
    if bool(issue) == bool(page):
        raise BadRef("issue (a Jira key such as PAY-12) or page (a Confluence page id), one of them")
    if issue and not ISSUE.match(issue):
        raise BadRef("issue: a Jira key such as PAY-12")
    if page and not PAGE.match(page):
        raise BadRef("page: a Confluence page id (digits)")
    found = [d for d in registry.decisions() if d.get("status") == "recorded" and _points_to(d, issue, page)]
    found.sort(key=lambda d: (str(d.get("decided_at") or ""), d["id"]), reverse=True)
    waiting = [
        e
        for e in DecisionDrafts(registry).all()
        if e.get("status") == "pending" and _points_to(e["decision"], issue, page)
    ]
    return {
        "decisions": [{**summary(d), "url": _console(f"/decisions/{d['id']}", registry)} for d in found[:limit]],
        "count": len(found),
        "drafts": [
            {
                "id": e["id"],
                "statement": e["decision"].get("statement"),
                "url": _console(f"/drafts/{e['id']}", registry),
            }
            for e in waiting[:limit]
        ],
        "console": _console("/decisions", registry),
    }


def _text(payload: Mapping[str, Any], name: str, *, required: bool = True) -> str | None:
    value = payload.get(name)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        raise BadRef(f"{name}: text")
    flat = value.strip()
    if len(flat) > LIMITS[name]:
        raise BadRef(f"{name}: at most {LIMITS[name]} characters")
    return flat


def draft(registry: Registry, payload: Any, *, by: Mapping[str, str]) -> dict[str, Any]:
    """Szkic z Jiry albo Confluence do zatwierdzenia w konsoli; `by` — osoba z tokenu (`sub`, `name`)."""
    if not isinstance(payload, Mapping):
        raise BadRef("the body must be a JSON object")
    statement = _text(payload, "statement")
    why = _text(payload, "why")
    kind = payload.get("kind") or "product"
    if kind not in KINDS:
        raise BadRef(f"kind: one of {', '.join(KINDS)}")
    source = payload.get("source")
    if not isinstance(source, Mapping) or source.get("kind") not in SOURCES:
        raise BadRef(f"source.kind: one of {', '.join(SOURCES)}")
    url = _text(source, "url")
    if not str(url).startswith("https://"):
        raise BadRef("source.url: the https address of the issue, comment or page")
    excerpt = _text(source, "excerpt", required=False)
    project = _text(payload, "project", required=False)
    tags = payload.get("tags") or []
    if not isinstance(tags, list) or len(tags) > MAX_TAGS or not all(isinstance(t, str) and t.strip() for t in tags):
        raise BadRef(f"tags: at most {MAX_TAGS} words")
    decision: dict[str, Any] = {
        "statement": statement,
        "why": why,
        "kind": kind,
        "source": {"kind": source["kind"], "url": url, **({"excerpt": excerpt} if excerpt else {})},
        "drafted_by": "human",
        "decided_by": by["name"],
        "decided_by_id": by["sub"],
    }
    if project:
        decision["project"] = project
    if tags:
        decision["tags"] = [t.strip() for t in tags]
    entry = DecisionDrafts(registry).present(decision, presented_by={"name": by["name"], "sub": by["sub"]})
    return {
        "draft_id": entry["id"],
        "sha256": entry["sha256"],
        "status": entry["status"],
        "approve_url": _console(f"/drafts/{entry['id']}", registry),
        "similar": overlap.similar(registry, entry["decision"], None),
    }
