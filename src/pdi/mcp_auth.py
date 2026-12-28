"""Autoryzacja zdalnego serwera MCP pdi tokenami suity (docs/plan-mcp-zdalny.md; ADR 17).

pdi jest tu tylko serwerem zasobów DI Decision: tokeny wydaje Keycloak z `dbqm45/di-identity` (realm `suite`), a
Claude Code loguje osobę klientem publicznym `di-decision-mcp` (PKCE), a polecenie `tf login` fabryki (tf, S4)
klientem `di-agent-factory-cli` (kod urządzenia); oba wydają tokeny tylko dla DI Decision (`PERSON_CLIENTS`). Token
dostępu sprawdzany tutaj: RS256 z kluczem z JWKS wystawcy (nigdy wskazanym przez sam token), `iss`, `aud`
(`di-decision`), `azp`, `exp`. Bez e-maila (DI3).

Dostęp jak w konsoli (`suite_login.access`): członek organizacji `PDI_SUITE_ORGANIZATION`; `editor` i `admin` mogą
też zapisywać, `viewer` tylko czyta. Agent (DI4: `kind` agent z właścicielem) tylko czyta, bez względu na role.

Token osobisty (`pdi_pat_…`, P3b, `pdi.personal_tokens`) dla klienta bez OAuth: wydany w konsoli, sprawdzany tu
z pliku; daje odczyt i szkic (editor, admin przy wydaniu) albo tylko odczyt (viewer), nigdy zapis decyzji (`allowed`).

Kilka organizacji (docs/plan-wielodostepnosc.md, decyzja 4; tylko gdy instalacja ma ich rejestry, `has`): organizacja
z tokenu, bez zgadywania. Token z rolą w jednej organizacji działa w niej; z rolami w kilku dostaje odmowę z instrukcją
zalogowania klienta zakresem `openid organization:<alias>`. Token osobisty należy do organizacji, w której rejestrze
leży. Konto usługowe czyta organizację z claimu, a bez claimu organizację domyślną, jak dotąd.

Konto usługowe innej aplikacji suity (ADR 17 §2.4: token `client_credentials`, `client_id` = `azp`, użytkownik
`service-account-<klient>`) tylko z klienta na liście `PDI_SERVICE_CLIENTS` i tylko w API do odczytu (`read_api`),
z rolą `decisions-reader` w `resource_access.di-decision`; narzędzia MCP i konsola nigdy go nie przyjmują.
"""

from __future__ import annotations

import time
import urllib.parse
from collections.abc import Callable, Iterable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Literal

import anyio.to_thread
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.transport_security import TransportSecuritySettings

from pdi import personal_tokens
from pdi.suite_login import (
    CLOCK_SKEW_SECONDS,
    Http,
    SuiteSignInError,
    UnknownKey,
    UrllibHttp,
    _strings,
    client_roles,
    organizations,
    signed_claims,
)

DEFAULT_PORT = 8790
LOOPBACK = "127.0.0.1"
AUDIENCE = "di-decision"
CLIENT_ID = "di-decision-mcp"
# Klienci publiczni DI Identity, z których przyjmujemy token osoby: MCP (Claude Code) i `tf login` (DI Agent Factory,
# kod urządzenia, dbqm45/di-identity). Oba niosą tylko role i odbiorcę `di-decision`.
PERSON_CLIENTS = (CLIENT_ID, "di-agent-factory-cli")
# Zakresy, o które prosi klient MCP (`scopes_supported` w metadanych zasobu): bez nich wziąłby całą listę wystawcy, z
# `email` (DI3), i Keycloak odmówiłby logowania. `organization:*` daje claim `organization` także osobie w kilku
# organizacjach (dziś lista, po przejściu na role per organizacja obiekt z rolami); nigdy z `organization:<alias>`.
SCOPES = ["openid", "organization:*"]
# Zakresy, których serwer wymaga w tokenie: tylko `openid`. Członkostwo i role sprawdza `caller()` z claimów, a tokeny
# agentów (`client_credentials`) i tokeny sprzed zmiany nie muszą nieść `organization:*` w `scope`.
REQUIRED_SCOPES = ["openid"]
DISCOVERY_TTL_SECONDS = 3600
JWKS_REFRESH_SECONDS = 300
# Klucze z JWKS trzymane najwyżej tyle: klucz, który wystawca przestał publikować (zmiana klucza, dbqm45/di-identity
# docs/plan-zmiana-klucza.md), przestaje działać najpóźniej po godzinie, nawet gdy nikt nie przyśle nieznanego `kid`.
JWKS_TTL_SECONDS = 3600

# write — zapis (editor, admin przez suitę); draft — odczyt i szkic (token osobisty, P3b); read — tylko odczyt.
Access = Literal["write", "draft", "read"]
SERVICE_ROLE = "decisions-reader"


@dataclass(frozen=True)
class McpAuthConfig:
    issuer: str
    organization: str
    resource_url: str
    audience: str = AUDIENCE
    person_clients: tuple[str, ...] = PERSON_CLIENTS
    listen: str = LOOPBACK
    port: int = DEFAULT_PORT
    service_clients: tuple[str, ...] = ()

    def transport_security(self) -> TransportSecuritySettings | None:
        """Ochrona przed DNS rebinding za proxy: tylko publiczny host i jego origin.

        None lokalnie: SDK sam ją włącza dla 127.0.0.1 (Host i Origin tylko localhost)."""
        parts = urllib.parse.urlsplit(self.resource_url)
        if parts.scheme != "https":
            return None
        return TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[parts.netloc],
            allowed_origins=[f"{parts.scheme}://{parts.netloc}"],
        )


def config_from_env(env: Mapping[str, str]) -> McpAuthConfig | None:
    """Ustawienia z `PDI_SUITE_ISSUER`, `PDI_SUITE_ORGANIZATION`, `PDI_MCP_PORT`, `PDI_MCP_PUBLIC_URL` i
    `PDI_MCP_LISTEN`; None bez wystawcy. Wystawca https, http tylko na localhost.

    Lokalnie serwer słucha na 127.0.0.1, a zasobem jest `http://127.0.0.1:<port>/mcp`. Za proxy TLS (kontener na
    serwerze) `PDI_MCP_PUBLIC_URL` to publiczny adres https bez ścieżki: zasobem jest `<adres>/mcp`, a Host i Origin
    żądań muszą być tym adresem. Nasłuch poza 127.0.0.1 (`PDI_MCP_LISTEN`, np. 0.0.0.0) tylko z publicznym adresem."""
    issuer = (env.get("PDI_SUITE_ISSUER") or "").strip()
    if not issuer:
        return None
    organization = (env.get("PDI_SUITE_ORGANIZATION") or "").strip()
    if not organization:
        raise ValueError("Zdalny serwer MCP wymaga także PDI_SUITE_ORGANIZATION.")
    parts = urllib.parse.urlsplit(issuer)
    local = parts.hostname in ("localhost", "127.0.0.1")
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise ValueError("PDI_SUITE_ISSUER musi być https (http tylko na localhost).")
    port = int((env.get("PDI_MCP_PORT") or "").strip() or DEFAULT_PORT)
    listen = (env.get("PDI_MCP_LISTEN") or "").strip() or LOOPBACK
    public = (env.get("PDI_MCP_PUBLIC_URL") or "").strip()
    if not public:
        if listen != LOOPBACK:
            raise ValueError(
                "Nasłuch poza 127.0.0.1 (PDI_MCP_LISTEN) wymaga PDI_MCP_PUBLIC_URL: adresu https za proxy."
            )
        resource_url = f"http://{LOOPBACK}:{port}/mcp"
    else:
        site = urllib.parse.urlsplit(public)
        if site.scheme != "https":
            raise ValueError("PDI_MCP_PUBLIC_URL musi być https.")
        if (
            not site.hostname
            or site.username
            or site.password
            or site.path not in ("", "/")
            or site.query
            or site.fragment
        ):
            raise ValueError("PDI_MCP_PUBLIC_URL to sam adres https bez ścieżki, np. https://mcp.example.com.")
        resource_url = f"https://{site.netloc}/mcp"
    services = tuple(s.strip() for s in (env.get("PDI_SERVICE_CLIENTS") or "").split(",") if s.strip())
    if any(s in PERSON_CLIENTS or s.startswith("agent-") for s in services):
        raise ValueError("PDI_SERVICE_CLIENTS to klienci aplikacji suity (np. di-definition), nie MCP ani agenci.")
    return McpAuthConfig(
        issuer=issuer,
        organization=organization,
        resource_url=resource_url,
        listen=listen,
        port=port,
        service_clients=services,
    )


def is_service(claims: Mapping[str, Any]) -> bool:
    """Token konta usługowego aplikacji (Keycloak: `client_id` = `azp`, użytkownik `service-account-<klient>`)."""
    azp = claims.get("azp")
    return (
        claims.get("kind") is None
        and isinstance(azp, str)
        and bool(azp)
        and claims.get("client_id") == azp
        and claims.get("preferred_username") == f"service-account-{azp}"
    )


def service_roles(claims: Mapping[str, Any], audience: str = AUDIENCE) -> tuple[str, ...]:
    """Role konta usługowego w kliencie `audience`, z `resource_access` (konto usługowe nie należy do organizacji)."""
    access = claims.get("resource_access")
    own = access.get(audience) if isinstance(access, dict) else None
    return _strings(own.get("roles")) if isinstance(own, dict) else ()


@dataclass(frozen=True)
class Caller:
    """Kto woła narzędzie: `access` None oznacza odmowę z powodem `reason` (po angielsku, jak w konsoli)."""

    sub: str
    name: str
    kind: Literal["person", "agent", "service"]
    access: Access | None
    reason: str = ""
    organization: str = ""  # organizacja, w której woła (pusta przy odmowie); jej rejestr dostaje narzędzie


# Zapis, który wolno każdej roli i agentowi (decyzja 5 planu AN2): zgłosić awarię ma być łatwo. Rozwiązanie
# incydentu i decyzja o reakcji zostają dla człowieka z rolą editor albo admin (DI4).
OPEN_TO_EVERY_ROLE = frozenset({"open_incident"})


def allowed(who: Caller, tool: str, *, read_only: bool) -> bool:
    """Czy `who` może wołać narzędzie: zapis — wszystko; szkic — odczyt i `DRAFT_TOOLS`; odczyt — odczyt; każdy
    z dostępem — też `OPEN_TO_EVERY_ROLE`."""
    if who.access is not None and tool in OPEN_TO_EVERY_ROLE:
        return True
    if who.access == "write":
        return True
    if who.access == "draft":
        return read_only or tool in personal_tokens.DRAFT_TOOLS
    return who.access == "read" and read_only


# Sprawdzanie, czy organizacja inna niż domyślna ma tu rejestr; None — instalacja ma tylko organizację domyślną.
Has = Callable[[str], bool] | None
PERSONAL_ORGANIZATION = "pdi_organization"  # claim tylko z tokenu osobistego: organizacja jego rejestru
SEVERAL = (
    "Your suite account has a role in DI Decision in more than one organization, so pdi does not know which one you "
    "mean. Sign the client in again with the scope `openid organization:<alias>` of one organization; the Connect page "
    "of the pdi console shows the setup for the organization you work in there."
)


def _usable(alias: str, config: McpAuthConfig, has: Has) -> bool:
    return alias == config.organization or (has is not None and alias != "" and has(alias))


def caller(claims: Mapping[str, Any], config: McpAuthConfig, has: Has = None) -> Caller:
    sub = str(claims.get("sub") or "")
    name = next(
        (v for v in (claims.get("name"), claims.get("preferred_username")) if isinstance(v, str) and v.strip()), sub
    )
    if claims.get(personal_tokens.CLAIM):
        # Token osobisty (P3b): zakres nadany przy wydaniu w konsoli; claimy składa tylko SuiteTokenVerifier.
        scope = claims.get("pdi_scope")
        access: Access = "draft" if scope == "draft" else "read"
        home = str(claims.get(PERSONAL_ORGANIZATION) or config.organization)
        return Caller(sub=sub, name=name.strip()[:200], kind="person", access=access, organization=home)
    if is_service(claims):
        # Narzędzia MCP są dla osób i agentów; aplikacja czyta tylko przez API (`service_caller`).
        return Caller(
            sub=sub,
            name=str(claims.get("azp"))[:200],
            kind="service",
            access=None,
            reason="Suite applications read pdi through its read API, not through MCP tools.",
        )
    kind: Literal["person", "agent"] = "agent" if claims.get("kind") == "agent" else "person"

    def refused(reason: str) -> Caller:
        return Caller(sub=sub, name=name.strip()[:200], kind=kind, access=None, reason=reason)

    def level(roles: tuple[str, ...]) -> Access | None:
        if "admin" in roles or "editor" in roles:
            return "write"
        return "read" if "viewer" in roles else None

    aliases = organizations(claims.get("organization"))
    usable = [a for a in aliases if _usable(a, config, has)]
    found = {a: lvl for a in usable if (lvl := level(client_roles(claims, a, config.audience))) is not None}
    if not found:
        if config.organization not in aliases and not usable:
            return refused("Your suite account is not a member of the organization that uses this pdi.")
        return refused("Your suite account has no role in DI Decision. Ask an administrator to grant you one.")
    if len(found) > 1:
        return refused(SEVERAL)  # decyzja 4: bez zgadywania, która to organizacja
    ((home, access),) = found.items()
    if kind == "agent":
        access = "read"  # AI szkicuje, człowiek zatwierdza: agent nigdy nie zapisuje.
    return Caller(sub=sub, name=name.strip()[:200], kind=kind, access=access, organization=home)


def service_caller(claims: Mapping[str, Any], config: McpAuthConfig, has: Has = None) -> Caller:
    """Konto usługowe aplikacji suity w API do odczytu: klient z `PDI_SERVICE_CLIENTS` z rolą `decisions-reader`.

    Czyta organizację z claimu `organization` (konto usługowe w niej, token z `organization:<alias>`); bez claimu
    organizację domyślną, jak dotąd. Kilka organizacji albo organizacja bez rejestru: odmowa."""
    azp = str(claims.get("azp") or "")
    sub = str(claims.get("sub") or "")
    aliases = organizations(claims.get("organization"))
    if len(aliases) > 1:
        return Caller(
            sub=sub, name=azp[:200], kind="service", access=None,
            reason="Ask for a token of one organization: scope organization:<alias>.",
        )  # fmt: skip
    home = aliases[0] if aliases else config.organization
    if not _usable(home, config, has):
        return Caller(sub=sub, name=azp[:200], kind="service", access=None, reason="This application may not read pdi.")
    if azp not in config.service_clients:
        return Caller(sub=sub, name=azp[:200], kind="service", access=None, reason="This application may not read pdi.")
    if SERVICE_ROLE not in service_roles(claims, config.audience):
        return Caller(
            sub=sub,
            name=azp[:200],
            kind="service",
            access=None,
            reason=f"The application's service account has no role {SERVICE_ROLE} in DI Decision.",
        )
    return Caller(sub=sub, name=azp[:200], kind="service", access="read", organization=home)


class SuiteTokenVerifier(TokenVerifier):
    """Sprawdza token dostępu suity; None (→ 401) dla każdego tokenu, którego nie przyjmuje. Bez tokenu w logach."""

    def __init__(
        self,
        config: McpAuthConfig,
        *,
        http: Http | None = None,
        now: Callable[[], float] = time.time,
        personal: Callable[[], Iterable[tuple[str, personal_tokens.PersonalTokens]] | personal_tokens.PersonalTokens]
        | None = None,
    ) -> None:
        self.config = config
        self.http: Http = http or UrllibHttp()
        self.now = now
        self.personal = personal
        self._discovery: tuple[dict[str, Any], float] | None = None
        self._keys: tuple[Any, float] | None = None

    def _jwks_uri(self) -> str:
        if self._discovery and self.now() - self._discovery[1] < DISCOVERY_TTL_SECONDS:
            return str(self._discovery[0]["jwks_uri"])
        meta = self.http.get_json(f"{self.config.issuer.rstrip('/')}/.well-known/openid-configuration")
        if (
            not isinstance(meta, dict)
            or meta.get("issuer") != self.config.issuer
            or not isinstance(meta.get("jwks_uri"), str)
        ):
            raise SuiteSignInError("metadane wystawcy się nie zgadzają")
        self._discovery = (meta, self.now())
        return str(meta["jwks_uri"])

    def _fetch_keys(self) -> Any:
        jwks = self.http.get_json(self._jwks_uri())
        keys = jwks.get("keys") if isinstance(jwks, dict) else None
        self._keys = (keys, self.now())
        return keys

    def _cached_keys(self) -> Any:
        if self._keys and self.now() - self._keys[1] < JWKS_TTL_SECONDS:
            return self._keys[0]
        try:
            return self._fetch_keys()
        except SuiteSignInError:
            if not self._keys:
                raise
            # Wystawca nie odpowiada: zostają poprzednie klucze, następna próba za JWKS_REFRESH_SECONDS.
            self._keys = (self._keys[0], self.now() - JWKS_TTL_SECONDS + JWKS_REFRESH_SECONDS)
            return self._keys[0]

    def _claims(self, token: str) -> dict[str, Any]:
        keys = self._cached_keys()
        try:
            return signed_claims(token, keys)
        except UnknownKey:
            # Po rotacji kluczy wystawcy: pobrać JWKS jeszcze raz, ale nie częściej niż co JWKS_REFRESH_SECONDS.
            if self._keys and self.now() - self._keys[1] < JWKS_REFRESH_SECONDS:
                raise
            return signed_claims(token, self._fetch_keys())

    def _personal(self, token: str) -> AccessToken | None:
        """Token osobisty z rejestru jednej z organizacji (`personal`: alias i plik tokenów każdej); należy do tej,
        w której rejestrze leży."""
        found = self.personal() if self.personal is not None else ()
        if isinstance(found, personal_tokens.PersonalTokens):  # jeden plik: organizacja domyślna
            found = [(self.config.organization, found)]
        for alias, store in found:
            entry = store.check(token)
            if entry is None:
                continue
            return AccessToken(
                token=token,
                client_id=personal_tokens.CLIENT_ID,
                scopes=list(REQUIRED_SCOPES),
                expires_at=int(entry.expires_at),
                subject=entry.sub,
                claims={**personal_tokens.claims(entry), PERSONAL_ORGANIZATION: alias},
            )
        return None

    def check(self, token: str) -> AccessToken | None:
        if token.startswith(personal_tokens.PREFIX):
            try:
                return self._personal(token)
            except (OSError, RuntimeError):  # brak rejestru albo pliku: token nie przechodzi
                return None
        try:
            claims = self._claims(token)
        except (SuiteSignInError, ValueError):
            return None
        if personal_tokens.CLAIM in claims or "pdi_scope" in claims or PERSONAL_ORGANIZATION in claims:
            return None  # te claimy nadaje tylko pdi tokenowi osobistemu
        c = self.config
        exp = claims.get("exp")
        sub = claims.get("sub")
        azp = claims.get("azp")
        if claims.get("iss") != c.issuer or c.audience not in _strings(claims.get("aud")):
            return None
        if not isinstance(exp, int | float) or exp + CLOCK_SKEW_SECONDS < self.now():
            return None
        if not isinstance(sub, str) or not sub or len(sub) > 200 or not isinstance(azp, str):
            return None
        if claims.get("kind") == "agent":
            # DI4: agent zawsze z właścicielem; wydany jego własnemu klientowi `agent-<persona>-<organizacja>`.
            if not isinstance(claims.get("owner"), str) or not claims["owner"] or not azp.startswith("agent-"):
                return None
        elif is_service(claims):
            if azp not in c.service_clients:
                return None
        elif azp not in c.person_clients:
            return None
        scope = claims.get("scope")
        scopes = scope.split() if isinstance(scope, str) else []
        return AccessToken(token=token, client_id=azp, scopes=scopes, expires_at=int(exp), subject=sub, claims=claims)

    async def verify_token(self, token: str) -> AccessToken | None:
        return await anyio.to_thread.run_sync(self.check, token)


current_caller: ContextVar[Caller | None] = ContextVar("pdi_mcp_caller", default=None)
"""Osoba z tokenu na czas jednego wywołania narzędzia przez HTTP; None w stdio."""
