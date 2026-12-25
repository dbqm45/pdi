"""Model organizacji dla drugiego przeglądu fabryki (AN14, kontrakt 0.40.1, decyzja DS5).

Drugi przegląd wymagań i architektury biegnie w przebiegu fazy fabryki agentów (GitHub Actions albo `sdlc dispatch`
lokalnie), który nie ma sekretu suity. Odbiornik pdi czyta więc połączenie organizacji z modelem z usługi tożsamości
(`GET <usługa tożsamości>/api/suite/model-connection?organization=<alias>`, token konta usługowego `di-decision`
z rolą `di-identity:model-connection-reader`) i podaje je przebiegowi na podpisane żądanie `GET /model` (sekret tf,
jak `/agents/status`). Przy uwierzytelnieniu `suite_token` dokłada krótko ważny token klienta modelu
`di-decision-model` (bez żadnej roli w suicie), wydany dla organizacji przebiegu: z zakresem `model-gateway-<alias>`,
więc z odbiorcą `di-model-gateway:<alias>` (do kroku 8f planu `docs/plan-model-wielu-firm.md` w dbqm45/di-identity
także wspólnym `di-model-gateway`); gateway jednej firmy nie użyje go u drugiej. Organizacja bez tego zakresu nie
dostaje tokenu (503 `no_gateway_scope`). Przy `app_key` klucz ma sam przebieg (`PDI_AI_GATEWAY_KEY`), odbiornik
żadnego klucza nie zna.

Odpowiedzi: 200 `{"connection": {...}, "gateway_token": {...}?}`; 404 `{"connection": null, "reason": ...}`, gdy
organizacja nie ustawiła połączenia albo nie wybrała modelu (przebieg bierze wtedy własne zmienne środowiska); 503
`{"error": ..., "reason": ...}`, gdy połączenia nie da się odczytać (AI wyłączone, przebieg niczego nie zgaduje).
Połączenie jest pamiętane CACHE_SECONDS, porażka FAILURE_SECONDS. Żaden token ani sekret nie trafia do logu
ani do komunikatu błędu.
"""

from __future__ import annotations

import json
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from pdi import contract, suite_login

API_PATH = "/api/suite/model-connection"
ROUTE = "/model"
EVENT = "model.connection"
DEFAULT_MODEL_CLIENT_ID = "di-decision-model"
GATEWAY_SCOPE_PREFIX = "model-gateway-"
TIMEOUT_SECONDS = 5.0
CACHE_SECONDS = 5 * 60
FAILURE_SECONDS = 60
# Pola połączenia, których potrzebuje przebieg; bez listy modeli, sprawdzeń i osoby, która zmieniała.
FIELDS = ("organization", "base_url", "auth", "protocol", "default_model", "fast_model")


class Unavailable(Exception):
    """Połączenia nie da się odczytać; `reason` to stała wartość dla przebiegu, komunikat idzie tylko do logu."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason


def oauth_error(error: suite_login.SuiteSignInError) -> str | None:
    """Kod `error` z odmowy endpointu tokenów (400), nigdy jego opis; None, gdy go nie ma."""
    cause = error.__cause__
    if not isinstance(cause, urllib.error.HTTPError) or cause.code != 400:
        return None
    try:
        body = json.loads(cause.read(4096))
    except (ValueError, OSError):
        return None
    code = body.get("error") if isinstance(body, dict) else None
    return code if isinstance(code, str) else None


class Http(suite_login.Http, Protocol):
    def get_bearer_status(self, url: str, token: str) -> tuple[int, Any]: ...


class UrllibHttp(suite_login.UrllibHttp):
    """Żądania jak przy logowaniu (JSON, limit rozmiaru); 404 wraca jako kod, nie jako wyjątek."""

    timeout = TIMEOUT_SECONDS

    def get_bearer_status(self, url: str, token: str) -> tuple[int, Any]:
        headers = {"accept": "application/json", "authorization": f"Bearer {token}"}
        try:
            return 200, self._read(urllib.request.Request(url, headers=headers))  # noqa: S310 — adres z konfiguracji
        except suite_login.SuiteSignInError as e:
            if isinstance(e.__cause__, urllib.error.HTTPError) and e.__cause__.code == 404:
                return 404, None
            raise


@dataclass(frozen=True)
class ModelLink:
    """Ustawienia: logowanie przez suitę (`PDI_SUITE_*`) i opcjonalnie sekret klienta modelu."""

    config: suite_login.SuiteConfig
    url: str
    model_client_id: str
    model_client_secret: str | None

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> ModelLink | None:
        """None, gdy logowanie przez suitę jest wyłączone; połowiczne ustawienia → ValueError."""
        config = suite_login.config_from_env(env)
        if config is None:
            return None
        site = urllib.parse.urlsplit(config.issuer)
        return cls(
            config=config,
            url=f"{site.scheme}://{site.netloc}{API_PATH}",
            model_client_id=(env.get("PDI_SUITE_MODEL_CLIENT_ID") or "").strip() or DEFAULT_MODEL_CLIENT_ID,
            model_client_secret=(env.get("PDI_SUITE_MODEL_CLIENT_SECRET") or "").strip() or None,
        )


def connection_view(data: Any, organization: str) -> dict[str, Any] | None:
    """Pola dla przebiegu z odpowiedzi usługi tożsamości; None, gdy organizacja nie wybrała jeszcze modelu.

    Unavailable, gdy odpowiedź nie przechodzi schematu kontraktu albo jest o innej organizacji."""
    if not isinstance(data, dict):
        raise Unavailable("bad_answer", "odpowiedź usługi tożsamości to nie obiekt")
    problems = contract.rules_broken("model_connection", data)  # bez wartości z odpowiedzi
    if problems:
        raise Unavailable("bad_answer", f"odpowiedź niezgodna z kontraktem: {problems[0]}")
    if data["organization"] != organization:
        raise Unavailable("bad_answer", "odpowiedź o innej organizacji")
    if data["protocol"] is None or data["default_model"] is None:
        return None
    return {k: data[k] for k in FIELDS}


class SuiteModel:
    """Połączenie organizacji z modelem dla przebiegu fazy; bezpieczne dla wielu wątków."""

    def __init__(
        self,
        link: ModelLink,
        *,
        http: Http | None = None,
        now: Callable[[], float] = time.time,
        log: Callable[[str], None] | None = None,
    ) -> None:
        self.link = link
        self.http: Http = http or UrllibHttp()
        self.now = now
        self.log = log or (lambda line: sys.stderr.write(line + "\n"))
        self._client = suite_login.SuiteClient(link.config, redirect_uri="", http=self.http, now=now)
        self._service: tuple[str, float] | None = None
        # (połączenie albo None, powód None, ważne do) albo porażka: (None, powód, ważne do).
        self._cached: tuple[dict[str, Any] | None, str | None, float] | None = None
        self._lock = threading.Lock()

    def _token(self, client_id: str, secret: str, scope: str | None = None) -> tuple[str, int]:
        form = {"grant_type": "client_credentials", "client_id": client_id, "client_secret": secret}
        if scope:
            form["scope"] = scope
        body = self.http.post_form(self._client.token_endpoint(), form)
        token = body.get("access_token") if isinstance(body, dict) else None
        if not isinstance(token, str) or not token:
            raise suite_login.SuiteSignInError(f"wystawca nie dał tokenu klientowi {client_id}")
        seconds = body.get("expires_in")
        life = seconds if isinstance(seconds, int) and not isinstance(seconds, bool) and seconds > 0 else 60
        return token, life

    def _service_token(self) -> str:
        with self._lock:
            if self._service and self._service[1] > self.now():
                return self._service[0]
        token, life = self._token(self.link.config.client_id, self.link.config.client_secret)
        with self._lock:
            self._service = (token, self.now() + max(10, life - 30))
        return token

    def _read(self) -> dict[str, Any] | None:
        organization = self.link.config.organization
        query = urllib.parse.urlencode({"organization": organization})
        try:
            status, data = self.http.get_bearer_status(f"{self.link.url}?{query}", self._service_token())
        except suite_login.SuiteSignInError as e:
            raise Unavailable("identity_unreachable", str(e)) from e
        if status == 404:
            return None
        return connection_view(data, organization)

    def connection(self) -> dict[str, Any] | None:
        """Połączenie (pola FIELDS) albo None; Unavailable, gdy nie da się go odczytać. Z pamięcią wyniku."""
        now = self.now()
        with self._lock:
            cached = self._cached
        if cached is not None and cached[2] > now:
            if cached[1] is not None:
                raise Unavailable(cached[1], "poprzedni odczyt się nie udał")
            return cached[0]
        try:
            value = self._read()
        except Unavailable as e:
            # Komunikat niesie ścieżkę, kod HTTP albo pierwszy problem ze schematem; nigdy tokenu ani sekretu.
            self.log(f"pdi-receiver: model connection unavailable ({e.reason}: {e})")
            with self._lock:
                self._cached = (None, e.reason, now + FAILURE_SECONDS)
            raise
        with self._lock:
            self._cached = (value, None, now + CACHE_SECONDS)
        return value

    def answer(self) -> tuple[int, dict[str, Any]]:
        """Kod i treść odpowiedzi `GET /model` dla przebiegu fazy; nigdy nie rzuca."""
        try:
            value = self.connection()
        except Unavailable as e:
            return 503, {"error": "Połączenia organizacji z modelem nie da się teraz odczytać.", "reason": e.reason}
        if value is None:
            return 404, {"connection": None, "reason": "not_set"}
        if value["auth"] != "suite_token":
            return 200, {"connection": value}
        if not self.link.model_client_secret:
            self.log("pdi-receiver: model connection needs PDI_SUITE_MODEL_CLIENT_SECRET (auth suite_token)")
            return 503, {"error": "Odbiornik nie ma sekretu klienta modelu.", "reason": "no_model_client"}
        scope = GATEWAY_SCOPE_PREFIX + self.link.config.organization
        try:
            token, life = self._token(self.link.model_client_id, self.link.model_client_secret, scope)
        except suite_login.SuiteSignInError as e:
            if oauth_error(e) == "invalid_scope":
                self.log(f"pdi-receiver: the identity service has no scope {scope} (run configure in DI Identity)")
                error = "Usługa tożsamości nie ma zakresu gatewaya tej organizacji."
                return 503, {"error": error, "reason": "no_gateway_scope"}
            self.log(f"pdi-receiver: model gateway token refused ({e})")
            return 503, {"error": "Usługa tożsamości nie wydała tokenu dla gatewaya.", "reason": "token_refused"}
        return 200, {"connection": value, "gateway_token": {"access_token": token, "expires_in": life}}
