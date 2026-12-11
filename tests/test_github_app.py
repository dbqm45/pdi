"""Aplikacja GitHub DI Decision (pdi.github_app, docs/plan-github-app-suity.md krok 1): JWT, zawężone tokeny instalacji,
pamięć tokenów, odmowy bez sekretów i użycie w uruchomieniu fazy, stanie PR-a, plikach zmiany i stanie połączenia."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

from pdi import change_files, github_app, pr_state, suite_connections
from pdi.dispatch import DispatchConfig, dispatch_phase
from pdi.github_app import Credential, GitHubApp, GitHubAppError

REPO = "acme/shop"
NOW = 1_800_000_000.0
TOKEN_A = "ghs_" + "a" * 36
TOKEN_B = "ghs_" + "b" * 36
LONG_TOKEN = "ghs_" + "c" * 400  # nowy, bezstanowy format: dłuższy niż 40 znaków
MANIFEST = Path(__file__).resolve().parents[1] / "deploy" / "github-app-manifest.json"


@pytest.fixture(scope="module")
def key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _pem(key: rsa.RSAPrivateKey) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()


def _stamp(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeApi:
    """API GitHuba dla aplikacji: instalacja w repozytorium i tokeny instalacji; zapisuje każde żądanie."""

    def __init__(self, clock: list[float], tokens: list[str] | None = None) -> None:
        self.clock = clock
        self.tokens = list(tokens or [TOKEN_A, TOKEN_B])
        self.calls: list[tuple[str, str, dict[str, str], Any]] = []
        self.installation_status = 200
        self.token_status = 201
        self.error: Exception | None = None

    def __call__(self, method: str, url: str, headers: dict[str, str], body: bytes | None) -> tuple[int, bytes]:
        self.calls.append((method, url, headers, json.loads(body) if body else None))
        if self.error:
            raise self.error
        if url.endswith(f"/repos/{REPO}/installation"):
            return self.installation_status, json.dumps({"id": 42}).encode()
        if url.endswith("/app/installations/42/access_tokens"):
            token = self.tokens.pop(0)
            body_out = {"token": token, "expires_at": _stamp(self.clock[0] + 3600)}
            return self.token_status, json.dumps(body_out).encode()
        return 404, b""


@pytest.fixture
def clock() -> list[float]:
    return [NOW]


@pytest.fixture
def api(clock: list[float]) -> FakeApi:
    return FakeApi(clock)


@pytest.fixture
def app(key: rsa.RSAPrivateKey, api: FakeApi, clock: list[float]) -> GitHubApp:
    return GitHubApp(app_id="123", private_key=key, request=api, clock=lambda: clock[0])


def _decode(part: str) -> Any:
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def test_ga01_jwt_is_rs256_signed_by_the_app_key_with_a_short_life(app: GitHubApp, key: rsa.RSAPrivateKey) -> None:
    header, payload, signature = app.jwt().split(".")
    assert _decode(header) == {"alg": "RS256", "typ": "JWT"}
    claims = _decode(payload)
    assert claims == {"iat": int(NOW) - 60, "exp": int(NOW) + 540, "iss": "123"}
    raw = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
    key.public_key().verify(raw, f"{header}.{payload}".encode(), padding.PKCS1v15(), hashes.SHA256())


def test_ga02_token_is_narrowed_to_one_repository_and_the_call_permissions(app: GitHubApp, api: FakeApi) -> None:
    assert app.token(REPO, github_app.DISPATCH_PERMISSIONS) == TOKEN_A
    (m1, u1, h1, _), (m2, u2, h2, body) = api.calls
    assert (m1, u1) == ("GET", "https://api.github.com/repos/acme/shop/installation")
    assert (m2, u2) == ("POST", "https://api.github.com/app/installations/42/access_tokens")
    assert body == {"repositories": ["shop"], "permissions": {"actions": "write"}}
    assert h1["authorization"].startswith("Bearer ey") and h2["x-github-api-version"] == "2022-11-28"


def test_ga03_tokens_are_kept_until_five_minutes_before_expiry(
    app: GitHubApp, api: FakeApi, clock: list[float]
) -> None:
    assert app.token(REPO, github_app.READ_PERMISSIONS) == TOKEN_A
    clock[0] += 3600 - 301
    assert app.token(REPO, github_app.READ_PERMISSIONS) == TOKEN_A
    assert len(api.calls) == 2  # instalacja i jeden token
    clock[0] += 2
    assert app.token(REPO, github_app.READ_PERMISSIONS) == TOKEN_B
    assert [c[0] for c in api.calls] == ["GET", "POST", "POST"]  # instalacja z pamięci


def test_ga04_other_permissions_get_their_own_token_and_fresh_asks_again(app: GitHubApp, api: FakeApi) -> None:
    api.tokens = [TOKEN_A, TOKEN_B, LONG_TOKEN]
    assert app.token(REPO, github_app.DISPATCH_PERMISSIONS) == TOKEN_A
    assert app.token(REPO, github_app.READ_PERMISSIONS) == TOKEN_B
    assert app.token(REPO, github_app.READ_PERMISSIONS, fresh=True) == LONG_TOKEN
    assert [c[0] for c in api.calls] == ["GET", "POST", "POST", "GET", "POST"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"installation_status": 404}, "GitHub odpowiedział 404 na instalację aplikacji GitHub w repozytorium."),
        ({"token_status": 403}, "GitHub odpowiedział 403 na token aplikacji GitHub."),
        ({"tokens": ["zły token\r\nx: y"]}, "GitHub zwrócił niepoprawny token aplikacji GitHub."),
        ({"error": OSError("Bearer eyJ… sekret")}, "Nie udało się nawiązać połączenia z GitHubem."),
    ],
)
def test_ga05_failures_are_fixed_sentences_without_secrets(
    app: GitHubApp, api: FakeApi, change: dict[str, Any], message: str
) -> None:
    for name, value in change.items():
        setattr(api, name, value)
    with pytest.raises(GitHubAppError) as caught:
        app.token(REPO, github_app.READ_PERMISSIONS)
    assert str(caught.value) == message
    assert caught.value.__cause__ is None or not isinstance(caught.value.__cause__, OSError)


def test_ga05b_a_repository_must_be_owner_slash_name(app: GitHubApp, api: FakeApi) -> None:
    for bad in ("shop", "acme/../shop", "acme/shop/x"):
        with pytest.raises(GitHubAppError, match="właściciel/repo"):
            app.token(bad, github_app.READ_PERMISSIONS)
    assert api.calls == []


def test_ga06_settings_from_env(key: rsa.RSAPrivateKey) -> None:
    pem = _pem(key)
    assert github_app.from_env({}) is None
    with pytest.raises(ValueError, match="obu"):
        github_app.from_env({"PDI_GITHUB_APP_ID": "123"})
    with pytest.raises(ValueError, match="identyfikatorem"):
        github_app.from_env({"PDI_GITHUB_APP_ID": "12 3", "PDI_GITHUB_APP_PRIVATE_KEY": pem})
    with pytest.raises(ValueError, match="PEM") as caught:
        github_app.from_env({"PDI_GITHUB_APP_ID": "123", "PDI_GITHUB_APP_PRIVATE_KEY": "-----BEGIN nie klucz"})
    assert "nie klucz" not in str(caught.value)
    ec_pem = (
        ec.generate_private_key(ec.SECP256R1())
        .private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        .decode()
    )
    with pytest.raises(ValueError, match="RSA"):
        github_app.from_env({"PDI_GITHUB_APP_ID": "123", "PDI_GITHUB_APP_PRIVATE_KEY": ec_pem})
    one_line = pem.strip().replace("\n", "\\n")  # klucz w pliku .env w jednej linii (jak w di-deploy)
    first = github_app.from_env({"PDI_GITHUB_APP_ID": "123", "PDI_GITHUB_APP_PRIVATE_KEY": one_line})
    again = github_app.from_env({"PDI_GITHUB_APP_ID": "123", "PDI_GITHUB_APP_PRIVATE_KEY": pem})
    assert first is not None and first is again  # tokeny w pamięci przeżywają kolejny odczyt konfiguracji
    assert "PRIVATE" not in repr(first) and "private_key" not in repr(first)
    client_id = github_app.from_env({"PDI_GITHUB_APP_ID": "Iv23liAbc", "PDI_GITHUB_APP_PRIVATE_KEY": pem})
    assert client_id is not None and client_id.app_id == "Iv23liAbc"


def test_ga07_code_never_asks_for_more_than_the_manifest_grants() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    granted = manifest["default_permissions"]
    order = {"read": 1, "write": 2}
    for wanted in (github_app.DISPATCH_PERMISSIONS, github_app.READ_PERMISSIONS):
        for name, level in wanted.items():
            assert order[granted[name]] >= order[level], name
    assert manifest["hook_attributes"]["active"] is False and manifest["default_events"] == []
    assert set(granted) == {"actions", "contents", "pull_requests", "metadata"}


# --- użycie w pdi ---


class FakePost:
    def __init__(self, statuses: list[int]) -> None:
        self.statuses = statuses
        self.headers: list[dict[str, str]] = []

    def __call__(self, url: str, headers: dict[str, str], body: bytes) -> int:
        self.headers.append(headers)
        return self.statuses.pop(0)


def _dispatch(cfg: DispatchConfig, post: FakePost) -> dict[str, Any]:
    return dispatch_phase(
        cfg, change="CHG-1", phase="design", gate="B2", outcome="approved", decision="DEC-1", rework=False,
        at="2026-12-11T10:00:00Z", post=post,
    )  # fmt: skip


def test_ga08_dispatch_uses_the_app_and_renews_once_after_a_refusal(app: GitHubApp, api: FakeApi) -> None:
    cfg = DispatchConfig(repo=REPO, token="ghp_stary_token_osobisty", app=app)  # noqa: S106
    post = FakePost([401, 204])
    result = _dispatch(cfg, post)
    assert result["status"] == "sent"
    assert [h["authorization"] for h in post.headers] == [f"Bearer {TOKEN_A}", f"Bearer {TOKEN_B}"]
    assert all(c[3] == {"repositories": ["shop"], "permissions": {"actions": "write"}} for c in api.calls[1:] if c[3])
    assert "ghp_" not in json.dumps(result) and TOKEN_A not in json.dumps(result)


def test_ga09_dispatch_failures_from_the_app_are_recorded_without_secrets(app: GitHubApp, api: FakeApi) -> None:
    api.installation_status = 404
    result = _dispatch(DispatchConfig(repo=REPO, app=app), FakePost([204]))
    assert result["status"] == "failed"
    assert result["error"] == "GitHub odpowiedział 404 na instalację aplikacji GitHub w repozytorium."
    broken = DispatchConfig(repo=REPO, app_error="PDI_GITHUB_APP_PRIVATE_KEY nie jest kluczem prywatnym PEM bez hasła.")
    assert _dispatch(broken, FakePost([204]))["error"].startswith("PDI_GITHUB_APP_PRIVATE_KEY")
    none = _dispatch(DispatchConfig(repo=REPO), FakePost([204]))
    assert "PDI_GITHUB_TOKEN ani aplikacji GitHub" in none["error"]


def test_ga10_dispatch_config_reads_the_app_from_env(monkeypatch: pytest.MonkeyPatch, key: rsa.RSAPrivateKey) -> None:
    monkeypatch.setenv("PDI_GITHUB_APP_ID", "123")
    monkeypatch.setenv("PDI_GITHUB_APP_PRIVATE_KEY", _pem(key))
    cfg = DispatchConfig.from_env()
    assert cfg.app is not None and cfg.app_error is None and cfg.connected
    monkeypatch.setenv("PDI_GITHUB_APP_PRIVATE_KEY", "zły")
    cfg = DispatchConfig.from_env()
    assert cfg.app is None and cfg.app_error is not None and "zły" not in cfg.app_error


def test_ga11_pr_state_reads_with_a_read_token_for_the_pr_repository(app: GitHubApp, api: FakeApi) -> None:
    seen: list[dict[str, str]] = []

    def get(url: str, headers: dict[str, str]) -> tuple[int, bytes]:
        seen.append(headers)
        return (401, b"") if len(seen) == 1 else (200, json.dumps({"state": "closed", "merged": True}).encode())

    found = pr_state.check(f"https://github.com/{REPO}/pull/7", DispatchConfig(repo=None, app=app), get=get)
    assert found == {"state": "merged"}
    assert [h["authorization"] for h in seen] == [f"Bearer {TOKEN_A}", f"Bearer {TOKEN_B}"]
    assert api.calls[1][3]["permissions"] == {"contents": "read", "pull_requests": "read"}
    other = pr_state.check("https://github.com/obcy/repo/pull/1", DispatchConfig(repo=None, app=app), get=get)
    assert other == {
        "state": "unknown",
        "reason": "GitHub odpowiedział 404 na instalację aplikacji GitHub w repozytorium.",
    }


def test_ga12_change_files_prefer_the_app_over_tokens(app: GitHubApp, api: FakeApi, key: rsa.RSAPrivateKey) -> None:
    env = {"PDI_DISPATCH_REPO": REPO, "PDI_GITHUB_APP_ID": "123", "PDI_GITHUB_APP_PRIVATE_KEY": _pem(key)}
    found = change_files.from_env({**env, "PDI_GITHUB_READ_TOKEN": "odczyt"}, checkout=None, git=lambda a, c: (0, ""))
    assert isinstance(found, change_files.GitHubFiles) and found.credential.renewable
    broken = change_files.from_env(
        {**env, "PDI_GITHUB_APP_PRIVATE_KEY": "zły", "PDI_GITHUB_READ_TOKEN": "odczyt"},
        checkout=None,
        git=lambda a, c: (0, ""),
    )
    assert isinstance(broken, change_files.GitHubFiles) and broken.credential.static == "odczyt"

    seen: list[str] = []

    def get(url: str, headers: dict[str, str]) -> tuple[int, bytes]:
        seen.append(headers["authorization"])
        return (401, b"") if len(seen) == 1 else (200, b"[]")

    files = change_files.GitHubFiles(REPO, Credential(REPO, github_app.READ_PERMISSIONS, app=app), get=get)
    assert files.list("main", "docs/project/changes/CHG-1/") == []
    assert seen == [f"Bearer {TOKEN_A}", f"Bearer {TOKEN_B}"]
    api.error = OSError("sekret")
    fresh = change_files.GitHubFiles(REPO, Credential("acme/other", github_app.READ_PERMISSIONS, app=app), get=get)
    assert fresh.list("main", "docs/") is None  # błąd aplikacji: nic, bez treści wyjątku


def test_ga13_connections_summary_names_the_app(app: GitHubApp) -> None:
    refused = {"dispatch": {"status": "failed", "at": "2026-12-11T10:00:00Z", "repo": REPO,
                            "error": "GitHub odpowiedział 401 na token aplikacji GitHub."}}  # fmt: skip
    found = suite_connections.github_connection(DispatchConfig(repo=REPO, app=app), [refused])
    assert (found["state"], found["error"]) == ("expired", suite_connections.APP_EXPIRED_TEXT)
    ok = suite_connections.github_connection(DispatchConfig(repo=REPO, app=app), [])
    assert ok["state"] == "connected"
    bad = suite_connections.github_connection(DispatchConfig(repo=REPO, app_error="x"), [])
    assert bad == {"tool": "github", "state": "error", "error": suite_connections.APP_SETTINGS_TEXT}
    assert suite_connections.github_connection(DispatchConfig(repo=None, app=app), [])["state"] == "not_connected"
