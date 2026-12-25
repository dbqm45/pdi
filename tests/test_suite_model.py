"""Model organizacji dla drugiego przeglądu fabryki (AN14, kontrakt 0.40.1; `pdi.suite_model`, `GET /model`)."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import hmac
import io
import json
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from pdi import contract, suite_login, suite_model
from pdi.inbox import Inbox
from pdi.receiver import make_server
from pdi.registry import Registry

ISSUER = "https://identity.example.test/realms/suite"
ENV = {
    "PDI_SUITE_ISSUER": ISSUER,
    "PDI_SUITE_CLIENT_SECRET": "console-secret",
    "PDI_SUITE_ORGANIZATION": "ck-global",
    "PDI_SUITE_MODEL_CLIENT_SECRET": "model-secret",
}
URL = "https://identity.example.test/api/suite/model-connection?organization=ck-global"
EXAMPLE = json.loads((contract.CONTRACT_DIR / "examples" / "model-connection.json").read_text(encoding="utf-8"))
SECRET = "tf-secret-" + "x" * 22  # noqa: S105 — sekret testowy


def _link(**env: str) -> suite_model.ModelLink:
    link = suite_model.ModelLink.from_env({**ENV, **env})
    assert link is not None
    return link


class FakeIdentity:
    """Discovery, token endpoint i połączenie z modelem usługi tożsamości; `answer` ustawia test."""

    def __init__(self, answer: Any = None, *, status: int = 200) -> None:
        self.answer: Any = copy.deepcopy(EXAMPLE) if answer is None else answer
        self.status = status
        self.token_forms: list[dict[str, str]] = []
        self.reads: list[tuple[str, str]] = []
        self.refuse_model_token = False
        # Jak Keycloak po `configure` z kroku 8a: zakres gatewaya mają tylko znane organizacje.
        self.gateway_scopes = {"model-gateway-ck-global", "model-gateway-acme"}

    def get_json(self, url: str) -> Any:
        assert url == f"{ISSUER}/.well-known/openid-configuration"
        return {
            "issuer": ISSUER,
            "authorization_endpoint": f"{ISSUER}/protocol/openid-connect/auth",
            "token_endpoint": f"{ISSUER}/protocol/openid-connect/token",
            "jwks_uri": f"{ISSUER}/protocol/openid-connect/certs",
        }

    def post_form(self, url: str, data: dict[str, str]) -> Any:
        assert url == f"{ISSUER}/protocol/openid-connect/token"
        self.token_forms.append(data)
        if data["client_id"] == "di-decision-model" and self.refuse_model_token:
            raise suite_login.SuiteSignInError("/realms/suite/protocol/openid-connect/token: HTTP 401")
        scope = data.get("scope")
        if scope is not None and scope not in self.gateway_scopes:
            body = json.dumps({"error": "invalid_scope", "error_description": f"Invalid scopes: {scope}"}).encode()
            refusal = urllib.error.HTTPError(url, 400, "Bad Request", None, io.BytesIO(body))  # type: ignore[arg-type]
            raise suite_login.SuiteSignInError("/realms/suite/protocol/openid-connect/token: HTTP 400") from refusal
        return {"access_token": f"{data['client_id']}-token-{len(self.token_forms)}", "expires_in": 300}

    def get_bearer_status(self, url: str, token: str) -> tuple[int, Any]:
        self.reads.append((url, token))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.status, self.answer


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


def _model(fake: FakeIdentity, clock: Clock | None = None, **env: str) -> tuple[suite_model.SuiteModel, list[str]]:
    lines: list[str] = []
    return suite_model.SuiteModel(_link(**env), http=fake, now=clock or Clock(), log=lines.append), lines


def test_settings_come_from_the_suite_sign_in_and_the_model_client_secret() -> None:
    assert suite_model.ModelLink.from_env({}) is None
    link = _link()
    assert link.url == "https://identity.example.test/api/suite/model-connection"
    assert (link.model_client_id, link.model_client_secret) == ("di-decision-model", "model-secret")
    assert _link(PDI_SUITE_MODEL_CLIENT_SECRET="").model_client_secret is None
    with pytest.raises(ValueError, match="PDI_SUITE_CLIENT_SECRET"):
        suite_model.ModelLink.from_env({"PDI_SUITE_ISSUER": ISSUER, "PDI_SUITE_ORGANIZATION": "ck-global"})


def test_app_key_connection_goes_to_the_run_without_any_key() -> None:
    fake = FakeIdentity()
    model, lines = _model(fake)

    status, body = model.answer()

    assert status == 200
    assert body == {"connection": {k: EXAMPLE[k] for k in suite_model.FIELDS}}
    assert fake.reads == [(URL, "di-decision-token-1")]
    assert fake.token_forms == [
        {"grant_type": "client_credentials", "client_id": "di-decision", "client_secret": "console-secret"}
    ]
    assert lines == []


def test_suite_token_connection_carries_a_fresh_token_of_the_model_client() -> None:
    fake = FakeIdentity({**EXAMPLE, "auth": "suite_token"})
    model, _ = _model(fake)

    status, body = model.answer()
    again = model.answer()

    assert status == 200 and body["connection"]["auth"] == "suite_token"
    assert body["gateway_token"] == {"access_token": "di-decision-model-token-2", "expires_in": 300}
    assert again[1]["gateway_token"]["access_token"] == "di-decision-model-token-3", "a new token for each run"  # noqa: S105
    assert len(fake.reads) == 1, "the connection itself is kept for five minutes"
    assert [f["client_id"] for f in fake.token_forms] == ["di-decision", "di-decision-model", "di-decision-model"]
    assert fake.token_forms[1]["client_secret"] == "model-secret"  # noqa: S105
    assert fake.token_forms[1]["scope"] == "model-gateway-ck-global", "the gateway scope of the run's organization"
    assert "scope" not in fake.token_forms[0], "the receiver's own service token has no gateway scope"


def test_step_8d_each_organization_gets_a_token_asked_for_it_alone() -> None:
    fake = FakeIdentity()
    tokens = {}
    for alias in ("ck-global", "acme"):
        fake.answer = {**EXAMPLE, "organization": alias, "auth": "suite_token"}
        link = _link()
        link = dataclasses.replace(link, config=dataclasses.replace(link.config, organization=alias))
        status, body = suite_model.SuiteModel(link, http=fake, now=Clock(), log=lambda _: None).answer()
        assert status == 200
        tokens[alias] = body["gateway_token"]["access_token"]
    assert tokens["ck-global"] != tokens["acme"]
    asked = [f.get("scope") for f in fake.token_forms if f["client_id"] == "di-decision-model"]
    assert asked == ["model-gateway-ck-global", "model-gateway-acme"]


def test_step_8d_an_organization_without_a_gateway_scope_gets_no_token() -> None:
    fake = FakeIdentity({**EXAMPLE, "organization": "initech", "auth": "suite_token"})
    link = _link()
    link = dataclasses.replace(link, config=dataclasses.replace(link.config, organization="initech"))
    lines: list[str] = []
    status, body = suite_model.SuiteModel(link, http=fake, now=Clock(), log=lines.append).answer()
    assert (status, body["reason"]) == (503, "no_gateway_scope")
    assert "gateway_token" not in body
    assert "model-gateway-initech" in lines[-1]
    assert "Invalid scopes" not in json.dumps(body) + " ".join(lines), "never the identity service's description"


def test_no_connection_or_no_chosen_model_sends_the_run_to_its_own_variables() -> None:
    assert _model(FakeIdentity({"error": "no model connection"}, status=404))[0].answer() == (
        404,
        {"connection": None, "reason": "not_set"},
    )
    unfinished = {**EXAMPLE, "default_model": None}
    assert _model(FakeIdentity(unfinished))[0].answer()[0] == 404
    assert _model(FakeIdentity({**EXAMPLE, "protocol": None}))[0].answer()[0] == 404


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (suite_login.SuiteSignInError("/api/suite/model-connection: HTTP 403"), "identity_unreachable"),
        ({**EXAMPLE, "organization": "other-org"}, "bad_answer"),
        ({**EXAMPLE, "base_url": "https://llm.example.com/v1"}, "bad_answer"),
        ({**EXAMPLE, "api_key": "sk-secret"}, "bad_answer"),
        (["not", "an", "object"], "bad_answer"),
    ],
)
def test_an_unreadable_connection_turns_ai_off_without_values_in_the_log(answer: Any, reason: str) -> None:
    model, lines = _model(FakeIdentity(answer))

    status, body = model.answer()

    assert status == 503 and body["reason"] == reason
    assert "sk-secret" not in json.dumps(body) and not any("sk-secret" in line for line in lines)
    assert not any("token" in line and "-token-" in line for line in lines)
    assert len(lines) == 1


def test_a_failure_is_kept_for_a_minute_and_a_success_for_five() -> None:
    clock = Clock()
    fake = FakeIdentity(suite_login.SuiteSignInError("wystawca nieosiągalny: URLError"))
    model, _ = _model(fake, clock)
    assert model.answer()[0] == 503
    fake.answer = copy.deepcopy(EXAMPLE)
    assert model.answer()[0] == 503 and len(fake.reads) == 1
    clock.t += suite_model.FAILURE_SECONDS + 1
    assert model.answer()[0] == 200 and len(fake.reads) == 2
    clock.t += suite_model.CACHE_SECONDS - 1
    assert model.answer()[0] == 200 and len(fake.reads) == 2
    clock.t += 2
    assert model.answer()[0] == 200 and len(fake.reads) == 3


def test_suite_token_without_the_model_client_secret_or_a_refused_token_is_unavailable() -> None:
    suite = {**EXAMPLE, "auth": "suite_token"}
    model, lines = _model(FakeIdentity(suite), PDI_SUITE_MODEL_CLIENT_SECRET="")
    assert model.answer() == (503, {"error": "Odbiornik nie ma sekretu klienta modelu.", "reason": "no_model_client"})
    assert "PDI_SUITE_MODEL_CLIENT_SECRET" in lines[0]
    fake = FakeIdentity(suite)
    fake.refuse_model_token = True
    status, body = _model(fake)[0].answer()
    assert (status, body["reason"]) == (503, "token_refused")


def test_urllib_http_turns_only_a_404_into_a_status(monkeypatch: pytest.MonkeyPatch) -> None:
    http = suite_model.UrllibHttp()

    def refuse(code: int) -> Any:
        def read(req: urllib.request.Request) -> Any:
            raise suite_login.SuiteSignInError(f"x: HTTP {code}") from urllib.error.HTTPError(
                req.full_url,
                code,
                "x",
                {},
                None,  # type: ignore[arg-type]
            )

        return read

    monkeypatch.setattr(http, "_read", refuse(404))
    assert http.get_bearer_status("https://identity.example.test/x", "t") == (404, None)
    monkeypatch.setattr(http, "_read", refuse(403))
    with pytest.raises(suite_login.SuiteSignInError):
        http.get_bearer_status("https://identity.example.test/x", "t")
    monkeypatch.setattr(http, "_read", lambda req: {"ok": True})
    assert http.get_bearer_status("https://identity.example.test/x", "t") == (200, {"ok": True})


# --- odbiornik: podpisany GET /model, tylko dla tf ---


@pytest.fixture
def registry(tmp_path: Path) -> Registry:
    return Registry(tmp_path / "pdi")


def _serve(registry: Registry, model: suite_model.SuiteModel | None, secrets: dict[str, str]) -> Iterator[str]:
    server = make_server(Inbox(registry), secrets, host="127.0.0.1", port=0, model=model)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def _get(base: str, *, secret: str = SECRET, event: str = "model.connection", ts: int | None = None) -> tuple[int, Any]:
    stamp = str(ts if ts is not None else int(datetime.now(UTC).timestamp()))
    sig = "v1=" + hmac.new(secret.encode(), f"{stamp}./model".encode(), hashlib.sha256).hexdigest()
    headers = {"x-pdi-timestamp": stamp, "x-pdi-signature": sig, "x-pdi-event": event}
    req = urllib.request.Request(f"{base}/model", headers=headers)  # noqa: S310 - lokalny serwer testu
    try:
        with urllib.request.urlopen(req, timeout=5) as r:  # noqa: S310
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def test_receiver_gives_the_signed_run_the_connection_and_the_gateway_token(registry: Registry) -> None:
    fake = FakeIdentity({**EXAMPLE, "auth": "suite_token"})
    model, _ = _model(fake)
    for base in _serve(registry, model, {"tf": SECRET}):
        code, body = _get(base)
        assert code == 200
        assert body["connection"]["base_url"] == EXAMPLE["base_url"]
        assert body["gateway_token"]["access_token"].startswith("di-decision-model-token-")
        assert "updated_by" not in body["connection"] and "listing" not in body["connection"]


def test_receiver_refuses_unsigned_replayed_or_foreign_requests(registry: Registry) -> None:
    model, _ = _model(FakeIdentity())
    for base in _serve(registry, model, {"tf": SECRET}):
        assert _get(base, secret="wrong")[0] == 401  # noqa: S106
        assert _get(base, ts=1)[0] == 401
        assert _get(base, event="agents.status")[0] == 400
    for base in _serve(registry, model, {"di-quality": SECRET}):
        assert _get(base)[0] == 404, "without tf's secret there is no such page"


def test_receiver_without_suite_sign_in_sends_the_run_to_its_own_variables(registry: Registry) -> None:
    for base in _serve(registry, None, {"tf": SECRET}):
        assert _get(base) == (404, {"connection": None, "reason": "not_configured"})
