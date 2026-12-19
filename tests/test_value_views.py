"""AN3 krok 3: strona „Value” konsoli (docs/plan-an3-pomiar-wartosci.md): miary obok baseline'u, przycisk propozycji."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from pdi import console, value, value_store, value_views
from pdi.inbox import Inbox
from pdi.registry import Registry
from tests.conftest import draft
from tests.test_console import TOKEN, _get, _post, _serve
from tests.test_console_suite import Console, FakeIssuer, _person

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
TODAY = "2026-12-18"


@pytest.fixture
def registry(tmp_path: Path) -> Registry:
    r = Registry(tmp_path / "registry")
    r.root.mkdir(parents=True, exist_ok=True)
    return r


def measured(**total: Any) -> dict[str, Any]:
    decisions = [
        {"id": "DEC-1", "decided_at": "2026-11-02", "automation": {"level": 2}, "decision_type": "gate.qa"},
        {"id": "DEC-2", "decided_at": "2026-12-09", "decision_type": "gate.qa"},
        {"id": "DEC-3", "decided_at": "2026-12-10", "decision_type": "risk.decision"},
    ]
    r = value.report(decisions, [], [], None, None, now=NOW)
    r["total"].update(total)
    return r


def test_v26_a_cell_shows_the_value_and_its_basis_and_a_dash_without_data() -> None:
    assert value_views.cell({"value": 0.33, "basis": 3}, "share") == '33%<br><small class="dis-muted">of 3</small>'
    assert value_views.cell({"value": None, "basis": 0}, "share") == '—<br><small class="dis-muted">of 0</small>'
    assert value_views.cell({"value": 4.5, "basis": 2}, "median") == '4.5<br><small class="dis-muted">of 2</small>'
    assert value_views.cell(None, "median") == "—"  # bez ShipScope M7 i M8 nie liczone wcale
    assert value_views.cell(7, "count") == "7"
    assert value_views.cell(1.5, "usd") == "1.50"


def test_v27_without_a_baseline_the_page_says_so_and_only_a_decider_gets_the_button() -> None:
    page = value_views.page_html(measured(), None, None, decides=True, token=TOKEN, today=TODAY)
    assert "No baseline yet" in page and "Propose baseline" in page
    assert f'action="/value/baseline?t={TOKEN}"' in page and f'name="t" value="{TOKEN}"' in page
    assert "2026-W44 to 2026-W51" in page and '<abbr title="2026-W51">W51</abbr>' in page
    assert "<small>current</small>" in page
    assert "M1 Autonomy" in page and "33%" in page  # całe okno: 1 z 3 decyzji przez automat
    assert "ShipScope not set" in page and "gate.qa" in page and "Too few data" in page
    read_only = value_views.page_html(measured(), None, None, decides=False, token="", today=TODAY)
    assert "Propose baseline" not in read_only and '<form method="post"' not in read_only
    assert 'name="t"' not in read_only  # w trybie suity strona nie niesie tokenu


def test_v28_a_baseline_fills_its_column_and_an_open_item_replaces_the_button() -> None:
    now = measured()
    frozen = value.baseline_document(
        measured(autonomy={"value": 0.75, "basis": 4}), frozen_on="2026-12-14", decision="DEC-9",
        decided_at="2026-12-14T10:00:00Z", version="0.0.0",
    )  # fmt: skip
    page = value_views.page_html(now, frozen, None, decides=True, token="", today=TODAY)
    assert "Baseline 2026-12-14" in page and "DEC-9" in page and "75%" in page
    assert 'action="/value/baseline"' in page
    item = {"id": "value-baseline-20261218", "kind": "value", "project": None}
    page = value_views.page_html(now, frozen, item, decides=True, token="", today=TODAY)
    assert 'href="/gate/value-baseline-20261218"' in page and "Propose baseline" not in page


def test_v29_a_project_filter_takes_only_a_project_name() -> None:
    assert value_views.project_of("billing-api") == "billing-api"
    assert value_views.project_of(" ") is None
    assert value_views.project_of("Billing") is None and value_views.project_of("a/../b") is None
    page = value_views.page_html(measured(), None, None, decides=True, token="", today=TODAY)
    assert 'name="project"' in page


def test_v30_the_local_console_shows_value_in_the_menu_and_proposes_one_item(registry: Registry) -> None:
    registry.record(draft(decided_at=registry.now().date().isoformat(), statement="Decyzja do pomiaru wartości."))
    deps = console.Deps(registry, checkout=None)
    server, url = _serve(deps)
    try:
        status, body, _ = _get(f"{url}/value?t={TOKEN}")
        page = body.decode("utf-8")
        assert status == 200 and "<h1>Value</h1>" in page and 'href="/value?t=' in page
        assert "No baseline yet" in page and "Propose baseline" in page
        status, body = _post(f"{url}/value/baseline?t={TOKEN}", {"t": TOKEN})
        [item] = Inbox(registry).items()
        assert status == 200 and item["kind"] == "value" and "Value baseline" in body.decode("utf-8")
        status, body = _post(f"{url}/value/baseline?t={TOKEN}", {"t": TOKEN})  # druga: bez nowej pozycji
        assert status == 200 and len(Inbox(registry).items()) == 1
        assert f'href="/gate/{item["id"]}?t={TOKEN}"' in body.decode("utf-8")
        assert not (registry.root / value_store.DIR).exists()  # baseline zapisuje dopiero decyzja (DW2)
        status, _ = _post(f"{url}/value/baseline?t={TOKEN}", {"t": TOKEN, "project": "Zły/projekt"})
        assert status == 400
        status, _ = _post(f"{url}/value/baseline", {"t": "zły"})
        assert status == 404 and len(Inbox(registry).items()) == 1
    finally:
        server.shutdown()


def test_v31_a_viewer_reads_the_value_page_and_cannot_propose(
    registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = Console(registry, FakeIssuer(), monkeypatch)
    try:
        app.fake.claims = _person(["viewer"])
        _, _, session = app.sign_in()
        status, _, page, _ = app.request("GET", "/value", cookie=session)
        assert status == 200 and "<h1>Value</h1>" in page and "Propose baseline" not in page
        status, _, _, _ = app.request("POST", "/value/baseline", cookie=session, form={})
        assert status == 403 and Inbox(registry).items() == []
        app.fake.claims = _person(["editor"])
        _, _, session = app.sign_in()
        status, _, page, _ = app.request("GET", "/value", cookie=session)
        assert 'action="/value/baseline"' in page
        status, headers, _, _ = app.request("POST", "/value/baseline", cookie=session, form={"project": "billing"})
        [item] = Inbox(registry).items()
        assert status == 303 and headers["location"] == f"/gate/{item['id']}" and item["project"] == "billing"
    finally:
        app.close()


def test_v32_after_todays_baseline_the_page_offers_no_second_one() -> None:
    frozen = value.baseline_document(
        measured(), frozen_on=TODAY, decision="DEC-4", decided_at="2026-12-18T11:00:00Z", version="0.0.0"
    )
    page = value_views.page_html(measured(), frozen, None, decides=True, token="", today=TODAY)
    assert f"Baseline {TODAY}" in page and "Today's baseline is frozen" in page
    assert "Propose baseline" not in page and 'action="/value/baseline"' not in page
    tomorrow = value_views.page_html(measured(), frozen, None, decides=True, token="", today="2026-12-19")
    assert "Propose baseline" in tomorrow and "Today's baseline is frozen" not in tomorrow


def test_v33_the_gate_page_shows_a_short_title_and_the_measures_as_evidence(registry: Registry) -> None:
    registry.record(draft(decided_at=registry.now().date().isoformat(), statement="Decyzja do pomiaru wartości."))
    [item] = Inbox(registry).propose_value_baseline()
    assert item["summary"] == f"Zamrozić baseline wartości ({value.span(item['measurement'])})?"
    deps = console.Deps(registry, checkout=None)
    server, url = _serve(deps)
    try:
        status, body, _ = _get(f"{url}/gate/{item['id']}?t={TOKEN}")
        page = body.decode("utf-8")
        assert status == 200
        [h1] = [line for line in page.split("<h1>")[1:2]]
        assert "decyzji" not in h1.split("</h1>")[0] and "Zamrozić baseline wartości (" in h1
        assert "Measures to freeze (" in page and "M1 Autonomy" in page and "ShipScope not set" in page
        assert '<th scope="col">Baseline</th>' not in page  # zatwierdza się ten pomiar, nie porównanie
        assert "<small>current</small>" not in page  # zamrażane tygodnie są pełne
    finally:
        server.shutdown()
