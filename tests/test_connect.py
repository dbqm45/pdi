"""P3 (docs/plan-przegladanie-decyzji.md): „Connect” — jak podłączyć pdi w dowolnym narzędziu z MCP."""

from pathlib import Path

from pdi import connect

ROOT = Path(__file__).resolve().parents[1]


def test_c01_the_rules_fragment_is_the_one_in_integrations() -> None:
    """Fragment reguł na stronie i w repo to ten sam tekst (obraz kontenera nie ma katalogu integrations/)."""
    lines = (ROOT / "integrations" / "agent-tools" / "AGENTS-fragment.md").read_text(encoding="utf-8").splitlines()
    assert "\n".join(lines[1:]).strip() == connect.RULES


def test_c02_the_page_names_the_server_address_and_every_client() -> None:
    page = connect.connect_html("https://mcp.example.com", tool="", token="")

    assert "https://mcp.example.com/mcp" in page
    for client in ("claude.ai", "Claude Desktop", "Claude Code", "Cursor", "VS Code", "Other MCP clients"):
        assert client in page, client
    assert "claude mcp add --transport http pdi https://mcp.example.com/mcp" in page
    assert "&quot;url&quot;: &quot;https://mcp.example.com/mcp&quot;" in page  # JSON Cursora, uciekniety


def test_c03_the_rules_carry_the_chosen_tool_name_and_refuse_odd_names() -> None:
    page = connect.connect_html("https://mcp.example.com", tool="cursor", token="")
    assert "tool: &quot;cursor&quot;" in page and "&lt;nazwa-narzędzia&gt;" not in page

    odd = connect.connect_html("https://mcp.example.com", tool='"><script>', token="")
    assert "<script>" not in odd and "&lt;nazwa-narzędzia&gt;" in odd


def test_c04_without_a_remote_server_the_page_says_how_to_run_pdi_locally() -> None:
    page = connect.connect_html(None, tool="", token="")

    assert "not set" in page and "PDI_MCP_PUBLIC_URL" in page and "uv run --directory" in page
