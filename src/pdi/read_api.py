"""API do odczytu pdi dla innych aplikacji suity (DA4 krok 3, docs/plan-da4-konsola-uslugi.md).

tf (`inbox_sync.py`, kopia decyzji D8) i DI Definition czytały pdi poleceniem lokalnym (`pdi-records inbox`,
`pdi-records changes`). Na serwerze nie ma do niego dostępu, więc te same odpowiedzi idą przez HTTP, w procesie
zdalnego MCP (`pdi-mcp --http`, ten sam adres i ten sam token suity):

- `GET /api/v1/inbox?since=&change=&limit=` — jak `pdi-records inbox` (`session_inbox.read`);
- `GET /api/v1/decisions/changes?since=&project=&app=&scope=&limit=` — jak `pdi-records changes`
  (`Registry.changes_since`);
- `GET /api/v1/context?change=&path=&component=` — jak narzędzie MCP `change_context` (`context.reconstruct`);
- `GET /api/v1/decisions?project=&kind=&type=&status=&from=&to=&q=&limit=` i `GET /api/v1/decisions/{id}` — rejestr
  jak w konsoli (P1, `decision_views`): skróty z liczbą i wartościami filtrów; decyzja z łańcuchem zastąpień;
- `GET /api/v1/guardian/pending` — kolejka strażnika założeń, jak `pdi-records guardian pending` i narzędzie MCP
  `guardian_pending` (hook startu sesji w tf, DM8);
- `GET /api/v1/related?issue=PAY-12` albo `?page=123` i `POST /api/v1/drafts` — aplikacja Forge w Jirze
  i Confluence (P9, `pdi.atlassian`): decyzje powiązane z zadaniem albo stroną i szkic do zatwierdzenia w konsoli.

Odczyt; jedyny zapis to szkic (`POST /drafts`), dla tokenu z zakresem szkicu albo zapisu, nigdy decyzja.
Token: `Authorization: Bearer` od wystawcy suity, sprawdzony tak samo jak w MCP
(`mcp_auth.SuiteTokenVerifier`); dostęp jak w MCP (`mcp_auth.caller`): członek organizacji z dowolną rolą w DI Decision
(viewer, editor, admin), agent z właścicielem też. Konto usługowe innej aplikacji suity (klient z
`PDI_SERVICE_CLIENTS` z rolą `decisions-reader`, `mcp_auth.service_caller`) czyta tylko `/decisions/changes` — kopię
indeksu decyzji DI Definition. Bez tokenu albo ze złym — 401 z adresem metadanych zasobu; bez dostępu — 403 z
powodem. Błędy po angielsku, jak w MCP; nigdy z treścią tokenu.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import anyio.to_thread
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from pdi import atlassian, context, decision_views, guardian, hints, mcp_auth, session_inbox, tenancy
from pdi.changes import ChangeNotFound
from pdi.registry import InvalidDecision, Registry

PREFIX = "/api/v1"
CHANGE = re.compile(r"^CHG-[0-9]{1,9}$")
MAX_VALUE = 300
MAX_REPEATED = 50
MAX_LIMIT = 1000


class BadRequest(ValueError):
    pass


class NotFound(LookupError):
    pass


class Forbidden(PermissionError):
    pass


def _one(request: Request, name: str) -> str | None:
    values = request.query_params.getlist(name)
    if len(values) > 1:
        raise BadRequest(f"{name}: give it once")
    if not values or values[0] == "":
        return None
    if len(values[0]) > MAX_VALUE:
        raise BadRequest(f"{name}: too long")
    return values[0]


def _many(request: Request, name: str) -> list[str]:
    values = [v for v in request.query_params.getlist(name) if v]
    if len(values) > MAX_REPEATED or any(len(v) > MAX_VALUE for v in values):
        raise BadRequest(f"{name}: at most {MAX_REPEATED} values of at most {MAX_VALUE} characters")
    return values


def _limit(request: Request) -> int:
    raw = _one(request, "limit")
    if raw is None:
        return 200
    if not raw.isdigit() or not 1 <= int(raw) <= MAX_LIMIT:
        raise BadRequest(f"limit: a number from 1 to {MAX_LIMIT}")
    return int(raw)


def routes(
    config: mcp_auth.McpAuthConfig,
    verifier: mcp_auth.SuiteTokenVerifier,
    registry: Callable[[], Registry] = tenancy.default,
    *,
    tenants: Callable[[], tenancy.Tenants] | None = None,
) -> list[Route]:
    """Trasy API do dołączenia do aplikacji HTTP zdalnego MCP.

    Z `tenants` (rejestry innych organizacji) odpowiedź idzie z rejestru organizacji z tokenu (`Caller.organization`,
    decyzja 4 planu wielodostępności); bez nich z rejestru domyślnego, jak dotąd."""

    def has(alias: str) -> bool:
        if tenants is None:
            return False
        try:
            found = tenants()
            return found.root is not None and not found.of(alias).is_default
        except (tenancy.UnknownOrganization, RuntimeError):
            return False

    def open_registry(who: mcp_auth.Caller) -> Registry:
        if tenants is None or who.organization in ("", config.organization):
            return registry()
        return tenants().of(who.organization)

    metadata = f"{config.resource_url.rsplit('/mcp', 1)[0]}/.well-known/oauth-protected-resource/mcp"

    def _unauthorized(reason: str) -> JSONResponse:
        return JSONResponse(
            {"error": reason},
            status_code=401,
            headers={"www-authenticate": f'Bearer error="invalid_token", resource_metadata="{metadata}"'},
        )

    async def _caller(request: Request, services: bool) -> mcp_auth.Caller | JSONResponse:
        header = request.headers.get("authorization") or ""
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return _unauthorized("Send a suite access token: Authorization: Bearer <token>.")
        checked = await anyio.to_thread.run_sync(verifier.check, token.strip())
        if checked is None or checked.claims is None:
            return _unauthorized("The suite access token is not valid for DI Decision.")
        if mcp_auth.is_service(checked.claims):
            if not services:
                return JSONResponse(
                    {"error": "Suite applications read only /api/v1/decisions/changes."}, status_code=403
                )
            who = mcp_auth.service_caller(checked.claims, config, has)
        else:
            who = mcp_auth.caller(checked.claims, config, has)
        if who.access is None:
            return JSONResponse({"error": who.reason}, status_code=403)
        return who

    def _endpoint(answer: Callable[[Request, Registry], Any], *, services: bool = False) -> Callable[[Request], Any]:
        async def handle(request: Request) -> JSONResponse:
            who = await _caller(request, services)
            if isinstance(who, JSONResponse):
                return who
            request.state.who = who
            if request.method == "POST":
                try:
                    request.state.payload = await request.json()
                except ValueError:
                    return JSONResponse({"error": "the body must be JSON"}, status_code=400)
            try:
                body = await anyio.to_thread.run_sync(lambda: answer(request, open_registry(who)))
            except (BadRequest, ValueError, InvalidDecision) as e:
                return JSONResponse({"error": str(e)[:300]}, status_code=400)
            except Forbidden as e:
                return JSONResponse({"error": str(e)[:300]}, status_code=403)
            except tenancy.UnknownOrganization as e:
                return JSONResponse({"error": str(e)[:300]}, status_code=403)
            except (ChangeNotFound, NotFound) as e:
                return JSONResponse({"error": str(e)[:300]}, status_code=404)
            return JSONResponse(body, headers={"cache-control": "no-store"})

        return handle

    def inbox(request: Request, reg: Registry) -> Any:
        changes = _many(request, "change")
        if any(not CHANGE.match(c) for c in changes):
            raise BadRequest("change: CHG-n")
        return session_inbox.read(reg, _one(request, "since"), changes=changes, limit=_limit(request))

    def decision_changes(request: Request, reg: Registry) -> Any:
        return reg.changes_since(
            _one(request, "since"),
            project=_one(request, "project"),
            app=_one(request, "app"),
            scope=_one(request, "scope"),
            limit=_limit(request),
        )

    def change_context(request: Request, reg: Registry) -> Any:
        change = _one(request, "change")
        if change is not None and not CHANGE.match(change):
            raise BadRequest("change: CHG-n")
        return context.reconstruct(reg, change, paths=_many(request, "path"), components=_many(request, "component"))

    def decision_hints(request: Request, reg: Registry) -> Any:
        """P2, DP8: tekst prośby tylko w treści POST — adres trafia do logów pośredników."""
        payload = request.state.payload
        if not isinstance(payload, dict) or not isinstance(payload.get("text"), str):
            raise BadRequest("text: the words of the prompt (a string)")
        paths = payload.get("paths") or []
        project = payload.get("project")
        if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
            raise BadRequest("paths: a list of file paths")
        if project is not None and not isinstance(project, str):
            raise BadRequest("project: a string")
        raw_source = payload.get("source")
        source = raw_source if isinstance(raw_source, str) else "api"
        return hints.decision_hints(reg, payload["text"], project=project, paths=paths, source=source)

    def decisions(request: Request, reg: Registry) -> Any:
        """P1: rejestr z filtrami jak w konsoli (project, kind, type, status, from, to, q)."""
        raw = {k: v for k in ("project", "kind", "type", "status", "from", "to", "q") if (v := _one(request, k))}
        return decision_views.listing(reg, decision_views.Filters.parse(raw), limit=_limit(request))

    def decision(request: Request, reg: Registry) -> Any:
        found = decision_views.one(reg, request.path_params["decision_id"])
        if found is None:
            raise NotFound("No such decision.")
        return found

    def guardian_pending(request: Request, reg: Registry) -> Any:
        return guardian.pending_report(reg)

    def related(request: Request, reg: Registry) -> Any:
        """P9: panel w zadaniu Jiry i makro w Confluence."""
        return atlassian.related(reg, issue=_one(request, "issue"), page=_one(request, "page"), limit=_limit(request))

    def drafts(request: Request, reg: Registry) -> Any:
        """P9: „Record decision” z Jiry albo Confluence — szkic, który człowiek zatwierdza w konsoli."""
        who: mcp_auth.Caller = request.state.who
        if who.access not in ("draft", "write") or who.kind == "service":
            raise Forbidden("This token reads only; issue one with the draft scope on the Connect page.")
        return atlassian.draft(reg, request.state.payload, by={"sub": who.sub, "name": who.name})

    return [
        Route(f"{PREFIX}/inbox", _endpoint(inbox), methods=["GET"]),
        Route(f"{PREFIX}/guardian/pending", _endpoint(guardian_pending), methods=["GET"]),
        Route(f"{PREFIX}/hints", _endpoint(decision_hints), methods=["POST"]),
        Route(f"{PREFIX}/decisions/changes", _endpoint(decision_changes, services=True), methods=["GET"]),
        Route(f"{PREFIX}/decisions", _endpoint(decisions), methods=["GET"]),
        Route(f"{PREFIX}/decisions/{{decision_id:str}}", _endpoint(decision), methods=["GET"]),
        Route(f"{PREFIX}/context", _endpoint(change_context), methods=["GET"]),
        Route(f"{PREFIX}/related", _endpoint(related), methods=["GET"]),
        Route(f"{PREFIX}/drafts", _endpoint(drafts), methods=["POST"]),
    ]
