"""P9: decyzje w Jirze i Confluence dla aplikacji Forge (pdi.atlassian, `read_api`)."""

from __future__ import annotations

import pytest

from pdi import atlassian
from pdi.drafts import DecisionDrafts
from pdi.registry import Registry
from tests.conftest import draft
from tests.test_mcp_http import in_org, token
from tests.test_read_api import api, get, post  # noqa: F401 — fikstura api

JIRA = "https://acme.atlassian.net/browse/PAY-12"
PAGE = "https://acme.atlassian.net/wiki/spaces/ENG/pages/4242/Kolejka"
BY = {"sub": "person-ola", "name": "Ola Test"}


def from_jira(**over: object) -> dict[str, object]:
    body: dict[str, object] = {
        "statement": "Kolejka zadań w Postgresie.",
        "why": "Jedna baza mniej do utrzymania.",
        "kind": "technical",
        "source": {"kind": "jira", "url": f"{JIRA}?focusedCommentId=10", "excerpt": "robimy kolejkę w Postgresie"},
    }
    body.update(over)
    return body


def test_a01_related_finds_decisions_by_the_issue_link_or_its_key_in_the_text(registry: Registry) -> None:
    linked = registry.record(draft(statement="Próg 199 zł.", source={"kind": "jira", "url": JIRA}))
    named = registry.record(draft(statement="Zwroty w 30 dni, jak ustalono w PAY-12."))
    registry.record(draft(statement="Inne: PAY-123 i PAY-1.", source={"kind": "jira", "url": f"{JIRA}3"}))
    old = registry.record(draft(statement="Stary próg.", source={"kind": "jira", "url": JIRA}))
    registry.supersede(old["id"], draft(statement="Nowy próg bez linku."))

    found = atlassian.related(registry, issue="PAY-12")

    assert sorted(d["id"] for d in found["decisions"]) == sorted([linked["id"], named["id"]])
    assert found["count"] == 2 and found["drafts"] == []


def test_a02_related_for_a_confluence_page_and_waiting_drafts(registry: Registry) -> None:
    on_page = registry.record(draft(source={"kind": "confluence", "url": PAGE}))
    registry.record(draft(source={"kind": "confluence", "url": PAGE.replace("4242", "42420")}))
    waiting = atlassian.draft(registry, from_jira(source={"kind": "confluence", "url": PAGE}), by=BY)

    found = atlassian.related(registry, page="4242")

    assert [d["id"] for d in found["decisions"]] == [on_page["id"]]
    assert [d["id"] for d in found["drafts"]] == [waiting["draft_id"]]


@pytest.mark.parametrize(
    "args", [{}, {"issue": "PAY-12", "page": "1"}, {"issue": "pay-12"}, {"issue": "PAY-0"}, {"page": "12a"}]
)
def test_a03_related_needs_exactly_one_good_reference(registry: Registry, args: dict[str, str]) -> None:
    with pytest.raises(atlassian.BadRef):
        atlassian.related(registry, **args)


def test_a04_record_decision_makes_a_draft_signed_by_the_token_person(registry: Registry) -> None:
    answer = atlassian.draft(registry, from_jira(tags=["kolejka"]), by=BY)

    entry = DecisionDrafts(registry).get(answer["draft_id"])
    shown = entry["decision"]
    assert entry["status"] == "pending" and answer["sha256"] == entry["sha256"]
    assert shown["source"]["kind"] == "jira" and shown["drafted_by"] == "human"
    assert (shown["decided_by"], shown["decided_by_id"]) == ("Ola Test", "person-ola")
    assert registry.decisions() == [], "nothing is recorded before a person approves in the console"


@pytest.mark.parametrize(
    "over",
    [
        {"statement": " "},
        {"why": "x" * 2001},
        {"kind": "gate"},
        {"source": {"kind": "slack", "url": JIRA}},
        {"source": {"kind": "jira", "url": "http://acme.atlassian.net/browse/PAY-12"}},
        {"tags": ["a", "b", "c", "d", "e", "f"]},
    ],
)
def test_a05_record_decision_refuses_a_bad_body(registry: Registry, over: dict[str, object]) -> None:
    with pytest.raises(atlassian.BadRef):
        atlassian.draft(registry, from_jira(**over), by=BY)


def test_a06_http_related_for_any_role_and_drafts_only_with_a_draft_or_write_scope(
    api: str,  # noqa: F811
    registry: Registry,
) -> None:
    registry.record(draft(source={"kind": "jira", "url": JIRA}))
    viewer = token({"organization": in_org(["viewer"])})
    editor = token({"organization": in_org(["editor"])})

    status, headers, body = get(f"{api}/related?issue=PAY-12", viewer)
    assert status == 200 and body["count"] == 1 and headers.get("cache-control") == "no-store"
    assert get(f"{api}/related?issue=nope", viewer)[0] == 400

    assert post(f"{api}/drafts", from_jira(), viewer)[0] == 403
    status, _, made = post(f"{api}/drafts", from_jira(), editor)
    assert status == 200 and made["draft_id"].startswith("DRF-")
    assert post(f"{api}/drafts", from_jira(kind="gate"), editor)[0] == 400
