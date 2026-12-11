"""Lista aplikacji suity dla przełącznika w konsoli (kontrakt 0.38.0, W5; `pdi.suite_apps`)."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from pdi import contract, suite_apps, suite_login

ISSUER = "https://identity.example.test/realms/suite"
CONFIG = suite_login.SuiteConfig(
    issuer=ISSUER,
    client_id="di-decision",
    client_secret="console-secret",  # noqa: S106 — sekret testowy
    organization="ck-global",
)
URL = "https://identity.example.test/api/suite/applications"
SUB = "6f1c2b9e-3a4d-4e5f-8a7b-9c0d1e2f3a4b"
EXAMPLE = json.loads((contract.CONTRACT_DIR / "examples" / "applications.json").read_text(encoding="utf-8"))


class FakeIdentity:
    """Discovery i token endpoint wystawcy oraz lista aplikacji usługi tożsamości; `answer` ustawia test."""

    def __init__(self, answer: Any = None) -> None:
        self.answer: Any = copy.deepcopy(EXAMPLE) if answer is None else answer
        self.token_forms: list[dict[str, str]] = []
        self.lists: list[tuple[str, str]] = []
        self.discoveries = 0
        self.expires_in: Any = 300

    def get_json(self, url: str) -> Any:
        assert url == f"{ISSUER}/.well-known/openid-configuration"
        self.discoveries += 1
        return {
            "issuer": ISSUER,
            "authorization_endpoint": f"{ISSUER}/protocol/openid-connect/auth",
            "token_endpoint": f"{ISSUER}/protocol/openid-connect/token",
            "jwks_uri": f"{ISSUER}/protocol/openid-connect/certs",
        }

    def post_form(self, url: str, data: dict[str, str]) -> Any:
        assert url == f"{ISSUER}/protocol/openid-connect/token"
        self.token_forms.append(data)
        return {"access_token": f"service-token-{len(self.token_forms)}", "expires_in": self.expires_in}

    def get_bearer(self, url: str, token: str) -> Any:
        self.lists.append((url, token))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


def _apps(fake: FakeIdentity, clock: Clock | None = None) -> tuple[suite_apps.SuiteApps, list[str]]:
    lines: list[str] = []
    return suite_apps.SuiteApps(CONFIG, URL, http=fake, now=clock or Clock(), log=lines.append), lines


def test_the_list_comes_with_the_consoles_service_token_and_follows_the_contract() -> None:
    fake = FakeIdentity()
    apps, lines = _apps(fake)

    got = apps.for_person(SUB)

    assert got is not None and [a.app for a in got] == [a["app"] for a in EXAMPLE["applications"]]
    assert got[0] == suite_apps.App(app="di-admin", name="Admin Console", url=EXAMPLE["applications"][0]["url"],
                                    access=True)  # fmt: skip
    assert fake.token_forms == [
        {"grant_type": "client_credentials", "client_id": "di-decision", "client_secret": "console-secret"}
    ]
    assert fake.lists == [(f"{URL}?organization=ck-global&sub={SUB}", "service-token-1")]
    assert lines == []


def test_the_address_is_the_identity_service_host_of_the_suite_home() -> None:
    assert suite_apps.applications_url("https://identity.example.test/admin") == URL
    assert suite_apps.applications_url("http://localhost:3000/admin") == "http://localhost:3000/api/suite/applications"


def test_lists_and_the_token_are_kept_and_asked_again_when_they_expire() -> None:
    fake, clock = FakeIdentity(), Clock()
    apps, _ = _apps(fake, clock)
    other = "0b6e7c1d-2f3a-4b5c-9d8e-7f6a5b4c3d2e"

    first = apps.for_person(SUB)
    assert apps.for_person(SUB) is first and len(fake.lists) == 1
    apps.for_person(other)
    assert len(fake.lists) == 2 and len(fake.token_forms) == 1 and fake.discoveries == 1

    clock.t += suite_apps.CACHE_SECONDS + 1
    apps.for_person(SUB)
    assert len(fake.lists) == 3 and len(fake.token_forms) == 2  # token żyje 300 s − 30 s, lista 5 minut


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (suite_login.SuiteSignInError("/api/suite/applications: HTTP 403"), "HTTP 403"),
        (suite_login.SuiteSignInError("/api/suite/applications: HTTP 404"), "HTTP 404"),
        (suite_login.SuiteSignInError("wystawca nieosiągalny: TimeoutError"), "TimeoutError"),
        ({"organization": "ck-global"}, "required"),
        ([], "type"),
        ({**EXAMPLE, "organization": "globex"}, "innej organizacji"),
        ({**EXAMPLE, "applications": [{**EXAMPLE["applications"][0], "url": "javascript:alert(1)"}]}, "pattern"),
        ({**EXAMPLE, "applications": [{**EXAMPLE["applications"][0], "url": "http://evil.example"}]}, "pattern"),
        ({**EXAMPLE, "applications": [{**EXAMPLE["applications"][0], "email": "ola@example.com"}]}, "additional"),
    ],
)
def test_any_failure_gives_no_list_and_is_tried_again_after_a_minute(answer: Any, reason: str) -> None:
    fake, clock = FakeIdentity(answer), Clock()
    apps, lines = _apps(fake, clock)

    assert apps.for_person(SUB) is None
    assert apps.for_person(SUB) is None and len(fake.lists) == 1  # porażka też jest pamiętana
    assert len(lines) == 1 and reason in lines[0]
    # w logu nie ma tokenu, sekretu ani wartości z odpowiedzi
    assert "service-token" not in lines[0] and "console-secret" not in lines[0]
    assert "javascript" not in lines[0] and "evil" not in lines[0] and "ola@" not in lines[0]

    clock.t += suite_apps.FAILURE_SECONDS + 1
    fake.answer = copy.deepcopy(EXAMPLE)
    assert apps.for_person(SUB) is not None


def test_a_token_endpoint_without_a_token_gives_no_list() -> None:
    fake = FakeIdentity()
    fake.post_form = lambda url, data: {"error": "unauthorized_client"}  # type: ignore[method-assign]
    apps, lines = _apps(fake)

    assert apps.for_person(SUB) is None and fake.lists == []
    assert "konta usługowego" in lines[0]


@pytest.mark.parametrize("sub", ["sub-1", "", "../admin", f"{SUB}&organization=globex", SUB.upper()])
def test_a_person_id_of_another_shape_is_never_sent(sub: str) -> None:
    fake = FakeIdentity()
    apps, _ = _apps(fake)

    assert apps.for_person(sub) is None and fake.lists == [] and fake.token_forms == []


def test_the_example_of_the_contract_is_what_the_parser_accepts() -> None:
    assert len(suite_apps.parse(EXAMPLE, "ck-global")) == len(EXAMPLE["applications"])
    with pytest.raises(ValueError, match="innej organizacji"):
        suite_apps.parse(EXAMPLE, "acme")


def test_the_real_http_client_sends_the_token_in_the_header_and_has_a_short_time_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    class Answer:
        def __enter__(self) -> Answer:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self, n: int) -> bytes:
            return json.dumps(EXAMPLE).encode()

    def fake_urlopen(req: Any, timeout: float) -> Answer:
        seen.update(url=req.full_url, auth=req.get_header("Authorization"), timeout=timeout)
        return Answer()

    monkeypatch.setattr(suite_apps.urllib.request, "urlopen", fake_urlopen)
    assert suite_apps.UrllibHttp().get_bearer(URL, "t0k") == EXAMPLE
    assert seen == {"url": URL, "auth": "Bearer t0k", "timeout": suite_apps.TIMEOUT_SECONDS}
    assert suite_apps.TIMEOUT_SECONDS < suite_login.TIMEOUT_SECONDS
