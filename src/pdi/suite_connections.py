"""Stan połączenia DI Decision z GitHubem dla konsoli suity (Admin Console, ekran Connections, krok 1b).

Kontrakt suity 0.29.0 (`connections-summary`): odbiornik odpowiada na `GET /api/suite/connections?organization=<alias>`
tylko z `PDI_SUITE_CONNECTIONS_SECRET` (ten sam co `CONNECTIONS_SECRET_DI_DECISION` w di-identity, co najmniej 32 znaki)
i `PDI_SUITE_ORGANIZATION`; bez nich trasy nie ma (404), a pdi niczego nie traci (DS2). Podpis konsoli:
`X-DI-Timestamp` i `X-DI-Signature: v1=<hex HMAC-SHA256(sekret, "<timestamp>.<ścieżka z zapytaniem>")>`, okno 5 minut.

Stan liczy się z konfiguracji uruchamiania faz (`PDI_DISPATCH_REPO` i aplikacja GitHub `PDI_GITHUB_APP_ID` albo
`PDI_GITHUB_TOKEN`) i z ostatnich uruchomień zapisanych w stanie zmian: `connected` (ostatnie się udało albo jeszcze
żadnego), `expired` (GitHub odrzucił token albo aplikację: 401 albo 403), `error` (inny błąd; także złe ustawienia
aplikacji), `not_connected` (brak repozytorium albo tokenu; także tryb lokalny, w którym pdi nie używa tokenu).
Odpowiedź nie ma tokenu, nazwy repozytorium ani treści błędu: tylko stałe zdania z tego modułu.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs

from pdi.dispatch import DispatchConfig

SUMMARY_PATH = "/api/suite/connections"
MIN_SECRET_LENGTH = 32
_ORG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_STAMP = "%Y-%m-%dT%H:%M:%SZ"
_REFUSED = re.compile(r"^GitHub odpowiedział (401|403) ")
_GITHUB_FAILURE = re.compile(r"^(GitHub odpowiedział \d{3} |Nie udało się nawiązać połączenia z GitHubem)")
EXPIRED_TEXT = "GitHub no longer accepts PDI_GITHUB_TOKEN: set a new token."
APP_EXPIRED_TEXT = "GitHub no longer accepts the DI Decision GitHub App: check its installation and key."
APP_SETTINGS_TEXT = "The DI Decision GitHub App settings are not valid."
ERROR_TEXT = "The last phase run could not be started on GitHub."


@dataclass(frozen=True)
class ConsoleLink:
    organization: str
    secret: str = field(repr=False)

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> ConsoleLink | None:
        """`None` bez sekretu; błąd konfiguracji (`ValueError`) dla za krótkiego sekretu albo braku organizacji."""
        e = os.environ if env is None else env
        secret = (e.get("PDI_SUITE_CONNECTIONS_SECRET") or "").strip()
        organization = (e.get("PDI_SUITE_ORGANIZATION") or "").strip()
        if not secret:
            return None
        if len(secret) < MIN_SECRET_LENGTH:
            raise ValueError(f"PDI_SUITE_CONNECTIONS_SECRET musi mieć co najmniej {MIN_SECRET_LENGTH} znaki.")
        if not _ORG.match(organization):
            raise ValueError("PDI_SUITE_CONNECTIONS_SECRET wymaga PDI_SUITE_ORGANIZATION (alias organizacji suity).")
        return cls(organization=organization, secret=secret)


def organization_of(query: str) -> str | None:
    """Jedna organizacja z zapytania albo `None`."""
    values = parse_qs(query, keep_blank_values=True).get("organization") or []
    return values[0] if len(values) == 1 and _ORG.match(values[0]) else None


def _when(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value, _STAMP).replace(tzinfo=UTC)
    except ValueError:
        return None


def github_connection(dispatch: DispatchConfig, states: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Połączenie z GitHubem z konfiguracji i ostatnich uruchomień faz (stan zmian, pole `dispatch`)."""
    if dispatch.local or dispatch.mode or not dispatch.repo:
        return {"tool": "github", "state": "not_connected"}
    if dispatch.app_error:
        return {"tool": "github", "state": "error", "error": APP_SETTINGS_TEXT}
    if not dispatch.connected:
        return {"tool": "github", "state": "not_connected"}
    runs: list[tuple[datetime, dict[str, Any]]] = []
    for state in states:
        d = state.get("dispatch") if isinstance(state, dict) else None
        at = _when(d.get("at")) if isinstance(d, dict) else None
        if not (at and isinstance(d, dict)) or d.get("mode") == "local" or "repo" not in d:
            continue
        # Tylko to, co powiedział GitHub: błąd konfiguracji pdi sprzed jej poprawienia nie jest stanem połączenia.
        if d.get("status") == "sent" or (
            d.get("status") == "failed" and _GITHUB_FAILURE.match(str(d.get("error") or ""))
        ):
            runs.append((at, d))
    runs.sort(key=lambda r: r[0])
    out: dict[str, Any] = {"tool": "github", "state": "connected", "scope": {"count": 1, "unit": "repositories"}}
    sent = [at for at, d in runs if d["status"] == "sent"]
    if sent:
        out["last_fetch_at"] = sent[-1].strftime(_STAMP)
    if runs and runs[-1][1]["status"] == "failed":
        refused = bool(_REFUSED.match(str(runs[-1][1].get("error") or "")))
        expired = APP_EXPIRED_TEXT if dispatch.app is not None else EXPIRED_TEXT
        out.update(state="expired" if refused else "error", error=expired if refused else ERROR_TEXT)
    return out


def summary(organization: str, served: str, connection: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Odpowiedź dla konsoli: obsługiwana organizacja dostaje połączenie, inna pustą listę."""
    return {
        "app": "di-decision",
        "organization": organization,
        "generated_at": now.astimezone(UTC).strftime(_STAMP),
        "connections": [connection] if organization == served else [],
    }
