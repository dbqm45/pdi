"""Strażnik założeń, krok 5: karta w konsoli, ocena trafności, adresaci z operating modelu i informowani (N5).

docs/plan-straznik-zalozen.md §3 i krok 5.
"""

import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from typing import Any

import pytest
import yaml

from pdi import console, guardian, operating_model, team_notify
from pdi.inbox import Inbox
from pdi.registry import Registry
from pdi.waiting import ChannelsConfig
from tests.test_guardian_inbox import ASSUMPTION, NOW, Draft, metric_event, proposal, record
from tests.test_guardian_inbox import clock as _clock
from tests.test_guardian_inbox import inbox as _inbox
from tests.test_guardian_inbox import registry as _registry
from tests.test_service_catalog import EXAMPLE

TOKEN = "tok"  # noqa: S105 — token testowy
OLA = {"name": "Ola Test", "id": "s-ola"}
ADM = {"name": "Adm Test", "id": "s-adm"}
ANNA = "3f1c2a9e-5b7d-4e21-9c4a-0d8e6f1b2a37"  # właścicielka charging-app w przykładzie katalogu
CFG = ChannelsConfig(url="http://localhost:3100", secret="s", console_url="http://127.0.0.1:8788")  # noqa: S106


clock = _clock
registry = _registry
inbox = _inbox


@pytest.fixture(autouse=True)
def _no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(operating_model.ENV_PATH, raising=False)
    monkeypatch.delenv("PDI_DECIDED_BY", raising=False)


def opened(inbox: Inbox, registry: Registry, make_draft: Draft, **fields: Any) -> dict[str, Any]:
    dec = record(registry, make_draft, **fields)
    inbox.receive(metric_event())
    return dict(inbox.propose_basis_invalidated(proposal(dec))["item"])


class Server:
    def __init__(self, registry: Registry) -> None:
        self.server = console.make_server(console.Deps(registry, checkout=None), token=TOKEN, port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def get(self, path: str) -> str:
        with urllib.request.urlopen(f"{self.base}{path}?t={TOKEN}", timeout=5) as resp:  # noqa: S310 — localhost
            return str(resp.read().decode("utf-8"))

    def post(self, path: str, fields: dict[str, str]) -> tuple[int, str]:
        data = urllib.parse.urlencode({"t": TOKEN, **fields}).encode()
        req = urllib.request.Request(f"{self.base}{path}?t={TOKEN}", data=data, method="POST")  # noqa: S310
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310 — localhost testowy
                return resp.status, str(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, str(e.read().decode("utf-8"))


@pytest.fixture
def server(registry: Registry) -> Iterator[Server]:
    s = Server(registry)
    yield s
    s.server.shutdown()


def decide_fields(item: dict[str, Any], **fields: str) -> dict[str, str]:
    base = {"loaded_at": item["received_at"], "statement": "Założenie już nie stoi.", "why": "12% to ponad próg."}
    return {**base, **fields}


# --- karta ---


def test_gc01_the_inbox_card_shows_the_basis_and_asks_for_accuracy(
    inbox: Inbox, registry: Registry, make_draft: Draft, server: Server
) -> None:
    item = opened(inbox, registry, make_draft)

    page = server.get("/inbox")

    assert 'name="outcome" value="holds"' in page and 'name="outcome" value="reconsider"' in page
    assert 'value="approved"' not in page.split(item["id"], 1)[1]
    for value in guardian.ACCURACY:
        assert f'name="accuracy" value="{value}"' in page
    assert ASSUMPTION["statement"] in page and ASSUMPTION["invalidated_if"] in page
    assert "card_payment_share: 12.0 wobec progu 5.0" in page  # cytat z sygnału
    assert "Agent assessment" in page and "Warunek mówi o 5%" in page
    assert "level 3" in page


def test_gc02_the_item_page_offers_the_two_outcomes_and_the_rating(
    inbox: Inbox, registry: Registry, make_draft: Draft, server: Server
) -> None:
    item = opened(inbox, registry, make_draft)

    page = server.get(f"/gate/{item['id']}")

    assert "Decision basis" in page
    assert "Assumption holds" in page and "Reconsider" in page and "opens a problem report" in page
    assert page.count('name="accuracy"') == len(guardian.ACCURACY)
    assert 'form="dd-gate"' in page and 'name="accuracy" value="accurate" required' in page
    assert item["decision"] in page and ASSUMPTION["invalidated_if"] in page


def test_gc03_without_a_rating_the_decision_is_refused(
    inbox: Inbox, registry: Registry, make_draft: Draft, server: Server
) -> None:
    item = opened(inbox, registry, make_draft)

    status, page = server.post(f"/inbox/{item['id']}/decide", decide_fields(item, outcome="holds"))

    assert status == 409 and "accuracy" in page
    assert inbox.get(item["id"])["status"] == "open"


def test_gc04_reconsider_records_the_review_and_shows_the_problem_report(
    inbox: Inbox, registry: Registry, make_draft: Draft, server: Server
) -> None:
    item = opened(inbox, registry, make_draft)

    status, page = server.post(
        f"/inbox/{item['id']}/decide", decide_fields(item, outcome="reconsider", accuracy="accurate")
    )

    assert status == 200, page
    closed = inbox.get(item["id"])
    assert closed["status"] == "decided" and closed["outcome"] == "reconsider" and closed["accuracy"] == "accurate"
    [problem] = inbox.problems.all()
    assert f"Problem report {problem['id']} opened" in page
    decision = registry.get(closed["decision"])
    assert decision["decision_type"] == guardian.DECISION_TYPE and decision["id"] in page
    assert "accuracy:accurate" in decision["tags"]
    assert closed["reviewed_decision"] == item["decision"], "the reviewed decision stays on the closed item"


def test_gc05_holds_closes_without_a_problem_report(
    inbox: Inbox, registry: Registry, make_draft: Draft, server: Server
) -> None:
    item = opened(inbox, registry, make_draft)

    status, page = server.post(
        f"/inbox/{item['id']}/decide", decide_fields(item, outcome="holds", accuracy="already_known")
    )

    assert status == 200, page
    assert inbox.get(item["id"])["accuracy"] == "already_known"
    assert inbox.problems.all() == [] and " opened:" not in page


def test_gc06_a_closed_item_shows_the_outcome_and_the_rating(
    inbox: Inbox, registry: Registry, make_draft: Draft, server: Server
) -> None:
    item = opened(inbox, registry, make_draft)
    server.post(f"/inbox/{item['id']}/decide", decide_fields(item, outcome="holds", accuracy="irrelevant"))

    page = server.get(f"/gate/{item['id']}")

    assert "holds" in page and "alert rated Irrelevant" in page and 'name="accuracy"' not in page


# --- adresaci (N1) ---


def write_model(registry: Registry, data: dict[str, Any]) -> None:
    path = registry.root / operating_model.MODEL_FILE
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


def test_gc10_the_decider_of_the_reviewed_decision_type_is_addressed(
    inbox: Inbox, registry: Registry, make_draft: Draft
) -> None:
    item = opened(inbox, registry, make_draft, decision_type="pricing.free_shipping")
    assert item["reviewed_type"] == "pricing.free_shipping"
    write_model(registry, {"decider": ADM, "types": {"pricing.free_shipping": {"decider": OLA}}})

    assert operating_model.recipients(registry, item) == [OLA]
    assert operating_model.authority(registry, item, "s-ola") == "decider"
    with pytest.raises(operating_model.NotYours):
        operating_model.authority(registry, item, "s-adm")


def test_gc11_an_own_rule_for_basis_reviews_wins(inbox: Inbox, registry: Registry, make_draft: Draft) -> None:
    item = opened(inbox, registry, make_draft, decision_type="pricing.free_shipping")
    write_model(
        registry,
        {
            "decider": ADM,
            "types": {"pricing.free_shipping": {"decider": OLA}, guardian.DECISION_TYPE: {"decider": ADM}},
        },
    )

    assert operating_model.recipients(registry, item) == [ADM]


def test_gc12_without_a_type_rule_the_default_decider_is_addressed(
    inbox: Inbox, registry: Registry, make_draft: Draft
) -> None:
    item = opened(inbox, registry, make_draft)
    write_model(registry, {"decider": ADM})

    assert operating_model.recipients(registry, item) == [ADM]


def test_gc13_without_a_model_the_author_of_the_decision_is_addressed(
    inbox: Inbox, registry: Registry, make_draft: Draft, server: Server
) -> None:
    item = opened(inbox, registry, make_draft, decided_by_id=ANNA)
    assert item["decider_id"] == ANNA

    assert operating_model.recipients(registry, item) == [{"id": ANNA, "name": "właściciel"}]
    assert "właściciel" in server.get(f"/gate/{item['id']}")


def test_gc14_without_a_model_and_without_an_id_nobody_specific_is_addressed(
    inbox: Inbox, registry: Registry, make_draft: Draft
) -> None:
    item = opened(inbox, registry, make_draft)

    assert "decider_id" not in item
    assert operating_model.recipients(registry, item) == []


# --- informowani (N5) ---


def test_gc20_service_owners_of_the_change_read_the_item_in_their_digest(registry: Registry) -> None:
    (registry.root / "service-catalog.yaml").write_text(yaml.safe_dump(EXAMPLE), encoding="utf-8")
    (registry.root / "agent-runs").mkdir()
    run = {"run": "run-1", "change": "CHG-12", "repo": "ck-global/charging-app", "status": "running"}
    (registry.root / "agent-runs" / "run-1.yaml").write_text(yaml.safe_dump(run), encoding="utf-8")
    (registry.root / "inbox").mkdir()
    data = {"id": "guardian-DEC-1-aaaa-bbbb", "kind": guardian.KIND, "status": "open", "change": "CHG-12",
            "summary": "DEC-1: założenie może już nie obowiązywać", "received_at": "2026-12-12T08:00:00Z"}  # fmt: skip
    (registry.root / "inbox" / f"{data['id']}.yaml").write_text(json.dumps(data), encoding="utf-8")

    rows, _ = team_notify.informed_rows(registry, [data], now=NOW, config=CFG)

    [row] = rows[ANNA]
    assert row["item"] == data["id"] and row["state"] == "waiting" and row["kind"] == guardian.KIND
    assert "gate" not in row
