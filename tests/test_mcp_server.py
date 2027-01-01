import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.server.mcpserver.exceptions import ToolError

from pdi.drafts import DecisionDrafts
from pdi.inbox import Inbox
from pdi.incidents import IncidentStore
from pdi.mcp_server import INSTRUCTIONS, build_server
from pdi.problems import ProblemStore
from pdi.registry import Registry
from pdi.run_review import RunReviewStore
from tests.conftest import draft
from tests.drafting import record_via_draft
from tests.test_inbox import gate_event, metric_event, released_event, stage_event

Draft = Callable[..., dict[str, Any]]
pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def server(registry: Registry):  # type: ignore[no-untyped-def]
    return build_server(lambda: registry)


async def call(server: Any, name: str, args: dict[str, Any]) -> Any:
    result = await server.call_tool(name, args)
    assert result.is_error is False
    return result.structured_content


async def test_exposes_task_oriented_tools(server: Any) -> None:
    tools = {t.name: t for t in await server.list_tools()}

    assert set(tools) == {
        "present_decision_draft",
        "decision_hints",
        "record_decision",
        "flag_contradiction",
        "decisions_without_topics",
        "propose_topics",
        "find_decisions",
        "get_decision",
        "list_inbox",
        "list_changes",
        "get_change",
        "retry_dispatch",
        "open_due_impact_reviews",
        "check_deadlines",
        "get_trace",
        "incidents",
        "run_review",
        "open_incident",
        "get_shipscope_connection",
        "record_problem",
        "record_problem_from_conversation",
        "list_problems",
        "get_problem",
        "retry_problem_notifications",
        "clarify_problem",
        "update_problem",
        "find_similar_problems",
        "autonomy_report",
        "propose_autonomy_changes",
        "add_option_effects",
        "discussion_agenda",
        "daily_digest",
        "forecast_change",
        "forecast_report",
        "propose_decisions_from_conversation",
        "list_decision_changes",
        "flow_delays",
        "flow_quality",
        "process_report",
        "risk_outcomes_report",
        "gate_policy_report",
        "propose_gate_policy_activations",
        "propose_gate_policy_resume",
        "propose_process_changes",
        "value_report",
        "propose_value_baseline",
        "change_context",
        "stale_problems",
        "guardian_pending",
        "propose_basis_invalidated",
        "guardian_dismiss",
        # Karta MCP App (mcp_app.py): tylko dla karty; klient bez MCP Apps ich nie dostaje (test_mcp_app.py).
        "approve_decision_draft",
        "reject_decision_draft",
    }
    assert tools["guardian_pending"].annotations.read_only_hint is True
    assert tools["propose_basis_invalidated"].annotations.read_only_hint is False
    assert tools["guardian_dismiss"].annotations.read_only_hint is False
    assert tools["list_decision_changes"].annotations.read_only_hint is True
    assert tools["flow_delays"].annotations.read_only_hint is True
    assert tools["flow_quality"].annotations.read_only_hint is True
    assert tools["process_report"].annotations.read_only_hint is True
    assert tools["risk_outcomes_report"].annotations.read_only_hint is True
    assert tools["gate_policy_report"].annotations.read_only_hint is True
    assert tools["propose_gate_policy_activations"].annotations.read_only_hint is False
    assert tools["propose_gate_policy_resume"].annotations.read_only_hint is False
    assert tools["propose_process_changes"].annotations.read_only_hint is False
    assert tools["value_report"].annotations.read_only_hint is True
    assert tools["propose_value_baseline"].annotations.read_only_hint is False
    assert tools["propose_decisions_from_conversation"].annotations.read_only_hint is False
    assert tools["record_problem_from_conversation"].annotations.read_only_hint is False
    assert tools["forecast_report"].annotations.read_only_hint is True
    assert tools["forecast_change"].annotations.read_only_hint is False
    assert tools["autonomy_report"].annotations.read_only_hint is True
    assert tools["propose_autonomy_changes"].annotations.read_only_hint is False
    assert tools["find_similar_problems"].annotations.read_only_hint is True
    assert tools["list_problems"].annotations.read_only_hint is True
    assert tools["get_trace"].annotations.read_only_hint is True
    assert tools["get_shipscope_connection"].annotations.read_only_hint is True
    assert tools["open_due_impact_reviews"].annotations.read_only_hint is False
    assert tools["list_changes"].annotations.read_only_hint is True
    assert tools["retry_dispatch"].annotations.read_only_hint is False
    assert tools["list_inbox"].annotations.read_only_hint is True
    assert tools["find_decisions"].annotations.read_only_hint is True
    assert tools["record_decision"].annotations.read_only_hint is False
    assert set(tools["record_decision"].input_schema["properties"]) == {"draft_id", "sha256"}
    assert tools["present_decision_draft"].annotations.read_only_hint is False
    record_params = tools["present_decision_draft"].input_schema["properties"]
    assert {"statement", "why", "kind", "source", "drafted_by", "assumptions", "project"} <= set(record_params)
    assert {"decision_type", "draft_edited", "supersedes"} <= set(record_params)
    assert {"consequences", "confirmation"} <= set(tools["present_decision_draft"].input_schema["properties"])
    assert {"project", "app"} <= set(tools["find_decisions"].input_schema["properties"])


async def test_record_then_find_and_get(server: Any, registry: Registry, make_draft: Draft) -> None:
    saved = await record_via_draft(server, registry, make_draft())

    found = await call(server, "find_decisions", {"query": "próg dostawy"})
    got = await call(server, "get_decision", {"decision_id": saved["id"]})

    assert saved["id"] == "DEC-0001"
    assert [d["id"] for d in found["decisions"]] == ["DEC-0001"]
    assert got["why"] == make_draft()["why"]


async def test_supersede_through_a_draft(server: Any, registry: Registry, make_draft: Draft) -> None:
    await record_via_draft(server, registry, make_draft())

    new = await record_via_draft(
        server, registry, {"supersedes": "DEC-0001", **make_draft(statement="Próg obniżamy do 149 zł.")}
    )

    assert new["supersedes"] == "DEC-0001"


async def test_the_model_cannot_record_without_the_human(
    server: Any, registry: Registry, make_draft: Draft, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Zapis tylko po zatwierdzeniu w konsoli: szkic czeka, a odrzucenie wraca z powodem."""
    monkeypatch.setenv("PDI_CONSOLE_URL", "http://127.0.0.1:8788/")
    shown = await call(server, "present_decision_draft", make_draft())
    assert shown["approve_url"] == f"http://127.0.0.1:8788/drafts/{shown['draft_id']}"
    assert "?t=" not in shown["approve_url"]
    with pytest.raises(ToolError, match="czeka na zatwierdzenie"):
        await server.call_tool("record_decision", {"draft_id": shown["draft_id"], "sha256": shown["sha256"]})
    DecisionDrafts(registry).reject(shown["draft_id"], shown["sha256"], by={"name": "Ola"}, reason="Za ogólne.")
    with pytest.raises(ToolError, match="Za ogólne"):
        await server.call_tool("record_decision", {"draft_id": shown["draft_id"], "sha256": shown["sha256"]})
    assert registry.decisions() == []


async def test_contract_violation_returns_fix_hint(server: Any, make_draft: Draft) -> None:
    with pytest.raises(ToolError, match="success_metric"):
        await server.call_tool("present_decision_draft", make_draft(success_metric={"metric": "marża"}))


async def test_unknown_id_returns_hint(server: Any) -> None:
    with pytest.raises(ToolError, match="find_decisions"):
        await server.call_tool("get_decision", {"decision_id": "DEC-0404"})


async def test_missing_registry_path_returns_setup_hint(monkeypatch: pytest.MonkeyPatch, make_draft: Draft) -> None:
    monkeypatch.delenv("PDI_REGISTRY_PATH", raising=False)
    server = build_server()

    with pytest.raises(ToolError, match="PDI_REGISTRY_PATH"):
        await server.call_tool("present_decision_draft", make_draft())


async def test_stdio_end_to_end(tmp_path: Path, make_draft: Draft) -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "pdi.mcp_server"],
        env={**os.environ, "PDI_REGISTRY_PATH": str(tmp_path / "rejestr")},
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        listed = await session.list_tools()
        shown = json.loads((await session.call_tool("present_decision_draft", make_draft())).content[0].text)
        DecisionDrafts(Registry(tmp_path / "rejestr")).approve(shown["draft_id"], shown["sha256"], by={"name": "Ola"})
        result = await session.call_tool("record_decision", {"draft_id": shown["draft_id"], "sha256": shown["sha256"]})

    assert len(listed.tools) == 51
    assert json.loads(result.content[0].text)["id"] == "DEC-0001"
    assert (tmp_path / "rejestr" / "decisions" / "_ogolne" / "DEC-0001.md").is_file()


def decide(registry: Registry, args: dict[str, Any]) -> dict[str, Any]:
    """Decyzja o pozycji skrzynki tak, jak robi ją przycisk w konsoli (agent nie decyduje przez MCP)."""
    args = dict(args)
    item_id, outcome = args.pop("item_id"), args.pop("outcome", None)
    return Inbox(registry).decide(item_id, args, outcome=outcome)


async def test_agent_cannot_decide_inbox_items_triage_or_stale_problems(server: Any) -> None:
    """docs/plan-decyzje-tylko-przyciskiem.md: decyzje o pozycjach skrzynki i zgłoszeniach tylko przyciskiem."""
    names = {t.name for t in await server.list_tools()}
    assert not {"decide_inbox_item", "triage_problem", "review_stale_problem"} & names
    assert "konsol" in server.instructions and "decide_inbox_item" not in server.instructions


async def test_inbox_list_and_decide_through_tools(server: Any, registry: Registry, make_draft: Draft) -> None:
    Inbox(registry).receive(stage_event())

    listed = await call(server, "list_inbox", {})
    decided = decide(registry, {"item_id": "evt-stage-1", "outcome": "approved", **make_draft()})

    assert [i["id"] for i in listed["items"]] == ["evt-stage-1"]
    assert decided["decision"]["kind"] == "gate"
    assert decided["decision"]["links"] == {"chg": "CHG-12"}
    assert (await call(server, "list_inbox", {}))["items"] == []


async def test_decide_inbox_item_takes_answers_to_gate_questions(
    server: Any, registry: Registry, make_draft: Draft
) -> None:
    Inbox(registry).receive(gate_event(questions=["Czy build.json zostaje w repo?"]))
    answers = [{"question": "Czy build.json zostaje w repo?", "answer": "Nie."}]

    decided = decide(
        registry,
        {"item_id": "evt-gate-1", "outcome": "approved", "answers": answers, **make_draft()},
    )

    assert decided["decision"]["answers"] == answers


async def test_changes_through_tools(
    server: Any, registry: Registry, make_draft: Draft, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PDI_DISPATCH_REPO", raising=False)
    Inbox(registry).receive(gate_event())
    decide(registry, {"item_id": "evt-gate-1", "outcome": "approved", **make_draft()})

    listed = await call(server, "list_changes", {})
    got = await call(server, "get_change", {"change": "CHG-12"})

    assert [c["change"] for c in listed["changes"]] == ["CHG-12"]
    assert got["approved"] == {"B1": "DEC-0001"}
    assert got["dispatch"]["status"] == "skipped"
    retried = await call(server, "retry_dispatch", {"change": "CHG-12"})
    assert retried["dispatch"]["status"] == "skipped"


async def test_impact_review_through_tools(
    server: Any, registry: Registry, make_draft: Draft, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PDI_SHIPSCOPE_URL", raising=False)
    Inbox(registry).receive(released_event())

    early = await call(server, "open_due_impact_reviews", {"today": "2026-11-21"})
    opened = await call(server, "open_due_impact_reviews", {"today": "2026-11-22"})
    decided = decide(registry, {"item_id": "impact-CHG-12-R1", "outcome": "not_met", **make_draft()})

    assert early == {"opened": []}
    assert [i["id"] for i in opened["opened"]] == ["impact-CHG-12-R1"]
    assert "impact:not_met" in decided["decision"]["tags"]
    with pytest.raises(ToolError, match="RRRR-MM-DD"):
        await server.call_tool("open_due_impact_reviews", {"today": "jutro"})


async def test_trace_through_tool(server: Any, registry: Registry, make_draft: Draft) -> None:
    registry.record(make_draft(kind="intent", links={"chg": "CHG-12", "prb": "PRB-3"}))

    graph = await call(server, "get_trace", {"change": "CHG-12", "live": False})

    assert {n["id"] for n in graph["nodes"]} == {"CHG-12", "PRB-3", "DEC-0001"}
    assert graph["mermaid"].startswith("flowchart LR")
    with pytest.raises(ToolError, match="list_changes"):
        await server.call_tool("get_trace", {"change": "CHG-404", "live": False})


async def test_problem_triage_through_tool(server: Any, registry: Registry, make_draft: Draft) -> None:
    Inbox(registry).receive(metric_event())

    args = {"item_id": "tf-metric-rollbacks-2026-10-10", "outcome": "accepted", **make_draft()}
    decided = decide(registry, args)

    assert decided["decision"]["kind"] == "triage"


async def test_problem_record_and_triage_through_tools(
    server: Any, registry: Registry, make_draft: Draft, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PDI_NOTIFY_URL", raising=False)
    from tests.test_problems import problem

    recorded = await call(server, "record_problem", problem())
    listed = await call(server, "list_problems", {})
    triaged = ProblemStore(registry).triage("PRB-1", "accepted", {**make_draft(), "kind": "triage"}, change="CHG-12")

    assert recorded["id"] == "PRB-1"
    assert [p["id"] for p in listed["problems"]] == ["PRB-1"]
    assert triaged["decision"]["kind"] == "triage" and triaged["notification"]["status"] == "skipped"
    assert (await call(server, "get_problem", {"problem_id": "PRB-1"}))["change"] == "CHG-12"
    with pytest.raises(ToolError, match="list_problems"):
        await server.call_tool("get_problem", {"problem_id": "PRB-404"})
    await call(server, "record_problem", problem(title="Drugie"))
    asked = await call(server, "clarify_problem", {"problem_id": "PRB-2", "questions": ["Jak często?"]})
    ready = await call(server, "update_problem", {"problem_id": "PRB-2", "frequency": "co tydzień", "ready": True})
    similar = await call(server, "find_similar_problems", {"problem_id": "PRB-2"})
    assert asked["problem"]["status"] == "clarifying"
    assert (ready["status"], ready["frequency"]) == ("ready_for_triage", "co tydzień")
    assert [s["id"] for s in similar["similar"]] == ["PRB-1"]


async def test_change_tools_return_hints(server: Any) -> None:
    with pytest.raises(ToolError, match="list_changes"):
        await server.call_tool("get_change", {"change": "CHG-404"})
    with pytest.raises(ToolError, match="list_changes"):
        await server.call_tool("retry_dispatch", {"change": "CHG-404"})


async def test_autonomy_through_tools(server: Any, registry: Registry, make_draft: Draft) -> None:
    for n in range(30):
        await record_via_draft(
            server,
            registry,
            make_draft(
                statement=f"Pytanie {n} zamknięte cytatem.", decision_type="finding.auto_close", draft_edited=False
            ),
        )

    report = await call(server, "autonomy_report", {})
    row = next(r for r in report["types"] if r["decision_type"] == "finding.auto_close")
    proposed = await call(server, "propose_autonomy_changes", {})
    decided = decide(
        registry,
        {"item_id": proposed["items"][0]["id"], "outcome": "approved", **make_draft(statement="Poziom 2.")},
    )

    assert row["recommendation"]["action"] == "lower"
    assert registry.get("DEC-0001")["draft_edited"] is False
    assert decided["decision"]["decision_type"] == "autonomy.level_change"


async def test_forecast_through_tools(
    server: Any, registry: Registry, make_draft: Draft, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PDI_SHIPSCOPE_URL", raising=False)
    Inbox(registry).receive(gate_event(gate="approve-for-implementation", source="ci_for_sdlc"))

    made = await call(server, "forecast_change", {"change": "CHG-12"})
    report = await call(server, "forecast_report", {})

    assert made["status"] == "failed" and "PDI_SHIPSCOPE_URL" in made["error"]
    assert report == {
        "count": 0,
        "ratio_median": None,
        "within_range_share": None,
        "changes": [],
        "without_forecast": [],
    }
    with pytest.raises(ToolError, match="list_changes"):
        await server.call_tool("forecast_change", {"change": "CHG-404"})


async def test_problem_from_conversation_through_tools(server: Any, registry: Registry) -> None:
    from tests.test_problem_capture import SOURCE, THREAD, candidate

    args = {"source": SOURCE, "text": THREAD, "candidate": candidate(), "reporter": "anna@example.com"}

    draft = await call(server, "record_problem_from_conversation", args)
    assert draft["status"] == "draft"
    assert (await call(server, "list_problems", {}))["problems"] == []

    recorded = await call(server, "record_problem_from_conversation", {**args, "confirmed": True})
    assert recorded["status"] == "recorded"
    assert recorded["problem"]["status"] == "new"
    assert recorded["problem"]["channel"] == "slack"

    again = await call(server, "record_problem_from_conversation", {**args, "confirmed": True})
    assert again == {"status": "duplicate", "problem": recorded["problem"]["id"]}

    invented = candidate(
        impact="koszt 10 tys. zł miesięcznie",
        quotes={**candidate()["quotes"], "impact": ["koszt 10 tys. zł miesięcznie"]},
    )
    refused = await call(server, "record_problem_from_conversation", {**args, "candidate": invented, "confirmed": True})
    assert refused["status"] == "refused"
    assert len((await call(server, "list_problems", {}))["problems"]) == 1

    with pytest.raises(ToolError, match="reporter"):
        await call(server, "record_problem_from_conversation", {**args, "reporter": " "})


async def test_decisions_from_conversation_through_tools(server: Any, registry: Registry, make_draft: Draft) -> None:
    from tests.test_capture import SOURCE, THREAD, candidate

    proposed = await call(
        server,
        "propose_decisions_from_conversation",
        {
            "source": SOURCE,
            "text": THREAD,
            "candidates": [candidate(), candidate(statement="X.", quotes=["brak w tekście"])],
        },
    )
    item = proposed["items"][0]
    decided = decide(
        registry,
        {
            "item_id": item["id"],
            "outcome": "approved",
            **make_draft(statement=item["draft"]["statement"], why=item["draft"]["why"]),
        },
    )

    assert len(proposed["refused"]) == 1
    assert decided["decision"]["source"]["kind"] == "slack"
    assert decided["decision"]["kind"] == "product"
    assert registry.get(decided["decision"]["id"])["draft_edited"] is False


async def test_ai_draft_needs_draft_edited_and_triage_keeps_it(
    server: Any, registry: Registry, make_draft: Draft, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PDI_NOTIFY_URL", raising=False)
    from tests.test_problems import problem

    with pytest.raises(ToolError, match="draft_edited"):
        await call(server, "present_decision_draft", make_draft(draft_edited=None))
    await call(server, "record_problem", problem())
    draft = {**make_draft(draft_edited=True), "kind": "triage"}
    triaged = ProblemStore(registry).triage("PRB-1", "accepted", draft, change="CHG-12")

    assert registry.get(triaged["decision"]["id"])["draft_edited"] is True


def test_instructions_say_how_to_fill_drafted_by_and_draft_edited(server: Any) -> None:
    assert "draft_edited" in server.instructions
    assert "kto napisał tekst szkicu" in server.instructions


async def test_consequences_and_confirmation_through_record_decision(
    server: Any, registry: Registry, make_draft: Draft
) -> None:
    saved = await record_via_draft(
        server,
        registry,
        make_draft(
            consequences=[{"text": "Marża zostaje dodatnia.", "effect": "good"}],
            confirmation={"how": "Raport marży", "kind": "metric"},
        ),
    )

    got = registry.get(saved["id"])
    assert got["consequences"] == [{"text": "Marża zostaje dodatnia.", "effect": "good"}]
    assert got["confirmation"] == {"how": "Raport marży", "kind": "metric"}
    assert got["record"] == "decision"


async def test_find_decisions_by_app_through_the_tool(server: Any, registry: Registry, make_draft: Draft) -> None:
    await record_via_draft(server, registry, make_draft(statement="Z pdi."))

    own = await call(server, "find_decisions", {"app": "pdi"})
    other = await call(server, "find_decisions", {"app": "tf"})

    assert [d["app"] for d in own["decisions"]] == ["pdi"]
    assert other["decisions"] == []


async def test_list_decision_changes_through_the_tool(server: Any, registry: Registry, make_draft: Draft) -> None:
    await record_via_draft(server, registry, make_draft(statement="A."))

    first = await call(server, "list_decision_changes", {})
    second = await call(server, "list_decision_changes", {"since": first["next"]})

    assert [d["id"] for d in first["decisions"]] == ["DEC-0001"]
    assert first["decisions"][0]["text"].startswith("---\nrecord: decision")
    assert second["decisions"] == []


async def test_flow_delays_through_the_tool(server: Any) -> None:
    report = await call(server, "flow_delays", {})

    assert report == {"waiting": [], "gates": [], "items": [], "changes": []}


async def test_flow_quality_through_the_tool_without_shipscope(server: Any) -> None:
    report = await call(server, "flow_quality", {})

    assert len(report["weeks"]) == 8 and report["signal"] is None
    assert report["shipscope"]["on"] is False and "PDI_SHIPSCOPE_URL" in report["shipscope"]["error"]


async def test_process_tools_without_history(server: Any) -> None:
    assert await call(server, "process_report", {}) == {"gates": []}
    report = await call(server, "risk_outcomes_report", {})
    assert report["gates"] == [] and report["months"] == [] and report["since"] is None
    assert await call(server, "propose_process_changes", {}) == {"items": []}
    policy = await call(server, "gate_policy_report", {})
    assert policy["version"] is None and policy["rules"] == [] and policy["window"] == 30
    assert await call(server, "propose_gate_policy_activations", {}) == {"items": []}
    with pytest.raises(ToolError, match="Nie ma polityki"):
        await call(server, "propose_gate_policy_resume", {"rule": "low-risk-intent"})


async def test_value_tools_report_the_weeks_and_open_one_baseline_item(server: Any) -> None:
    report = await call(server, "value_report", {})
    assert len(report["weeks"]) == 8 and report["total"]["decisions"] == 0 and report["baseline"] is None
    assert report["shipscope"] == {"on": False, "error": None}  # nie ustawiony to nie błąd odczytu

    [item] = (await call(server, "propose_value_baseline", {}))["items"]
    assert item["kind"] == "value" and item["decision_type"] == "value.baseline"
    assert await call(server, "propose_value_baseline", {}) == {"items": []}


async def test_find_decisions_has_no_reverted_status(server: Any) -> None:
    """Kontrakt 0.23.0: status decyzji to tylko recorded albo superseded."""
    tools = {t.name: t for t in await server.list_tools()}
    status = json.dumps(tools["find_decisions"].input_schema["properties"]["status"])
    assert "superseded" in status and "reverted" not in status


async def test_a_decision_from_an_agent_tool_names_it(server: Any, registry: Registry, make_draft: Draft) -> None:
    """Contract 0.30.0: source.kind agent with source.tool (Cursor, Copilot CLI, a Claude Code plugin…)."""
    source = {"kind": "agent", "tool": "cursor", "excerpt": "ok"}
    saved = await record_via_draft(server, registry, make_draft(source=source))
    assert saved["source"] == {"kind": "agent", "tool": "cursor", "excerpt": "ok"}
    [path] = (registry.root / "decisions").rglob(f"{saved['id']}.md")
    text = path.read_text(encoding="utf-8")
    assert "Źródło: agent (cursor)" in text

    with pytest.raises(ToolError, match="tool"):  # the contract requires the tool's name with kind agent
        await server.call_tool("present_decision_draft", make_draft(source={"kind": "agent"}))
    with pytest.raises(ToolError):  # lower case, no spaces
        await server.call_tool("present_decision_draft", make_draft(source={"kind": "agent", "tool": "Cursor IDE"}))


async def test_decision_hints_tells_the_model_what_was_decided_in_the_area(server: Any, registry: Registry) -> None:
    """P2: podpowiedź do tekstu prośby — narzędzie tylko do odczytu, ta sama odpowiedź co pdi.hints."""
    saved = registry.record(draft(statement="Kolejka zadań w Postgresie zamiast Redisa.", why="Jedna baza mniej."))

    tools = {t.name: t for t in await server.list_tools()}
    assert tools["decision_hints"].annotations.read_only_hint is True
    found = await call(server, "decision_hints", {"text": "Dodajmy Redis jako kolejkę zadań"})

    assert [h["ref"] for h in found["hints"]] == [saved["id"]] and "zapadła" in found["text"]
    log = (registry.root / "hints" / "shown.jsonl").read_text(encoding="utf-8")
    assert '"source": "mcp"' in log and "Dodajmy" not in log
    assert "decision_hints" in INSTRUCTIONS
    flat = " ".join(INSTRUCTIONS.split())
    assert "synonim" in flat and "po polsku i po angielsku" in flat  # parafrazy i język mostkuje model


async def test_a_draft_shows_similar_decisions_and_the_model_can_flag_a_contradiction(
    server: Any, registry: Registry
) -> None:
    """P4 (DP3): podobne obowiązujące decyzje w wyniku szkicu; sprzeczność z cytatami sprawdzonymi przez pdi."""
    saved = registry.record(
        draft(statement="Kolejka zadań w Postgresie zamiast Redisa.", why="Jedna baza mniej dla workerów.")
    )
    shown = await call(
        server,
        "present_decision_draft",
        draft(statement="Kolejka zadań workerów przechodzi na Redisa.", why="Postgres nie nadąża."),
    )
    assert [s["id"] for s in shown["similar"]] == [saved["id"]] and "flag_contradiction" in shown["next"]

    tools = {t.name: t for t in await server.list_tools()}
    assert tools["flag_contradiction"].annotations.read_only_hint is False
    args = {"draft_id": shown["draft_id"], "decision_id": saved["id"], "reasoning": "Wraca odrzucony Redis."}
    with pytest.raises(ToolError, match="dosłowny"):
        await server.call_tool("flag_contradiction", {**args, "draft_quote": "zostajemy przy Postgresie",
                                                      "decision_quote": "w Postgresie zamiast Redisa"})  # fmt: skip
    flagged = await call(
        server,
        "flag_contradiction",
        {**args, "draft_quote": "przechodzi na Redisa", "decision_quote": "w Postgresie zamiast Redisa"},
    )
    assert flagged["contradiction"]["decision_id"] == saved["id"]
    entry = DecisionDrafts(registry).get(shown["draft_id"])
    assert entry["status"] == "pending" and entry["sha256"] == shown["sha256"] and entry["contradictions"]
    assert "flag_contradiction" in INSTRUCTIONS


async def test_the_model_proposes_topics_for_untagged_decisions(server: Any, registry: Registry) -> None:
    """P6 (DP2): decyzje bez tematu i tematy w użyciu; propozycja czeka na człowieka w konsoli."""
    registry.record(draft(statement="Próg 199 zł.", why="Koszt paczki.", tags=["dostawa"]))
    bare = registry.record(draft(statement="Kurier X od stycznia.", why="Taniej."))

    tools = {t.name: t for t in await server.list_tools()}
    assert tools["decisions_without_topics"].annotations.read_only_hint is True
    assert tools["propose_topics"].annotations.read_only_hint is False
    found = await call(server, "decisions_without_topics", {})
    assert [d["id"] for d in found["decisions"]] == [bare["id"]] and found["vocabulary"] == {"dostawa": 1}
    shown = await call(server, "propose_topics", {"decision_id": bare["id"], "topics": ["Dostawa"], "reasoning": "x"})
    assert shown["proposal"]["topics"] == ["dostawa"]
    with pytest.raises(ToolError, match="1–3"):
        await server.call_tool("propose_topics", {"decision_id": bare["id"], "topics": [], "reasoning": "x"})


async def test_run_review_through_tools(server: Any, registry: Registry) -> None:
    tools = {t.name: t for t in await server.list_tools()}
    assert tools["run_review"].annotations.read_only_hint is True
    assert await call(server, "run_review", {}) == {
        "summary": {"rounds": 0, "changes": 0, "notes": 0, "categories": 0, "across_teams": 0, "missed_questions": 0},
        "rounds": [],
        "categories": [],
        "missed_questions": [],
    }
    registry.root.mkdir(parents=True, exist_ok=True)
    store = RunReviewStore(registry)
    store.prepare("2026-01", [], [{"change": "CHG-1", "repo": "acme/api", "started_at": "2026-01-05T09:00:00Z"}])
    store.save_note("2026-01", "CHG-1", {"first_step": "plan", "what": "x", "category": "flaky test", "fix": "retry"})

    found = await call(server, "run_review", {"month": "2026-01"})

    assert found["summary"]["notes"] == 1 and found["rounds"][0]["month"] == "2026-01"
    assert found["rounds"][0]["changes"][0]["note"] == {"what": "x", "first_step": "plan", "category": "flaky test",
                                                        "fix": "retry"}  # fmt: skip
    assert found["categories"][0]["factory_problem"] is None
    with pytest.raises(ToolError, match="month"):
        await server.call_tool("run_review", {"month": "styczeń"})


async def test_incidents_through_tools(server: Any, registry: Registry, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PDI_DECIDED_BY", "Ola Test")
    assert await call(server, "incidents", {}) == {"incidents": [], "mttr_hours": None}
    opened = await call(server, "open_incident", {
        "title": "Koszyk nie działa", "severity": "sev3", "services": ["checkout"], "change": "CHG-4",
    })  # fmt: skip
    assert (opened["status"], opened["incident"], opened["item"]) == ("created", "INC-1", None)
    again = await call(server, "open_incident", {"title": "Logowanie", "severity": "sev2", "source_id": "alert-7"})
    assert again["item"]["id"] == "incident-INC-2"
    duplicate = await call(server, "open_incident", {"title": "Logowanie", "severity": "sev2", "source_id": "alert-7"})
    assert (duplicate["status"], duplicate["incident"]) == ("duplicate", "INC-2")

    store = IncidentStore(registry)
    assert store.get("INC-1")["detected_by"] == {"kind": "person", "name": "Ola Test"}
    store.resolve("INC-1", resolved_at="2099-01-01T01:30:00Z")
    store.write_report("INC-1", "# INC-1\n\n## Actions\n\n- Dodać alarm na koszyk\n")

    listed = await call(server, "incidents", {})
    assert [i["id"] for i in listed["incidents"]] == ["INC-2", "INC-1"]
    assert listed["mttr_hours"] is not None
    assert [i["id"] for i in (await call(server, "incidents", {"status": "open"}))["incidents"]] == ["INC-2"]
    one = await call(server, "incidents", {"incident_id": "INC-1"})
    assert one["actions"] == ["Dodać alarm na koszyk"]
    assert one["incident"]["restore_minutes"] is not None and "## Actions" in one["report_text"]

    with pytest.raises(ToolError, match="services"):
        await server.call_tool("open_incident", {"title": "X", "severity": "sev3", "services": ["Zła Nazwa"]})
    with pytest.raises(ToolError, match="INC-9"):
        await server.call_tool("incidents", {"incident_id": "INC-9"})
