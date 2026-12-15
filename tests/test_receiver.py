import http.client
import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from http.server import HTTPServer
from typing import Any

import pytest

from pdi.di_quality import ResultStore
from pdi.inbox import Inbox
from pdi.receiver import MAX_BODY, PATH, connection_line, main, make_server
from pdi.registry import Registry
from pdi.runs import RunStore
from tests.test_di_quality import quality_event
from tests.test_inbox import SECRET, gate_event, metric_event, readiness_event, released_event, sign, stage_event
from tests.test_runs import finished, started

TF_SECRET = "sekret-tf"  # noqa: S105 — sekret testowy
FORM_TOKEN = "tok-formularza"  # noqa: S105 — token testowy
CI_SECRET = "s-ci"  # noqa: S105 — sekret testowy
QUALITY_SECRET = "s-quality"  # noqa: S105 — sekret testowy

NOW = datetime(2026, 10, 23, 9, 30, tzinfo=UTC)
TS = str(int(NOW.timestamp()))


@pytest.fixture
def server(registry: Registry) -> Iterator[HTTPServer]:
    srv = make_server(
        Inbox(registry), {"shipscope": SECRET, "tf": TF_SECRET}, port=0, clock=lambda: NOW, form_token=FORM_TOKEN
    )
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def post(
    server: HTTPServer,
    body: bytes,
    *,
    path: str = PATH,
    signature: str | None = None,
    timestamp: str = TS,
    event: str | None = "release.stage_changed",
    prefix: str = "x-shipscope",
    secret: str = SECRET,
) -> tuple[int, dict[str, Any]]:
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    headers = {"content-type": "application/json", f"{prefix}-timestamp": timestamp}
    headers[f"{prefix}-signature"] = signature if signature is not None else sign(timestamp, body, secret)
    if event:
        headers[f"{prefix}-event"] = event
    conn.request("POST", path, body=body, headers=headers)
    response = conn.getresponse()
    data = response.read()
    conn.close()
    return response.status, json.loads(data) if data else {}


def encode(event: dict[str, Any]) -> bytes:
    return json.dumps(event).encode()


def test_new_event_is_202_and_lands_in_inbox(server: HTTPServer, registry: Registry) -> None:
    status, body = post(server, encode(stage_event()))

    assert (status, body["status"], body["item"]) == (202, "created", "evt-stage-1")
    assert Inbox(registry).get("evt-stage-1")["kind"] == "gate"


def test_duplicate_and_recorded_events_are_200(server: HTTPServer) -> None:
    post(server, encode(stage_event()))

    dup, dup_body = post(server, encode(stage_event()))
    recorded, recorded_body = post(server, encode(released_event(release="R2")), event="feature.released")

    assert (dup, dup_body["status"]) == (200, "duplicate")
    assert (recorded, recorded_body["status"]) == (200, "recorded")


def test_mvp_release_is_scheduled_with_200(server: HTTPServer) -> None:
    status, body = post(server, encode(released_event()), event="feature.released")

    assert (status, body) == (200, {"status": "scheduled", "item": None})


def test_bad_signature_is_401_and_stores_nothing(server: HTTPServer, registry: Registry) -> None:
    status, body = post(server, encode(stage_event()), signature="v1=" + "0" * 64)

    assert status == 401
    assert "payment-retry" not in json.dumps(body)
    assert Inbox(registry).items() == []


def test_stale_timestamp_is_401(server: HTTPServer) -> None:
    old = str(int(NOW.timestamp()) - 3600)

    status, _ = post(server, encode(stage_event()), timestamp=old)

    assert status == 401


def test_event_header_must_match_body_type(server: HTTPServer) -> None:
    status, body = post(server, encode(stage_event()), event="feature.released")

    assert status == 400
    assert "x-shipscope-event" in body["error"].lower()


def test_invalid_json_and_schema_are_400_without_echoing_content(server: HTTPServer) -> None:
    bad_json, _ = post(server, b"{nie json")
    event = stage_event()
    event["payload"]["rollout"] = 500
    bad_schema, body = post(server, encode(event))

    assert bad_json == 400
    assert bad_schema == 400
    assert "rollout" in body["error"]
    assert "payment-retry" not in body["error"]


def test_other_path_is_404_and_too_large_body_is_413(server: HTTPServer) -> None:
    other, _ = post(server, encode(stage_event()), path="/events/inne")
    large, _ = post(server, b"x" * (MAX_BODY + 1))

    assert other == 404
    assert large == 413


def test_get_is_405(server: HTTPServer) -> None:
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    conn.request("GET", PATH)
    response = conn.getresponse()
    response.read()
    conn.close()

    assert response.status == 405


def ping(
    server: HTTPServer, *, path: str = PATH, secret: str = SECRET, signature: str | None = None, event: str = "ping"
) -> int:
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    headers = {"x-shipscope-timestamp": TS, "x-shipscope-event": event}
    headers["x-shipscope-signature"] = signature if signature is not None else sign(TS, b"", secret)
    conn.request("GET", path, headers=headers)
    response = conn.getresponse()
    response.read()
    conn.close()
    return response.status


def test_signed_ping_is_200_and_stores_nothing(server: HTTPServer, registry: Registry) -> None:
    assert ping(server) == 200
    assert Inbox(registry).items(None) == []


def test_ping_needs_the_senders_secret(server: HTTPServer) -> None:
    assert ping(server, secret="inny") == 401  # noqa: S106 — sekret testowy
    assert ping(server, signature="v1=00") == 401
    assert ping(server, path="/events/ci_for_sdlc") == 404, "path without a configured secret"
    assert ping(server, event="feature.released") == 405, "GET carries only a ping"


def test_main_requires_secret(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path))
    monkeypatch.delenv("PDI_SHIPSCOPE_SIGNING_SECRET", raising=False)

    monkeypatch.delenv("PDI_TF_SIGNING_SECRET", raising=False)
    monkeypatch.delenv("PDI_CI_FOR_SDLC_SIGNING_SECRET", raising=False)
    monkeypatch.delenv("PDI_DI_QUALITY_SIGNING_SECRET", raising=False)

    with pytest.raises(SystemExit, match="PDI_SHIPSCOPE_SIGNING_SECRET.*PDI_TF_SIGNING_SECRET"):
        main()


def test_tf_gate_request_uses_pdi_headers_and_its_own_secret(server: HTTPServer, registry: Registry) -> None:
    body = encode(gate_event())

    status, answer = post(server, body, path="/events/tf", event="gate.requested", prefix="x-pdi", secret=TF_SECRET)

    assert (status, answer["item"]) == (202, "evt-gate-1")
    assert Inbox(registry).get("evt-gate-1")["gate"] == "B1"


def test_tf_breached_metric_becomes_problem_item(server: HTTPServer, registry: Registry) -> None:
    body = encode(metric_event())
    status, answer = post(server, body, path="/events/tf", event="metric.breached", prefix="x-pdi", secret=TF_SECRET)

    assert (status, answer["status"]) == (202, "created")
    assert Inbox(registry).get("tf-metric-rollbacks-2026-10-10")["kind"] == "problem"


def test_tf_run_events_are_200_and_land_in_agent_runs(server: HTTPServer, registry: Registry) -> None:
    for e in (started(), finished()):
        status, answer = post(server, encode(e), path="/events/tf", event=e["type"], prefix="x-pdi", secret=TF_SECRET)
        assert (status, answer["status"], answer["item"]) == (200, "recorded", None)

    run = RunStore(registry).get("run-1")
    assert run is not None and run["status"] == "done"


def test_tf_path_refuses_the_shipscope_secret(server: HTTPServer) -> None:
    status, _ = post(server, encode(gate_event()), path="/events/tf", event="gate.requested", prefix="x-pdi")

    assert status == 401


def test_event_source_must_match_the_path(server: HTTPServer) -> None:
    body = encode(stage_event())

    status, answer = post(server, body, path="/events/tf", prefix="x-pdi", secret=TF_SECRET)

    assert status == 400
    assert "source" in answer["error"]


def test_path_without_configured_secret_is_404(server: HTTPServer) -> None:
    body = encode(readiness_event("ready"))

    status, _ = post(server, body, path="/events/ci_for_sdlc", event="readiness.changed", prefix="x-pdi")

    assert status == 404


def test_main_reads_secrets_per_sender(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    started: dict[str, Any] = {}

    def fake_make_server(inbox: Inbox, secrets: dict[str, str], **kwargs: Any) -> Any:
        started.update(secrets=secrets, **kwargs)

        class Stop(Exception):
            pass

        class Server:
            def serve_forever(self) -> None:
                raise Stop

        started["stop"] = Stop
        return Server()

    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path))
    monkeypatch.delenv("PDI_SHIPSCOPE_SIGNING_SECRET", raising=False)
    monkeypatch.setenv("PDI_TF_SIGNING_SECRET", TF_SECRET)
    monkeypatch.setenv("PDI_CI_FOR_SDLC_SIGNING_SECRET", "s-ci")
    monkeypatch.setenv("PDI_DI_QUALITY_SIGNING_SECRET", QUALITY_SECRET)
    monkeypatch.setattr("pdi.receiver.make_server", fake_make_server)

    with pytest.raises(Exception) as stopped:  # noqa: PT011 — Stop powstaje w podstawionym serwerze
        main()

    assert stopped.type is started["stop"]
    assert started["secrets"] == {"tf": TF_SECRET, "ci_for_sdlc": "s-ci", "di-quality": QUALITY_SECRET}


# --- DI Quality: tests.completed (kontrakt 0.28.0) ---


@pytest.fixture
def quality_server(registry: Registry) -> Iterator[HTTPServer]:
    srv = make_server(Inbox(registry), {"tf": TF_SECRET, "di-quality": QUALITY_SECRET}, port=0, clock=lambda: NOW)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def post_quality(server: HTTPServer, event: dict[str, Any], **kwargs: Any) -> tuple[int, dict[str, Any]]:
    options: dict[str, Any] = {"path": "/events/di-quality", "event": event["type"], "prefix": "x-pdi"}
    return post(server, encode(event), **{**options, "secret": QUALITY_SECRET, **kwargs})


def test_di_quality_result_is_200_and_stored(quality_server: HTTPServer, registry: Registry) -> None:
    status, answer = post_quality(quality_server, quality_event())
    again, again_answer = post_quality(quality_server, quality_event())

    assert (status, answer) == (200, {"status": "recorded", "item": None, "execution_id": "exec-1"})
    assert (again, again_answer["status"]) == (200, "duplicate")
    assert [r["execution_id"] for r in ResultStore(registry).for_change("CHG-12")] == ["exec-1"]
    assert Inbox(registry).items(None) == []


def test_di_quality_needs_its_own_signature(quality_server: HTTPServer, registry: Registry) -> None:
    wrong_secret, _ = post_quality(quality_server, quality_event(), secret=TF_SECRET)
    bad_signature, _ = post_quality(quality_server, quality_event(), signature="v1=00")

    assert (wrong_secret, bad_signature) == (401, 401)
    assert ResultStore(registry).all() == []


def test_di_quality_path_without_secret_is_404(server: HTTPServer) -> None:
    status, answer = post_quality(server, quality_event())

    assert status == 404
    assert "/events/di-quality" not in answer["error"]


def test_di_quality_sends_only_test_results(quality_server: HTTPServer) -> None:
    gate = gate_event(source="di-quality")

    status, answer = post_quality(quality_server, gate)

    assert status == 400
    assert "gate.requested nie jest przyjmowane od source di-quality" in answer["error"]


def test_test_results_only_through_the_di_quality_path(quality_server: HTTPServer) -> None:
    from_tf = {**quality_event(), "source": "tf"}

    via_tf, tf_answer = post_quality(quality_server, from_tf, path="/events/tf", secret=TF_SECRET)
    wrong_source, source_answer = post_quality(quality_server, from_tf)

    assert via_tf == 400 and "tests.completed nie jest przyjmowane od source tf" in tf_answer["error"]
    assert wrong_source == 400 and "source" in source_answer["error"]


def test_di_quality_schema_invalid_is_400_without_echoing(quality_server: HTTPServer, registry: Registry) -> None:
    event = quality_event(failures=[{"test": "t", "message": "sekretny-tekst" * 100}])

    status, answer = post_quality(quality_server, event)

    assert status == 400
    assert "payload.failures.0.message" in answer["error"] and "sekretny-tekst" not in answer["error"]
    assert ResultStore(registry).all() == []


# --- F3: formularz zgłoszeń ---


def request(server: HTTPServer, method: str, path: str, body: bytes | None = None) -> tuple[int, str, str]:
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    headers = {"content-type": "application/x-www-form-urlencoded"} if body is not None else {}
    conn.request(method, path, body=body, headers=headers)
    response = conn.getresponse()
    data = response.read().decode()
    conn.close()
    return response.status, response.getheader("content-type") or "", data


def test_form_page_needs_the_form_token(server: HTTPServer) -> None:
    ok, kind, page = request(server, "GET", f"/problems/new?t={FORM_TOKEN}")
    wrong, _, _ = request(server, "GET", "/problems/new?t=zly")
    other, _, _ = request(server, "GET", "/events/tf")

    assert (ok, kind.split(";")[0]) == (200, "text/html")
    assert 'name="who"' in page
    assert wrong == 404
    assert other == 405


def test_form_post_records_problem_and_thanks(server: HTTPServer, registry: Registry) -> None:
    from pdi.problems import ProblemStore
    from tests.test_form import body

    status, kind, page = request(server, "POST", "/problems", body(t=FORM_TOKEN))

    assert (status, kind.split(";")[0]) == (201, "text/html")
    assert "PRB-1" in page
    stored = ProblemStore(registry).get("PRB-1")
    assert (stored["channel"], stored["status"]) == ("form", "new")


def test_form_post_with_errors_or_bad_token(server: HTTPServer, registry: Registry) -> None:
    from tests.test_form import body

    invalid, _, page = request(server, "POST", "/problems", body(t=FORM_TOKEN, who=""))
    forbidden, _, _ = request(server, "POST", "/problems", body(t="zly"))

    assert invalid == 400 and 'name="who"' in page
    assert forbidden == 403
    assert not (registry.root / "problems").exists()


def test_form_paths_are_404_without_form_token(registry: Registry) -> None:
    srv = make_server(Inbox(registry), {"tf": TF_SECRET}, port=0, clock=lambda: NOW)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, _ = request(srv, "GET", "/problems/new?t=x")
    finally:
        srv.shutdown()
        srv.server_close()

    assert status == 404


# --- połączenie z ShipScope: odczyt przy starcie i raz dziennie ---


def test_connection_line_says_the_state_or_the_problem() -> None:
    line = connection_line({"workspace": "Acme", "state": "connected", "receiver_url": "https://pdi.example.com"}, None)
    assert line == "pdi-receiver: ShipScope: workspace Acme, połączenie z pdi: connected\n"
    assert "pending" in connection_line({"workspace": "Acme", "state": "pending", "receiver_url": None}, None)
    assert connection_line(None, "ShipScope odpowiedział 401 na połączenie.") == (
        "pdi-receiver: ShipScope: ShipScope odpowiedział 401 na połączenie.\n"
    )


def test_main_watches_shipscope_when_configured(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    watched: list[Any] = []

    class Stop(Exception):
        pass

    class Server:
        def serve_forever(self) -> None:
            raise Stop

    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path))
    monkeypatch.setenv("PDI_SHIPSCOPE_SIGNING_SECRET", SECRET)
    monkeypatch.setattr("pdi.receiver.make_server", lambda *a, **k: Server())
    monkeypatch.setattr("pdi.receiver.watch_shipscope", lambda config: watched.append(config))

    monkeypatch.delenv("PDI_SHIPSCOPE_URL", raising=False)
    with pytest.raises(Stop):
        main()
    assert watched == [], "nothing to read without PDI_SHIPSCOPE_URL"

    monkeypatch.setenv("PDI_SHIPSCOPE_URL", "https://shipscope.example.com")
    monkeypatch.setenv("PDI_SHIPSCOPE_TOKEN", "shps_test")
    with pytest.raises(Stop):
        main()
    assert [c.url for c in watched] == ["https://shipscope.example.com"]


def test_ci_for_sdlc_decision_is_recorded_and_answered_with_its_number(registry: Registry) -> None:
    from tests.test_decision_recorded import recorded_event

    srv = make_server(Inbox(registry), {"ci_for_sdlc": CI_SECRET}, port=0, clock=lambda: NOW)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        body = encode(recorded_event())
        args: dict[str, Any] = {"path": "/events/ci_for_sdlc", "event": "decision.recorded", "prefix": "x-pdi"}
        status, answer = post(srv, body, secret=CI_SECRET, **args)
        again, again_answer = post(srv, body, secret=CI_SECRET, **args)
    finally:
        srv.shutdown()
        srv.server_close()

    assert (status, answer["status"], answer["item"]) == (200, "recorded", None)
    assert registry.get(answer["decision"])["decision_type"] == "finding.auto_close"
    assert (again, again_answer["status"], again_answer["decision"]) == (200, "duplicate", answer["decision"])


def test_recorded_decision_answer_links_its_console_page(registry: Registry, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_decision_recorded import recorded_event

    body = encode(recorded_event())
    args: dict[str, Any] = {"path": "/events/ci_for_sdlc", "event": "decision.recorded", "prefix": "x-pdi"}
    srv = make_server(Inbox(registry), {"ci_for_sdlc": CI_SECRET}, port=0, clock=lambda: NOW)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        _, without = post(srv, body, secret=CI_SECRET, **args)
        monkeypatch.setenv("PDI_CONSOLE_URL", "https://pdi.example.com/")
        _, again = post(srv, body, secret=CI_SECRET, **args)
    finally:
        srv.shutdown()
        srv.server_close()

    assert "decision_url" not in without
    assert again["decision_url"] == f"https://pdi.example.com/decisions/{again['decision']}"


def test_tf_decision_is_recorded_through_the_tf_path(registry: Registry) -> None:
    from tests.test_decision_recorded import tf_event

    srv = make_server(Inbox(registry), {"tf": TF_SECRET}, port=0, clock=lambda: NOW)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        args: dict[str, Any] = {"path": "/events/tf", "event": "decision.recorded", "prefix": "x-pdi"}
        status, answer = post(srv, encode(tf_event()), secret=TF_SECRET, **args)
    finally:
        srv.shutdown()
        srv.server_close()

    assert (status, answer["status"]) == (200, "recorded")
    assert registry.get(answer["decision"])["origin"]["app"] == "tf"
