"""Odbiornik zdarzeń (G1.5, F4): `POST /events/<nadawca>` → skrzynka pdi (`pdi.inbox`).

Nadawcy: `shipscope` (nagłówki `X-ShipScope-*`, jak wysyła ShipScope), `tf`, `ci_for_sdlc` i `di-quality` (DI Quality,
tylko `tests.completed`, kontrakt 0.28.0), `di-channels` (DI Channels, tylko `problem.reported`, kontrakt 0.31.0)
i `monitor` (dowolny monitoring organizacji, tylko `incident.opened` i `incident.resolved`, kontrakt 0.41.0, AN2)
(`X-PDI-*`). Sekrety: `PDI_SHIPSCOPE_SIGNING_SECRET`, `PDI_TF_SIGNING_SECRET`,
`PDI_CI_FOR_SDLC_SIGNING_SECRET`, `PDI_DI_QUALITY_SIGNING_SECRET`, `PDI_DI_CHANNELS_SIGNING_SECRET`,
`PDI_MONITOR_SIGNING_SECRET`. Podpis
wszędzie ten sam: `v1=<hex HMAC-SHA256(sekret nadawcy, "<timestamp>.<body>")>`. Ścieżka nadawcy bez ustawionego
sekretu odpowiada 404. `GET /events/<nadawca>` z nagłówkiem `<prefiks>-event: ping` i podpisem nad pustą treścią
odpowiada 200: tak ShipScope sprawdza połączenie z pdi (Settings → pdi, co godzinę). Dziennik działań agentów
(AN15, kontrakt 0.39.0): `POST /audit/tf` z paczką `{"records": [wpisy agent-audit-event]}`, nagłówkiem
`x-pdi-event: agent.audit` i podpisem sekretem tf jak przy zdarzeniach (`pdi.agent_audit`); bez sekretu tf 404.
Model organizacji dla drugiego przeglądu fabryki (AN14, kontrakt 0.40.1): `GET /model` z nagłówkiem
`x-pdi-event: model.connection` i podpisem sekretem tf nad ścieżką (`pdi.suite_model`); bez sekretu tf 404.
Z `PDI_SHIPSCOPE_URL` i `PDI_SHIPSCOPE_TOKEN` odbiornik czyta przy starcie i raz dziennie stan połączenia
w ShipScope i wypisuje go na stderr; ten odczyt jest dla ShipScope potwierdzeniem, że pdi go czyta.
Z `PDI_SUITE_CONNECTIONS_SECRET`
i `PDI_SUITE_ORGANIZATION` `GET /api/suite/connections?organization=<alias>` podaje konsoli suity stan
połączenia z GitHubem (`pdi.suite_connections`, podpis `X-DI-*` nad ścieżką z zapytaniem). Formularz zgłoszeń (F3):
`GET /problems/new?t=<PDI_FORM_TOKEN>` i `POST /problems` (`pdi.form`), bez tokenu 404. Biblioteka standardowa, jeden
wątek (plus wątek w tle odczytu ShipScope). ShipScope wysyła tylko na publiczne `https://`, więc
przed odbiornikiem stoi proxy TLS albo tunel. Kod 2xx kończy ponowienia nadawcy.

Kilka organizacji (docs/plan-wielodostepnosc.md, krok 6, kontrakt 0.44.0; `Organizations`): organizację zdarzenia
wskazuje sekret, którym zgadza się podpis (nadawcy, których sekret trzyma firma; inna organizacja ma go w połączeniu
`senders`), a u aplikacji suity (`APP_HELD`) podpisane pole `organization`. Niezgodna, nieznana i nieobsługiwana
organizacja: 403 `REFUSED`, bez aliasów i bez zapisu. Połączenie ma limit `TIMEOUT_SECONDS`: jeden wątek, więc powolny
nadawca jednej firmy nie trzyma pozostałych dłużej.
"""

from __future__ import annotations

import hmac
import json
import os
import sys
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from pdi import agent_audit, agents_pause, form, suite_connections, suite_model, suite_operating_model, tenancy
from pdi.dispatch import DispatchConfig
from pdi.hints import _console
from pdi.impact import ShipScopeConfig, read_connection
from pdi.inbox import BadSignature, Inbox, InvalidEvent, verify_signature
from pdi.problems import InvalidProblem
from pdi.registry import Registry

PATH = "/events/shipscope"
PREFIX = "/events/"
AGENTS_STATUS = "/agents/status"
AUDIT_PATH = "/audit/tf"
AUDIT_EVENT = "agent.audit"
# Nadawca → (zmienna z sekretem, prefiks nagłówków).
SENDERS = {
    "shipscope": ("PDI_SHIPSCOPE_SIGNING_SECRET", "x-shipscope"),
    "tf": ("PDI_TF_SIGNING_SECRET", "x-pdi"),
    "ci_for_sdlc": ("PDI_CI_FOR_SDLC_SIGNING_SECRET", "x-pdi"),
    "di-quality": ("PDI_DI_QUALITY_SIGNING_SECRET", "x-pdi"),
    "di-channels": ("PDI_DI_CHANNELS_SIGNING_SECRET", "x-pdi"),
    "monitor": ("PDI_MONITOR_SIGNING_SECRET", "x-pdi"),
}
MAX_BODY = 64 * 1024
MAX_AUDIT_BODY = 512 * 1024  # paczka do agent_audit.MAX_BATCH wpisów
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8787
SHIPSCOPE_CHECK_SECONDS = 24 * 3600
WRITE_LOCK = threading.Lock()  # jeden zapis do rejestru naraz: żądania i wątek okien weta
GATE_POLICY_SECONDS = 60  # okna weta polityki bramek: rozliczenie co minutę (DV2 część 2, krok 4)


# Nadawcy, których sekret trzyma aplikacja suity (decyzja 5): jeden sekret, organizację podaje podpisane pole
# `organization` zdarzenia (kontrakt 0.44.0), a brak pola oznacza organizację domyślną. Sekret pozostałych trzyma
# firma: organizację wskazuje sekret, którym zgadza się podpis.
APP_HELD = frozenset({"ci_for_sdlc", "di-channels"})
# Ta sama odpowiedź dla organizacji niezgodnej, nieznanej i nieobsługiwanej: bez aliasów i bez zapisu.
REFUSED = "This organization is not set up for this sender in DI Decision here."
TIMEOUT_SECONDS = 10  # powolny nadawca jednej firmy nie trzyma odbiornika dłużej (jeden wątek, krok 6)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Refused(Exception):
    """Organizacja zdarzenia nie jest tu obsługiwana dla tego nadawcy (403 `REFUSED`)."""


class Organizations:
    """Organizacje odbiornika (docs/plan-wielodostepnosc.md, krok 6): sekrety nadawców, skrzynki i model każdej.

    Organizacja domyślna ma sekrety ze zmiennych (`secrets`) i skrzynkę `inbox`. Inne, tylko z `tenants`
    (`PDI_REGISTRIES_PATH`), mają sekrety nadawców w swoim pliku połączeń (`senders`) i własną skrzynkę z własnymi
    połączeniami. Sekret aplikacji suity (`APP_HELD`) jest jeden, ze zmiennych."""

    def __init__(
        self,
        inbox: Inbox,
        secrets: dict[str, str],
        *,
        tenants: tenancy.Tenants | None = None,
        organization: str | None = None,
        model: suite_model.ModelLink | None = None,
    ) -> None:
        self.default_inbox = inbox
        self.secrets = secrets
        self.tenants = tenants if tenants is not None and tenants.root is not None else None
        self.default = organization if organization is not None else inbox.registry.organization
        self.model = model
        self._inboxes: dict[str, Inbox] = {}
        self._models: dict[str, suite_model.SuiteModel] = {}
        self._lock = threading.Lock()

    def others(self) -> list[Registry]:
        return [r for r in self.tenants.existing() if not r.is_default] if self.tenants is not None else []

    def candidates(self, sender: str) -> list[tuple[str | None, str]]:
        """Organizacje z sekretem tego nadawcy: (alias, sekret); domyślna pierwsza. Zły plik innej jest pominięty."""
        found: list[tuple[str | None, str]] = []
        if sender in self.secrets:
            found.append((self.default, self.secrets[sender]))
        if sender in APP_HELD:
            return found
        for registry in self.others():
            try:
                stored = self.tenants.store(registry.organization or "").get("senders")  # type: ignore[union-attr]
            except tenancy.TenancyError:
                continue
            if stored.get(sender):
                found.append((registry.organization, stored[sender]))
        return found

    def serves(self, sender: str) -> bool:
        return bool(self.candidates(sender))

    def verify(
        self, sender: str, timestamp: str | None, body: bytes, signature: str | None, now: datetime
    ) -> str | None:
        """Organizacja, której sekret nadawcy zgadza się z podpisem; BadSignature, gdy żaden."""
        error: BadSignature | None = None
        for alias, secret in self.candidates(sender):
            try:
                verify_signature(secret, timestamp, body, signature, now=now)
            except BadSignature as e:
                error = error or e
                continue
            return alias
        raise error or BadSignature("Brak sekretu podpisu tego nadawcy.")

    def of_event(self, sender: str, signed: str | None, event: dict[str, Any]) -> str | None:
        """Organizacja zdarzenia: z sekretu (firma) albo z pola `organization` (aplikacja suity). Refused, gdy pole
        nie zgadza się z sekretem albo organizacji nie ma tu rejestru."""
        field = event.get("organization")
        if field is not None and not isinstance(field, str):
            raise Refused
        if sender in APP_HELD:
            alias = field if field is not None else self.default
        else:
            if field is not None and field != signed:
                raise Refused
            alias = signed
        self.inbox(alias)  # organizacja musi mieć tu rejestr
        return alias

    def inbox(self, alias: str | None) -> Inbox:
        if alias is None or alias == self.default:
            return self.default_inbox
        if self.tenants is None:
            raise Refused
        with self._lock:
            found = self._inboxes.get(alias)
            if found is None:
                try:
                    registry = self.tenants.of(alias)
                except tenancy.UnknownOrganization as e:
                    raise Refused from e
                if registry.is_default:
                    return self.default_inbox
                links = tenancy.connections(registry)
                found = Inbox(
                    registry, dispatch=links.dispatch, notify=links.notify, reporters=links.reporters,
                    channels=links.channels,
                )  # fmt: skip
                self._inboxes[alias] = found
        return found

    def suite_model(self, alias: str | None, default: suite_model.SuiteModel | None) -> suite_model.SuiteModel | None:
        """Połączenie z modelem organizacji, pamiętane osobno dla każdej (kontrakt 0.40.1)."""
        if alias is None or alias == self.default:
            return default
        if self.model is None:
            return None
        with self._lock:
            found = self._models.get(alias)
            if found is None:
                found = suite_model.SuiteModel(
                    replace(self.model, config=replace(self.model.config, organization=alias))
                )
                self._models[alias] = found
        return found


def make_server(
    inbox: Inbox,
    secrets: dict[str, str],
    *,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    clock: Callable[[], datetime] = _utc_now,
    form_token: str | None = None,
    console: suite_connections.ConsoleLink | None = None,
    dispatch: DispatchConfig | None = None,
    admin: suite_operating_model.AdminLink | None = None,
    organization: str | None = None,
    model: suite_model.SuiteModel | None = None,
    organizations: Organizations | None = None,
) -> HTTPServer:
    """Serwer HTTP odbiornika; `secrets`: nadawca → sekret podpisu; `form_token` włącza formularz zgłoszeń;
    `port=0` wybiera wolny port (testy); `organization` — organizacja suity tej instalacji (dziennik agentów
    odrzuca wpisy innej); `model` — połączenie organizacji z modelem dla drugiego przeglądu (`GET /model`).

    Z `organizations` (rejestry innych organizacji, krok 6 planu wielodostępności) każde zdarzenie, wpis dziennika
    i odczyt idzie do organizacji wskazanej przez sekret nadawcy albo, u aplikacji suity, przez pole `organization`."""
    orgs = organizations or Organizations(inbox, secrets, organization=organization)

    def token_ok(given: str) -> bool:
        return bool(form_token) and hmac.compare_digest(given.encode(), str(form_token).encode())

    class Handler(BaseHTTPRequestHandler):
        timeout = TIMEOUT_SECONDS

        def do_PUT(self) -> None:  # noqa: N802
            with WRITE_LOCK:
                self._put()

        def do_POST(self) -> None:  # noqa: N802 — nazwa wymagana przez http.server
            with WRITE_LOCK:  # zapisy z żądań i z wątku okien weta polityki bramek po kolei
                self._post()

        def _put(self) -> None:
            if urlsplit(self.path).path == suite_operating_model.MODEL_PATH:
                return self._operating_model("PUT")
            return self._answer(405, {"error": "PUT tylko na " + suite_operating_model.MODEL_PATH + "."})

        def _post(self) -> None:
            if self.path == "/problems":
                return self._form_post()
            if self.path == AUDIT_PATH:
                return self._audit()
            sender = self.path.removeprefix(PREFIX) if self.path.startswith(PREFIX) else ""
            if sender not in SENDERS or not orgs.serves(sender):
                known = ", ".join(PREFIX + s for s in SENDERS if orgs.serves(s))
                return self._answer(404, {"error": f"Zdarzenia przyjmuje: {known}."})
            header = SENDERS[sender][1]
            length = self.headers.get("content-length", "")
            if not length.isdigit():
                return self._answer(411, {"error": "Brak Content-Length."})
            if int(length) > MAX_BODY:
                return self._answer(413, {"error": f"Treść większa niż {MAX_BODY} bajtów."})
            body = self.rfile.read(int(length))
            try:
                signed = orgs.verify(
                    sender, self.headers.get(f"{header}-timestamp"), body, self.headers.get(f"{header}-signature"),
                    clock(),
                )  # fmt: skip
            except BadSignature as e:
                return self._answer(401, {"error": str(e)})
            try:
                event = json.loads(body)
            except (ValueError, UnicodeDecodeError):
                return self._answer(400, {"error": "Treść nie jest poprawnym JSON."})
            if not isinstance(event, dict):
                return self._answer(400, {"error": "Zdarzenie musi być obiektem JSON."})
            if self.headers.get(f"{header}-event") != event.get("type"):
                return self._answer(400, {"error": f"Nagłówek {header}-event nie zgadza się z polem type."})
            if event.get("source") != sender:
                return self._answer(400, {"error": f"source zdarzenia nie zgadza się ze ścieżką {self.path}."})
            try:
                target = orgs.inbox(orgs.of_event(sender, signed, event))
            except Refused:
                return self._answer(403, {"error": REFUSED})
            try:
                result = target.receive(event)
            except InvalidEvent as e:
                return self._answer(400, {"error": str(e)})
            item = result["item"]
            answer: dict[str, Any] = {"status": result["status"], "item": item["id"] if item else None}
            if "decision" in result:  # decision.recorded: numer DEC dla nadawcy (A2b)
                answer["decision"] = result["decision"]
                url = _console(f"/decisions/{result['decision']}", target.registry)
                if url:  # strona decyzji w konsoli: nadawca może podać link tam, skąd przyszła decyzja (P8)
                    answer["decision_url"] = url
            if "problem" in result:  # problem.reported: numer PRB (powtórka zdarzenia zwraca ten sam)
                answer["problem"] = result["problem"]
            if "execution_id" in result:  # tests.completed: który przebieg testów pdi zapisał
                answer["execution_id"] = result["execution_id"]
            if "incident" in result:  # incident.*: numer INC (powtórka tego samego source_id zwraca ten sam)
                answer["incident"] = result["incident"]
            self._answer(202 if result["status"] == "created" else 200, answer)

        def do_GET(self) -> None:  # noqa: N802
            url = urlsplit(self.path)
            if url.path == AGENTS_STATUS:
                return self._agents_status(url.query)
            if url.path == suite_model.ROUTE:
                return self._model()
            if url.path == suite_connections.SUMMARY_PATH:
                return self._connections(url.query)
            if url.path == suite_operating_model.MODEL_PATH:
                return self._operating_model("GET")
            sender = url.path.removeprefix(PREFIX) if url.path.startswith(PREFIX) else ""
            if sender in SENDERS:
                return self._ping(sender)
            if url.path == "/problems/new":
                given = (parse_qs(url.query).get("t") or [""])[0]
                if not token_ok(given):
                    return self._answer(404, {"error": "Nie ma takiej strony."})
                return self._html(200, form.form_page(given))
            self._answer(405, {"error": "Tylko POST."})

        def _audit(self) -> None:
            """Paczka wpisów dziennika agentów od tf (AN15): podpis sekretem tf nad `<timestamp>.<treść>`."""
            if not orgs.serves("tf"):
                return self._answer(404, {"error": "Nie ma takiej strony."})
            if self.headers.get("x-pdi-event") != AUDIT_EVENT:
                return self._answer(400, {"error": f"Nagłówek x-pdi-event musi być {AUDIT_EVENT}."})
            length = self.headers.get("content-length", "")
            if not length.isdigit():
                return self._answer(411, {"error": "Brak Content-Length."})
            if int(length) > MAX_AUDIT_BODY:
                return self._answer(413, {"error": f"Treść większa niż {MAX_AUDIT_BODY} bajtów."})
            body = self.rfile.read(int(length))
            try:
                alias = orgs.verify(
                    "tf", self.headers.get("x-pdi-timestamp"), body, self.headers.get("x-pdi-signature"), clock()
                )
                registry = orgs.inbox(alias).registry
            except BadSignature as e:
                return self._answer(401, {"error": str(e)})
            except Refused:
                return self._answer(403, {"error": REFUSED})
            try:
                batch = json.loads(body)
            except (ValueError, UnicodeDecodeError):
                return self._answer(400, {"error": "Treść nie jest poprawnym JSON."})
            if not isinstance(batch, dict) or set(batch) != {"records"}:
                return self._answer(400, {"error": 'Treść musi być obiektem {"records": [...]}.'})
            try:
                result = agent_audit.record_batch(registry, batch["records"], organization=alias)
            except agent_audit.BadBatch as e:
                return self._answer(400, {"error": str(e)})
            self._answer(200, result)

        def _agents_status(self, query: str) -> None:
            """Wyłącznik agentów (AN6) dla tf: podpis sekretem tf nad `<timestamp>.<ścieżka z zapytaniem>`."""
            if not orgs.serves("tf"):
                return self._answer(404, {"error": "Nie ma takiej strony."})
            if self.headers.get("x-pdi-event") != "agents.status":
                return self._answer(400, {"error": "Nagłówek x-pdi-event musi być agents.status."})
            try:
                registry = self._signed_by_tf()
            except BadSignature as e:
                return self._answer(401, {"error": str(e)})
            except Refused:
                return self._answer(403, {"error": REFUSED})
            change = (parse_qs(query).get("change") or [""])[0] or None
            try:
                self._answer(200, agents_pause.status(registry, change))
            except ValueError as e:
                self._answer(400, {"error": str(e)})

        def _signed_by_tf(self) -> Registry:
            """Rejestr organizacji, której sekret tf podpisał `<timestamp>.<ścieżka z zapytaniem>`."""
            alias = orgs.verify(
                "tf", self.headers.get("x-pdi-timestamp"), self.path.encode(), self.headers.get("x-pdi-signature"),
                clock(),
            )  # fmt: skip
            return orgs.inbox(alias).registry

        def _model(self) -> None:
            """Model organizacji dla drugiego przeglądu (AN14): podpis sekretem tf nad `<timestamp>.<ścieżka>`."""
            if not orgs.serves("tf"):
                return self._answer(404, {"error": "Nie ma takiej strony."})
            if self.headers.get("x-pdi-event") != suite_model.EVENT:
                return self._answer(400, {"error": f"Nagłówek x-pdi-event musi być {suite_model.EVENT}."})
            try:
                registry = self._signed_by_tf()
            except BadSignature as e:
                return self._answer(401, {"error": str(e)})
            except Refused:
                return self._answer(403, {"error": REFUSED})
            found = orgs.suite_model(registry.organization if not registry.is_default else None, model)
            if found is None:  # bez logowania przez suitę: przebieg bierze własne zmienne środowiska
                return self._answer(404, {"connection": None, "reason": "not_configured"})
            self._answer(*found.answer())

        def _connections(self, query: str) -> None:
            """Stan połączenia z GitHubem dla konsoli suity: podpis nad `<timestamp>.<ścieżka z zapytaniem>`."""
            if console is None:
                return self._answer(404, {"error": "Nie ma takiej strony."})
            try:
                verify_signature(
                    console.secret,
                    self.headers.get("x-di-timestamp"),
                    self.path.encode(),
                    self.headers.get("x-di-signature"),
                    now=clock(),
                )
            except BadSignature as e:
                return self._answer(401, {"error": str(e)})
            organization = suite_connections.organization_of(query)
            if organization is None:
                return self._answer(400, {"error": "organization: jeden alias organizacji suity."})
            served, config, box = console.organization, dispatch or DispatchConfig(repo=None), inbox
            if organization != console.organization:
                try:  # Admin Console pyta podpisanym `?organization=` (decyzja 8): inna organizacja z rejestrem tutaj
                    box = orgs.inbox(organization)
                    served, config = organization, tenancy.connections(box.registry).dispatch
                except Refused:
                    pass  # nieobsługiwana: odpowiedź bez połączeń, jak dotąd
            connection = suite_connections.github_connection(config, box.changes.all(status=None))
            self._answer(200, suite_connections.summary(organization, served, connection, clock()))

        def _operating_model(self, method: str) -> None:
            """Model operacyjny dla konsoli suity (AC3): podpis nad `<ts>.<METODA>.<ścieżka z zapytaniem>.<treść>`."""
            if admin is None:
                return self._answer(404, {"error": "Nie ma takiej strony."})
            body = b""
            if method == "PUT":
                length = self.headers.get("content-length", "")
                if not length.isdigit():
                    return self._answer(411, {"error": "Brak Content-Length."})
                if int(length) > MAX_BODY:
                    return self._answer(413, {"error": f"Treść większa niż {MAX_BODY} bajtów."})
                body = self.rfile.read(int(length))
            try:
                verify_signature(
                    admin.secret,
                    self.headers.get("x-di-timestamp"),
                    f"{method}.{self.path}.".encode() + body,
                    self.headers.get("x-di-signature"),
                    now=clock(),
                )
            except BadSignature as e:
                return self._answer(401, {"error": str(e)})
            organization = suite_connections.organization_of(urlsplit(self.path).query)
            if organization is None:
                return self._answer(400, {"error": "organization: jeden alias organizacji suity."})
            registry = inbox.registry
            if organization != admin.organization:
                try:  # decyzja 8: podpisane `?organization=`, organizacja z rejestrem w tej instalacji
                    registry = orgs.inbox(organization).registry
                except Refused:
                    return self._answer(404, {"error": "Ta instalacja DI Decision obsługuje inną organizację."})
            if method == "GET":
                return self._answer(200, suite_operating_model.console_state(registry, organization))
            try:
                update = json.loads(body)
            except (ValueError, UnicodeDecodeError):
                return self._answer(400, {"error": "Treść nie jest poprawnym JSON."})
            try:
                state = suite_operating_model.console_update(registry, organization, update)
            except suite_operating_model.BadUpdate as e:
                refusal: dict[str, Any] = {"error": str(e)}
                if e.problems:
                    refusal["problems"] = e.problems
                return self._answer(e.status, refusal)
            self._answer(200, state)

        def _ping(self, sender: str) -> None:
            """Podpisany ping nadawcy: sprawdza sekret, niczego nie zapisuje."""
            if not orgs.serves(sender):
                return self._answer(404, {"error": "Nie ma takiej strony."})
            header = SENDERS[sender][1]
            if self.headers.get(f"{header}-event") != "ping":
                return self._answer(405, {"error": "Tylko POST (albo podpisany ping)."})
            try:
                orgs.verify(
                    sender, self.headers.get(f"{header}-timestamp"), b"", self.headers.get(f"{header}-signature"),
                    clock(),
                )  # fmt: skip
            except BadSignature as e:
                return self._answer(401, {"error": str(e)})
            self._answer(200, {"status": "ok", "sender": sender})

        def _form_post(self) -> None:
            if not form_token:
                return self._answer(404, {"error": "Formularz zgłoszeń jest wyłączony."})
            length = self.headers.get("content-length", "")
            if not length.isdigit():
                return self._answer(411, {"error": "Brak Content-Length."})
            if int(length) > MAX_BODY:
                return self._answer(413, {"error": f"Treść większa niż {MAX_BODY} bajtów."})
            body = self.rfile.read(int(length))
            draft, errors, given = form.parse_form(body)
            if not token_ok(given):
                return self._html(
                    403, "<!doctype html><title>Brak dostępu</title><p>Link formularza jest nieważny.</p>"
                )
            if not errors:
                try:
                    problem = inbox.problems.record(draft)
                except InvalidProblem:
                    errors = {"form": "Zgłoszenie nie przeszło sprawdzenia — popraw pola i wyślij jeszcze raz."}
                else:
                    return self._html(201, form.thanks_page(problem, problem["similar"]))
            return self._html(400, form.form_page(given, values=form.values_of(body), errors=errors))

        def _html(self, status: int, page: str) -> None:
            data = page.encode()
            self.send_response(status)
            self.send_header("content-type", "text/html; charset=utf-8")
            self.send_header("content-length", str(len(data)))
            self.send_header(
                "content-security-policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'"
            )
            self.send_header("x-frame-options", "DENY")
            self.end_headers()
            self.wfile.write(data)

        def _answer(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json; charset=utf-8")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 — sygnatura z http.server
            # Linia dostępu bez treści zdarzenia i bez tokenu formularza: metoda, ścieżka, kod.
            path = urlsplit(self.path).path
            sys.stderr.write(f"pdi-receiver: {self.command} {path} {args[1] if len(args) > 1 else ''}\n")

    return HTTPServer((host, port), Handler)


def connection_line(value: dict[str, Any] | None, error: str | None) -> str:
    """Linia na stderr ze stanem połączenia w ShipScope albo z problemem (bez tokenu)."""
    if value is None:
        return f"pdi-receiver: ShipScope: {error}\n"
    return f"pdi-receiver: ShipScope: workspace {value['workspace']}, połączenie z pdi: {value['state']}\n"


def watch_shipscope(config: ShipScopeConfig) -> None:
    """Czyta stan połączenia w ShipScope teraz i potem raz dziennie, w wątku w tle (nie blokuje odbiornika)."""

    def check() -> None:
        while True:
            sys.stderr.write(connection_line(*read_connection(config)))
            stop.wait(SHIPSCOPE_CHECK_SECONDS)

    stop = threading.Event()
    threading.Thread(target=check, name="shipscope-connection", daemon=True).start()


def settle_policy_passes(organizations: Organizations) -> list[dict[str, Any]]:
    """Jedno rozliczenie okien weta polityki bramek (DV2 część 2, krok 4) w organizacji domyślnej i pozostałych.
    Błąd jednej organizacji nie zatrzymuje innych; do dziennika idzie tylko jego rodzaj, bez treści pozycji."""
    done: list[dict[str, Any]] = []
    inboxes = [organizations.default_inbox]
    for registry in organizations.others():
        try:
            inboxes.append(organizations.inbox(registry.organization))
        except Refused:
            continue
    for inbox in inboxes:
        try:
            with WRITE_LOCK:
                found = inbox.settle_policy_passes()
        except Exception as e:  # noqa: BLE001 — wątek w tle nie może zatrzymać odbiornika
            sys.stderr.write(f"pdi-receiver: polityka bramek — rozliczenie nieudane ({e.__class__.__name__})\n")
            continue
        for entry in found:
            what = f"przepuszczona ({entry['decision']})" if "decision" in entry else "zostaje u człowieka"
            sys.stderr.write(f"pdi-receiver: polityka bramek — {entry['item']}: {what}\n")
        done += found
    return done


def watch_gate_policy(organizations: Organizations, interval: float = GATE_POLICY_SECONDS) -> threading.Event:
    """Co `interval` sekund rozlicza okna weta polityki bramek, w wątku w tle (nie blokuje odbiornika)."""

    def loop() -> None:
        while not stop.wait(interval):
            settle_policy_passes(organizations)

    stop = threading.Event()
    threading.Thread(target=loop, name="gate-policy-veto-windows", daemon=True).start()
    return stop


def main() -> None:
    secrets = {sender: os.environ[var] for sender, (var, _) in SENDERS.items() if os.environ.get(var)}
    form_token = os.environ.get("PDI_FORM_TOKEN") or None
    if not secrets and not form_token:
        names = ", ".join([*(var for var, _ in SENDERS.values()), "PDI_FORM_TOKEN"])
        raise SystemExit(f"Brak sekretu podpisu ani tokenu formularza — ustaw co najmniej jedną zmienną: {names}.")
    try:
        tenants = tenancy.Tenants.from_env()
        tenants.check()  # pliki połączeń otwierają się, żaden sekret się nie powtarza (krok 5)
        registry = tenants.default
    except RuntimeError as e:
        raise SystemExit(str(e)) from e
    host = os.environ.get("PDI_RECEIVER_HOST", DEFAULT_HOST)
    port = int(os.environ.get("PDI_RECEIVER_PORT", str(DEFAULT_PORT)))
    links = tenancy.connections(registry)
    inbox = Inbox(
        registry,
        dispatch=links.dispatch,
        notify=links.notify,
        reporters=links.reporters,
        channels=links.channels,
    )
    try:
        console = suite_connections.ConsoleLink.from_env()
        admin = suite_operating_model.AdminLink.from_env()
        model_link = suite_model.ModelLink.from_env(os.environ)
    except ValueError as e:
        raise SystemExit(str(e)) from e
    model = suite_model.SuiteModel(model_link) if model_link else None
    organizations = Organizations(inbox, secrets, tenants=tenants, organization=registry.organization, model=model_link)
    server = make_server(
        inbox,
        secrets,
        host=host,
        port=port,
        form_token=form_token,
        console=console,
        dispatch=links.dispatch,
        admin=admin,
        organization=registry.organization,
        model=model,
        organizations=organizations,
    )
    shipscope = links.shipscope
    if shipscope.url:
        watch_shipscope(shipscope)
    watch_gate_policy(organizations)
    paths = ", ".join([
        *(PREFIX + s for s in secrets),
        *([AUDIT_PATH, suite_model.ROUTE] if "tf" in secrets else []),
        *(["/problems/new"] if form_token else []),
        *([suite_connections.SUMMARY_PATH] if console else []),
        *([suite_operating_model.MODEL_PATH] if admin else []),
    ])  # fmt: skip
    sys.stderr.write(f"pdi-receiver: nasłuchuje na http://{host}:{port} ({paths})\n")
    server.serve_forever()


if __name__ == "__main__":
    main()
