"""AN2 krok 4: raport po incydencie `incidents/INC-n.md` (decyzja 8 planu), działania jako zgłoszenia PRB i incydent
na śladzie zmiany."""

from __future__ import annotations

from typing import Any

import pytest

from pdi import console, incidents, operating_model, service_catalog, trace
from pdi.inbox import Inbox
from pdi.problems import ProblemStore
from pdi.registry import Registry
from tests.test_ask_team import sign_in
from tests.test_console import TOKEN, _get, _post, _serve, _write_change
from tests.test_console_suite import Console, FakeIssuer
from tests.test_incidents import opened

REPORT = """# INC-1: Document upload fails

## Timeline

09:08 alert, 09:40 rollback.

## Actions

- Add an alert on 502 rate
* Test the upload with a 50 MB file
1. Add an alert on 502 rate
-

## Notes

- not an action
"""


@pytest.fixture(autouse=True)
def _environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PDI_SUITE_ORGANIZATION", raising=False)
    monkeypatch.delenv(service_catalog.ENV_PATH, raising=False)
    monkeypatch.delenv(operating_model.ENV_PATH, raising=False)


def _inbox(registry: Registry) -> Inbox:
    inbox = Inbox(registry)
    inbox.receive(opened())  # INC-1, sev2, prod, CHG-12
    return inbox


def test_the_template_carries_the_facts_and_the_five_sections(registry: Registry) -> None:
    record = _inbox(registry).incidents.get("INC-1")
    text = incidents.report_template(record)
    assert text.startswith("# INC-1: Document upload fails with 502 for all users\n")
    assert "- Severity: sev2" in text and "- Change: CHG-12" in text
    for heading in ("## Timeline", "## Impact", "## Cause", "## What worked", "## Actions"):
        assert heading in text
    assert incidents.report_actions(text) == []  # pusty punkt szablonu to jeszcze nie działanie


def test_actions_are_the_list_under_the_actions_heading() -> None:
    assert incidents.report_actions(REPORT) == ["Add an alert on 502 rate", "Test the upload with a 50 MB file"]
    assert incidents.report_actions("- loose line\n") == []


def test_the_report_is_written_next_to_the_record(registry: Registry) -> None:
    store = _inbox(registry).incidents
    status, record, paths = store.write_report("INC-1", REPORT.replace("\n", "\r\n"))
    assert status == "updated" and record["report"] == "incidents/INC-1.md"
    assert store.read_report("INC-1") == REPORT
    assert store.get("INC-1")["report"] == "incidents/INC-1.md"
    assert [p.name for p in paths] == ["INC-1.md", "INC-1.json"]
    assert store.write_report("INC-1", REPORT)[0] == "unchanged"


@pytest.mark.parametrize(
    ("text", "message"), [("  \n ", "Raport jest pusty."), ("x" * (incidents.REPORT_LIMIT + 1), "dłuższy niż 32 KB")]
)
def test_an_empty_or_too_long_report_is_refused(registry: Registry, text: str, message: str) -> None:
    store = _inbox(registry).incidents
    with pytest.raises(incidents.InvalidIncident, match=message):
        store.write_report("INC-1", text)
    assert store.read_report("INC-1") is None and "report" not in store.get("INC-1")


def test_an_action_becomes_a_postmortem_problem(registry: Registry) -> None:
    record = _inbox(registry).incidents.get("INC-1")
    problem = ProblemStore(registry).record(incidents.action_problem_draft(record, "Add an alert", reporter="Ola"))
    assert (problem["channel"], problem["title"], problem["reporter"]) == ("postmortem", "Add an alert", "Ola")
    assert problem["source_url"] == "https://alerts.example.com/alerts/9f2c41d07b"
    assert "document-processing" in problem["who"]
    found = incidents.action_problem(ProblemStore(registry).all(), record, "Add an alert")
    assert found == problem["id"]
    assert incidents.action_problem(ProblemStore(registry).all(), record, "Another action") is None


def test_the_trace_shows_the_incident_of_the_change(registry: Registry) -> None:
    inbox = _inbox(registry)
    _write_change(registry, "CHG-12")
    inbox.incidents.write_report("INC-1", REPORT)
    graph = trace.trace(registry, "CHG-12", live=False)
    node = next(n for n in graph["nodes"] if n["kind"] == "incident")
    assert (node["id"], node["label"], node["status"]) == ("INC-1", "INC-1 sev2", "open")
    assert node["data"]["report"] == "incidents/INC-1.md"
    assert {"from": "CHG-12", "to": "INC-1", "kind": "incident"} in graph["edges"]


# --- konsola, tryb lokalny ---


def test_saving_the_report_and_turning_an_action_into_a_problem(
    registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    inbox = _inbox(registry)
    _write_change(registry, "CHG-12")
    commits: list[tuple[list[str], str]] = []
    monkeypatch.setattr(registry, "commit", lambda paths, message: commits.append(([p.name for p in paths], message)))
    server, url = _serve(console.Deps(registry, checkout=None, inbox=inbox))
    try:
        _, before, _ = _get(f"{url}/incidents/INC-1?t={TOKEN}")
        saved, page = _post(f"{url}/incidents/INC-1/report?t={TOKEN}", {"t": TOKEN, "report": REPORT})
        first, _ = _post(f"{url}/incidents/INC-1/action?t={TOKEN}", {"t": TOKEN, "action": "1"})
        again, after = _post(f"{url}/incidents/INC-1/action?t={TOKEN}", {"t": TOKEN, "action": "1"})
        gone, gone_page = _post(f"{url}/incidents/INC-1/action?t={TOKEN}", {"t": TOKEN, "action": "9"})
        _, trace_page, _ = _get(f"{url}/trace/CHG-12?t={TOKEN}")
    finally:
        server.shutdown()
    assert "Post-incident report" in before.decode() and "## Timeline" in before.decode()  # szablon w formularzu
    assert saved == 200 and first == 200 and again == 200
    assert inbox.incidents.read_report("INC-1") == REPORT
    problems = ProblemStore(registry).all()
    assert [p["title"] for p in problems] == ["Add an alert on 502 rate"]  # drugie kliknięcie nie dubluje
    assert f">{problems[0]['id']}</a>" in after.decode()
    assert "Report as a problem" in after.decode()  # drugie działanie czeka na przycisk
    assert gone == 400 and "This action is not in the report any more." in gone_page.decode()
    page_text = trace_page.decode()
    assert "<h2>Incidents</h2>" in page_text and "/incidents/INC-1" in page_text and ">report</a>" in page_text
    assert (["INC-1.md", "INC-1.json"], "incident INC-1: report by console") in commits


def test_an_empty_report_comes_back_with_the_text(registry: Registry) -> None:
    _inbox(registry)
    server, url = _serve(console.Deps(registry, checkout=None))
    try:
        status, body = _post(f"{url}/incidents/INC-1/report?t={TOKEN}", {"t": TOKEN, "report": "   "})
    finally:
        server.shutdown()
    assert status == 400 and "Raport jest pusty." in body.decode()


def test_the_flow_page_counts_incidents(registry: Registry) -> None:
    _inbox(registry)
    server, url = _serve(console.Deps(registry, checkout=None))
    try:
        _, body, _ = _get(f"{url}/flow?t={TOKEN}")
    finally:
        server.shutdown()
    assert "<th>New PRB</th><th>Incidents</th></tr>" in body.decode()
    assert console._incidents_cell(4, 2) == "4, 2 after PROD" and console._incidents_cell(3, 0) == "3"


# --- tryb suity: role ---


@pytest.fixture
def app(registry: Registry, monkeypatch: pytest.MonkeyPatch) -> Any:
    console_app = Console(registry, FakeIssuer(), monkeypatch)
    yield console_app
    console_app.close()


def test_a_viewer_reads_the_report_but_does_not_write_it(app: Console, registry: Registry) -> None:
    _inbox(registry).incidents.write_report("INC-1", REPORT)
    viewer = sign_in(app, "s-3", "Trzecia Osoba", ["viewer"])
    status, _, page, _ = app.request("GET", "/incidents/INC-1", cookie=viewer)
    assert status == 200 and "Test the upload with a 50 MB file" in page
    assert "Save report" not in page and "Report as a problem" not in page
    for action, form in (("report", {"report": "x"}), ("action", {"action": "1"})):
        assert app.request("POST", f"/incidents/INC-1/{action}", cookie=viewer, form=form)[0] == 403
    assert ProblemStore(registry).all() == []


def test_an_editor_writes_the_report(app: Console, registry: Registry) -> None:
    _inbox(registry)
    editor = sign_in(app, "s-ola", "Ola Test", ["editor"])
    status, headers, _, _ = app.request("POST", "/incidents/INC-1/report", cookie=editor, form={"report": REPORT})
    assert (status, headers["location"]) == (303, "/incidents/INC-1")
    assert incidents.IncidentStore(registry).read_report("INC-1") == REPORT
    app.request("POST", "/incidents/INC-1/action", cookie=editor, form={"action": "2"})
    assert [p["reporter"] for p in ProblemStore(registry).all()] == ["Ola Test"]
