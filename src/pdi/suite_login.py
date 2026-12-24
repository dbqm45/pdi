"""Logowanie do konsoli pdi przez tożsamość suity (docs/plan-konsola-tozsamosc.md; ADR 17 §3, krok 4).

Kod autoryzacji z PKCE wobec `dbqm45/di-identity` (Keycloak, realm `suite`, klient `di-decision`). ID token sprawdzany
tutaj: tylko RS256, klucz z JWKS wystawcy (nigdy wskazany przez sam token), `iss`, `aud`, `azp`, `exp`, `nonce` —
te same zasady co w DI Release Control, DI Definition i DI Release. Token nie niesie e-maila (DI3).

Dostęp: członek organizacji `PDI_SUITE_ORGANIZATION` z rolą klienta — `editor` albo `admin` decyduje przyciskami,
`viewer` tylko czyta. Z rejestrami innych organizacji (`usable`, docs/plan-wielodostepnosc.md, krok 3) także osoba
z rolą w innej organizacji; sesja zna wtedy wszystkie organizacje osoby z jej rolą w każdej i organizację bieżącą.
Sesje w pamięci procesu: restart konsoli wymaga ponownego logowania. Konsola jako usługa (DA4,
docs/plan-da4-konsola-uslugi.md) podaje plik sesji (`store`): sesje przeżywają restart kontenera, a w pliku są tylko
skróty SHA-256 identyfikatorów z ciasteczek, nigdy same identyfikatory.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Literal, Protocol, cast

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

DEFAULT_CLIENT_ID = "di-decision"
CLOCK_SKEW_SECONDS = 60
# `organization:*` daje claim `organization` także osobie w kilku organizacjach: dziś listę aliasów, po przejściu na
# role per organizacja obiekt po aliasie z rolami. Nigdy razem z `organization:<alias>` (Keycloak: `invalid_scope`).
SCOPE = "openid profile organization:*"
TIMEOUT_SECONDS = 5
LOGIN_TTL_SECONDS = 10 * 60
SESSION_TTL_SECONDS = 12 * 60 * 60
MAX_RESPONSE = 256 * 1024
# Format pliku sesji z organizacją (wielodostępność, krok 3). Leży w nowym pliku (`sessions-v2.json`): starszy obraz
# czytałby sesję osoby z innej firmy jako dostęp do rejestru domyślnego, więc po wycofaniu nie może jej zobaczyć.
SESSIONS_VERSION = 2

Access = Literal["decide", "read"]


class SuiteSignInError(Exception):
    """Wystawca odmówił albo odpowiedział czymś, czego klient nie przyjmuje (502); bez tokenu w treści."""


class UnknownKey(SuiteSignInError):
    """Token podpisany kluczem, którego nie ma w JWKS wystawcy (może być po rotacji kluczy)."""


class Refused(Exception):
    """Osoba zalogowana, ale bez dostępu do konsoli (403): spoza organizacji albo bez roli."""


@dataclass(frozen=True)
class SuiteConfig:
    issuer: str
    client_id: str
    client_secret: str
    organization: str


@dataclass(frozen=True)
class Person:
    sub: str
    name: str
    organizations: tuple[str, ...]
    roles: tuple[str, ...]  # role w organizacji domyślnej (`SuiteConfig.organization`)
    # Role w każdej organizacji z claimu, po aliasie (wielodostępność, krok 3); nie bierze udziału w porównaniu.
    roles_in: tuple[tuple[str, tuple[str, ...]], ...] = field(default=(), compare=False)


@dataclass(frozen=True)
class Membership:
    """Dostęp osoby w jednej organizacji tej instalacji: `access` i rola admin w DI Decision."""

    organization: str
    access: Access
    admin: bool = False


@dataclass(frozen=True)
class Checks:
    state: str
    nonce: str
    verifier: str


class Http(Protocol):
    def get_json(self, url: str) -> Any: ...

    def post_form(self, url: str, data: dict[str, str]) -> Any: ...


class UrllibHttp:
    """Prawdziwe żądania do wystawcy: JSON, limit czasu i rozmiaru, bez przekierowań do innych hostów."""

    timeout: float = TIMEOUT_SECONDS

    def _read(self, req: urllib.request.Request) -> Any:
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310 — adres wystawcy z konfiguracji
                body = resp.read(MAX_RESPONSE + 1)
        except urllib.error.HTTPError as e:
            raise SuiteSignInError(f"{urllib.parse.urlsplit(req.full_url).path}: HTTP {e.code}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise SuiteSignInError(f"wystawca nieosiągalny: {type(e).__name__}") from e
        if len(body) > MAX_RESPONSE:
            raise SuiteSignInError("odpowiedź wystawcy za duża")
        try:
            return json.loads(body)
        except ValueError as e:
            raise SuiteSignInError("odpowiedź wystawcy to nie JSON") from e

    def get_json(self, url: str) -> Any:
        return self._read(urllib.request.Request(url, headers={"accept": "application/json"}))  # noqa: S310

    def post_form(self, url: str, data: dict[str, str]) -> Any:
        body = urllib.parse.urlencode(data).encode()
        headers = {"accept": "application/json", "content-type": "application/x-www-form-urlencoded"}
        return self._read(urllib.request.Request(url, data=body, headers=headers, method="POST"))  # noqa: S310


def config_from_env(env: Mapping[str, str]) -> SuiteConfig | None:
    """Ustawienia z `PDI_SUITE_*`; None, gdy logowanie przez suitę jest wyłączone.

    Połowiczne albo niebezpieczne ustawienia → ValueError."""
    issuer = (env.get("PDI_SUITE_ISSUER") or "").strip()
    secret = (env.get("PDI_SUITE_CLIENT_SECRET") or "").strip()
    organization = (env.get("PDI_SUITE_ORGANIZATION") or "").strip()
    if not issuer and not secret and not organization:
        return None
    missing = [k for k, v in (("PDI_SUITE_ISSUER", issuer), ("PDI_SUITE_CLIENT_SECRET", secret),
                              ("PDI_SUITE_ORGANIZATION", organization)) if not v]  # fmt: skip
    if missing:
        raise ValueError(f"Logowanie przez suitę wymaga także: {', '.join(missing)}.")
    parts = urllib.parse.urlsplit(issuer)
    local = parts.hostname in ("localhost", "127.0.0.1")
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise ValueError("PDI_SUITE_ISSUER musi być https (http tylko na localhost).")
    client_id = (env.get("PDI_SUITE_CLIENT_ID") or "").strip() or DEFAULT_CLIENT_ID
    return SuiteConfig(issuer=issuer, client_id=client_id, client_secret=secret, organization=organization)


def access(person: Person, config: SuiteConfig) -> Access:
    """Co osoba może w konsoli: `decide` (editor, admin), `read` (viewer); inaczej Refused z powodem."""
    if config.organization not in person.organizations:
        raise Refused("Your suite account is not a member of the organization that uses this pdi console.")
    if "admin" in person.roles or "editor" in person.roles:
        return "decide"
    if "viewer" in person.roles:
        return "read"
    raise Refused("Your suite account has no role in DI Decision. Ask an administrator to grant you one.")


def _level(roles: tuple[str, ...]) -> Access | None:
    if "admin" in roles or "editor" in roles:
        return "decide"
    if "viewer" in roles:
        return "read"
    return None


def memberships(
    person: Person, config: SuiteConfig, usable: Callable[[str], bool] | None = None
) -> tuple[Membership, ...]:
    """Organizacje, do których osoba wchodzi w tej konsoli, według aliasu (docs/plan-wielodostepnosc.md, decyzja 3).

    Organizacja domyślna jak w `access`. Inna tylko z rolą w DI Decision i tylko wtedy, gdy `usable(alias)` ją przyjmie
    (instalacja ma na nią miejsce; pierwsze logowanie zakłada rejestr, decyzja 2). Bez `usable` jest tylko domyślna.
    Brak każdej daje Refused z tym samym powodem co dziś."""
    found: dict[str, Membership] = {}
    if config.organization in person.organizations:
        level = _level(person.roles)
        if level is not None:
            found[config.organization] = Membership(config.organization, level, "admin" in person.roles)
    for alias, roles in person.roles_in:
        level = _level(roles)
        if alias == config.organization or alias in found or level is None or usable is None:
            continue
        if usable(alias):
            found[alias] = Membership(alias, level, "admin" in roles)
    if not found:
        access(person, config)  # ten sam powód odmowy co przy jednej organizacji
        raise Refused("Your suite account has no role in DI Decision. Ask an administrator to grant you one.")
    return tuple(found[k] for k in sorted(found))


def _stored_access(value: Any) -> Access:
    if value not in ("decide", "read"):
        raise ValueError("access")
    return cast(Access, value)


def _b64decode(segment: str) -> bytes:
    if not segment or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for c in segment):
        raise SuiteSignInError("ID token to nie JWT")
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def _json_part(segment: str) -> dict[str, Any]:
    try:
        value = json.loads(_b64decode(segment))
    except ValueError as e:
        raise SuiteSignInError("ID token to nie JSON") from e
    if not isinstance(value, dict):
        raise SuiteSignInError("ID token to nie obiekt JSON")
    return value


def _strings(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list):
        return tuple(v for v in value if isinstance(v, str))
    return ()


def organizations(value: Any) -> tuple[str, ...]:
    """Aliasy organizacji z claimu `organization`: dziś lista aliasów, po przejściu na role per organizacja obiekt
    po aliasie (docs/plan-konsola-tozsamosc.md, „Role per organizacja”). Każdy inny kształt to brak organizacji."""
    if isinstance(value, dict):
        return tuple(k for k in value if isinstance(k, str) and k)
    return _strings(value)


def client_roles(claims: Mapping[str, Any], organization: str, client_id: str) -> tuple[str, ...]:
    """Role klienta `client_id` w organizacji `organization`.

    Tylko z `organization[<alias>].resource_access.<klient>.roles`, gdy claim jest obiektem. Zwykłego
    `resource_access` nie czyta (krok 6 planu ról per organizacja), a claim w postaci listy daje członkostwo bez ról.
    Nigdy role innej organizacji."""
    org_claim = claims.get("organization")
    entry = org_claim.get(organization) if isinstance(org_claim, dict) else None
    nested = entry.get("resource_access") if isinstance(entry, dict) else None
    own = nested.get(client_id) if isinstance(nested, dict) else None
    return _strings(own.get("roles")) if isinstance(own, dict) else ()


def signed_claims(token: str, keys: Any) -> dict[str, Any]:
    """Treść JWT podpisanego RS256 kluczem z JWKS wystawcy (`keys`), wybranym po `kid`; inaczej SuiteSignInError.

    Klucz nigdy nie pochodzi z samego tokenu; `alg` musi być RS256. Roszczeń (`iss`, `aud`, `exp`) nie sprawdza."""
    parts = token.split(".")
    if len(parts) != 3:
        raise SuiteSignInError("ID token to nie JWT")
    header = _json_part(parts[0])
    if header.get("alg") != "RS256":
        raise SuiteSignInError("ID token nie jest podpisany RS256")
    jwk = next(
        (k for k in keys or [] if isinstance(k, dict) and k.get("kid") == header.get("kid") and k.get("kty") == "RSA"),
        None,
    )
    if jwk is None or not isinstance(jwk.get("n"), str) or not isinstance(jwk.get("e"), str):
        raise UnknownKey("ID token podpisany nieznanym kluczem")
    public = rsa.RSAPublicNumbers(
        e=int.from_bytes(_b64decode(jwk["e"]), "big"), n=int.from_bytes(_b64decode(jwk["n"]), "big")
    ).public_key()
    try:
        public.verify(_b64decode(parts[2]), f"{parts[0]}.{parts[1]}".encode(), padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature as e:
        raise SuiteSignInError("podpis ID tokenu się nie zgadza") from e
    return _json_part(parts[1])


def _random() -> str:
    return secrets.token_urlsafe(32)


class SuiteClient:
    """Klient jednego wystawcy: `start()` daje adres logowania i sprawdziany, `finish()` sprawdza ID token."""

    def __init__(self, config: SuiteConfig, *, redirect_uri: str, http: Http | None = None,
                 now: Callable[[], float] = time.time) -> None:  # fmt: skip
        self.config = config
        self.redirect_uri = redirect_uri
        self.http: Http = http or UrllibHttp()
        self.now = now
        self._discovery: tuple[dict[str, Any], float] | None = None

    def _discover(self) -> dict[str, Any]:
        if self._discovery and self.now() - self._discovery[1] < 3600:
            return self._discovery[0]
        meta = self.http.get_json(f"{self.config.issuer.rstrip('/')}/.well-known/openid-configuration")
        if not isinstance(meta, dict) or meta.get("issuer") != self.config.issuer:
            raise SuiteSignInError("wystawca podaje inny issuer")
        for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
            if not isinstance(meta.get(key), str):
                raise SuiteSignInError(f"metadane wystawcy bez {key}")
        self._discovery = (meta, self.now())
        return meta

    def token_endpoint(self) -> str:
        """Adres tokenów wystawcy z jego metadanych (np. dla tokenu konta usługowego konsoli)."""
        return str(self._discover()["token_endpoint"])

    def start(self) -> tuple[str, Checks]:
        meta = self._discover()
        checks = Checks(state=_random(), nonce=_random(), verifier=_random())
        challenge = base64.urlsafe_b64encode(hashlib.sha256(checks.verifier.encode()).digest()).rstrip(b"=").decode()
        query = urllib.parse.urlencode({
            "client_id": self.config.client_id,
            "response_type": "code",
            "scope": SCOPE,
            "redirect_uri": self.redirect_uri,
            "state": checks.state,
            "nonce": checks.nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        })  # fmt: skip
        return f"{meta['authorization_endpoint']}?{query}", checks

    def finish(self, code: str, checks: Checks) -> Person:
        meta = self._discover()
        tokens = self.http.post_form(meta["token_endpoint"], {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.redirect_uri,
            "client_id": self.config.client_id,
            "client_secret": self.config.client_secret,
            "code_verifier": checks.verifier,
        })  # fmt: skip
        id_token = tokens.get("id_token") if isinstance(tokens, dict) else None
        if not isinstance(id_token, str):
            raise SuiteSignInError("wystawca nie dał ID tokenu")
        jwks = self.http.get_json(meta["jwks_uri"])
        claims = signed_claims(id_token, jwks.get("keys") if isinstance(jwks, dict) else None)
        if claims.get("iss") != self.config.issuer:
            raise SuiteSignInError("ID token od innego wystawcy")
        if self.config.client_id not in _strings(claims.get("aud")):
            raise SuiteSignInError("ID token dla innej aplikacji")
        # Keycloak dopisuje do `aud` każdą aplikację, w której osoba ma role; `azp` mówi, komu go wydano.
        if "azp" in claims and claims["azp"] != self.config.client_id:
            raise SuiteSignInError("ID token wydany innej aplikacji")
        exp = claims.get("exp")
        if not isinstance(exp, int | float) or exp + CLOCK_SKEW_SECONDS < self.now():
            raise SuiteSignInError("ID token wygasł")
        nonce = claims.get("nonce")
        if not isinstance(nonce, str) or not hmac.compare_digest(nonce.encode(), checks.nonce.encode()):
            raise SuiteSignInError("ID token z innego logowania")
        sub = claims.get("sub")
        if not isinstance(sub, str) or not sub or len(sub) > 200:
            raise SuiteSignInError("ID token bez osoby")
        name = next(
            (v for v in (claims.get("name"), claims.get("preferred_username")) if isinstance(v, str) and v.strip()), sub
        )
        roles = client_roles(claims, self.config.organization, self.config.client_id)
        aliases = organizations(claims.get("organization"))
        return Person(
            sub=sub, name=name.strip()[:200], organizations=aliases, roles=roles,
            roles_in=tuple((a, client_roles(claims, a, self.config.client_id)) for a in aliases),
        )  # fmt: skip


@dataclass(frozen=True)
class Session:
    sub: str
    name: str
    access: Access
    expires_at: float
    admin: bool = False  # rola admin w DI Decision (T7: eskalacja typów chronionych tylko do admina)
    # Wielodostępność (krok 3): organizacja bieżąca i wszystkie, do których osoba wchodzi; `access` i `admin` są
    # dostępem w bieżącej. Pusta organizacja: sesja sprzed zapisu organizacji (nie powstaje już przy logowaniu).
    organization: str = ""
    memberships: tuple[Membership, ...] = ()

    def membership(self, alias: str) -> Membership | None:
        return next((m for m in self.memberships if m.organization == alias), None)


class SuiteLogin:
    """Logowanie konsoli: klient wystawcy, logowania w toku (`state` → sprawdziany) i sesje — w pamięci procesu.

    Ze `store` sesje są też w pliku (0600, zapis przez plik tymczasowy i `replace`), kluczem jest skrót SHA-256
    identyfikatora z ciasteczka. Logowania w toku (10 minut) zostają tylko w pamięci."""

    def __init__(
        self,
        config: SuiteConfig,
        *,
        http: Http | None = None,
        now: Callable[[], float] = time.time,
        store: Path | None = None,
        usable: Callable[[str], bool] | None = None,
    ) -> None:
        self.config = config
        self.http = http
        self.now = now
        self.store = store
        self.usable = usable
        self._client: SuiteClient | None = None
        self._pending: dict[str, tuple[Checks, float]] = {}
        self._sessions: dict[str, Session] = self._load()
        self._lock = threading.Lock()

    def _load(self) -> dict[str, Session]:
        """Sesje z pliku; zepsuty wpis jest pomijany (osoba loguje się ponownie), nigdy nie zatrzymuje startu."""
        if self.store is None:
            return {}
        try:
            raw = json.loads(self.store.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict) or raw.get("version") != SESSIONS_VERSION:
            return {}  # inny format: każdy loguje się ponownie
        out: dict[str, Session] = {}
        now = self.now()
        for key, value in (raw.get("sessions") or {}).items():
            try:
                member = tuple(
                    Membership(str(m["organization"]), _stored_access(m["access"]), m.get("admin") is True)
                    for m in value["memberships"]
                )
                session = Session(
                    sub=str(value["sub"]),
                    name=str(value["name"]),
                    access=_stored_access(value["access"]),
                    expires_at=float(value["expires_at"]),
                    admin=value.get("admin") is True,
                    organization=str(value["organization"]),
                    memberships=member,
                )
            except (KeyError, TypeError, ValueError):
                continue
            current = session.membership(session.organization)
            if current is None or (current.access, current.admin) != (session.access, session.admin):
                continue
            if isinstance(key, str) and len(key) == 64 and session.expires_at > now:
                out[key] = session
        return out

    def _save(self) -> None:
        """Zapis sesji (wołane pod `_lock`); porażka zapisu nie psuje logowania — sesja działa do restartu."""
        if self.store is None:
            return
        now = self.now()
        live = {k: asdict(v) for k, v in self._sessions.items() if v.expires_at > now}
        try:
            self.store.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, tmp = tempfile.mkstemp(dir=self.store.parent, prefix=".sessions-")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump({"version": SESSIONS_VERSION, "sessions": live}, f)
                os.chmod(tmp, 0o600)
                os.replace(tmp, self.store)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
        except OSError:
            return

    def client(self, redirect_uri: str) -> SuiteClient:
        if self._client is None or self._client.redirect_uri != redirect_uri:
            self._client = SuiteClient(self.config, redirect_uri=redirect_uri, http=self.http, now=self.now)
        return self._client

    def begin(self, redirect_uri: str) -> tuple[str, str]:
        """Adres logowania u wystawcy i `state` do ciasteczka logowania."""
        url, checks = self.client(redirect_uri).start()
        with self._lock:
            now = self.now()
            self._pending = {k: v for k, v in self._pending.items() if v[1] > now}
            self._pending[checks.state] = (checks, now + LOGIN_TTL_SECONDS)
        return url, checks.state

    def complete(self, redirect_uri: str, *, code: str, state: str, cookie_state: str) -> tuple[str, Session]:
        """Kończy logowanie: identyfikator nowej sesji (do ciasteczka) i sesja. KeyError — logowanie nieznane albo
        przeterminowane; SuiteSignInError — wystawca/token; Refused — brak dostępu."""
        with self._lock:
            entry = self._pending.pop(state, None)
        if (
            entry is None
            or not cookie_state
            or not hmac.compare_digest(cookie_state.encode(), state.encode())
            or entry[1] < self.now()
        ):
            raise KeyError(state)
        person = self.client(redirect_uri).finish(code, entry[0])
        member = memberships(person, self.config, self.usable)
        # Na start organizacja domyślna, jeśli osoba ma w niej rolę, inaczej pierwsza według aliasu (decyzja 3).
        current = next((m for m in member if m.organization == self.config.organization), member[0])
        session_id = secrets.token_urlsafe(32)
        session = Session(
            sub=person.sub,
            name=person.name,
            access=current.access,
            expires_at=self.now() + SESSION_TTL_SECONDS,
            admin=current.admin,
            organization=current.organization,
            memberships=member,
        )
        with self._lock:
            self._sessions = {k: v for k, v in self._sessions.items() if v.expires_at > self.now()}
            self._sessions[hashlib.sha256(session_id.encode()).hexdigest()] = session
            self._save()
        return session_id, session

    def session(self, session_id: str | None) -> Session | None:
        if not session_id:
            return None
        key = hashlib.sha256(session_id.encode()).hexdigest()
        with self._lock:
            found = self._sessions.get(key)
            if found is not None and found.expires_at < self.now():
                del self._sessions[key]
                self._save()
                return None
        return found

    def switch(self, session_id: str | None, alias: str) -> Session:
        """Organizacja bieżąca sesji zmieniona na `alias`; tylko organizacja z sesji, inaczej Refused (403)."""
        key = hashlib.sha256((session_id or "").encode()).hexdigest()
        with self._lock:
            found = self._sessions.get(key) if session_id else None
            if found is None or found.expires_at < self.now():
                raise Refused("Sign in again.")
            member = found.membership(alias)
            if member is None:
                raise Refused("You have no access to that organization in DI Decision.")
            changed = replace(found, organization=alias, access=member.access, admin=member.admin)
            self._sessions[key] = changed
            self._save()
        return changed

    def end(self, session_id: str | None) -> None:
        if session_id:
            with self._lock:
                if self._sessions.pop(hashlib.sha256(session_id.encode()).hexdigest(), None) is not None:
                    self._save()
