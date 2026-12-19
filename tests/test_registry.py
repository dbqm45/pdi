import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from pdi.registry import CannotSupersede, DecisionNotFound, InvalidDecision, Registry

Draft = Callable[..., dict[str, Any]]


def frontmatter(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    _, head, _ = text.split("---\n", 2)
    data = yaml.safe_load(head)
    assert isinstance(data, dict)
    return data


def test_record_assigns_id_status_and_timestamp(registry: Registry, make_draft: Draft) -> None:
    saved = registry.record(make_draft())

    assert saved["id"] == "DEC-0001"
    assert saved["status"] == "recorded"
    assert saved["recorded_at"] == "2026-10-23T09:30:00Z"


def test_record_writes_markdown_with_frontmatter_and_readable_body(registry: Registry, make_draft: Draft) -> None:
    saved = registry.record(make_draft())

    path = registry.root / "decisions" / "_ogolne" / "DEC-0001.md"
    assert saved["path"] == str(path)
    assert frontmatter(path)["statement"] == make_draft()["statement"]
    body = path.read_text(encoding="utf-8").split("---\n", 2)[2]
    assert "# DEC-0001" in body
    assert make_draft()["why"] in body


def test_answers_are_kept_and_shown_in_the_body(registry: Registry, make_draft: Draft) -> None:
    answers = [{"question": "Czy build.json zostaje w repo?", "answer": "Nie, generuje go build."}]

    saved = registry.record(make_draft(answers=answers))

    assert registry.get(saved["id"])["answers"] == answers
    body = Path(saved["path"]).read_text(encoding="utf-8").split("---\n", 2)[2]
    assert "## Odpowiedzi na pytania" in body
    assert "Czy build.json zostaje w repo? → Nie, generuje go build." in body


def test_ids_are_sequential(registry: Registry, make_draft: Draft) -> None:
    first = registry.record(make_draft(statement="Pierwsza."))
    second = registry.record(make_draft(statement="Druga."))

    assert (first["id"], second["id"]) == ("DEC-0001", "DEC-0002")


def test_get_returns_stored_decision(registry: Registry, make_draft: Draft) -> None:
    registry.record(make_draft())

    got = registry.get("DEC-0001")

    assert got["statement"] == make_draft()["statement"]
    assert got["source"]["kind"] == "claude-cli"


def test_get_unknown_id_raises(registry: Registry) -> None:
    with pytest.raises(DecisionNotFound, match="DEC-0042"):
        registry.get("DEC-0042")


def test_decided_at_defaults_to_today(registry: Registry, make_draft: Draft) -> None:
    d = make_draft()
    del d["decided_at"]

    assert registry.record(d)["decided_at"] == "2026-10-23"


def test_decided_by_defaults_to_env(registry: Registry, make_draft: Draft, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PDI_DECIDED_BY", "dbqm45")
    d = make_draft()
    del d["decided_by"]

    assert registry.record(d)["decided_by"] == "dbqm45"


def test_missing_decided_by_without_env_explains_fix(
    registry: Registry, make_draft: Draft, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PDI_DECIDED_BY", raising=False)
    d = make_draft()
    del d["decided_by"]

    with pytest.raises(InvalidDecision, match="PDI_DECIDED_BY"):
        registry.record(d)


def test_invalid_draft_is_rejected_and_nothing_written(registry: Registry, make_draft: Draft) -> None:
    with pytest.raises(InvalidDecision, match="kind"):
        registry.record(make_draft(kind="whim"))

    assert not list(registry.root.rglob("*.md"))


def test_client_cannot_set_registry_fields(registry: Registry, make_draft: Draft) -> None:
    with pytest.raises(InvalidDecision, match="id"):
        registry.record(make_draft(id="DEC-0099"))


def test_repeated_record_returns_existing_instead_of_duplicate(registry: Registry, make_draft: Draft) -> None:
    first = registry.record(make_draft())
    again = registry.record(make_draft())

    assert again["id"] == first["id"]
    assert again["duplicate"] is True
    assert len(list((registry.root / "decisions").rglob("*.md"))) == 1


def test_find_matches_words_case_insensitively_and_ranks(registry: Registry, make_draft: Draft) -> None:
    registry.record(make_draft(statement="Zostajemy przy PostgreSQL.", why="Zespół zna bazę.", kind="technical"))
    registry.record(make_draft())
    registry.record(make_draft(statement="Przewoźnik Y dla dostaw ekspresowych.", why="Szybszy na trasie dostawy."))

    found = registry.find("dostaw przewoźnik")

    assert [f["id"] for f in found] == ["DEC-0003", "DEC-0002"]


def test_find_summary_includes_load_bearing_assumptions_only(registry: Registry, make_draft: Draft) -> None:
    registry.record(
        make_draft(
            assumptions=[
                {"statement": "udział X ok. 65%", "load_bearing": True, "invalidated_if": "udział X < 40%"},
                {"statement": "pogoda bez znaczenia", "load_bearing": False, "invalidated_if": "nigdy"},
            ]
        )
    )

    (hit,) = registry.find("próg")

    assert set(hit) >= {"id", "statement", "why", "decided_at", "status", "kind"}
    assert hit["load_bearing_assumptions"] == [{"statement": "udział X ok. 65%", "invalidated_if": "udział X < 40%"}]


def test_find_filters(registry: Registry, make_draft: Draft) -> None:
    registry.record(make_draft(statement="A.", tags=["dostawa"], decided_at="2026-09-01"))
    registry.record(make_draft(statement="B.", tags=["dostawa", "ceny"], kind="process"))
    registry.record(make_draft(statement="C.", tags=["ceny"]))

    assert [f["id"] for f in registry.find(tags=["dostawa"])] == ["DEC-0002", "DEC-0001"]
    assert [f["id"] for f in registry.find(kind="process")] == ["DEC-0002"]
    assert [f["id"] for f in registry.find(since="2026-10-01")] == ["DEC-0003", "DEC-0002"]
    assert len(registry.find(limit=1)) == 1


def test_find_on_empty_registry_returns_nothing(registry: Registry) -> None:
    assert registry.find("cokolwiek") == []


def test_supersede_links_both_decisions(registry: Registry, make_draft: Draft) -> None:
    registry.record(make_draft())

    new = registry.supersede("DEC-0001", make_draft(statement="Próg darmowej dostawy obniżamy do 149 zł."))

    old = registry.get("DEC-0001")
    assert new["supersedes"] == "DEC-0001"
    assert old["status"] == "superseded"
    assert old["superseded_by"] == new["id"]
    assert [f["id"] for f in registry.find(status="recorded")] == [new["id"]]


def test_supersede_only_active_decision(registry: Registry, make_draft: Draft) -> None:
    registry.record(make_draft())
    registry.supersede("DEC-0001", make_draft(statement="Nowa."))

    with pytest.raises(CannotSupersede, match="DEC-0002"):
        registry.supersede("DEC-0001", make_draft(statement="Jeszcze nowsza."))


def test_supersede_unknown_decision(registry: Registry, make_draft: Draft) -> None:
    with pytest.raises(DecisionNotFound):
        registry.supersede("DEC-0007", make_draft())


def test_record_commits_when_registry_is_git_repo(
    tmp_path: Path, make_draft: Draft, monkeypatch: pytest.MonkeyPatch
) -> None:
    for var, val in {
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }.items():
        monkeypatch.setenv(var, val)
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)

    Registry(root).record(make_draft())

    log = subprocess.run(
        ["git", "-C", str(root), "log", "--format=%s"], check=True, capture_output=True, text=True
    ).stdout
    assert log.startswith("DEC-0001:")


def test_from_env_requires_registry_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PDI_REGISTRY_PATH", raising=False)

    with pytest.raises(RuntimeError, match="PDI_REGISTRY_PATH"):
        Registry.from_env()


def test_hand_edited_unquoted_dates_are_read_as_text(registry: Registry, make_draft: Draft) -> None:
    registry.record(make_draft())
    path = registry.root / "decisions" / "_ogolne" / "DEC-0001.md"
    path.write_text(path.read_text(encoding="utf-8").replace("'2026-10-22'", "2026-10-22"), encoding="utf-8")

    assert registry.get("DEC-0001")["decided_at"] == "2026-10-22"
    assert [f["id"] for f in registry.find(since="2026-10-01")] == ["DEC-0001"]


def test_failed_commit_keeps_decision_and_warns(
    tmp_path: Path, make_draft: Draft, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "nie-ma"))  # każde polecenie git zawiedzie

    saved = Registry(root).record(make_draft())

    assert saved["id"] == "DEC-0001"
    assert "git" in saved["warning"]
    assert (root / "decisions" / "_ogolne" / "DEC-0001.md").is_file()


def test_decision_is_stored_in_project_directory(registry: Registry, make_draft: Draft) -> None:
    saved = registry.record(make_draft(project="sklep"))

    assert saved["path"] == str(registry.root / "decisions" / "sklep" / "DEC-0001.md")
    assert registry.get("DEC-0001")["project"] == "sklep"


def test_decision_without_project_goes_to_general_directory(registry: Registry, make_draft: Draft) -> None:
    saved = registry.record(make_draft())

    assert saved["path"] == str(registry.root / "decisions" / "_ogolne" / "DEC-0001.md")


def test_ids_are_global_across_projects(registry: Registry, make_draft: Draft) -> None:
    registry.record(make_draft(statement="A.", project="sklep"))
    second = registry.record(make_draft(statement="B.", project="pdi"))
    third = registry.record(make_draft(statement="C."))

    assert (second["id"], third["id"]) == ("DEC-0002", "DEC-0003")


@pytest.mark.parametrize(
    ("given", "stored"),
    [("Sklep Online", "sklep-online"), ("Zamówienia_B2B", "zamowienia-b2b"), ("  pdi  ", "pdi"), ("Łódź", "lodz")],
)
def test_project_name_is_normalized_to_directory_slug(
    registry: Registry, make_draft: Draft, given: str, stored: str
) -> None:
    assert registry.record(make_draft(project=given))["project"] == stored


def test_project_name_that_normalizes_to_nothing_is_rejected(registry: Registry, make_draft: Draft) -> None:
    with pytest.raises(InvalidDecision, match="project"):
        registry.record(make_draft(project="///"))


def test_find_filters_by_project(registry: Registry, make_draft: Draft) -> None:
    registry.record(make_draft(statement="Próg w sklepie.", project="sklep"))
    registry.record(make_draft(statement="Próg w pdi.", project="pdi"))

    found = registry.find("próg", project="sklep")

    assert [(f["id"], f["project"]) for f in found] == [("DEC-0001", "sklep")]


def test_supersede_across_projects_updates_old_file_in_place(registry: Registry, make_draft: Draft) -> None:
    registry.record(make_draft(project="sklep"))

    new = registry.supersede("DEC-0001", make_draft(statement="Nowa.", project="pdi"))

    assert registry.get("DEC-0001")["superseded_by"] == new["id"]
    assert (registry.root / "decisions" / "sklep" / "DEC-0001.md").is_file()
    assert (registry.root / "decisions" / "pdi" / "DEC-0002.md").is_file()


def test_id_without_leading_zeros_finds_same_decision(registry: Registry, make_draft: Draft) -> None:
    registry.record(make_draft())

    assert registry.get("DEC-1")["id"] == "DEC-0001"


def test_project_is_shown_in_readable_body(registry: Registry, make_draft: Draft) -> None:
    saved = registry.record(make_draft(project="sklep"))

    body = Path(saved["path"]).read_text(encoding="utf-8").split("---\n", 2)[2]
    assert "projekt: sklep" in body


def test_manually_moved_file_is_found_by_frontmatter_project(registry: Registry, make_draft: Draft) -> None:
    saved = registry.record(make_draft(project="sklep"))
    moved = registry.root / "decisions" / "inny" / "DEC-0001.md"
    moved.parent.mkdir()
    Path(saved["path"]).rename(moved)

    assert registry.get("DEC-0001")["project"] == "sklep"
    assert [f["id"] for f in registry.find(project="sklep")] == ["DEC-0001"]


def test_rewriting_moved_file_returns_it_to_project_directory_without_copies(
    registry: Registry, make_draft: Draft
) -> None:
    saved = registry.record(make_draft(project="sklep"))
    moved = registry.root / "decisions" / "inny" / "DEC-0001.md"
    moved.parent.mkdir()
    Path(saved["path"]).rename(moved)

    registry.supersede("DEC-0001", make_draft(statement="Nowa.", project="sklep"))

    assert sorted(p.relative_to(registry.root).as_posix() for p in registry.root.rglob("*.md")) == [
        "decisions/sklep/DEC-0001.md",
        "decisions/sklep/DEC-0002.md",
    ]
    assert registry.get("DEC-0001")["status"] == "superseded"


def test_moved_file_return_is_committed_in_git_registry(
    tmp_path: Path, make_draft: Draft, monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(var, "t")
    for var in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(var, "t@example.com")
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    reg = Registry(root)
    reg.record(make_draft(project="sklep"))
    subprocess.run(["git", "-C", str(root), "mv", "decisions/sklep", "decisions/inny"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "przeniesienie ręczne"], check=True)

    saved = reg.supersede("DEC-0001", make_draft(statement="Nowa.", project="sklep"))

    status = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain"], check=True, capture_output=True, text=True
    ).stdout
    assert "warning" not in saved
    assert status == ""
    assert not (root / "decisions" / "inny" / "DEC-0001.md").exists()


def test_every_contract_field_is_written_to_the_file() -> None:
    from pdi import contract
    from pdi.registry import FIELD_ORDER

    assert set(contract.load("decision")["properties"]) <= set(FIELD_ORDER)


def test_autonomy_fields_survive_record_and_get(registry: Registry, make_draft: Draft) -> None:
    registry.record(
        make_draft(
            decision_type="flag.stage_advance",
            draft_edited=True,
            automation={"level": 2, "rule": "kryteria wyjścia", "veto_until": "2026-10-27T10:00:00Z"},
        )
    )

    got = registry.get("DEC-0001")
    assert (got["decision_type"], got["draft_edited"], got["automation"]["level"]) == ("flag.stage_advance", True, 2)


def test_decision_record_fields_survive_record_and_get(registry: Registry, make_draft: Draft) -> None:
    consequences = [
        {"text": "Marża dostawy zostaje dodatnia.", "effect": "good"},
        {"text": "Część klientów porzuci koszyk poniżej progu.", "effect": "bad"},
    ]
    confirmation = {"how": "Raport marży dostawy co miesiąc", "kind": "metric", "ref": "marza_dostawy"}
    registry.record(make_draft(consequences=consequences, confirmation=confirmation))

    got = registry.get("DEC-0001")
    assert (got["consequences"], got["confirmation"]) == (consequences, confirmation)


# --- pomiar szkiców AI (DA2, PRB-21) ---


def test_ai_draft_without_draft_edited_is_refused(registry: Registry, make_draft: Draft) -> None:
    with pytest.raises(InvalidDecision, match="draft_edited"):
        registry.record(make_draft(draft_edited=None))
    with pytest.raises(InvalidDecision, match="draft_edited"):
        registry.supersede("DEC-0001", make_draft(draft_edited=None))
    assert registry.decisions() == []


@pytest.mark.parametrize(
    "fields",
    [
        {"draft_edited": False},
        {"draft_edited": True},
        {"drafted_by": "human"},
        {"draft_edited": None, "automation": {"level": 0, "rule": "zielone CI i zgodny format"}},
    ],
)
def test_measured_human_and_automation_decisions_are_recorded(
    registry: Registry, make_draft: Draft, fields: dict[str, Any]
) -> None:
    assert registry.record(make_draft(**fields))["id"] == "DEC-0001"


# --- D4: wyszukiwarka decyzji całej suity (plan docs/plan-d4-wyszukiwanie-suity.md) ---

TF_ORIGIN = {
    "app": "tf",
    "scope": "dbqm45/sklep",
    "local_id": "D-012",
    "url": "https://github.com/dbqm45/sklep/blob/main/docs/project/decisions.md",
}


@pytest.mark.parametrize(
    ("fields", "query"),
    [
        pytest.param(
            {"evidence": [{"text": "Przewoźnik podnosi cenę paczki o 14%.", "epistemic_status": "observation"}]},
            "przewoźnik",
            id="dowod",
        ),
        pytest.param(
            {"consequences": [{"text": "Koszyki poniżej progu porzucane częściej.", "effect": "bad"}]},
            "porzucane",
            id="skutek",
        ),
        pytest.param({"confirmation": {"how": "Raport marży dostawy co miesiąc"}}, "marży", id="potwierdzenie"),
        pytest.param(
            {"answers": [{"question": "Czy dotyczy kurierów?", "answer": "Tylko paczkomatów."}]},
            "paczkomat",
            id="odpowiedz",
        ),
        pytest.param({"origin": TF_ORIGIN, "source": {"kind": "tf"}}, "D-012", id="local-id"),
    ],
)
def test_find_searches_evidence_consequences_and_origin(
    registry: Registry, make_draft: Draft, fields: dict[str, Any], query: str
) -> None:
    registry.record(make_draft(statement="Inna decyzja.", why="Bez związku."))
    registry.record(make_draft(statement="Próg zostaje.", why="Uzasadnienie.", **fields))

    found = registry.find(query)

    assert [d["statement"] for d in found] == ["Próg zostaje."]


def test_find_filters_by_source_app_and_links_to_the_original(registry: Registry, make_draft: Draft) -> None:
    registry.record(make_draft(statement="Z pdi."))
    registry.record(make_draft(statement="Z tf.", origin=TF_ORIGIN, source={"kind": "tf"}))
    registry.record(
        make_draft(
            statement="Z ci sprzed 0.16.", source={"kind": "ci_for_sdlc", "url": "https://ci.example.com/items/PAY-12"}
        )
    )

    by_app = {
        app: [d["statement"] for d in registry.find(app=app)] for app in ("pdi", "tf", "ci_for_sdlc", "shipscope")
    }

    assert by_app == {"pdi": ["Z pdi."], "tf": ["Z tf."], "ci_for_sdlc": ["Z ci sprzed 0.16."], "shipscope": []}
    tf = registry.find(app="tf")[0]
    assert (tf["app"], tf["link"]) == ("tf", TF_ORIGIN["url"])
    assert tf["origin"] == {"app": "tf", "scope": "dbqm45/sklep", "local_id": "D-012"}
    ci = registry.find(app="ci_for_sdlc")[0]
    assert (ci["app"], ci["link"]) == ("ci_for_sdlc", "https://ci.example.com/items/PAY-12")
    own = registry.find(app="pdi")[0]
    assert own["app"] == "pdi" and "link" not in own and "origin" not in own


def test_suite_apps_are_the_event_sources_of_the_contract() -> None:
    from pdi import contract, incidents
    from pdi.registry import SUITE_APPS

    # Monitoring organizacji (incydenty, kontrakt 0.41.0) wysyła zdarzenia, ale nie jest aplikacją suity.
    sources = contract.load("event")["properties"]["source"]["enum"]
    assert [*SUITE_APPS, incidents.SENDER] == sources
