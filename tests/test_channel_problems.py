"""Zgłoszenia z komunikatorów (kontrakt 0.31.0, `problem.reported`): PRB `new`, idempotencja, odbiornik."""

import json
import threading
from collections.abc import Iterator
from http.server import HTTPServer
from pathlib import Path
from typing import Any

import pytest

from pdi import channel_problems
from pdi.contract import errors as contract_errors
from pdi.inbox import Inbox, InvalidEvent
from pdi.problems import ProblemStore
from pdi.receiver import make_server
from pdi.registry import Registry
from tests.test_receiver import NOW, TF_SECRET, encode, post

EXAMPLE = Path(__file__).resolve().parents[1] / "contract" / "examples" / "event-problem.reported.json"
CHANNELS_SECRET = "s-channels"  # noqa: S105 — sekret testowy


def reported_event(event_id: str = "evt-slack-T1-1700000000.000100", **payload: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "kind": "problem",
        "title": "Karta wygasa w trakcie zamówienia",
        "who": "Klienci z kartą kończącą ważność",
        "cannot": "Dokończyć zamówienie",
        "impact": "Porzucone koszyki",
        "reporter": "slack:T1/U1",
        "channel": "slack",
        "source_url": "https://acme.slack.com/archives/C1/p1700000000000100",
    }
    return {
        "id": event_id,
        "type": "problem.reported",
        "occurred_at": "2026-12-06T09:30:00Z",
        "source": "di-channels",
        "contract_version": "0.31.0",
        "payload": {**base, **payload},
    }


@pytest.fixture
def inbox(registry: Registry) -> Inbox:
    return Inbox(registry)


def test_the_test_event_and_the_contract_example_are_valid() -> None:
    assert contract_errors("event", reported_event()) == []
    assert contract_errors("event", json.loads(EXAMPLE.read_text(encoding="utf-8"))) == []


def test_a_report_becomes_a_new_problem_from_slack(inbox: Inbox, registry: Registry) -> None:
    result = inbox.receive(reported_event())
    saved = ProblemStore(registry).get(result["problem"])

    assert result["status"] == "created"
    assert (saved["status"], saved["channel"], saved["reporter"]) == ("new", "slack", "slack:T1/U1")
    assert saved["source_url"].endswith("/p1700000000000100")
    assert inbox.items(None) == []


def test_the_same_event_twice_is_one_problem(inbox: Inbox, registry: Registry) -> None:
    first = inbox.receive(reported_event())
    again = inbox.receive(reported_event())

    assert (again["status"], again["problem"]) == ("duplicate", first["problem"])
    assert len(ProblemStore(registry).all()) == 1


def test_a_different_event_with_the_same_text_is_a_new_problem(inbox: Inbox, registry: Registry) -> None:
    inbox.receive(reported_event())
    other = inbox.receive(reported_event("evt-slack-T1-1700000999.000200"))

    assert other["status"] == "created"
    assert len(ProblemStore(registry).all()) == 2


def test_an_interrupted_write_is_completed_by_the_retry(inbox: Inbox, registry: Registry) -> None:
    reports = channel_problems.ReportStore(registry)
    reports._write("evt-slack-T1-1700000000.000100", None, create=True)  # trace only: the crash came before the PRB

    result = inbox.receive(reported_event())

    assert result["status"] == "created"
    assert reports.get("evt-slack-T1-1700000000.000100") == {
        "event": "evt-slack-T1-1700000000.000100",
        "problem": result["problem"],
    }
    assert len(ProblemStore(registry).all()) == 1


@pytest.mark.parametrize("missing", ["who", "cannot", "impact", "reporter", "source_url"])
def test_a_report_without_a_required_field_is_refused(inbox: Inbox, registry: Registry, missing: str) -> None:
    event = reported_event()
    del event["payload"][missing]

    with pytest.raises(InvalidEvent):
        inbox.receive(event)
    assert ProblemStore(registry).all() == []


def test_only_di_channels_may_send_it(inbox: Inbox) -> None:
    event = {**reported_event(), "source": "tf"}

    with pytest.raises(InvalidEvent):
        inbox.receive(event)


@pytest.fixture
def channels_server(registry: Registry) -> Iterator[HTTPServer]:
    srv = make_server(Inbox(registry), {"tf": TF_SECRET, "di-channels": CHANNELS_SECRET}, port=0, clock=lambda: NOW)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def post_report(server: HTTPServer, event: dict[str, Any], **kwargs: Any) -> tuple[int, dict[str, Any]]:
    options: dict[str, Any] = {"path": "/events/di-channels", "event": event["type"], "prefix": "x-pdi"}
    return post(server, encode(event), **{**options, "secret": CHANNELS_SECRET, **kwargs})


def test_the_receiver_answers_202_with_the_number_and_200_on_a_repeat(channels_server: HTTPServer) -> None:
    status, answer = post_report(channels_server, reported_event())
    again, again_answer = post_report(channels_server, reported_event())

    assert (status, answer["status"], again, again_answer["status"]) == (202, "created", 200, "duplicate")
    assert answer["problem"] == again_answer["problem"]


def test_the_receiver_needs_the_channels_signature(channels_server: HTTPServer, registry: Registry) -> None:
    wrong_secret, _ = post_report(channels_server, reported_event(), secret=TF_SECRET)
    bad_signature, _ = post_report(channels_server, reported_event(), signature="v1=00")

    assert (wrong_secret, bad_signature) == (401, 401)
    assert ProblemStore(registry).all() == []


def test_the_path_without_a_secret_is_404(registry: Registry) -> None:
    srv = make_server(Inbox(registry), {"tf": TF_SECRET}, port=0, clock=lambda: NOW)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        status, _ = post_report(srv, reported_event())
    finally:
        srv.shutdown()
        srv.server_close()

    assert status == 404


def thread_decision(event_id: str = "evt-slack-T1-decision-1", **payload: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "decision_type": "slack.thread_decision",
        "ref": "C0123ABCD/1700000000.000100",
        "origin": {
            "app": "di-channels",
            "scope": "slack/T1",
            "local_id": "C0123ABCD/1700000000.000100",
            "url": "https://slack.com/app_redirect?team=T1&channel=C0123ABCD&message_ts=1700000000.000100",
        },
        "statement": "Karty wygasające w bieżącym miesiącu przyjmujemy do końca miesiąca.",
        "why": "Klienci tracą zamówienia, a bank honoruje takie karty do końca miesiąca.",
        "decided_by": "Ola Nowak",
        "decided_by_id": "sub-ola",
        "drafted_by": "ai",
        "draft_edited": True,
        "kind": "product",
    }
    base.update(payload)
    return {
        "id": event_id,
        "type": "decision.recorded",
        "occurred_at": "2026-12-06T10:00:00Z",
        "source": "di-channels",
        "contract_version": "0.36.0",
        "payload": {k: v for k, v in base.items() if v is not None},
    }


def test_a_decision_from_a_slack_thread_is_recorded_with_its_origin(inbox: Inbox, registry: Registry) -> None:
    result = inbox.receive(thread_decision())
    saved = registry.get(result["decision"])

    assert result["status"] == "recorded"
    assert (saved["source"]["kind"], saved["origin"]["app"], saved["decided_by"]) == (
        "di-channels",
        "di-channels",
        "Ola Nowak",
    )
    assert saved["drafted_by"] == "ai"


def test_the_same_decision_event_twice_is_one_decision(inbox: Inbox) -> None:
    first = inbox.receive(thread_decision())
    again = inbox.receive(thread_decision())

    assert (again["status"], again["decision"]) == ("duplicate", first["decision"])


def test_a_slack_decision_needs_its_origin_and_may_not_claim_another_app(inbox: Inbox) -> None:
    with pytest.raises(InvalidEvent):
        inbox.receive(thread_decision(origin=None))
    with pytest.raises(InvalidEvent):
        inbox.receive(thread_decision(origin={"app": "tf", "scope": "x", "local_id": "y"}))


def test_di_channels_may_still_not_send_other_event_types(inbox: Inbox) -> None:
    event = {**thread_decision(), "type": "gate.requested"}

    with pytest.raises(InvalidEvent):
        inbox.receive(event)


def test_the_receiver_answers_200_with_the_decision_number(channels_server: HTTPServer) -> None:
    status, answer = post_report(channels_server, thread_decision())

    assert status == 200
    assert answer["decision"].startswith("DEC-")
