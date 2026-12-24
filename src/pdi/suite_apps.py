"""Przełącznik aplikacji suity w konsoli: lista aplikacji dla zalogowanej osoby z usługi tożsamości suity.

Kontrakt 0.38.0 (`applications.schema.json`), decyzja W5 docs/plan-redesign-suity.md. Konsola pyta
`GET <usługa tożsamości>/api/suite/applications?organization=<alias>&sub=<id osoby>` tokenem własnego konta usługowego
(client credentials klienta `di-decision`; rola `di-identity:applications-reader`, którą nadaje `configure`
w dbqm45/di-identity). Adres usługi to początek `PDI_SUITE_HOME_URL`: Admin Console i API usługi tożsamości są pod tym
samym hostem. Odpowiedź musi przejść schemat kontraktu i nieść organizację konsoli.

Lista to dodatek: każda porażka (brak roli, usługa nieosiągalna, osoba spoza organizacji, zła odpowiedź) daje None, a
pasek górny pokazuje wtedy dotychczasowy link do strony startowej suity. Wynik jest pamiętany dla osoby przez
CACHE_SECONDS, porażka przez FAILURE_SECONDS, żeby strony nie czekały na usługę przy każdym wejściu. Token nie trafia
do logu ani na stronę.
"""

from __future__ import annotations

import re
import sys
import threading
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from pdi import contract, suite_login

API_PATH = "/api/suite/applications"
TIMEOUT_SECONDS = 3.0
CACHE_SECONDS = 5 * 60
FAILURE_SECONDS = 60
MAX_PEOPLE = 500
# `sub` w usłudze tożsamości suity to UUID Keycloaka; inny kształt nie idzie w adres żądania.
_SUB = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


@dataclass(frozen=True)
class App:
    """Jedna aplikacja w przełączniku: `app` to klient w usłudze tożsamości (znak `marks/<app>.svg`)."""

    app: str
    name: str
    url: str | None
    access: bool


class Http(suite_login.Http, Protocol):
    def get_bearer(self, url: str, token: str) -> Any: ...


class UrllibHttp(suite_login.UrllibHttp):
    """Żądania jak przy logowaniu (JSON, limit rozmiaru), z krótszym limitem czasu: strona czeka na tę listę."""

    timeout = TIMEOUT_SECONDS

    def get_bearer(self, url: str, token: str) -> Any:
        headers = {"accept": "application/json", "authorization": f"Bearer {token}"}
        return self._read(urllib.request.Request(url, headers=headers))  # noqa: S310 — adres z konfiguracji


def applications_url(home: str) -> str:
    """Adres listy aplikacji z adresu strony startowej suity (`PDI_SUITE_HOME_URL`, już sprawdzonego): ten sam host."""
    site = urllib.parse.urlsplit(home)
    return f"{site.scheme}://{site.netloc}{API_PATH}"


def parse(data: Any, organization: str) -> tuple[App, ...]:
    """Lista z odpowiedzi usługi tożsamości; ValueError, gdy odpowiedź nie przechodzi schematu kontraktu albo jest
    o innej organizacji."""
    problems = contract.rules_broken("applications", data)  # bez wartości z odpowiedzi: komunikat idzie do logu
    if problems:
        raise ValueError(f"odpowiedź niezgodna z kontraktem: {problems[0]}")
    if data["organization"] != organization:
        raise ValueError("odpowiedź o innej organizacji")
    return tuple(App(app=a["app"], name=a["name"], url=a["url"], access=a["access"]) for a in data["applications"])


class SuiteApps:
    """Lista aplikacji dla osoby, z tokenem konta usługowego i pamięcią wyników; bezpieczna dla wielu wątków."""

    def __init__(
        self,
        config: suite_login.SuiteConfig,
        url: str,
        *,
        http: Http | None = None,
        now: Callable[[], float] = time.time,
        log: Callable[[str], None] | None = None,
    ) -> None:
        self.config = config
        self.url = url
        self.http: Http = http or UrllibHttp()
        self.now = now
        self.log = log or (lambda line: sys.stderr.write(line + "\n"))
        self._client = suite_login.SuiteClient(config, redirect_uri="", http=self.http, now=now)
        self._token: tuple[str, float] | None = None
        self._people: dict[tuple[str, str], tuple[tuple[App, ...] | None, float]] = {}
        self._lock = threading.Lock()

    def _service_token(self) -> str:
        with self._lock:
            if self._token and self._token[1] > self.now():
                return self._token[0]
        body = self.http.post_form(
            self._client.token_endpoint(),
            {
                "grant_type": "client_credentials",
                "client_id": self.config.client_id,
                "client_secret": self.config.client_secret,
            },
        )
        token = body.get("access_token") if isinstance(body, dict) else None
        if not isinstance(token, str) or not token:
            raise suite_login.SuiteSignInError("wystawca nie dał tokenu konta usługowego")
        seconds = body.get("expires_in")
        life = seconds if isinstance(seconds, int) and not isinstance(seconds, bool) else 60
        with self._lock:
            self._token = (token, self.now() + max(10, life - 30))
        return token

    def _fetch(self, sub: str, organization: str) -> tuple[App, ...]:
        query = urllib.parse.urlencode({"organization": organization, "sub": sub})
        return parse(self.http.get_bearer(f"{self.url}?{query}", self._service_token()), organization)

    def for_person(self, sub: str, organization: str | None = None) -> tuple[App, ...] | None:
        """Aplikacje osoby w organizacji (domyślnie organizacji konsoli) albo None (pasek górny pokazuje wtedy link);
        nigdy nie rzuca. Pamiętane osobno dla każdej organizacji (wielodostępność, krok 3)."""
        organization = organization or self.config.organization
        if not _SUB.fullmatch(sub):
            return None
        key = (organization, sub)
        now = self.now()
        with self._lock:
            cached = self._people.get(key)
            if cached is not None and cached[1] > now:
                return cached[0]
        try:
            apps: tuple[App, ...] | None = self._fetch(sub, organization)
            until = now + CACHE_SECONDS
        except (suite_login.SuiteSignInError, ValueError, KeyError, TypeError, AttributeError) as e:
            # Komunikaty niosą ścieżkę, kod HTTP albo pierwszy problem ze schematem; nigdy tokenu ani sekretu.
            self.log(f"pdi-console: suite applications list unavailable ({type(e).__name__}: {e})")
            apps, until = None, now + FAILURE_SECONDS
        with self._lock:
            if len(self._people) >= MAX_PEOPLE:
                self._people = {k: v for k, v in self._people.items() if v[1] > now}
                if len(self._people) >= MAX_PEOPLE:
                    self._people.clear()
            self._people[key] = (apps, until)
        return apps
