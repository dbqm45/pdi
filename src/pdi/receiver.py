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
"""

from __future__ import annotations

import hmac
import json
import os
import sys
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from pdi import agent_audit, agents_pause, form, suite_connections, suite_model, suite_operating_model
from pdi.dispatch import DispatchConfig
from pdi.hints import _console
from pdi.impact import ShipScopeConfig, read_connection
from pdi.inbox import BadSignature, Inbox, InvalidEvent, verify_signature
from pdi.notify import NotifyConfig, ReporterNotifyConfig
from pdi.problems import InvalidProblem
from pdi.registry import Registry
from pdi.waiting import ChannelsConfig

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


def _utc_now() -> datetime:
    return datetime.now(UTC)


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
) -> HTTPServer:
    """Serwer HTTP odbiornika; `secrets`: nadawca → sekret podpisu; `form_token` włącza formularz zgłoszeń;
    `port=0` wybiera wolny port (testy); `organization` — organizacja suity tej instalacji (dziennik agentów
    odrzuca wpisy innej); `model` — połączenie organizacji z modelem dla drugiego przeglądu (`GET /model`)."""

    def token_ok(given: str) -> bool:
        return bool(form_token) and hmac.compare_digest(given.encode(), str(form_token).encode())

    class Handler(BaseHTTPRequestHandler):
        def do_PUT(self) -> None:  # noqa: N802
            if urlsplit(self.path).path == suite_operating_model.MODEL_PATH:
                return self._operating_model("PUT")
            return self._answer(405, {"error": "PUT tylko na " + suite_operating_model.MODEL_PATH + "."})

        def do_POST(self) -> None:  # noqa: N802 — nazwa wymagana przez http.server
            if self.path == "/problems":
                return self._form_post()
            if self.path == AUDIT_PATH:
                return self._audit()
            sender = self.path.removeprefix(PREFIX) if self.path.startswith(PREFIX) else ""
            if sender not in SENDERS or sender not in secrets:
                known = ", ".join(PREFIX + s for s in SENDERS if s in secrets)
                return self._answer(404, {"error": f"Zdarzenia przyjmuje: {known}."})
            header = SENDERS[sender][1]
            length = self.headers.get("content-length", "")
            if not length.isdigit():
                return self._answer(411, {"error": "Brak Content-Length."})
            if int(length) > MAX_BODY:
                return self._answer(413, {"error": f"Treść większa niż {MAX_BODY} bajtów."})
            body = self.rfile.read(int(length))
            try:
                verify_signature(
                    secrets[sender],
                    self.headers.get(f"{header}-timestamp"),
                    body,
                    self.headers.get(f"{header}-signature"),
                    now=clock(),
                )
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
                result = inbox.receive(event)
            except InvalidEvent as e:
                return self._answer(400, {"error": str(e)})
            item = result["item"]
            answer: dict[str, Any] = {"status": result["status"], "item": item["id"] if item else None}
            if "decision" in result:  # decision.recorded: numer DEC dla nadawcy (A2b)
                answer["decision"] = result["decision"]
                url = _console(f"/decisions/{result['decision']}")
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
            if "tf" not in secrets:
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
                verify_signature(
                    secrets["tf"],
                    self.headers.get("x-pdi-timestamp"),
                    body,
                    self.headers.get("x-pdi-signature"),
                    now=clock(),
                )
            except BadSignature as e:
                return self._answer(401, {"error": str(e)})
            try:
                batch = json.loads(body)
            except (ValueError, UnicodeDecodeError):
                return self._answer(400, {"error": "Treść nie jest poprawnym JSON."})
            if not isinstance(batch, dict) or set(batch) != {"records"}:
                return self._answer(400, {"error": 'Treść musi być obiektem {"records": [...]}.'})
            try:
                result = agent_audit.record_batch(inbox.registry, batch["records"], organization=organization)
            except agent_audit.BadBatch as e:
                return self._answer(400, {"error": str(e)})
            self._answer(200, result)

        def _agents_status(self, query: str) -> None:
            """Wyłącznik agentów (AN6) dla tf: podpis sekretem tf nad `<timestamp>.<ścieżka z zapytaniem>`."""
            if "tf" not in secrets:
                return self._answer(404, {"error": "Nie ma takiej strony."})
            if self.headers.get("x-pdi-event") != "agents.status":
                return self._answer(400, {"error": "Nagłówek x-pdi-event musi być agents.status."})
            try:
                verify_signature(
                    secrets["tf"],
                    self.headers.get("x-pdi-timestamp"),
                    self.path.encode(),
                    self.headers.get("x-pdi-signature"),
                    now=clock(),
                )
            except BadSignature as e:
                return self._answer(401, {"error": str(e)})
            change = (parse_qs(query).get("change") or [""])[0] or None
            try:
                self._answer(200, agents_pause.status(inbox.registry, change))
            except ValueError as e:
                self._answer(400, {"error": str(e)})

        def _model(self) -> None:
            """Model organizacji dla drugiego przeglądu (AN14): podpis sekretem tf nad `<timestamp>.<ścieżka>`."""
            if "tf" not in secrets:
                return self._answer(404, {"error": "Nie ma takiej strony."})
            if self.headers.get("x-pdi-event") != suite_model.EVENT:
                return self._answer(400, {"error": f"Nagłówek x-pdi-event musi być {suite_model.EVENT}."})
            try:
                verify_signature(
                    secrets["tf"],
                    self.headers.get("x-pdi-timestamp"),
                    self.path.encode(),
                    self.headers.get("x-pdi-signature"),
                    now=clock(),
                )
            except BadSignature as e:
                return self._answer(401, {"error": str(e)})
            if model is None:  # bez logowania przez suitę: przebieg bierze własne zmienne środowiska
                return self._answer(404, {"connection": None, "reason": "not_configured"})
            self._answer(*model.answer())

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
            connection = suite_connections.github_connection(
                dispatch or DispatchConfig(repo=None), inbox.changes.all(status=None)
            )
            self._answer(200, suite_connections.summary(organization, console.organization, connection, clock()))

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
            if organization != admin.organization:
                return self._answer(404, {"error": "Ta instalacja DI Decision obsługuje inną organizację."})
            if method == "GET":
                return self._answer(200, suite_operating_model.console_state(inbox.registry, organization))
            try:
                update = json.loads(body)
            except (ValueError, UnicodeDecodeError):
                return self._answer(400, {"error": "Treść nie jest poprawnym JSON."})
            try:
                state = suite_operating_model.console_update(inbox.registry, organization, update)
            except suite_operating_model.BadUpdate as e:
                refusal: dict[str, Any] = {"error": str(e)}
                if e.problems:
                    refusal["problems"] = e.problems
                return self._answer(e.status, refusal)
            self._answer(200, state)

        def _ping(self, sender: str) -> None:
            """Podpisany ping nadawcy: sprawdza sekret, niczego nie zapisuje."""
            if sender not in secrets:
                return self._answer(404, {"error": "Nie ma takiej strony."})
            header = SENDERS[sender][1]
            if self.headers.get(f"{header}-event") != "ping":
                return self._answer(405, {"error": "Tylko POST (albo podpisany ping)."})
            try:
                verify_signature(
                    secrets[sender],
                    self.headers.get(f"{header}-timestamp"),
                    b"",
                    self.headers.get(f"{header}-signature"),
                    now=clock(),
                )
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


def main() -> None:
    secrets = {sender: os.environ[var] for sender, (var, _) in SENDERS.items() if os.environ.get(var)}
    form_token = os.environ.get("PDI_FORM_TOKEN") or None
    if not secrets and not form_token:
        names = ", ".join([*(var for var, _ in SENDERS.values()), "PDI_FORM_TOKEN"])
        raise SystemExit(f"Brak sekretu podpisu ani tokenu formularza — ustaw co najmniej jedną zmienną: {names}.")
    try:
        registry = Registry.from_env()
    except RuntimeError as e:
        raise SystemExit(str(e)) from e
    host = os.environ.get("PDI_RECEIVER_HOST", DEFAULT_HOST)
    port = int(os.environ.get("PDI_RECEIVER_PORT", str(DEFAULT_PORT)))
    inbox = Inbox(
        registry,
        dispatch=DispatchConfig.from_env(),
        notify=NotifyConfig.from_env(),
        reporters=ReporterNotifyConfig.from_env(),
        channels=ChannelsConfig.from_env(),
    )
    try:
        console = suite_connections.ConsoleLink.from_env()
        admin = suite_operating_model.AdminLink.from_env()
        model_link = suite_model.ModelLink.from_env(os.environ)
    except ValueError as e:
        raise SystemExit(str(e)) from e
    server = make_server(
        inbox,
        secrets,
        host=host,
        port=port,
        form_token=form_token,
        console=console,
        dispatch=DispatchConfig.from_env(),
        admin=admin,
        organization=agent_audit.organization_from_env(),
        model=suite_model.SuiteModel(model_link) if model_link else None,
    )
    shipscope = ShipScopeConfig.from_env()
    if shipscope.url:
        watch_shipscope(shipscope)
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
