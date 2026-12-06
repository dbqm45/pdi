"""N5: trzy poziomy powiadomień (decydujesz, jesteś pytany, informowany) i czystość kanału „decydujesz”.

Operating model §6, plan budowy suity §3b; właściciele z katalogu usług (AN4, `pdi.service_catalog`).
"""

from __future__ import annotations

import copy
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from pdi import stats, team_notify
from pdi.registry import Registry
from pdi.waiting import ChannelsConfig
from tests.test_ask_team import ask, inbox, sign_in
from tests.test_console_suite import Console, FakeIssuer, _write_inbox_gate
from tests.test_service_catalog import EXAMPLE

NOW = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
CFG = ChannelsConfig(url="http://localhost:3100", secret="s", console_url="http://127.0.0.1:8788")  # noqa: S106
ANNA = "3f1c2a9e-5b7d-4e21-9c4a-0d8e6f1b2a37"  # właścicielka charging-app w przykładzie kontraktu
MAREK = "8a2d4c6e-1f3b-4a59-b7c8-2e9d0f4a6b13"  # zastępca charging-app, właściciel charging-sessions


@pytest.fixture
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Registry:
    monkeypatch.delenv("PDI_SERVICE_CATALOG", raising=False)
    r = Registry(tmp_path / "registry")
    r.root.mkdir(parents=True, exist_ok=True)
    (r.root / "service-catalog.yaml").write_text(yaml.safe_dump(EXAMPLE), encoding="utf-8")
    return r


def run(registry: Registry, change: str, repo: str, run_id: str = "run-1") -> None:
    (registry.root / "agent-runs").mkdir(exist_ok=True)
    data = {"run": run_id, "change": change, "repo": repo, "status": "running"}
    (registry.root / "agent-runs" / f"{run_id}.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")


def item(registry: Registry, item_id: str, change: str, **fields: Any) -> None:
    (registry.root / "inbox").mkdir(exist_ok=True)
    data = {"id": item_id, "kind": "gate", "status": "open", "change": change, "gate": "B2",
            "summary": f"Bramka {change}", "received_at": "2026-12-06T10:00:00Z", **fields}  # fmt: skip
    (registry.root / "inbox" / f"{item_id}.yaml").write_text(json.dumps(data), encoding="utf-8")


def digests(registry: Registry) -> tuple[dict[str, Any] | None, dict[str, dict[str, Any]], dict[str, str]]:
    approver, personal, names = team_notify.collect(registry, CFG, now=NOW)
    return approver, {d["to"]["person"]: d for d in personal}, names


# --- polityka ---


def test_n5_01_the_policy_has_three_levels_and_informed_never_notifies_at_once() -> None:
    policy = team_notify.NOTIFICATION_POLICY
    assert list(policy) == ["decide", "asked", "informed"]
    assert policy["decide"]["now"] and policy["asked"]["now"]
    assert policy["informed"]["now"] == [] and policy["informed"]["digest"] == "in_your_services"


# --- informowany ---


def test_n5_02_owner_and_deputy_read_their_services_changes_in_the_daily_digest(registry: Registry) -> None:
    item(registry, "evt-1", "CHG-1")
    run(registry, "CHG-1", "ck-global/charging-app")

    approver, personal, names = digests(registry)

    [row] = personal[ANNA]["in_your_services"]
    assert row["item"] == "evt-1" and row["change"] == "CHG-1" and row["gate"] == "B2"
    assert (row["state"], row["service"], row["role"]) == ("waiting", "charging-app", "owner")
    assert row["url"] == "http://127.0.0.1:8788/inbox"
    assert personal[MAREK]["in_your_services"][0]["role"] == "deputy"
    assert personal[ANNA]["asked_of_you"] == [] and personal[ANNA]["escalated_to_you"] == []
    assert (names[ANNA], names[MAREK]) == ("Anna", "Marek"), "people who never signed in are named from the catalog"
    assert approver is not None and approver["waiting"]["items"][0]["owners"] == [
        "charging-app: Anna (zastępca: Marek)"
    ]


def test_n5_03_decisions_of_the_last_day_count_older_ones_and_other_kinds_do_not(registry: Registry) -> None:
    item(registry, "evt-new", "CHG-1", status="decided", outcome="approved", decided_at="2026-12-06T15:00:00Z")
    item(registry, "evt-old", "CHG-1", status="decided", outcome="approved", decided_at="2026-12-05T15:00:00Z")
    item(registry, "evt-day", "CHG-1", status="decided", decided_at="2026-12-06")
    item(registry, "evt-sup", "CHG-1", status="superseded")
    item(registry, "evt-tri", "CHG-1", kind="triage")
    run(registry, "CHG-1", "ck-global/charging-app")

    _, personal, _ = digests(registry)

    rows = {r["item"]: r for r in personal[ANNA]["in_your_services"]}
    assert set(rows) == {"evt-new", "evt-day"}
    assert rows["evt-new"]["state"] == "decided" and rows["evt-new"]["outcome"] == "approved"


def test_n5_04_nobody_is_informed_without_a_catalog_an_id_or_a_known_repo(registry: Registry) -> None:
    item(registry, "evt-1", "CHG-1")
    run(registry, "CHG-1", "acme/elsewhere")
    item(registry, "evt-2", "CHG-2")
    data = copy.deepcopy(EXAMPLE)
    (registry.root / "service-catalog.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    run(registry, "CHG-2", "ck-global/ev-platform", "run-2")

    _, personal, _ = digests(registry)

    assert ANNA not in personal, "her service's repo is not in any run"
    assert [r["service"] for r in personal[MAREK]["in_your_services"]] == ["charging-sessions"]
    assert all("Ewa" not in json.dumps(d) for d in personal.values()), "an owner without a suite id cannot be reached"
    (registry.root / "service-catalog.yaml").unlink()
    assert digests(registry)[1] == {}


# --- jesteś pytany: właściciele proponowani w „Ask team” ---


@pytest.fixture
def app(registry: Registry, monkeypatch: pytest.MonkeyPatch) -> Any:
    console = Console(registry, FakeIssuer(), monkeypatch)
    yield console
    console.close()


def test_n5_05_ask_team_proposes_the_services_owners_and_the_decider_sends_it(app: Console, registry: Registry) -> None:
    _write_inbox_gate(registry)
    run(registry, "CHG-1", "ck-global/charging-app")
    ola = sign_in(app, "s-ola", "Ola Test", ["editor"])
    sign_in(app, "s-3", "Trzecia Osoba", ["viewer"])

    page = inbox(app, ola)

    assert re.search(rf'name="ask_{ANNA}" value="1" checked> Anna <small>\(owner: charging-app\)</small>', page)
    assert re.search(rf'name="ask_{MAREK}" value="1" checked> Marek', page)
    assert 'name="ask_s-3" value="1">' in page, "people who signed in stay unchecked"
    assert ask(app, ola, [ANNA])[0] == 303
    assert re.search(r"With team · 0/1 · closes", inbox(app, ola))


def test_n5_06_without_a_catalog_ask_team_offers_only_people_who_signed_in(app: Console, registry: Registry) -> None:
    (registry.root / "service-catalog.yaml").unlink()
    _write_inbox_gate(registry)
    run(registry, "CHG-1", "ck-global/charging-app")
    ola = sign_in(app, "s-ola", "Ola Test", ["editor"])
    sign_in(app, "s-3", "Trzecia Osoba", ["viewer"])

    page = inbox(app, ola)

    assert ANNA not in page and " checked>" not in page.split("Ask team", 1)[1].split("</form>", 1)[0]
    assert ask(app, ola, [ANNA])[0] == 409, "an owner from no catalog is not someone to ask: nobody is asked"
    assert not (registry.root / "consultations" / "evt-1.json").exists()


# --- czystość kanału „decydujesz” ---


def test_n5_07_the_decide_channel_counts_items_closed_without_the_approvers_decision(registry: Registry) -> None:
    item(registry, "a", "CHG-1", status="decided", decision="DEC-1", outcome="approved")
    item(registry, "b", "CHG-1", status="decided", decision="DEC-2", outcome="approved")
    item(registry, "c", "CHG-1", status="decided", decision="DEC-3", outcome="approved")
    item(registry, "d", "CHG-1", status="superseded")
    item(registry, "e", "CHG-1", status="decided", decision=None, outcome="rejected")
    item(registry, "f", "CHG-1")  # otwarta: jeszcze nie liczy się do zamkniętych
    item(registry, "g", "CHG-1", status="superseded", received_at="2026-10-01T10:00:00Z")  # poza oknem 30 dni

    d = stats.decide_channel(registry, now=NOW)

    assert (d["sent"], d["closed"], d["without_decision"]) == (6, 5, 2)
    assert d["reasons"] == {"superseded": 1, "not_a_decision": 1}
    assert d["share"] == 0.4 and d["warn"] is True
    assert stats.CLEANLINESS_WARN_SHARE == 0.20


def test_n5_08_escalation_and_review_count_and_an_empty_window_is_no_warning(registry: Registry) -> None:
    assert stats.decide_channel(registry, now=NOW) == {
        "days": 30, "sent": 0, "closed": 0, "without_decision": 0, "reasons": {}, "share": None, "warn": False,
    }  # fmt: skip
    item(registry, "a", "CHG-1", status="decided", decision="DEC-1", outcome="approved", needs_review=True)
    for i in ("b", "c", "d", "e"):
        item(registry, i, "CHG-1", status="decided", decision=f"DEC-{i}", outcome="approved")
    (registry.root / "escalations").mkdir()
    (registry.root / "escalations" / "b.json").write_text(json.dumps({"item": "b", "to": {"sub": "x"}}))

    d = stats.decide_channel(registry, now=NOW)

    assert d["reasons"] == {"review": 1, "escalated": 1} and d["share"] == 0.4
