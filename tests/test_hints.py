"""P2 (docs/plan-przegladanie-decyzji.md): podpowiedzi decyzji do tekstu prośby — zapadłe i w trakcie, z ruchem.

DP7: najwyżej 3 pozycje, cisza, gdy nic nie pasuje dość mocno; dopasowanie deterministyczne, bez modelu.
DP8: tekst prośby nie jest nigdzie zapisywany; w logu tylko liczby i ID.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from pdi import hints
from pdi.drafts import DecisionDrafts
from pdi.registry import Registry

Draft = Callable[..., dict[str, Any]]

QUEUE = "Kolejka zadań w Postgresie (SKIP LOCKED) zamiast Redisa."
QUEUE_WHY = "Jedna baza mniej do utrzymania; obciążenie workerów jest małe."


def inbox_item(registry: Registry, item_id: str, summary: str, *, status: str = "open", kind: str = "gate") -> None:
    folder = registry.root / "inbox"
    folder.mkdir(parents=True, exist_ok=True)
    item = {"id": item_id, "kind": kind, "status": status, "summary": summary, "received_at": "2026-10-22T08:00:00Z"}
    (folder / f"{item_id}.yaml").write_text(yaml.safe_dump(item, allow_unicode=True), encoding="utf-8")


def test_h01_nothing_related_is_silence(registry: Registry, make_draft: Draft) -> None:
    registry.record(make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical"))

    found = hints.decision_hints(registry, "Popraw literówkę w stopce strony głównej")

    assert {k: found[k] for k in ("hints", "count", "text")} == {"hints": [], "count": 0, "text": ""}


def test_h02_a_decision_in_the_area_is_shown_with_the_words_that_matched(registry: Registry, make_draft: Draft) -> None:
    saved = registry.record(make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical"))

    found = hints.decision_hints(registry, "Dodajmy Redis jako kolejkę dla workerów, żeby przyspieszyć zadania")

    [hint] = found["hints"]
    assert hint["state"] == "decided" and hint["ref"] == saved["id"] and hint["action"] == "review"
    assert {"redis", "kolej"} <= set(hint["matched"])
    assert saved["id"] in found["text"] and "zapadła" in found["text"]


def test_h03_one_shared_word_is_not_enough(registry: Registry, make_draft: Draft) -> None:
    registry.record(make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical"))

    assert hints.decision_hints(registry, "Napisz testy dla workerów raportu")["hints"] == []


def test_h04_a_superseded_decision_points_to_the_one_in_force(registry: Registry, make_draft: Draft) -> None:
    old = registry.record(make_draft(statement="Kolejka zadań w Redisie.", why="Szybki start.", kind="technical"))
    new = registry.supersede(old["id"], make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical"))

    found = hints.decision_hints(registry, "Czy kolejka zadań ma być w Redisie?")

    [hint] = found["hints"]
    assert hint["ref"] == new["id"] and hint["replaces"] == old["id"]


def test_h05_a_draft_waiting_for_approval_is_in_progress(registry: Registry, make_draft: Draft) -> None:
    drafts = DecisionDrafts(registry)
    pending = drafts.present(make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical"))
    rejected = drafts.present(make_draft(statement="Kolejka zadań w Kafce.", why="Skala.", kind="technical"))
    drafts.reject(rejected["id"], rejected["sha256"], by={"name": "Ola"}, reason="za duże")

    found = hints.decision_hints(registry, "Gdzie trzymamy kolejkę zadań — Redis czy Postgres?")

    assert [(h["ref"], h["state"], h["action"]) for h in found["hints"]] == [(pending["id"], "in_progress", "add")]
    assert "w trakcie" in found["text"]


def test_h06_an_open_inbox_item_is_in_progress_and_a_closed_one_is_not(registry: Registry) -> None:
    inbox_item(registry, "evt-1", "Bramka B2 dla CHG-7: kolejka zadań w Postgresie, decyduje Ola")
    inbox_item(registry, "evt-2", "Bramka B1 dla CHG-6: kolejka zadań w Postgresie", status="closed")

    found = hints.decision_hints(registry, "Zmieńmy kolejkę zadań na Postgres")

    assert [(h["ref"], h["state"], h["kind"]) for h in found["hints"]] == [("evt-1", "in_progress", "gate")]


def test_h07_at_most_three_and_the_best_first(registry: Registry, make_draft: Draft) -> None:
    for n in range(5):
        registry.record(make_draft(statement=f"Kolejka zadań numer {n} w Postgresie.", why="Prosto.", kind="technical"))
    best = registry.record(make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical"))

    found = hints.decision_hints(registry, "kolejka zadań Postgres Redis workerów")

    assert found["count"] == 3 and len(found["hints"]) == 3
    assert found["hints"][0]["ref"] == best["id"]


def test_h08_the_files_being_changed_are_enough(registry: Registry, make_draft: Draft) -> None:
    saved = registry.record(
        make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical", applies_to={"paths": ["src/jobs/**"]})
    )

    found = hints.decision_hints(registry, "popraw to", paths=["src/jobs/worker.py"])

    assert [h["ref"] for h in found["hints"]] == [saved["id"]]
    assert found["hints"][0]["matched"] == ["src/jobs/worker.py"]


def test_h09_another_project_is_left_out_general_decisions_stay(registry: Registry, make_draft: Draft) -> None:
    mine = registry.record(make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical", project="sklep"))
    registry.record(make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical", project="blog"))
    general = registry.record(
        make_draft(statement="Kolejki zadań tylko w Postgresie.", why="Standard.", kind="process")
    )

    found = hints.decision_hints(registry, "kolejka zadań w Redisie czy Postgresie?", project="sklep")

    assert {h["ref"] for h in found["hints"]} == {mine["id"], general["id"]}


def test_h10_the_log_keeps_counts_and_ids_never_the_text(registry: Registry, make_draft: Draft) -> None:
    saved = registry.record(make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical"))
    prompt = "Dodajmy Redis jako kolejkę zadań — tajny-projekt-xyz"

    hints.decision_hints(registry, prompt, source="hook")
    hints.decision_hints(registry, "nic wspólnego", source="mcp")

    lines = [json.loads(x) for x in (registry.root / "hints" / "shown.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(e["source"], e["refs"], e["count"]) for e in lines] == [("hook", [saved["id"]], 1), ("mcp", [], 0)]
    assert "tajny" not in (registry.root / "hints" / "shown.jsonl").read_text(encoding="utf-8")


def test_h11_links_to_the_console_when_its_address_is_known(
    registry: Registry, make_draft: Draft, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved = registry.record(make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical"))
    monkeypatch.setenv("PDI_CONSOLE_URL", "https://decision.example.com/")

    found = hints.decision_hints(registry, "Redis jako kolejka zadań?")
    [hint] = found["hints"]

    # przez konsolę, która zapisze kliknięcie (DP7) i przekieruje na stronę decyzji
    assert hint["url"] == f"https://decision.example.com/hints/{found['shown']}/{saved['id']}"
    assert hints.target(saved["id"]) == f"/decisions/{saved['id']}"


def test_h12_an_empty_or_huge_prompt_is_handled(registry: Registry, make_draft: Draft) -> None:
    registry.record(make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical"))

    assert hints.decision_hints(registry, "")["hints"] == []
    big = "kolejka zadań Redis " + "słowo " * 50_000
    assert len(hints.decision_hints(registry, big)["hints"]) == 1


def test_h13_no_registry_yet_is_silence(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "pusty")

    assert hints.decision_hints(registry, "kolejka zadań Redis")["count"] == 0


def test_h14_pdi_records_hints_reads_the_prompt_from_stdin(
    registry: Registry, make_draft: Draft, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """DP8: tekst prośby przez stdin, nie w argumentach (te widać na liście procesów); JSON jak pdi.hints."""
    import io

    from pdi.records import main

    saved = registry.record(
        make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical", applies_to={"paths": ["src/jobs/**"]})
    )
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(registry.root))
    monkeypatch.setattr("sys.stdin", io.StringIO("Dodajmy Redis jako kolejkę zadań"))

    main(["hints", "--source", "hook", "--path", "src/jobs/a.py"])

    answer = json.loads(capsys.readouterr().out)
    assert [h["ref"] for h in answer["hints"]] == [saved["id"]] and answer["text"].startswith("pdi")
    assert '"source": "hook"' in (registry.root / "hints" / "shown.jsonl").read_text(encoding="utf-8")
    assert answer["hints"][0]["signals"] == ["words", "files"]

    main(["hints", "--measures"])
    measures = json.loads(capsys.readouterr().out)
    assert (measures["requests"], measures["shown"], measures["by_signal"]["files"]["shown"]) == (1, 1, 1)


def test_h15_the_calling_model_bridges_synonyms_and_languages(registry: Registry, make_draft: Draft) -> None:
    """Słowa nie łapią parafraz ani innego języka; w MCP model dopisuje do text synonimy po polsku i angielsku."""
    saved = registry.record(make_draft(statement="Background jobs run on a Postgres queue.", why="One database less."))

    assert hints.decision_hints(registry, "Przenieśmy zadania w tle do bazy")["count"] == 0
    widened = "Przenieśmy zadania w tle do bazy. Sedno: kolejka zadań w tle, background jobs queue, Postgres"
    assert [h["ref"] for h in hints.decision_hints(registry, widened)["hints"]] == [saved["id"]]


def test_h13_clicks_and_irrelevant_marks_count_only_for_what_was_shown(registry: Registry, make_draft: Draft) -> None:
    """DP7, P2b: pokazane / kliknięte / nietrafne, według sygnału; bez tekstu prośby w logach."""
    saved = registry.record(make_draft(statement=QUEUE, why=QUEUE_WHY, kind="technical"))
    other = registry.record(make_draft(statement="Próg darmowej dostawy 199 zł.", why="Marża."))
    first = hints.decision_hints(registry, "Redis jako kolejka zadań?", source="hook")
    second = hints.decision_hints(registry, "Kolejka zadań w Redisie, tajny plan", source="mcp")
    hints.decision_hints(registry, "literówka w stopce")

    assert hints.feedback(registry, first["shown"], saved["id"], "click")
    assert hints.feedback(registry, first["shown"], saved["id"], "click")  # drugi raz: to samo kliknięcie
    assert hints.feedback(registry, second["shown"], saved["id"], "irrelevant")
    assert not hints.feedback(registry, first["shown"], other["id"], "click"), "not shown there"
    assert not hints.feedback(registry, "hs-000000000000", saved["id"], "click")
    assert not hints.feedback(registry, "../../etc", saved["id"], "click")
    assert not hints.feedback(registry, first["shown"], saved["id"], "like")

    m = hints.metrics(registry)
    assert (m["requests"], m["silent"], m["shown"], m["clicked"], m["irrelevant"]) == (3, 1, 2, 1, 1)
    assert m["by_signal"] == {"words": {"shown": 2, "clicked": 1, "irrelevant": 1}}
    logs = "".join(p.read_text(encoding="utf-8") for p in (registry.root / "hints").iterdir())
    assert "tajny" not in logs and "Redis" not in logs
