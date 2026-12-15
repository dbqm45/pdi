"""P7 (docs/plan-przegladanie-decyzji.md): „stan decyzji projektu” — obowiązujące decyzje według obszaru z historią.

Markdown do wklejenia (wiki, README, PR) i strona w konsoli; `pdi-records export` drukuje to samo. MADR bez zmian
(`pdi-records export-madr`).
"""

import json
from collections.abc import Callable
from typing import Any

import pytest

from pdi import export
from pdi.registry import Registry

Draft = Callable[..., dict[str, Any]]


def test_e01_decisions_in_force_by_area_with_their_history(registry: Registry, make_draft: Draft) -> None:
    old = registry.record(make_draft(statement="Kolejka w Redisie.", kind="technical", project="sklep",
                                     applies_to={"components": ["kolejka"]}))  # fmt: skip
    new = registry.supersede(
        old["id"],
        make_draft(statement="Kolejka w Postgresie.", why="Jedna baza mniej.", kind="technical", project="sklep",
                   applies_to={"components": ["kolejka"]}, decided_at="2026-11-02"),
    )  # fmt: skip
    price = registry.record(make_draft(project="sklep", tags=["dostawa"]))
    general = registry.record(make_draft(statement="Decyzje zapisujemy w pdi.", kind="process"))
    registry.record(make_draft(statement="Blog bez komentarzy.", project="blog"))

    state = export.state(registry, project="sklep")

    assert state["project"] == "sklep" and state["count"] == 3
    areas = {(a["project"], a["area"]): [d["id"] for d in a["decisions"]] for a in state["areas"]}
    assert areas == {("General", "process"): [general["id"]], ("sklep", "kolejka"): [new["id"]],
                     ("sklep", "product"): [price["id"]]}  # fmt: skip
    queue = next(a for a in state["areas"] if a["area"] == "kolejka")["decisions"][0]
    assert queue["history"] == [{"id": old["id"], "statement": "Kolejka w Redisie.", "decided_at": "2026-10-22"}]
    assert next(a for a in state["areas"] if a["area"] == "product")["decisions"][0]["topics"] == ["dostawa"]


def test_e02_markdown_reads_as_a_page(registry: Registry, make_draft: Draft) -> None:
    old = registry.record(make_draft(statement="Kolejka w Redisie.", kind="technical", project="sklep"))
    new = registry.supersede(old["id"], make_draft(statement="Kolejka w Postgresie.", why="Jedna baza mniej.",
                                                   kind="technical", project="sklep"))  # fmt: skip

    text = export.markdown(registry, project="sklep")

    assert text.startswith("# Decisions in force — sklep\n")
    assert f"### {new['id']} — Kolejka w Postgresie." in text and "Jedna baza mniej." in text
    assert f"Replaces: {old['id']} (2026-10-22) — Kolejka w Redisie." in text
    assert f"### {old['id']}" not in text, "zastąpiona tylko w historii"


def test_e03_no_project_means_everything_and_an_empty_registry_is_fine(
    registry: Registry, make_draft: Draft, tmp_path: Any
) -> None:
    assert export.state(Registry(tmp_path / "pusty"))["count"] == 0
    registry.record(make_draft(project="sklep"))
    registry.record(make_draft(statement="Blog bez komentarzy.", project="blog"))
    assert export.state(registry)["count"] == 2
    assert export.markdown(registry).startswith("# Decisions in force\n")


def test_e04_pdi_records_export_prints_markdown_or_json(
    registry: Registry, make_draft: Draft, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from pdi import records

    saved = registry.record(make_draft(project="sklep"))
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(registry.root))

    records.main(["export", "--project", "sklep"])
    assert capsys.readouterr().out.startswith("# Decisions in force — sklep")
    records.main(["export", "--project", "sklep", "--format", "json"])
    assert json.loads(capsys.readouterr().out)["areas"][0]["decisions"][0]["id"] == saved["id"]


def test_e05_the_console_shows_the_page_and_serves_markdown(
    registry: Registry, make_draft: Draft, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_ask_team import people
    from tests.test_console_suite import Console, FakeIssuer

    saved = registry.record(make_draft(statement="Próg <b>199</b> zł.", project="sklep"))
    app = Console(registry, FakeIssuer(), monkeypatch)
    try:
        s = people(app)
        status, _, page, _ = app.request("GET", "/decisions/export?project=sklep", cookie=s["viewer"])
        assert status == 200 and saved["id"] in page and "Próg &lt;b&gt;199" in page and "<b>199" not in page
        assert "format=md" in page
        status, headers, text, _ = app.request("GET", "/decisions/export?project=sklep&format=md", cookie=s["viewer"])
        assert status == 200 and text.startswith("# Decisions in force — sklep")
        assert "text/markdown" in str(headers).lower()
        assert app.request("GET", "/decisions/export?format=pdf", cookie=s["viewer"])[0] == 400
        _, _, page, _ = app.request("GET", "/decisions", cookie=s["viewer"])
        assert "/decisions/export" in page
    finally:
        app.close()
