"""`pdi-records inbox`: skrzynka dla sesji lokalnej tf (L3 + L10)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from pdi import operating_model, records, session_inbox
from pdi.inbox import Inbox
from pdi.registry import Registry
from tests.test_console_suite import _write_inbox_gate
from tests.test_operating_model import ADM, BEFORE_DEADLINE, OLA, Clock, draft, write_model


@pytest.fixture
def clock() -> Clock:
    return Clock(BEFORE_DEADLINE)


@pytest.fixture
def registry(tmp_path: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch) -> Registry:
    monkeypatch.delenv(operating_model.ENV_PATH, raising=False)
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path / "registry"))
    r = Registry(tmp_path / "registry", clock=clock)
    r.root.mkdir(parents=True, exist_ok=True)
    return r


ANSWERS = [{"question": "Czy B2 obejmuje API?", "answer": "Tak, tylko publiczne."}]


def run(registry: Registry, since: str | None = None, *changes: str) -> dict[str, Any]:
    return session_inbox.read(registry, since, changes=changes)


def test_si01_a_waiting_item_says_its_stage_deadline_and_who_decides(registry: Registry) -> None:
    _write_inbox_gate(registry)
    answer = run(registry)
    assert answer["now"] == answer["next"] == "2026-11-09T12:00:00Z"
    assert answer["decided"] == [] and answer["truncated"] is False
    (item,) = answer["waiting"]
    assert item == {"item": "evt-1", "kind": "gate", "change": "CHG-1", "gate": "B2",
                    "summary": "Prośba o bramkę B2", "received_at": "2026-11-06T10:00:00Z", "stage": "reminder",
                    "due_at": "2026-11-10T10:00:00Z", "decides": []}  # fmt: skip
    write_model(registry, {"decider": OLA, "deputy": ADM})
    assert run(registry)["waiting"][0]["decides"] == ["Ola Test"]
    assert run(registry, None, "CHG-9")["waiting"] == []


def test_si02_a_decision_comes_back_in_the_shape_tf_imports_and_only_once_per_cursor(
    registry: Registry, clock: Clock
) -> None:
    item = _write_inbox_gate(registry)
    (registry.root / "inbox" / "evt-1.yaml").write_text(
        json.dumps({**item, "questions": [ANSWERS[0]["question"]]}), encoding="utf-8"
    )
    before = run(registry)
    Inbox(registry).decide("evt-1", {**draft(), "answers": ANSWERS}, outcome="changes_requested")
    answer = run(registry, before["next"])
    assert answer["waiting"] == []
    (entry,) = answer["decided"]
    assert (entry["item"], entry["change"], entry["gate"], entry["outcome"]) == (
        "evt-1", "CHG-1", "B2", "changes_requested")  # fmt: skip
    decision = entry["decision"]
    assert decision["id"].startswith("DEC-") and decision["statement"] == "Poprawki przed B2."
    assert (decision["decided_at"], decision["decided_by"], decision["kind"]) == ("2026-11-09", "Ola Test", "gate")
    assert (decision["source_kind"], decision["drafted_by"], decision["answers"]) == ("console", "human", ANSWERS)
    assert set(decision) <= {"id", "statement", "why", "decided_at", "decided_by", "kind", "source_kind",
                             "drafted_by", "answers", "authority", "decision_type", "automation"}  # fmt: skip
    clock.at = clock.at.replace(hour=13)
    assert run(registry, "2026-11-09T12:30:00Z")["decided"] == []


def test_si03_the_command_bad_arguments_and_the_limit(registry: Registry, capsys: pytest.CaptureFixture[str]) -> None:
    _write_inbox_gate(registry)
    records.main(["inbox", "--change", "CHG-1"])
    assert [w["item"] for w in json.loads(capsys.readouterr().out)["waiting"]] == ["evt-1"]
    with pytest.raises(SystemExit) as e:
        records.main(["inbox", "--since", "wczoraj"])
    assert e.value.code == 2
    with pytest.raises(ValueError, match="limit"):
        session_inbox.read(registry, limit=0)
    second = {**json.loads((registry.root / "inbox" / "evt-1.yaml").read_text(encoding="utf-8")), "id": "evt-2"}
    (registry.root / "inbox" / "evt-2.yaml").write_text(json.dumps(second), encoding="utf-8")
    Inbox(registry).decide("evt-1", draft(), outcome="approved")
    Inbox(registry).decide("evt-2", draft(), outcome="approved")
    answer = session_inbox.read(registry, limit=1)
    assert answer["truncated"] is True and [d["item"] for d in answer["decided"]] == ["evt-1"]
    assert answer["next"] == answer["decided"][0]["decided_at"], "the next read starts at the last one returned"
    assert [d["item"] for d in session_inbox.read(registry, answer["next"])["decided"]] == ["evt-1", "evt-2"]
