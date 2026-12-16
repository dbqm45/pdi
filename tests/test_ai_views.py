"""Strona „AI inventory” konsoli (AN15): inwentarz systemów AI i dziennik działań agentów, tylko do odczytu."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from pdi import agent_audit, ai_inventory, ai_views, console
from pdi.contract import CONTRACT_DIR
from pdi.registry import Registry
from tests.test_console import TOKEN, _get, _serve

EXAMPLE = json.loads((CONTRACT_DIR / "examples" / "agent-audit-event.json").read_text(encoding="utf-8"))
INVENTORY = json.loads((CONTRACT_DIR / "examples" / "ai-inventory.json").read_text(encoding="utf-8"))
TODAY = date(2026, 12, 16)


def audit_record(n: int, **changes: Any) -> dict[str, Any]:
    out = copy.deepcopy(EXAMPLE)
    out["id"] = f"audit-record-{n:04d}"
    out.update(changes)
    return out


def seed_ai(registry: Registry) -> None:
    """Inwentarz z przykładu kontraktu i cztery wpisy dziennika: zatwierdzony PR, wykonanie bez zatwierdzenia,
    odmowa i system spoza inwentarza."""
    registry.root.mkdir(parents=True, exist_ok=True)
    (registry.root / ai_inventory.INVENTORY_FILE).write_text(json.dumps(INVENTORY), encoding="utf-8")
    execute = {"kind": "execute", "tool": "Bash", "target": {"system": "repo", "repo": "ck-global/ev-platform"}}
    batch = [
        audit_record(1),
        audit_record(2, at="2026-12-15T10:00:00Z", action=execute, outcome="failed", change="CHG-13"),
        audit_record(3, at="2026-11-30T08:00:00Z", outcome="denied", ai_system="story-readiness-analysis"),
        audit_record(4, at="2026-12-15T11:00:00Z", ai_system="shadow-helper", action=execute),
    ]
    for r in batch[1:]:
        r.pop("approval", None)
    result = agent_audit.record_batch(registry, batch, organization=None)
    assert result["accepted"] == 4, result


@pytest.fixture
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Registry:
    monkeypatch.delenv(ai_inventory.ENV_PATH, raising=False)
    monkeypatch.delenv("PDI_SERVICE_CATALOG", raising=False)
    monkeypatch.delenv("PDI_SUITE_ORGANIZATION", raising=False)
    r = Registry(tmp_path / "registry")
    r.root.mkdir(parents=True, exist_ok=True)
    return r


@pytest.fixture
def site(registry: Registry) -> Iterator[str]:
    seed_ai(registry)
    server, url = _serve(console.Deps(registry, checkout=None))
    yield url
    server.shutdown()


def _page(url: str) -> str:
    status, body, _ = _get(url)
    assert status == 200, url
    return body.decode("utf-8")


def _rows(page: str) -> list[str]:
    return re.findall(r"<tr>(?!<th).*?</tr>|<tr id=[^>]*>.*?</tr>", page)


def test_ai1_inventory_lists_each_system_with_stage_risk_owner_and_its_log(site: str) -> None:
    page = _page(f"{site}/ai?t={TOKEN}")

    assert f'<a class="dis-snav is-active" aria-current="page" href="/ai?t={TOKEN}">' in page
    assert '<a class="dis-tab is-active" aria-current="page" href="/ai?t=' in page
    for name in ("Story readiness analysis", "Agent jan (backend)", "dispatcher-assistant"):
        assert name in page
    assert "Production" in page and "Pilot" in page and "Planned" in page and "Not classified" in page
    assert f'<a class="dis-tag" href="/decisions/DEC-41?t={TOKEN}">DEC-41</a>' in page
    assert '<span class="dis-tag">personal data</span>' in page
    assert "Marek" in page and "charging-sessions" in page and "review by 2027-06-10" in page
    # agent-jan ma w dzienniku 2 wpisy (1 i 2), link prowadzi do dziennika zawężonego do systemu
    assert f'<a href="/ai/log?system=agent-jan&amp;t={TOKEN}">2</a>' in page


def test_ai2_systems_seen_only_in_the_log_are_listed_apart(site: str) -> None:
    page = _page(f"{site}/ai?t={TOKEN}")

    assert "In the agent log, not in the inventory" in page
    assert '<span class="dis-mono">shadow-helper</span></a> <small>1 log entry</small>' in page


def test_ai3_a_classification_past_its_review_date_is_marked(registry: Registry) -> None:
    seed_ai(registry)

    before = ai_views.inventory_html(registry, "", TODAY)
    after = ai_views.inventory_html(registry, "", date(2027, 6, 11))

    assert "Review due</span> <small>since" not in before
    assert "Review due</span> <small>since 2027-06-10</small>" in after
    assert '<span class="dis-stat__label">Review due</span><span class="dis-stat__value">1</span>' in after


def test_ai4_without_a_file_the_page_says_how_to_add_one(registry: Registry) -> None:
    page = ai_views.inventory_html(registry, "", TODAY)

    assert "There is no AI inventory yet" in page and "pdi-records inventory check" in page


def test_ai5_a_bad_file_is_a_problem_banner_not_an_error_page(registry: Registry) -> None:
    bad = copy.deepcopy(INVENTORY)
    bad["systems"][0]["status"] = "<b>live</b>"
    (registry.root / ai_inventory.INVENTORY_FILE).write_text(json.dumps(bad), encoding="utf-8")
    server, url = _serve(console.Deps(registry, checkout=None))
    try:
        page = _page(f"{url}/ai?t={TOKEN}")
    finally:
        server.shutdown()

    assert '<div class="dis-banner dis-banner--problem">' in page and "cannot be read" in page
    assert "<b>live</b>" not in page


def test_ai6_the_log_shows_newest_first_with_approval_or_autonomy(site: str) -> None:
    page = _page(f"{site}/ai/log?t={TOKEN}")

    assert f'<a class="dis-snav is-active" aria-current="page" href="/ai?t={TOKEN}">' in page
    assert "4 actions · 2 executed without an approval" in page
    rows = _rows(page)
    assert [r.split("</td>", 1)[0] for r in rows] == [
        "<tr><td>2026-12-15 11:00:00",
        "<tr><td>2026-12-15 10:00:00",
        "<tr><td>2026-12-15 09:14:05",
        "<tr><td>2026-11-30 08:00:00",
    ]
    assert "Ola <small>by gate</small> <small>CHG-12/B4</small>" in rows[2]
    assert "none · autonomy level 3" in rows[1]
    assert "shadow-helper</span><br><small>not in the inventory</small>" in rows[0]
    assert f'href="/ai?t={TOKEN}#system-agent-jan">agent-jan</a>' in rows[2]
    assert f'<a class="dis-tag" href="/trace/CHG-13?t={TOKEN}">CHG-13</a>' in rows[1]
    assert "ck-global/ev-platform · 2 files" in rows[2]


@pytest.mark.parametrize(
    ("query", "count"),
    [
        ("outcome=failed", 1),
        ("system=agent-jan", 2),
        ("month=2026-11", 1),
        ("change=CHG-12", 3),
        ("agent=jan", 4),
        ("agent=nobody", 0),
        ("month=2026-13&outcome=lost&change=x", 4),  # zły kształt: filtr pominięty
    ],
)
def test_ai7_the_filters_narrow_the_log(site: str, query: str, count: int) -> None:
    page = _page(f"{site}/ai/log?{query}&t={TOKEN}")

    assert len(_rows(page)) == (count or 1)
    if not count:
        assert "no action matches these filters." in page and "Clear the filters" in page


def test_ai8_values_from_the_log_are_escaped(registry: Registry) -> None:
    hostile = audit_record(9)
    hostile["action"]["summary"] = '<script>alert("x")</script>'
    hostile["agent"]["name"] = "<img src=x>"
    assert agent_audit.record_batch(registry, [hostile], organization=None)["accepted"] == 1

    page = ai_views.log_html(registry, "", ai_views.log_filters({}))

    assert "<script>" not in page and "<img src=x>" not in page
    assert "&lt;script&gt;" in page and "&lt;img src=x&gt;" in page


def test_ai9_an_empty_log_says_how_records_arrive(registry: Registry) -> None:
    page = ai_views.log_html(registry, "", ai_views.log_filters({}))

    assert "The agent log is empty" in page and "PDI_SUITE_ORGANIZATION" in page and "<table" not in page


def test_ai10_without_a_token_the_links_carry_none(registry: Registry) -> None:
    seed_ai(registry)

    pages = ai_views.inventory_html(registry, "", TODAY) + ai_views.log_html(registry, "", ai_views.log_filters({}))

    assert not re.search(r"[?&]t=", pages) and 'name="t"' not in pages
    assert 'href="/ai/log?system=agent-jan"' in pages and 'href="/trace/CHG-13"' in pages


def test_ai11_the_pages_have_no_form_that_changes_anything(site: str) -> None:
    for path in ("/ai", "/ai/log"):
        page = _page(f"{site}{path}?t={TOKEN}")
        assert 'method="post"' not in page.split('<main class="dis-main">', 1)[1], path
