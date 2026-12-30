"""Uprawnienia agentów organizacji w DI Decision (AN16, krok 4; kontrakt 0.45.0, `agent-permissions.schema.json`).

Macierz agent → system → poziom (`none` < `read` < `propose` < `execute`) leży w usłudze tożsamości suity (DI Identity)
i zmienia ją tylko admin organizacji w Admin Console (docs/plan-an16-uprawnienia-agentow.md, decyzje 1–8). Fabryka (tf)
pilnuje jej hookiem przed działaniem; DI Decision tylko ją czyta i pokazuje w dzienniku agentów (`pdi.agent_audit`)
wpisy, w których agent działał powyżej swojego poziomu, np. bez hooka albo przed pobraniem kopii.

Konsola i `pdi-stats` pytają `GET <usługa tożsamości>/api/suite/agent-permissions?organization=<alias>` tokenem
własnego konta usługowego (client credentials klienta `di-decision`, rola `di-identity:agent-permissions-reader`, którą
nadaje `configure` w dbqm45/di-identity). Adres usługi to początek wystawcy `PDI_SUITE_ISSUER`, jak przy połączeniu
z modelem (`pdi.suite_model`). Odpowiedź musi przejść schemat kontraktu i nieść organizację rejestru.

Poziom agenta w systemie liczy się jak w fabryce i w DI Identity: wpis w wierszu agenta (nazwa bez wielkości liter),
bez niego wpis w wierszu `*`, bez niego `read`. Wpis dziennika jest oceniany względem macierzy w obecnym kształcie
(`updated_at`), a nie tej z chwili działania: DI Identity nie oddaje historii macierzy. Wpis bez `action.target.system`
nie jest oceniany. Organizacja bez macierzy (404) niczego nie oznacza, jak przed AN16. Wynik jest pamiętany
CACHE_SECONDS, porażka FAILURE_SECONDS; token nie trafia do logu ani na stronę.
"""

from __future__ import annotations

import sys
import threading
import time
import urllib.parse
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from pdi import contract, suite_login, suite_model

API_PATH = "/api/suite/agent-permissions"
LEVELS = ("none", "read", "propose", "execute")
RANK = {level: i for i, level in enumerate(LEVELS)}
DEFAULT_LEVEL = "read"
CACHE_SECONDS = 5 * 60
FAILURE_SECONDS = 60
MAX_ORGANIZATIONS = 200


@dataclass(frozen=True)
class Reading:
    """Macierz organizacji (`state` `set`), jej brak (`none`, 404) albo porażka odczytu (`unavailable`, `reason`)."""

    state: str
    matrix: dict[str, Any] | None = None
    reason: str = ""


NONE = Reading("none")


def matrix_url(issuer: str) -> str:
    """Adres macierzy z adresu wystawcy (`PDI_SUITE_ISSUER`, już sprawdzonego): ten sam host."""
    site = urllib.parse.urlsplit(issuer)
    return f"{site.scheme}://{site.netloc}{API_PATH}"


def parse(data: Any, organization: str) -> dict[str, Any]:
    """Macierz z odpowiedzi usługi tożsamości; ValueError (bez wartości z odpowiedzi), gdy nie przechodzi schematu
    kontraktu, ma powtórzoną nazwę agenta albo jest o innej organizacji."""
    if not isinstance(data, dict):
        raise ValueError("odpowiedź usługi tożsamości to nie obiekt")
    problems = contract.rules_broken("agent_permissions", data)
    if problems:
        raise ValueError(f"odpowiedź niezgodna z kontraktem: {problems[0]}")
    names = [str(row["agent"]).lower() for row in data["agents"]]
    if len(names) != len(set(names)):
        raise ValueError("odpowiedź niezgodna z kontraktem: agents: nazwa agenta dwa razy")
    if data["organization"] != organization:
        raise ValueError("odpowiedź o innej organizacji")
    return data


def decide(matrix: Mapping[str, Any], agent: str, system: str) -> tuple[str, str | None]:
    """Poziom agenta w systemie i wiersz, który go dał (nazwa agenta, `*`, albo None dla domyślnego `read`)."""
    name, system = agent.strip().lower(), system.strip().lower()
    rows = [r for r in matrix.get("agents") or () if isinstance(r, dict)]
    own = next((r for r in rows if r.get("agent") != "*" and str(r.get("agent", "")).lower() == name), None)
    star = next((r for r in rows if r.get("agent") == "*"), None)
    for row in (own, star):
        level = ((row or {}).get("systems") or {}).get(system)
        if level in RANK:
            return str(level), str((row or {})["agent"])
    return DEFAULT_LEVEL, None


def overstep(record: Mapping[str, Any], matrix: Mapping[str, Any]) -> dict[str, Any] | None:
    """Gdy wpis dziennika jest powyżej poziomu agenta: `kind`, `system`, `level` i `row` (jak w `decide`); inaczej
    None. Wpis bez nazwy agenta, rodzaju działania albo systemu nie jest oceniany."""
    agent = record.get("agent")
    action = record.get("action")
    if not isinstance(agent, dict) or not isinstance(action, dict):
        return None
    name, kind = agent.get("name"), action.get("kind")
    target = action.get("target")
    system = target.get("system") if isinstance(target, dict) else None
    if not isinstance(name, str) or kind not in RANK or not isinstance(system, str) or not system.strip():
        return None
    level, row = decide(matrix, name, system)
    if RANK[kind] <= RANK[level]:
        return None
    return {"kind": kind, "system": system.strip().lower(), "level": level, "row": row}


def judged(record: Mapping[str, Any]) -> bool:
    """Czy wpis da się ocenić (ma nazwę agenta, rodzaj działania i system)."""
    action = record.get("action")
    target = action.get("target") if isinstance(action, dict) else None
    return (
        isinstance(record.get("agent"), dict)
        and isinstance(record["agent"].get("name"), str)
        and isinstance(action, dict)
        and action.get("kind") in RANK
        and isinstance(target, dict)
        and isinstance(target.get("system"), str)
        and bool(target["system"].strip())
    )


def row_text(found: Mapping[str, Any]) -> str:
    """Który wiersz macierzy dał poziom, po angielsku jak na stronie i w fabryce."""
    if found["row"] is None:
        return "no row names it, so the default `read`"
    if found["row"] == "*":
        return "the `*` row"
    return f"the row `{found['row']}`"


def summary(records: Iterable[Mapping[str, Any]], reading: Reading) -> dict[str, Any]:
    """Liczby do `pdi-stats`: stan macierzy, ile wpisów oceniono, ile powyżej poziomu, według agenta i systemu."""
    out: dict[str, Any] = {"matrix": reading.state, "reason": reading.reason, "judged": 0, "above": 0}
    out["updated_at"] = (reading.matrix or {}).get("updated_at")
    agents: Counter[str] = Counter()
    systems: Counter[str] = Counter()
    if reading.matrix is not None:
        for record in records:
            if not judged(record):
                continue
            out["judged"] += 1
            found = overstep(record, reading.matrix)
            if found is not None:
                out["above"] += 1
                agents[str(record["agent"]["name"])] += 1
                systems[found["system"]] += 1
    out["agents"] = dict(sorted(agents.items()))
    out["systems"] = dict(sorted(systems.items()))
    return out


class SuiteAgentPermissions:
    """Macierz organizacji z usługi tożsamości, z tokenem konta usługowego i pamięcią wyniku; bezpieczna dla wielu
    wątków. Nigdy nie rzuca: porażka to `Reading("unavailable", reason=...)`."""

    def __init__(
        self,
        config: suite_login.SuiteConfig,
        *,
        url: str | None = None,
        http: suite_model.Http | None = None,
        now: Callable[[], float] = time.time,
        log: Callable[[str], None] | None = None,
    ) -> None:
        self.config = config
        self.url = url or matrix_url(config.issuer)
        self.http: suite_model.Http = http or suite_model.UrllibHttp()
        self.now = now
        self.log = log or (lambda line: sys.stderr.write(line + "\n"))
        self._client = suite_login.SuiteClient(config, redirect_uri="", http=self.http, now=now)
        self._token: tuple[str, float] | None = None
        self._cached: dict[str, tuple[Reading, float]] = {}
        self._lock = threading.Lock()

    def _service_token(self) -> str:
        with self._lock:
            if self._token and self._token[1] > self.now():
                return self._token[0]
        form = {
            "grant_type": "client_credentials",
            "client_id": self.config.client_id,
            "client_secret": self.config.client_secret,
        }
        body = self.http.post_form(self._client.token_endpoint(), form)
        token = body.get("access_token") if isinstance(body, dict) else None
        if not isinstance(token, str) or not token:
            raise suite_login.SuiteSignInError("wystawca nie dał tokenu konta usługowego")
        seconds = body.get("expires_in")
        life = seconds if isinstance(seconds, int) and not isinstance(seconds, bool) and seconds > 0 else 60
        with self._lock:
            self._token = (token, self.now() + max(10, life - 30))
        return token

    def _read(self, organization: str) -> Reading:
        query = urllib.parse.urlencode({"organization": organization})
        try:
            status, data = self.http.get_bearer_status(f"{self.url}?{query}", self._service_token())
        except suite_login.SuiteSignInError as e:
            # 403 bez roli czytającej też tu trafia: komunikat niesie ścieżkę i kod HTTP, nigdy tokenu.
            self.log(f"pdi: agent permissions unavailable ({e})")
            return Reading("unavailable", reason="identity_unreachable")
        if status == 404:
            return NONE
        try:
            return Reading("set", parse(data, organization))
        except ValueError as e:
            self.log(f"pdi: agent permissions unavailable ({e})")
            return Reading("unavailable", reason="bad_answer")

    def for_organization(self, organization: str | None) -> Reading:
        """Macierz organizacji; bez aliasu — jak bez macierzy."""
        if not organization:
            return NONE
        now = self.now()
        with self._lock:
            cached = self._cached.get(organization)
        if cached is not None and cached[1] > now:
            return cached[0]
        reading = self._read(organization)
        until = now + (FAILURE_SECONDS if reading.state == "unavailable" else CACHE_SECONDS)
        with self._lock:
            if len(self._cached) >= MAX_ORGANIZATIONS:
                self._cached.clear()
            self._cached[organization] = (reading, until)
        return reading


def from_env(env: Mapping[str, str]) -> SuiteAgentPermissions | None:
    """Klient z ustawień logowania przez suitę (`PDI_SUITE_*`); None, gdy są wyłączone. Połowiczne → ValueError."""
    config = suite_login.config_from_env(env)
    return SuiteAgentPermissions(config) if config is not None else None
