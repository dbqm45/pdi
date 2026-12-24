"""„Connect” — jak podłączyć pdi w dowolnym narzędziu z MCP (P3, docs/plan-przegladanie-decyzji.md).

Strona konsoli `/connect` dla każdej roli: adres zdalnego serwera MCP suity (`PDI_MCP_PUBLIC_URL` + `/mcp`), kroki dla
claude.ai, Claude Desktop, Claude Code, Cursora, VS Code (GitHub Copilot) i innych klientów MCP oraz fragment reguł do
`AGENTS.md` z nazwą narzędzia (`?tool=cursor`) — ten sam tekst co `integrations/agent-tools/AGENTS-fragment.md`
(obraz kontenera nie ma katalogu `integrations/`, test pilnuje zgodności). Logowanie w narzędziu idzie przez suitę
(OAuth); klienci bez OAuth — token osobisty (P3b, DP6; `tokens_html`), tylko w konsoli z logowaniem suity.
"""

from __future__ import annotations

import html
import json
import re
import time
from collections.abc import Iterable
from typing import Any

from pdi import personal_tokens

PLACEHOLDER = "<nazwa-narzędzia>"
_TOOL = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
TOOLS = ("claude-ai", "claude-desktop", "cursor", "vscode", "copilot-cli", "windsurf", "zed")

RULES = """\
## Decyzje (pdi)
- Na początku każdej prośby o rozwiązanie, plan, wybór albo zmianę wywołaj `decision_hints` (pdi) z treścią prośby
  i jej sednem: główne pojęcia z synonimami po polsku i po angielsku (pdi dopasowuje słowa, nie znaczenie),
  `project` = nazwa bieżącego repo i ścieżkami plików, o których mowa. Puste `hints` — nic o pdi nie mów. Inaczej
  przed odpowiedzią powiedz krótko: co już zapadło (ID), co jest w trakcie (szkic, skrzynka) i zapytaj, czy człowiek
  chce coś dodać albo przejrzeć decyzję. pdi nie zapisuje treści prośby — tylko liczbę i ID pokazanych podpowiedzi.
- Zanim zaproponujesz rozwiązanie w obszarze, który mógł być już rozstrzygnięty, sprawdź `find_decisions` (pdi),
  najpierw z `project` = nazwa bieżącego repo. Gdy propozycja przeczy wcześniejszej decyzji, powiedz to i podaj jej ID.
- Gdy w rozmowie zapadnie decyzja (wybór między opcjami, odrzucenie podejścia, ustalony próg), zaproponuj jej zapis.
  Po zgodzie człowieka wywołaj `present_decision_draft` z `source: {kind: "agent", tool: "<nazwa-narzędzia>",
  excerpt: <krótki cytat z rozmowy>}` i `drafted_by: "ai"`. Pisz tylko to, co padło w rozmowie.
- Wynik `present_decision_draft` ma `similar` — obowiązujące decyzje podobne do szkicu: pokaż je człowiekowi (w konsoli
  wybierze: zastąp, zapisz obok, odrzuć). Gdy szkic którejś przeczy, wywołaj `flag_contradiction` z dosłownym cytatem
  ze szkicu i z decyzji; czy to sprzeczność, rozstrzyga człowiek.
- Szkic zatwierdza człowiek (konsola pdi albo karta w rozmowie). Po zatwierdzeniu w konsoli wywołaj
  `record_decision` z `draft_id` i `sha256`. Nigdy nie zapisuj decyzji bez zgody człowieka."""


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def server_url(public: str | None) -> str | None:
    """Adres zasobu MCP z `PDI_MCP_PUBLIC_URL` (sam adres https, jak w mcp_auth) albo None."""
    base = (public or "").strip().rstrip("/")
    return f"{base}/mcp" if base.startswith("https://") else None


def tool_name(raw: str) -> str:
    """Nazwa narzędzia do `source.tool` (kontrakt 0.30.0) albo symbol zastępczy, gdy pusta lub niepoprawna."""
    name = (raw or "").strip().lower()
    return name if _TOOL.match(name) else PLACEHOLDER


def rules(tool: str) -> str:
    return RULES.replace(PLACEHOLDER, tool_name(tool))


def _code(text: str) -> str:
    return f"<pre><code>{_e(text)}</code></pre>"


def _step(title: str, body: str) -> str:
    return f'<section class="dis-card dd-card"><h2>{_e(title)}</h2>{body}</section>'


def scopes(organization: str) -> str:
    """Zakresy, które przypinają token klienta do jednej organizacji (decyzja 4 planu wielodostępności)."""
    return f"openid organization:{organization}"


def connect_html(public: str | None, *, tool: str, token: str, organization: str | None = None) -> str:
    """Strona Connect. Z `organization` (osoba z rolą w kilku organizacjach) konfiguracja klienta przypina token do
    tej organizacji: pdi odmawia tokenu z rolami w kilku, bo nie zgaduje, w której firmie zapisać."""
    url = server_url(public)
    q = f'<input type="hidden" name="t" value="{_e(token)}">' if token else ""
    chosen = tool_name(tool)
    picker = (
        f'<form method="get" action="/connect">{q}<label class="dis-field"><span class="dis-label">Your tool</span>'
        f'<input name="tool" list="dd-tools" value="{_e("" if chosen == PLACEHOLDER else chosen)}" '
        'placeholder="cursor"></label><datalist id="dd-tools">'
        + "".join(f'<option value="{t}">' for t in TOOLS)
        + '</datalist><button class="dis-btn dis-btn--sm">Show</button></form>'
    )
    parts = [
        "<h1>Connect</h1>",
        "<p>Plug DI Decision into any AI tool that speaks MCP: it shows what was already decided or is being decided "
        "while you work, and drafts new decisions for you to approve here.</p>",
    ]
    if url is None:
        parts.append(
            _step(
                "Remote server not set",
                "<p>The suite's remote MCP address is not set on this server (<code>PDI_MCP_PUBLIC_URL</code>). "
                "Ask the suite admin, or run pdi locally — Local below.</p>",
            )
        )
    else:
        cursor = json.dumps({"mcpServers": {"pdi": {"url": url}}}, indent=2)
        vscode = json.dumps({"servers": {"pdi": {"type": "http", "url": url}}}, indent=2)
        claude_code = _code(f"claude mcp add --transport http pdi {url}")
        if organization:
            pinned = json.dumps({"type": "http", "url": url, "oauth": {"scopes": scopes(organization)}})
            claude_code = _code(f"claude mcp add-json pdi '{pinned}'")
            parts.append(
                _step(
                    f"You work in more than one organization: this setup is for {organization}",
                    "<p>pdi refuses a token with roles in several organizations, so the tool must sign in for one. "
                    f"Ask for the scope <code>{_e(scopes(organization))}</code>. Claude Code below does it; in "
                    "another tool set the requested scopes the same way, or use a personal token of this "
                    "organization. Switch the organization at the top of the console for the setup of another one."
                    "</p>",
                )
            )
        parts += [
            _step(
                "Server address",
                f"<p>{_code(url)}</p><p>Each tool signs you in through the suite (OAuth). "
                "Saving a decision needs the editor or admin role in DI Decision; a viewer reads.</p>",
            ),
            _step(
                "claude.ai and Claude Desktop",
                "<p>Settings → Connectors → Add custom connector → paste the "
                "address above → Connect, then sign in to the suite.</p>",
            ),
            _step(
                "Claude Code",
                claude_code + "<p>Then <code>/mcp</code> in a session → pdi → Authenticate.</p>",
            ),
            _step(
                "Cursor",
                "<p><code>~/.cursor/mcp.json</code> (or <code>.cursor/mcp.json</code> in a project):</p>"
                + _code(cursor),
            ),
            _step("VS Code (GitHub Copilot)", "<p><code>.vscode/mcp.json</code> in a project:</p>" + _code(vscode)),
            _step(
                "Other MCP clients",
                "<p>Add a remote MCP server (Streamable HTTP) with the address above; it "
                "signs in through the suite. A client without OAuth will use a personal token — coming next.</p>",
            ),
        ]
    parts += [
        _step(
            "Tell the agent when to use pdi",
            picker
            + "<p>Add this to <code>AGENTS.md</code>, <code>CLAUDE.md</code> or your tool's rules file:</p>"
            + _code(rules(tool)),
        ),
        _step(
            "Local (your own register, no suite)",
            _code(
                'PDI_REGISTRY_PATH="$HOME/pdi-decisions" PDI_DECIDED_BY="<you>" uv run --directory "$HOME/pdi" pdi-mcp'
            )
            + "<p>As a stdio MCP server in the tool's settings; install steps in pdi's "
            "<code>integrations/claude-code/README.md</code>.</p>",
        ),
    ]
    return "".join(parts)


def _day(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ts))


def tokens_html(
    entries: Iterable[personal_tokens.Entry], *, scope: str, now: float, fresh: str | None = None, error: str = ""
) -> str:
    """Tokeny osobiste osoby (P3b): nowy pokazany raz, lista bez sekretów, odwołanie; zakres z roli przy wydaniu."""
    what = "read and draft (you approve drafts here)" if scope == "draft" else "read only"
    shown = ""
    if fresh:
        shown = (
            '<div class="dis-card dd-card"><p><strong>Copy it now — it is shown only once.</strong></p>'
            f"{_code(fresh)}<p>Send it as <code>Authorization: Bearer &lt;token&gt;</code> to the server address "
            "above.</p></div>"
        )
    rows = []
    for e in entries:
        state = "revoked" if e.revoked else ("expired" if e.expires_at <= now else f"until {_day(e.expires_at)}")
        action = (
            f'<form method="post" action="/connect/tokens/{_e(e.id)}/revoke"><button class="dis-btn dis-btn--sm '
            'dis-btn--danger">Revoke</button></form>'
            if e.active(now)
            else ""
        )
        rows.append(
            f"<tr><td>{_e(e.label)}</td><td>{_e(e.id)}</td><td>{_e(e.scope)}</td><td>{_e(_day(e.created_at))}</td>"
            f"<td>{_e(state)}</td><td>{action}</td></tr>"
        )
    table = (
        "<table><thead><tr><th>Name</th><th>ID</th><th>Scope</th><th>Created</th><th>Valid</th><th></th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
        if rows
        else "<p><small>No personal tokens yet.</small></p>"
    )
    days = "".join(
        f'<option value="{d}"{" selected" if d == 30 else ""}>{d} days</option>' for d in personal_tokens.DAYS
    )
    form = (
        '<form method="post" action="/connect/tokens"><label class="dis-field"><span class="dis-label">Name (the '
        f'tool)</span><input name="label" maxlength="{personal_tokens.MAX_LABEL}" required placeholder="cursor">'
        "</label>"
        f'<label class="dis-field"><span class="dis-label">Valid for</span><select name="days">{days}</select></label>'
        '<button class="dis-btn dis-btn--sm">Create token</button></form>'
    )
    problem = f'<p class="dd-err">{_e(error)}</p>' if error else ""
    return _step(
        "Personal tokens (clients without suite sign-in)",
        f"<p>For a tool that cannot sign in through the suite. Your token can <strong>{_e(what)}</strong> — never "
        "record a decision. Revoke it when you stop using the tool.</p>" + problem + shown + form + table,
    )
