"""AN9 krok 2 (docs/plan-an9-analiza-bledow.md): strona „Run review” konsoli — próbka, notatki, zamknięcie, role."""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from pdi import console, run_review
from pdi.registry import Registry
from pdi.run_review import RunReviewStore
from pdi.runs import RunStore
from tests.test_ask_team import sign_in
from tests.test_console import TOKEN, _get, _post, _write_change
from tests.test_console_suite import Console, FakeIssuer

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


@pytest.fixture
def registry(tmp_path: Path) -> Registry:
    """Rejestr z zegarem z grudnia 2026: listopad jest wtedy miesiącem, który już był."""
    return Registry(tmp_path / "registry", clock=lambda: NOW)


def _serve(registry: Registry) -> tuple[console.ThreadedHTTPServer, str]:
    server = console.make_server(console.Deps(registry, checkout=None), token=TOKEN, port=0, clock=lambda: NOW)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


def _run(registry: Registry, run_id: str, change: str, *, repo: str, **payload: Any) -> None:
    store = RunStore(registry)
    store.apply({"id": f"s-{run_id}", "type": "run.started", "source": "tf", "occurred_at": "2026-11-10T09:00:00Z",
                 "payload": {"run": run_id, "change": change, "repo": repo}})  # fmt: skip
    store.apply({"id": f"e-{run_id}", "type": "run.finished", "source": "tf", "occurred_at": "2026-11-10T10:00:00Z",
                 "payload": {"run": run_id, "change": change, "outcome": "done", **payload}})  # fmt: skip


def _seed(registry: Registry) -> None:
    registry.root.mkdir(parents=True, exist_ok=True)
    _run(registry, "r1", "CHG-1", cost_usd=4.5, repo="acme/api")
    _run(registry, "r2", "CHG-2", outcome="failed", repo="acme/web")
    stopped = [{"at": "2026-11-05T09:00:00Z", "what": "gate.decided", "gate": "B2", "outcome": "rejected",
                "decision": "DEC-1"}]  # fmt: skip
    _write_change(registry, "CHG-3", status="rejected", history=stopped)


def test_the_page_prepares_the_previous_month_and_lists_the_sample(registry: Registry) -> None:
    _seed(registry)
    server, url = _serve(registry)
    try:
        status, body, _ = _get(f"{url}/run-review?t={TOKEN}")
        empty = body.decode()
        prepared, _ = _post(f"{url}/run-review/prepare?t={TOKEN}", {"t": TOKEN, "month": "2026-11"})
        again, _ = _post(f"{url}/run-review/prepare?t={TOKEN}", {"t": TOKEN, "month": "2026-11"})
        page_status, page_body, _ = _get(f"{url}/run-review?month=2026-11&t={TOKEN}")
    finally:
        server.shutdown()
    assert status == 200 and "No sample yet." in empty
    assert '<option value="2026-11">November 2026</option><option value="2026-12">December 2026</option>' in empty
    assert prepared == 200 and again == 200  # przekierowanie do rundy; drugi raz bez nowego losowania
    record = RunReviewStore(registry).get("2026-11")
    assert record is not None and {c["change"] for c in record["changes"]} == {"CHG-1", "CHG-2", "CHG-3"}
    page = page_body.decode()
    assert page_status == 200 and "Sample for November 2026" in page
    assert f'href="/trace/CHG-3?t={TOKEN}"' in page and "a gate stopped the change" in page
    assert "$4.50" in page and "acme/web" in page and "To read" in page
    assert '<option value="2026-11">' not in page  # przygotowanego miesiąca nie ma już w wyborze
    assert 'aria-current="page" href="/run-review' in page or f'href="/run-review?t={TOKEN}"' in page


def test_a_note_is_saved_a_bad_one_comes_back_and_a_closed_round_refuses(registry: Registry) -> None:
    _seed(registry)
    RunReviewStore(registry).prepare("2026-11", [], RunStore(registry).list())
    server, url = _serve(registry)
    base = f"{url}/run-review/2026-11"
    try:
        typed = {"t": TOKEN, "change": "CHG-1", "first_step": "plan", "what": "<b>missed</b> a migration"}
        bad, bad_body = _post(f"{base}/note?t={TOKEN}", {**typed, "category": ""})
        saved, _ = _post(f"{base}/note?t={TOKEN}", {"t": TOKEN, "change": "CHG-1", "first_step": "plan",
                                                   "what": "Missed a migration", "category": "Missing migration",
                                                   "fix": "Add a migration check to the plan template"})  # fmt: skip
        foreign, _ = _post(f"{base}/note?t={TOKEN}", {"t": TOKEN, "change": "CHG-9", "first_step": "none"})
        closed, _ = _post(f"{base}/close?t={TOKEN}", {"t": TOKEN})
        late, late_body = _post(f"{base}/note?t={TOKEN}", {"t": TOKEN, "change": "CHG-2", "first_step": "none"})
        missing, _ = _post(f"{url}/run-review/2026-10/close?t={TOKEN}", {"t": TOKEN})
        _, page_body, _ = _get(f"{url}/run-review?t={TOKEN}")
    finally:
        server.shutdown()
    text = bad_body.decode()
    assert bad == 400 and "Not saved." in text and "category: give a category" in text
    assert "&lt;b&gt;missed&lt;/b&gt; a migration" in text and "<b>missed</b>" not in text  # wpisany tekst wraca
    assert saved == 200 and foreign == 400 and closed == 200 and missing == 404
    assert late == 409 and "is closed" in late_body.decode()
    record = yaml.safe_load((registry.root / "run-review" / "2026-11.yaml").read_text(encoding="utf-8"))
    note = next(c for c in record["changes"] if c["change"] == "CHG-1")["note"]
    assert note["category"] == "missing migration" and record["closed_at"]
    page = page_body.decode()
    assert "Missed a migration" in page and "missing migration" in page and "Has a fix" in page
    assert "Save note" not in page and "Close the review" not in page  # runda zamknięta: bez formularzy


def test_categories_mark_a_pattern_across_teams(registry: Registry) -> None:
    store = RunReviewStore(registry)
    runs = [
        {"change": "CHG-1", "repo": "acme/api", "started_at": "2026-11-01T09:00:00Z"},
        {"change": "CHG-2", "repo": "acme/web", "started_at": "2026-11-02T09:00:00Z"},
    ]
    store.prepare("2026-11", [], runs)
    for change in ("CHG-1", "CHG-2"):
        store.save_note("2026-11", change, {"first_step": "delivery", "what": "Flaky", "category": "flaky test"})
    server, url = _serve(registry)
    try:
        _, body, _ = _get(f"{url}/run-review?t={TOKEN}")
    finally:
        server.shutdown()
    row = body.decode().split('<th scope="row">flaky test', 1)[1].split("</tr>", 1)[0]
    assert "Several teams" in row


# --- tryb suity: role ---


@pytest.fixture
def app(registry: Registry, monkeypatch: pytest.MonkeyPatch) -> Any:
    console_app = Console(registry, FakeIssuer(), monkeypatch)
    yield console_app
    console_app.close()


def test_a_viewer_reads_but_cannot_prepare_or_note_and_an_editor_can(app: Console, registry: Registry) -> None:
    _seed(registry)
    RunReviewStore(registry).prepare("2026-11", [], RunStore(registry).list())
    viewer = sign_in(app, "s-3", "Trzecia Osoba", ["viewer"])
    status, _, page, _ = app.request("GET", "/run-review", cookie=viewer)
    assert status == 200 and "Sample for November 2026" in page
    assert "Save note" not in page and "Prepare sample" not in page and "No note yet." in page
    for path, form in (("/run-review/prepare", {"month": "2026-12"}),
                       ("/run-review/2026-11/note", {"change": "CHG-1", "first_step": "none"}),
                       ("/run-review/2026-11/close", {})):  # fmt: skip
        assert app.request("POST", path, cookie=viewer, form=form)[0] == 403
    editor = sign_in(app, "s-ola", "Ola Test", ["editor"])
    status, _, _, _ = app.request("POST", "/run-review/2026-11/note", cookie=editor,
                                  form={"change": "CHG-1", "first_step": "none"})  # fmt: skip
    assert status == 303
    text = (registry.root / "run-review" / "2026-11.yaml").read_text(encoding="utf-8")
    assert "Ola" not in text and "s-ola" not in text  # notatka bez autora
    assert run_review.summary(RunReviewStore(registry).all())["notes"] == 1


# --- krok 3: kategoria do fabryki ---


def _noted_round(registry: Registry) -> None:
    registry.root.mkdir(parents=True, exist_ok=True)
    _run(registry, "r1", "CHG-1", repo="acme/api", url="https://ci.example/runs/1")
    _run(registry, "r2", "CHG-2", repo="acme/web")
    store = RunReviewStore(registry)
    store.prepare("2026-11", [], RunStore(registry).list())
    store.save_note("2026-11", "CHG-1", {"first_step": "delivery", "what": "Flaky e2e", "category": "flaky test",
                                         "fix": "Retry e2e once before failing"})  # fmt: skip
    store.save_note("2026-11", "CHG-2", {"first_step": "plan", "what": "No migration", "category": "missing migration"})


def test_a_category_with_a_fix_goes_to_the_factory_once(registry: Registry) -> None:
    _noted_round(registry)
    server, url = _serve(registry)
    try:
        _, before, _ = _get(f"{url}/run-review?t={TOKEN}")
        first, _ = _post(f"{url}/run-review/factory?t={TOKEN}", {"t": TOKEN, "category": "flaky test",
                                                                   "month": "2026-11"})  # fmt: skip
        second, _ = _post(f"{url}/run-review/factory?t={TOKEN}", {"t": TOKEN, "category": "flaky test"})
        factory = f"{url}/run-review/factory?t={TOKEN}"
        no_fix, no_fix_body = _post(factory, {"t": TOKEN, "category": "missing migration"})
        _, after, _ = _get(f"{url}/run-review?t={TOKEN}")
    finally:
        server.shutdown()
    row = before.decode().split('<th scope="row">flaky test', 1)[1].split("</tr>", 1)[0]
    assert "Report to the factory" in row
    other = before.decode().split('<th scope="row">missing migration', 1)[1].split("</tr>", 1)[0]
    assert "Report to the factory" not in other  # bez naprawy nie ma czego zgłosić
    assert first == 200 and second == 200
    assert no_fix == 400 and "no fix yet" in no_fix_body.decode()
    problems = sorted((registry.root / "problems").glob("PRB-*"))
    assert len(problems) == 1
    problem = yaml.safe_load(problems[0].read_text(encoding="utf-8"))
    assert problem["channel"] == "postmortem" and problem["status"] == "new"
    assert problem["proposed_solution"] == "Retry e2e once before failing"
    assert problem["source_url"] == "https://ci.example/runs/1"
    assert problem["evidence"][0]["text"] == run_review.factory_marker("flaky test")
    done = after.decode().split('<th scope="row">flaky test', 1)[1].split("</tr>", 1)[0]
    assert problem["id"] in done and "Report to the factory" not in done


def test_a_viewer_sees_the_report_state_but_cannot_send_it(app: Console, registry: Registry) -> None:
    _noted_round(registry)
    viewer = sign_in(app, "s-3", "Trzecia Osoba", ["viewer"])
    _, _, page, _ = app.request("GET", "/run-review", cookie=viewer)
    assert "Not reported yet" in page and "Report to the factory</button>" not in page
    assert app.request("POST", "/run-review/factory", cookie=viewer, form={"category": "flaky test"})[0] == 403
    editor = sign_in(app, "s-ola", "Ola Test", ["editor"])
    assert app.request("POST", "/run-review/factory", cookie=editor, form={"category": "flaky test"})[0] == 303


def test_a_missed_question_is_marked_on_a_stopped_change_and_counted_per_gate(registry: Registry) -> None:
    """AN10 krok 2: zaznaczenie tylko przy zmianie zatrzymanej na bramce bez pytań; tabela per bramka."""
    _seed(registry)
    server, url = _serve(registry)
    base = f"{url}/run-review/2026-11"
    try:
        _post(f"{url}/run-review/prepare?t={TOKEN}", {"t": TOKEN, "month": "2026-11"})
        _, form_body, _ = _get(f"{url}/run-review?month=2026-11&t={TOKEN}")
        note = {"t": TOKEN, "first_step": "design", "what": "Chose the tenant alone", "category": "scope guess"}
        saved, _ = _post(f"{base}/note?t={TOKEN}", {**note, "change": "CHG-3", "missed_question": "1"})
        refused, refused_body = _post(f"{base}/note?t={TOKEN}", {**note, "change": "CHG-1", "missed_question": "1"})
        _, page_body, _ = _get(f"{url}/run-review?month=2026-11&t={TOKEN}")
    finally:
        server.shutdown()
    form = form_body.decode()
    assert form.count('name="missed_question"') == 1  # tylko CHG-3 zatrzymana na bramce
    assert "Stopped at B2 with no questions in the request" in form
    assert saved == 200 and refused == 400 and "missed_question: only for a change stopped" in refused_body.decode()
    page = page_body.decode()
    assert "Missed questions" in page and '<th scope="row">B2</th><td>—</td><td>1</td><td>CHG-3</td>' in page
    assert "The agent decided alone and should have asked</label>" in page and " checked>" in page
