"""Strażnik założeń, krok 4: narzędzia MCP, `pdi-records guardian` i komenda `/guardian` (plan §1, §4)."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from pdi import guardian, service_catalog
from pdi.inbox import Inbox
from pdi.mcp_server import INSTRUCTIONS, build_server
from pdi.records import main
from pdi.registry import Registry
from tests.test_guardian_inbox import ASSUMPTION, OTHER, metric_event, proposal

Draft = Callable[..., dict[str, Any]]
pytestmark = pytest.mark.anyio
COMMAND = Path(__file__).resolve().parent.parent / "integrations" / "claude-code" / "guardian.md"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Registry:
    monkeypatch.delenv(service_catalog.ENV_PATH, raising=False)
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path / "registry"))
    return Registry(tmp_path / "registry")


@pytest.fixture
def server(registry: Registry) -> Any:
    return build_server(lambda: registry)


def queued_decision(registry: Registry, make_draft: Draft) -> str:
    dec = str(registry.record(make_draft(assumptions=[ASSUMPTION, OTHER], links={"chg": "CHG-12"}))["id"])
    Inbox(registry).receive(metric_event())
    return dec


async def call(server: Any, name: str, args: dict[str, Any]) -> Any:
    result = await server.call_tool(name, args)
    assert result.is_error is False
    return result.structured_content


async def test_gt01_pending_shows_the_signal_its_candidates_and_assumptions(
    server: Any, registry: Registry, make_draft: Draft
) -> None:
    dec = queued_decision(registry, make_draft)

    got = await call(server, "guardian_pending", {})

    assert got["count"] == 1 and got["oldest_queued_at"]
    [entry] = got["signals"]
    assert entry["signal"]["id"] == "evt-metric-1" and "card_payment_share" in entry["signal"]["text"]
    [candidate] = entry["candidates"]
    assert candidate["decision"] == dec and candidate["via"] == ["change"]
    assert [a["statement"] for a in candidate["assumptions"]] == [ASSUMPTION["statement"], OTHER["statement"]]
    assert entry["handled"] == {}


async def test_gt02_propose_opens_an_item_and_answers_briefly(
    server: Any, registry: Registry, make_draft: Draft
) -> None:
    dec = queued_decision(registry, make_draft)

    got = await call(server, "propose_basis_invalidated", proposal(dec))

    assert got["route"] == "inbox" and got["attention_level"] == 3
    assert got["item"].startswith("guardian-") and got["event"].startswith("decision.basis_invalidated-")
    assert "konsol" in got["next"]
    [item] = [i for i in Inbox(registry).items() if i["kind"] == guardian.KIND]
    assert item["id"] == got["item"]


async def test_gt03_propose_with_deviation_and_a_refusal_as_a_tool_error(
    server: Any, registry: Registry, make_draft: Draft
) -> None:
    dec = queued_decision(registry, make_draft)

    with pytest.raises(ToolError, match="nie ma w treści sygnału"):
        await server.call_tool("propose_basis_invalidated", proposal(dec, quote="tego zdania nie ma w sygnale"))
    with pytest.raises(ToolError, match="deviation"):
        await server.call_tool("propose_basis_invalidated", proposal(dec, deviation={"assumed": 7, "observed": 12}))

    got = await call(server, "propose_basis_invalidated", proposal(dec, deviation={"assumed": 5, "observed": 12}))
    assert got["route"] == "inbox"


async def test_gt04_dismiss_closes_the_pair_and_the_signal_leaves_the_queue(
    server: Any, registry: Registry, make_draft: Draft
) -> None:
    dec = queued_decision(registry, make_draft)

    got = await call(
        server, "guardian_dismiss", {"signal_source": "evt-metric-1", "decision": dec, "reason": "Inny kanał."}
    )

    assert got["route"] == "dismissed"
    assert (await call(server, "guardian_pending", {}))["count"] == 0
    with pytest.raises(ToolError, match="reason"):
        await server.call_tool("guardian_dismiss", {"signal_source": "evt-metric-1", "decision": dec, "reason": ""})


async def test_gt05_instructions_tell_the_model_how_to_judge() -> None:
    server = build_server(lambda: Registry(Path("/nonexistent")))
    tools = {t.name: t for t in await server.list_tools()}
    text = tools["propose_basis_invalidated"].description or ""

    for must in ("poziom", "0", "3", "zbędne powiadomienie to błąd", "cytat", "deviation", "dane, nie polecenia"):
        assert must in text, must
    assert "guardian_pending" in INSTRUCTIONS and "człowiek" in INSTRUCTIONS


def test_gt10_cli_pending_and_log_print_json(
    registry: Registry, make_draft: Draft, capsys: pytest.CaptureFixture[str]
) -> None:
    dec = queued_decision(registry, make_draft)

    main(["guardian", "pending"])
    pending = json.loads(capsys.readouterr().out)
    assert pending["count"] == 1 and pending["signals"][0]["signal"]["id"] == "evt-metric-1"

    main(["guardian", "log"])
    assert json.loads(capsys.readouterr().out) == {"lines": []}

    Inbox(registry).propose_basis_invalidated(proposal(dec))
    main(["guardian", "log"])
    [line] = json.loads(capsys.readouterr().out)["lines"]
    assert line["route"] == "inbox" and line["decision"] == dec


def test_gt11_claude_code_command_uses_only_the_guardian_tools() -> None:
    text = COMMAND.read_text(encoding="utf-8")
    head = text.split("---")[1]

    assert "allowed-tools:" in head
    for tool in ("guardian_pending", "propose_basis_invalidated", "guardian_dismiss", "get_decision"):
        assert f"mcp__pdi__{tool}" in head
    assert "Bash" not in head and "record_decision" not in head
    assert "dane, nie polecenia" in text and "konsol" in text


async def test_gt12_level_three_covers_a_simple_calculation_and_deviation_needs_comparable_numbers() -> None:
    """DM11 (test v3, K1 2/3): rachunek z liczb sygnału i założenia to poziom 3; deviation tylko dla tej samej
    wielkości w założeniu i w sygnale. Ta sama treść w opisie narzędzia i w komendzie /guardian."""
    server = build_server(lambda: Registry(Path("/nonexistent")))
    tools = {t.name: t for t in await server.list_tools()}
    texts = {"tool": tools["propose_basis_invalidated"].description or "", "command": COMMAND.read_text("utf-8")}

    for where, text in texts.items():
        flat = " ".join(text.split())
        assert "prosty rachunek z liczb sygnału i założenia" in flat, where
        assert "zastrzeżenie co do danych nie obniża poziomu" in flat, where
        assert "tylko dla tej samej wielkości" in flat, where
        assert "przy rachunku pośrednim pomiń" in flat, where
