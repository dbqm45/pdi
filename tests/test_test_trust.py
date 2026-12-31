"""DV8 krok 5: zaufanie do testów w DI Decision — „Known flaky” przy wyniku testów (decyzja 6) i test regresji
incydentu z tagiem `@INC-n` (decyzja 7). Wynik testów nadal nie zmienia bramki."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from pdi import console, console_assets, context, di_quality, guardian, incident_views, service_catalog, stats
from pdi.contract import errors as contract_errors
from pdi.inbox import Inbox
from pdi.mcp_server import build_server
from pdi.registry import Registry
from tests.test_console import TOKEN, _get, _serve
from tests.test_di_quality import ARTIFACT_COMMIT, quality_event
from tests.test_inbox import gate_event
from tests.test_incidents import opened

NOW = datetime(2026, 10, 23, 9, 30, tzinfo=UTC)  # = FIXED_NOW rejestru testowego
RUN_URL = "https://quality.example.com/o/acme/p/shop/e/exec-1"


@pytest.fixture(autouse=True)
def _environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PDI_SUITE_ORGANIZATION", raising=False)
    monkeypatch.delenv(service_catalog.ENV_PATH, raising=False)


def flaky_event(event_id: str = "evt-tests-1", **payload: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "counts": {"total": 24, "passed": 21, "failed": 2, "skipped": 1},
        "failures": [
            {"test": "checkout.retry", "classification": "assertion", "message": "spinner stayed", "flaky": True},
            {"test": "checkout.pay", "classification": "application_bug", "message": "500"},
        ],
        "report_url": RUN_URL,
    }
    event = quality_event(event_id, **{**fields, **payload})
    event["contract_version"] = "0.47.0"
    return event


def regression_event() -> dict[str, Any]:
    """Przebieg testu z tagiem `@INC-1`, który przeszedł (bez zmiany CHG: test po incydencie)."""
    event = quality_event("evt-reg-1", outcome="passed", failures=[], items=["INC-1"], execution_id="reg-1")
    del event["payload"]["change"]
    return event


def incident(number: int = 1, **fields: Any) -> dict[str, Any]:
    return {
        "id": f"INC-{number}",
        "severity": "sev2",
        "status": "resolved",
        "opened_at": "2026-10-01T09:00:00Z",
        "resolved_at": "2026-10-01T10:00:00Z",
        **fields,
    }


def passed(execution_id: str = "x1", items: tuple[str, ...] = ("INC-1",), **fields: Any) -> dict[str, Any]:
    return {"execution_id": execution_id, "outcome": "passed", "items": list(items), **fields}


# --- czyste reguły ---


def test_known_flaky_takes_only_failures_marked_true() -> None:
    result = {"failures": [{"test": "a", "flaky": True}, {"test": "b", "flaky": False}, {"test": "c"}, "x"]}
    assert di_quality.known_flaky(result) == [{"test": "a", "flaky": True}]
    assert di_quality.known_flaky({}) == []


@pytest.mark.parametrize(
    ("report_url", "test", "expected"),
    [
        (RUN_URL, "checkout.retry", "https://quality.example.com/o/acme/p/shop/t/checkout.retry"),
        ("https://q.example.com:8443/o/a/p/b/e/x", "login:ok", "https://q.example.com:8443/o/a/p/b/t/login:ok"),
        ("https://qa.example.com/executions/exec-1", "checkout.retry", None),  # nie strona przebiegu DI Quality
        ("http://quality.example.com/o/acme/p/shop/e/exec-1", "checkout.retry", None),
        (RUN_URL, "Checkout/Retry", None),  # nie STABLE_ID przypadku
        (RUN_URL, "../x", None),
        (None, "checkout.retry", None),
        (RUN_URL, None, None),
    ],
)
def test_the_test_case_page_comes_from_the_run_page(report_url: Any, test: Any, expected: str | None) -> None:
    assert di_quality.test_case_url(report_url, test) == expected


def test_a_passed_run_with_the_incident_in_items_covers_it() -> None:
    newest, older = passed("x2", finished_at="2026-10-03"), passed("x1")
    status = di_quality.regression_status(incident(), [newest, older], now=NOW)
    assert status == {"state": "covered", "result": newest, "overdue": False}


@pytest.mark.parametrize(
    "result",
    [
        {"execution_id": "x1", "outcome": "failed", "items": ["INC-1"]},  # nie wiadomo, który przypadek padł
        passed(items=("INC-12",)),
        passed(items=()),
        {"execution_id": "x1", "outcome": "passed"},
    ],
)
def test_other_results_do_not_cover_the_incident(result: dict[str, Any]) -> None:
    status = di_quality.regression_status(incident(), [result], now=NOW)
    assert status == {"state": "missing", "result": None, "overdue": True}


def test_a_missing_test_is_overdue_only_after_seven_days() -> None:
    fresh = incident(resolved_at="2026-10-17T09:31:00Z")
    week = incident(resolved_at="2026-10-16T09:30:00Z")
    assert di_quality.regression_status(fresh, [], now=NOW)["overdue"] is False
    assert di_quality.regression_status(week, [], now=NOW)["overdue"] is True
    assert di_quality.regression_status(incident(resolved_at="?"), [], now=NOW)["overdue"] is False


@pytest.mark.parametrize(
    ("fields", "state"),
    [
        ({"severity": "sev1"}, "missing"),
        ({"severity": "sev3"}, "not_needed"),
        ({"severity": "sev4"}, "not_needed"),
        ({"response": "none"}, "not_needed"),  # bez zmiany kodu
        ({"response": "rollback"}, "missing"),
        ({"status": "open", "resolved_at": None}, "pending"),
    ],
)
def test_which_incidents_need_a_regression_test(fields: dict[str, Any], state: str) -> None:
    assert di_quality.regression_status(incident(**fields), [], now=NOW)["state"] == state


def test_a_test_counts_even_where_it_is_not_required() -> None:
    assert di_quality.regression_status(incident(severity="sev3"), [passed()], now=NOW)["state"] == "covered"


def test_the_summary_counts_resolved_sev1_sev2_only() -> None:
    records = [
        incident(1),
        incident(2, resolved_at="2026-10-20T10:00:00Z"),
        incident(10),
        incident(3, severity="sev3"),
        incident(4, response="none"),
        incident(5, status="open"),
    ]
    summary = di_quality.regression_summary(records, [passed(items=("INC-10",))], now=NOW)
    assert summary == {"required": 3, "covered": 1, "share": 0.33, "missing": ["INC-1", "INC-2"], "overdue": ["INC-1"]}
    assert di_quality.regression_summary([], [], now=NOW)["share"] is None


# --- Known flaky przy wyniku testów ---


def test_the_flaky_field_is_in_the_contract() -> None:
    assert contract_errors("event", flaky_event()) == []


def _card(registry: Registry) -> str:
    page = console._inbox_body(console.Deps(registry, checkout=None), "tok")
    return page.split("evt-gate-1", 1)[1]


def test_the_gate_card_marks_known_flaky_failures(registry: Registry) -> None:
    inbox = Inbox(registry)
    inbox.receive(gate_event(change="CHG-12", artifact_commit=ARTIFACT_COMMIT))
    inbox.receive(flaky_event())

    card = _card(registry)

    assert "21/24 passed · 2 failed, 1 of them known flaky · 1 skipped" in card
    flaky_row, other_row = card.split("<li>")[1:3]
    assert "<code>checkout.retry</code>" in flaky_row and console_assets.pill("waiting", "Known flaky") in flaky_row
    assert 'href="https://quality.example.com/o/acme/p/shop/t/checkout.retry"' in flaky_row
    assert "Known flaky" not in other_row
    assert "DI Quality saw this test both fail and pass" in card
    assert console_assets.pill("problem", "tests: failed") in card  # bramka bez zmian


def test_without_the_field_nothing_says_known_flaky(registry: Registry) -> None:
    inbox = Inbox(registry)
    inbox.receive(gate_event(change="CHG-12", artifact_commit=ARTIFACT_COMMIT))
    inbox.receive(quality_event(failures=[{"test": "checkout.retry", "message": "x", "flaky": False}]))
    card = _card(registry)
    assert "known flaky" not in card.lower()


def test_without_a_di_quality_run_page_the_mark_has_no_link(registry: Registry) -> None:
    inbox = Inbox(registry)
    inbox.receive(gate_event(change="CHG-12", artifact_commit=ARTIFACT_COMMIT))
    inbox.receive(flaky_event(report_url="https://qa.example.com/executions/exec-1"))
    card = _card(registry)
    assert console_assets.pill("waiting", "Known flaky") in card and "history in DI Quality" not in card


def test_the_change_page_marks_known_flaky_too(registry: Registry) -> None:
    inbox = Inbox(registry)
    inbox.receive(gate_event(change="CHG-12", artifact_commit=ARTIFACT_COMMIT))
    inbox.receive(flaky_event())
    page = console._trace_body(console.Deps(registry, checkout=None), "CHG-12", "tok")
    section = page.split("<h2>Tests (DI Quality)</h2>")[1]
    assert "1 of them known flaky" in section and "Known flaky" in section


def test_guardian_and_agents_see_the_mark(registry: Registry) -> None:
    signal = guardian.signal_from_event(flaky_event())
    assert signal is not None
    assert "checkout.retry (znany jako niestabilny): spinner stayed" in signal["text"]
    assert "checkout.pay: 500" in signal["text"]

    inbox = Inbox(registry)
    inbox.receive(gate_event(change="CHG-12"))
    inbox.receive(flaky_event())
    found = context.reconstruct(registry, "CHG-12")["tests"]
    assert "flaky" in found["note"]
    assert found["latest"][0]["failures"][0]["flaky"] is True


# --- test regresji incydentu ---


def _resolved_incident(inbox: Inbox, resolved_at: str = "2026-10-01T10:00:00Z") -> None:
    inbox.receive(opened(opened_at="2026-10-01T09:00:00Z", detected_at=None))
    inbox.incidents.resolve("INC-1", resolved_at=resolved_at)


def _page(registry: Registry, inbox: Inbox, path: str) -> str:
    server, url = _serve(console.Deps(registry, checkout=None, inbox=inbox))
    try:
        status, body, _ = _get(f"{url}{path}?t={TOKEN}")
    finally:
        server.shutdown()
    assert status == 200
    return body.decode()


def test_a_resolved_incident_without_a_test_says_so(registry: Registry) -> None:
    inbox = Inbox(registry)
    _resolved_incident(inbox)

    page = _page(registry, inbox, "/incidents/INC-1")
    facts, report = page.split("Post-incident report", 1)
    assert console_assets.pill("waiting", "No regression test yet") in facts
    assert "<code>@INC-1</code>" in facts and "more than 7 days" in facts
    assert "No regression test yet" in report

    listing = _page(registry, inbox, "/incidents")
    assert "Regression test" in listing and console_assets.pill("waiting", "Missing") in listing


def test_a_passed_run_tagged_with_the_incident_covers_it(registry: Registry) -> None:
    inbox = Inbox(registry)
    _resolved_incident(inbox)
    inbox.receive(regression_event())

    page = _page(registry, inbox, "/incidents/INC-1")
    assert console_assets.pill("ok", "Passed") in page and "run reg-1" in page
    assert "No regression test yet" not in page
    assert console_assets.pill("ok", "Passed") in _page(registry, inbox, "/incidents")


def test_an_open_incident_waits_for_the_fix(registry: Registry) -> None:
    inbox = Inbox(registry)
    inbox.receive(opened(opened_at="2026-10-01T09:00:00Z", detected_at=None))
    page = _page(registry, inbox, "/incidents/INC-1")
    assert "after the fix: a test tagged <code>@INC-1</code>" in page and "No regression test yet" not in page


def test_the_queue_lists_incidents_without_a_test_after_seven_days(registry: Registry) -> None:
    inbox = Inbox(registry)
    deps = console.Deps(registry, checkout=None, inbox=inbox)
    assert "No regression test yet" not in console._flow_body(deps, "tok", NOW)

    _resolved_incident(inbox, resolved_at="2026-10-20T10:00:00Z")
    assert "No regression test yet" not in console._flow_body(deps, "tok", NOW)  # jeszcze nie 7 dni

    body = console._flow_body(deps, "tok", datetime(2026, 10, 28, 10, tzinfo=UTC))
    after_queue = body.split("<h2>Queue and quality</h2>", 1)[1].split("<h2>Changes</h2>")[0]
    assert '<a href="/incidents/INC-1?t=tok">INC-1</a>' in after_queue
    assert "0 of 1 resolved sev1–sev2 incidents have one" in after_queue


def test_pdi_stats_gives_the_share_with_a_regression_test(registry: Registry) -> None:
    inbox = Inbox(registry)
    _resolved_incident(inbox)
    report = stats.summarize(registry)["regression_tests"]
    assert (report["required"], report["covered"], report["missing"]) == (1, 0, ["INC-1"])
    lines = stats._regression_lines(report)
    assert lines[0].startswith("Testy regresji po incydentach (DV8): 0 z 1 rozwiązanych sev1–sev2 (0%")
    assert lines[1] == "  bez testu regresji: INC-1, dłużej niż 7 dni: INC-1"
    assert stats._regression_lines({"required": 0}) == []


def test_the_regression_cell_and_text_stay_escaped() -> None:
    assert incident_views.regression_html(None, "INC-1") == incident_views.DASH
    covered = {"state": "covered", "result": {"execution_id": "<x>", "finished_at": "2026-10-01T10:00:00Z"}}
    assert "run &lt;x&gt;" in incident_views.regression_html(covered, "INC-1")


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_agents_get_the_regression_test_state(registry: Registry, anyio_backend: str) -> None:
    inbox = Inbox(registry)
    _resolved_incident(inbox)
    server = build_server(lambda: registry)
    listed = (await server.call_tool("incidents", {})).structured_content
    assert listed["incidents"][0]["regression_test"] == {"state": "missing", "overdue": True}

    inbox.receive(regression_event())
    one = (await server.call_tool("incidents", {"incident_id": "INC-1"})).structured_content
    assert one["incident"]["regression_test"] == {
        "state": "covered",
        "overdue": False,
        "execution_id": "reg-1",
        "finished_at": "2026-12-01T09:30:00Z",
    }
