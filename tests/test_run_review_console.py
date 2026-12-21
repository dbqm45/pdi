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
