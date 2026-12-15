"""Karta zatwierdzenia szkicu jako MCP App (src/pdi/mcp_app.py), przez prawdziwego klienta MCP w procesie."""

from collections.abc import Callable
from typing import Any

import pytest
from mcp import Client
from mcp.client import advertise
from mcp.server.apps import APP_MIME_TYPE, EXTENSION_ID

from pdi.drafts import DecisionDrafts
from pdi.mcp_app import APP_ONLY_TOOLS, DRAFT_CARD_URI
from pdi.mcp_server import build_server
from pdi.registry import Registry

Draft = Callable[..., dict[str, Any]]
pytestmark = pytest.mark.anyio
APPS = [advertise(EXTENSION_ID, {"mimeTypes": [APP_MIME_TYPE]})]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def text_of(result: Any) -> str:
    return " ".join(getattr(c, "text", "") for c in result.content)


async def present(client: Client, make_draft: Draft, **overrides: Any) -> dict[str, Any]:
    shown = await client.call_tool("present_decision_draft", make_draft(**overrides))
    assert shown.is_error is False
    return shown.structured_content


async def test_a_host_with_mcp_apps_gets_the_card_and_its_app_only_tools(registry: Registry) -> None:
    async with Client(build_server(lambda: registry), extensions=APPS) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert tools["present_decision_draft"].meta == {"ui": {"resourceUri": DRAFT_CARD_URI}}
        for name in APP_ONLY_TOOLS:
            # visibility ["app"]: the host never offers them to the model, only the card calls them
            assert tools[name].meta["ui"]["visibility"] == ["app"]
            assert tools[name].annotations.read_only_hint is False

        card = (await client.read_resource(DRAFT_CARD_URI)).contents[0]
        assert card.mime_type == APP_MIME_TYPE
        assert card.text.startswith("<!doctype html>")
        # the draft is written by a model: the card puts it on the page as text, never as HTML
        assert "innerHTML" not in card.text
        assert "textContent" in card.text
        assert "similarBox" in card.text  # P4: podobne decyzje na karcie


async def test_a_host_without_mcp_apps_never_sees_the_approval_tools(registry: Registry, make_draft: Draft) -> None:
    async with Client(build_server(lambda: registry)) as client:
        names = {t.name for t in (await client.list_tools()).tools}
        assert "present_decision_draft" in names
        assert not names & APP_ONLY_TOOLS

        # called anyway (a host that does not honour visibility): refused, the console stays the only way to approve
        d = await present(client, make_draft)
        refused = await client.call_tool("approve_decision_draft", {"draft_id": d["draft_id"], "sha256": d["sha256"]})
        assert refused.is_error is True
        assert "pdi console" in text_of(refused)
        assert DecisionDrafts(registry).get(d["draft_id"])["status"] == "pending"


async def test_the_card_approves_and_records_exactly_the_presented_draft(registry: Registry, make_draft: Draft) -> None:
    async with Client(build_server(lambda: registry), extensions=APPS) as client:
        d = await present(client, make_draft, options=[{"option": "keep 199 zł", "chosen": True}])
        # what the card shows: the content the person approves
        assert d["draft"]["statement"].startswith("Próg darmowej dostawy")
        assert d["draft"]["options"] == [{"option": "keep 199 zł", "chosen": True}]

        stale = await client.call_tool("approve_decision_draft", {"draft_id": d["draft_id"], "sha256": "0" * 64})
        assert stale.is_error is True  # approval binds to this content's hash, like the console

        ok = await client.call_tool("approve_decision_draft", {"draft_id": d["draft_id"], "sha256": d["sha256"]})
        assert ok.is_error is False
        assert ok.structured_content["status"] == "approved"
        saved = await client.call_tool("record_decision", {"draft_id": d["draft_id"], "sha256": d["sha256"]})
        assert saved.is_error is False
        assert saved.structured_content["statement"] == d["draft"]["statement"]

        again = await client.call_tool("approve_decision_draft", {"draft_id": d["draft_id"], "sha256": d["sha256"]})
        assert again.is_error is True


async def test_the_card_rejects_with_a_reason_for_the_model(registry: Registry, make_draft: Draft) -> None:
    async with Client(build_server(lambda: registry), extensions=APPS) as client:
        d = await present(client, make_draft)
        ids = {"draft_id": d["draft_id"], "sha256": d["sha256"]}
        empty = await client.call_tool("reject_decision_draft", {**ids, "reason": " "})
        assert empty.is_error is True

        reason = "Próg dotyczy tylko PL."
        no = await client.call_tool("reject_decision_draft", {**ids, "reason": reason})
        assert no.structured_content == {"draft_id": d["draft_id"], "status": "rejected", "reason": reason}
        refused = await client.call_tool("record_decision", ids)
        assert refused.is_error is True
        assert "Próg dotyczy tylko PL." in text_of(refused)
