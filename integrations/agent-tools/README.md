# pdi w dowolnym narzędziu agentowym

Każde narzędzie, które łączy się z serwerem MCP (Cursor, Copilot CLI, Claude Desktop, claude.ai, VS Code, plugin albo
framework przepływów w Claude Code itp.), może zapisywać decyzje w pdi, a więc w rejestrze suity. pdi nie musi znać
tego narzędzia: widzi klienta MCP, który woła `present_decision_draft`, `record_decision` i `find_decisions`.
Przed odpowiedzią na prośbę o zmianę narzędzie woła `decision_hints`: pdi mówi, co w tym obszarze już zapadło
albo jest w trakcie (fragment reguł niżej).
Claude Code ma własną instrukcję z komendami: [`../claude-code/README.md`](../claude-code/README.md).

## 1. Podłącz serwer pdi

W konfiguracji serwerów MCP narzędzia (każde ma ją w swoich ustawieniach) dodaj jeden z dwóch wariantów:

- **Zdalny serwer suity** (po wdrożeniu `dbqm45/di-deploy`): adres `https://<MCP_DOMAIN>/mcp`. Narzędzie loguje
  przez suitę (OAuth). Decyzje z narzędzi wszystkich osób trafiają do jednego rejestru organizacji, a „kto
  zdecydował” pochodzi z tokenu. Zapis wymaga roli `editor` albo `admin` w DI Decision; agent suity tylko czyta.
- **Narzędzie bez logowania OAuth:** w konsoli DI Decision → Connect → „Personal tokens” wydaj token
  (`pdi_pat_…`, ważny 7, 30 albo 90 dni, pokazany raz) i ustaw w narzędziu nagłówek `Authorization: Bearer <token>`
  dla adresu `https://<MCP_DOMAIN>/mcp`. Token czyta i wystawia szkice (rola editor/admin) albo tylko czyta (viewer);
  decyzji nie zapisze — szkic zatwierdzasz w konsoli. Odwołanie w tym samym miejscu działa od razu.
- **Lokalnie** (rejestr na Twoim komputerze): polecenie `uv run --directory <ścieżka do klonu pdi> pdi-mcp` ze
  zmiennymi `PDI_REGISTRY_PATH` (katalog rejestru) i `PDI_DECIDED_BY` (Twój podpis). Instalacja pdi:
  kroki 1–3 w [`../claude-code/README.md`](../claude-code/README.md).

## 2. Powiedz agentowi, kiedy zapisywać

Sama rejestracja serwera niczego nie zapisuje. Dodaj do instrukcji projektu, którą czyta Twoje narzędzie (np.
`AGENTS.md`, `CLAUDE.md` albo plik reguł narzędzia), fragment z [`AGENTS-fragment.md`](AGENTS-fragment.md) i podaj
w nim nazwę narzędzia. Albo poproś agenta wprost, gdy coś ustalicie: „zapisz to jako decyzję w pdi”.

## 3. Zatwierdź

Agent wystawia szkic. Ty zatwierdzasz go w konsoli pdi albo w karcie w rozmowie, jeśli narzędzie obsługuje MCP Apps.
Dopiero wtedy decyzja trafia do rejestru. Narzędzia do zatwierdzania nie są widoczne dla modelu
([`src/pdi/mcp_app.py`](../../src/pdi/mcp_app.py)).

## Źródło decyzji

Decyzja z narzędzia innego niż Claude Code ma `source: {kind: agent, tool: <nazwa>}` (kontrakt 0.30.0). `tool` to nazwa
narzędzia małymi literami, z cyframi, `.`, `_` i `-`, do 64 znaków, np. `cursor`, `copilot-cli`, `maister`. Nowe
narzędzie nie wymaga zmiany kontraktu. Rejestr pokazuje je jako „Źródło: agent (cursor)”.
