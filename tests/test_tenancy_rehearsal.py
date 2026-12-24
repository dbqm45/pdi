"""Skrypt próby wielodostępności (tools/tenancy_rehearsal.py, krok 7): działa na danych przykładowych i nie zmienia
wejścia. Właściciel uruchamia go potem na kopii z produkcji (docs/plan-wielodostepnosc.md)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from pdi.registry import Registry
from tests.conftest import draft
from tests.test_inbox import gate_event
from tests.test_incidents import opened

TOOL = Path(__file__).parents[1] / "tools" / "tenancy_rehearsal.py"


def test_tr01_the_rehearsal_passes_and_leaves_the_copy_untouched(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from pdi.inbox import Inbox

    registry = Registry(tmp_path / "copy" / "registry")
    registry.record(draft())
    Inbox(registry).receive(gate_event())
    Inbox(registry).receive(opened())
    files = sorted(p.relative_to(registry.root) for p in registry.root.rglob("*") if p.is_file())
    spec = importlib.util.spec_from_file_location("tenancy_rehearsal", TOOL)
    assert spec is not None and spec.loader is not None
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    monkeypatch.delenv("PDI_CONNECTIONS_KEY", raising=False)

    code = tool.main(["--registry", str(registry.root), "--organization", "acme"])

    report = json.loads(capsys.readouterr().out)
    assert code == 0, report["problems"]
    assert report["started"] == {"receiver": True, "mcp": True, "console": True}
    assert report["second"] == {"event": 202, "wrong_organization": 403, "decisions": 1}
    assert report["new_before"]["decisions"] == 1 and report["new_before"] == report["new_after"]
    assert sorted(p.relative_to(registry.root) for p in registry.root.rglob("*") if p.is_file()) == files
