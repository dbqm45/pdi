"""AN3 krok 2: baseline wartości zamrażany decyzją człowieka (docs/plan-an3-pomiar-wartosci.md, DW1, DW2, DW5)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
import yaml

from pdi import value, value_store
from pdi.impact import ShipScopeConfig
from pdi.inbox import Inbox
from pdi.registry import InvalidDecision, Registry
from tests.conftest import draft

# Registry w testach stoi na 2026-10-23 (piątek 2026-W43): baseline bierze 2026-W35–2026-W42.
FROZEN_ON = "2026-10-23"
SHIPSCOPE = ShipScopeConfig(url="https://shipscope.example.com", token="shps_test")  # noqa: S106 — atrapa ShipScope


class FakeShipScope:
    def __init__(self, routes: dict[str, tuple[int, Any]]) -> None:
        self.routes = routes
        self.calls: list[str] = []

    def __call__(self, url: str, headers: dict[str, str]) -> tuple[int, bytes]:
        self.calls.append(url)
        for part, (status, body) in self.routes.items():
            if part in url:
                return status, json.dumps(body).encode()
        return 404, b"{}"


def record(registry: Registry, day: str, **extra: Any) -> dict[str, Any]:
    return registry.record(draft(decided_at=day, statement=f"Decyzja z {day} dla pomiaru.", **extra))


def baseline_files(registry: Registry) -> list[str]:
    folder = registry.root / value_store.DIR
    return sorted(p.name for p in folder.glob("*.yaml")) if folder.is_dir() else []


def test_v15_the_report_has_a_total_for_the_whole_window() -> None:
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    decisions = [
        {"id": "DEC-1", "decided_at": "2026-11-02", "automation": {"level": 2}},
        {"id": "DEC-2", "decided_at": "2026-12-09"},
        {"id": "DEC-3", "decided_at": "2026-12-10"},
        {"id": "DEC-4", "decided_at": "2026-10-01", "automation": {"level": 2}},  # przed oknem
    ]
    r = value.report(decisions, [], [], None, None, now=now)
    assert r["total"]["from"] == "2026-10-26" and r["total"]["to"] == "2026-12-20"
    assert r["total"]["decisions"] == 3 and r["total"]["autonomy"] == {"value": 0.33, "basis": 3}
    assert r["total"]["cfr"] is None and "week" not in r["total"] and "current" not in r["total"]


def test_v16_the_baseline_takes_eight_full_weeks_before_the_freeze_day() -> None:
    moment = value.freeze_moment(datetime(2026, 12, 18, 12, 0, tzinfo=UTC))
    assert moment == datetime(2026, 12, 13, 23, 59, 59, 999999, tzinfo=UTC)
    r = value.report([], [], [], None, None, now=moment)
    assert [w["week"] for w in r["weeks"]] == [f"2026-W{n}" for n in range(43, 51)]
    assert r["weeks"][-1]["to"] == "2026-12-13"
    # poniedziałek: bieżący tydzień dopiero się zaczął, więc też poprzednie osiem
    assert value.freeze_moment(datetime(2026, 12, 14, 0, 0, tzinfo=UTC)) == moment


def test_v17_pdi_proposes_one_baseline_item_with_the_measures_as_evidence(registry: Registry) -> None:
    record(registry, "2026-10-12")
    record(registry, "2026-10-13", draft_edited=True)
    record(registry, "2026-10-20")  # bieżący tydzień: poza baseline'em
    inbox = Inbox(registry)
    [item] = inbox.propose_value_baseline()
    assert item["kind"] == "value" and item["decision_type"] == value.BASELINE_TYPE
    assert item["id"] == "value-baseline-20261023" and item["frozen_on"] == FROZEN_ON
    measured = item["measurement"]
    assert measured["weeks"][0]["week"] == "2026-W35" and measured["weeks"][-1]["week"] == "2026-W42"
    assert measured["total"]["decisions"] == 2
    assert measured["total"]["drafts_unedited"] == {"value": 0.5, "basis": 2}
    assert item["summary"] == "Zamrozić baseline wartości (2026-W35–2026-W42)?"
    assert "decyzji 2" in value.describe(measured)  # liczby idą do dowodu decyzji, nie do nagłówka
    assert inbox.propose_value_baseline() == []  # jedna otwarta naraz
    assert baseline_files(registry) == []  # bez decyzji nic się nie zapisuje


def test_v18_a_rejected_baseline_is_a_decision_but_writes_no_file(registry: Registry) -> None:
    inbox = Inbox(registry)
    [item] = inbox.propose_value_baseline()
    result = inbox.decide(item["id"], draft(statement="Za wcześnie na baseline.", kind="process"), outcome="rejected")
    d = result["decision"]
    assert d["kind"] == "process" and d["decision_type"] == value.BASELINE_TYPE
    assert "value" in d["tags"] and "value:rejected" in d["tags"]
    assert any(e["text"].startswith("pdi, pomiar wartości AN3") for e in d["evidence"])
    assert baseline_files(registry) == [] and value_store.latest(registry.root) is None
    assert result["item"]["status"] == "decided"


def test_v19_an_approved_baseline_is_written_once_with_window_version_and_decision(registry: Registry) -> None:
    record(registry, "2026-10-12")
    inbox = Inbox(registry)
    [item] = inbox.propose_value_baseline()
    result = inbox.decide(item["id"], draft(statement="Zamrażamy baseline.", kind="process"), outcome="approved")
    assert baseline_files(registry) == ["baseline-2026-10-23.yaml"]
    saved = yaml.safe_load((registry.root / value_store.DIR / "baseline-2026-10-23.yaml").read_text(encoding="utf-8"))
    assert saved["decision"] == result["decision"]["id"] and saved["baseline"] == FROZEN_ON
    assert saved["window"] == {
        "from": "2026-08-24",
        "to": "2026-10-18",
        "weeks": [f"2026-W{n}" for n in range(35, 43)],
    }
    assert saved["pdi_version"] and saved["total"]["decisions"] == 1
    assert all("current" not in w for w in saved["weeks"])
    assert result["baseline"] == f"{value_store.DIR}/baseline-2026-10-23.yaml"
    assert value_store.latest(registry.root) == saved


def test_v20_a_baseline_file_never_changes(registry: Registry) -> None:
    inbox = Inbox(registry)
    [item] = inbox.propose_value_baseline()
    inbox.decide(item["id"], draft(statement="Zamrażamy baseline.", kind="process"), outcome="approved")
    path = registry.root / value_store.DIR / "baseline-2026-10-23.yaml"
    before = path.read_bytes()
    assert inbox.propose_value_baseline() == []  # baseline z tego dnia już jest
    with pytest.raises(FileExistsError):
        value_store.write(registry.root, {"baseline": FROZEN_ON})
    assert path.read_bytes() == before


def test_v21_only_a_human_freezes_the_baseline(registry: Registry) -> None:
    inbox = Inbox(registry)
    [item] = inbox.propose_value_baseline()
    automated = draft(statement="Automat zamraża.", kind="process", automation={"level": 1, "rule": "co tydzień"})
    with pytest.raises(InvalidDecision, match="DW2"):
        inbox.decide(item["id"], automated, outcome="approved")
    with pytest.raises(InvalidDecision, match="approved albo rejected"):
        inbox.decide(item["id"], draft(statement="Zamrażamy.", kind="process"), outcome="met")
    assert baseline_files(registry) == [] and inbox.get(item["id"])["status"] == "open"


def test_v22_the_baseline_holds_numbers_only(registry: Registry) -> None:
    record(registry, "2026-10-12", decided_by="Anna Kowalska")
    inbox = Inbox(registry)
    [item] = inbox.propose_value_baseline()
    inbox.decide(item["id"], draft(statement="Zamrażamy baseline.", kind="process"), outcome="approved")
    text = (registry.root / value_store.DIR / "baseline-2026-10-23.yaml").read_text(encoding="utf-8")
    assert "Anna Kowalska" not in text and "Decyzja z 2026-10-12" not in text


def test_v23_the_baseline_reads_flow_and_cfr_from_shipscope(registry: Registry) -> None:
    shipscope = FakeShipScope(
        {
            "/flow": (
                200,
                {"items": [{"key": "TSK-1", "firstProdAt": "2026-10-14T10:00:00Z", "flowDays": 3}], "changes": []},
            ),
            "/metrics": (
                200,
                {"days": [{"date": "2026-10-14", "deployments": 3, "failedDeployments": 1, "rollbacks": 0}]},
            ),
        }
    )
    inbox = Inbox(registry, shipscope=SHIPSCOPE, shipscope_get=shipscope)
    [item] = inbox.propose_value_baseline()
    total = item["measurement"]["total"]
    assert total["flow_days"] == {"value": 3.0, "basis": 1} and total["cfr"] == {"value": 0.25, "basis": 4}
    assert item["measurement"]["shipscope"] == {"on": True, "error": None}
    assert all("from=2026-08-24" in url and "to=2026-10-18" in url for url in shipscope.calls)
    assert "CFR 25% (podstawa 4)" in value.describe(item["measurement"])


def test_v24_without_shipscope_the_baseline_says_so(registry: Registry) -> None:
    [item] = Inbox(registry).propose_value_baseline()
    assert item["measurement"]["shipscope"] == {"on": False, "error": None}  # nie ustawiony to nie błąd
    assert item["measurement"]["total"]["cfr"] is None


def test_v25_a_project_baseline_counts_only_that_project(registry: Registry) -> None:
    record(registry, "2026-10-12", project="sklep")
    record(registry, "2026-10-12", project="magazyn")
    [item] = Inbox(registry).propose_value_baseline(project="sklep")
    assert item["id"] == "value-baseline-20261023-sklep" and item["project"] == "sklep"
    assert item["measurement"]["total"]["decisions"] == 1
