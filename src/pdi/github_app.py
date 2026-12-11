"""Aplikacja GitHub DI Decision: krótkie tokeny instalacji zamiast tokenów osobistych (plan-github-app-suity.md, k. 1).

Z `PDI_GITHUB_APP_ID` i `PDI_GITHUB_APP_PRIVATE_KEY` (PEM; w pliku `.env` w jednej linii z `\\n`) pdi podpisuje JWT
aplikacji (RS256, 9 minut), znajduje instalację w repozytorium (`GET /repos/{owner}/{repo}/installation`) i wydaje token
instalacji zawężony do tego jednego repozytorium i do uprawnień danego wywołania (`POST
/app/installations/{id}/access_tokens` z `repositories` i `permissions`). GitHub wydaje go na godzinę; pdi trzyma go
w pamięci do 5 minut przed wygaśnięciem, a po odmowie (401) wydaje nowy raz. Bez tych ustawień zostają
`PDI_GITHUB_TOKEN` i `PDI_GITHUB_READ_TOKEN`; aplikacja ma pierwszeństwo, gdy są obie.

Błąd to `GitHubAppError` ze stałym zdaniem („GitHub odpowiedział <kod> …” albo o połączeniu): bez klucza, JWT, tokenu
i treści odpowiedzi GitHuba.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

API = "https://api.github.com"
TIMEOUT_SECONDS = 10
MAX_RESPONSE = 100_000
JWT_SECONDS = 9 * 60
CLOCK_SKEW_SECONDS = 60
RENEW_BEFORE_SECONDS = 5 * 60
_REPO = re.compile(r"^([A-Za-z0-9_.-]{1,100})/([A-Za-z0-9_.-]{1,100})$")
_APP_ID = re.compile(r"^(?:[0-9]{1,20}|Iv[A-Za-z0-9._]{1,60})$")
# Tokeny instalacji mają różne formaty (`ghs_…`, od 2026 także dłuższe, bezstanowe): tylko znaki bezpieczne w nagłówku.
_TOKEN = re.compile(r"^[A-Za-z0-9_.\-]{20,4096}$")

# Uprawnienia tokenów na wywołanie (plan §4); żadne nie przekracza uprawnień aplikacji z `github-app-manifest.json`.
DISPATCH_PERMISSIONS = {"actions": "write"}
READ_PERMISSIONS = {"contents": "read", "pull_requests": "read"}

# (metoda, adres, nagłówki, treść) -> (status, treść)
Request = Callable[[str, str, dict[str, str], bytes | None], tuple[int, bytes]]


class GitHubAppError(Exception):
    """Stałe zdanie do zapisu w stanie zmiany; nigdy treść odpowiedzi GitHuba ani sekret."""


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


@dataclass
class GitHubApp:
    app_id: str
    private_key: rsa.RSAPrivateKey = field(repr=False)
    request: Request | None = field(default=None, repr=False, compare=False)
    clock: Callable[[], float] = field(default=time.time, repr=False, compare=False)
    _installations: dict[str, int] = field(default_factory=dict, repr=False, compare=False)
    _tokens: dict[tuple[str, tuple[tuple[str, str], ...]], tuple[str, float]] = field(
        default_factory=dict, repr=False, compare=False
    )
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def jwt(self) -> str:
        now = int(self.clock())
        header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
        claims = {"iat": now - CLOCK_SKEW_SECONDS, "exp": now + JWT_SECONDS, "iss": self.app_id}
        payload = _b64url(json.dumps(claims, separators=(",", ":")).encode())
        signing_input = f"{header}.{payload}".encode()
        signature = self.private_key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
        return f"{header}.{payload}.{_b64url(signature)}"

    def token(self, repo: str, permissions: Mapping[str, str], *, fresh: bool = False) -> str:
        """Token instalacji tylko dla `repo` i tylko z `permissions`; z pamięci, chyba że `fresh` (po odmowie)."""
        m = _REPO.match(repo)
        if m is None or ".." in repo:
            raise GitHubAppError("Repozytorium musi mieć postać właściciel/repo.")
        key = (repo.lower(), tuple(sorted(permissions.items())))
        with self._lock:
            now = self.clock()
            cached = self._tokens.get(key)
            if cached and not fresh and cached[1] - RENEW_BEFORE_SECONDS > now:
                return cached[0]
            if fresh:
                self._installations.pop(repo.lower(), None)
            installation = self._installation(repo)
            body = json.dumps({"repositories": [m.group(2)], "permissions": dict(permissions)}).encode()
            status, raw = self._call("POST", f"{API}/app/installations/{installation}/access_tokens", body)
            if status != 201:
                if status == 404:
                    self._installations.pop(repo.lower(), None)
                raise GitHubAppError(f"GitHub odpowiedział {status} na token aplikacji GitHub.")
            token, expires = _parse_token(raw, now)
            self._tokens[key] = (token, expires)
            return token

    def _installation(self, repo: str) -> int:
        found = self._installations.get(repo.lower())
        if found is not None:
            return found
        status, raw = self._call("GET", f"{API}/repos/{repo}/installation", None)
        if status != 200:
            raise GitHubAppError(f"GitHub odpowiedział {status} na instalację aplikacji GitHub w repozytorium.")
        try:
            data: Any = json.loads(raw)
        except ValueError:
            data = None
        if not isinstance(data, dict) or not isinstance(data.get("id"), int) or isinstance(data.get("id"), bool):
            raise GitHubAppError("GitHub zwrócił niepoprawną instalację aplikacji GitHub.")
        self._installations[repo.lower()] = data["id"]
        return int(data["id"])

    def _call(self, method: str, url: str, body: bytes | None) -> tuple[int, bytes]:
        headers = {
            "accept": "application/vnd.github+json",
            "authorization": f"Bearer {self.jwt()}",
            "x-github-api-version": "2022-11-28",
        }
        if body is not None:
            headers["content-type"] = "application/json"
        try:
            return (self.request or _request)(method, url, headers, body)
        except (OSError, ValueError):
            # Treść wyjątku może nieść nagłówki z JWT — nie przepisujemy jej.
            raise GitHubAppError("Nie udało się nawiązać połączenia z GitHubem.") from None


def _parse_token(raw: bytes, now: float) -> tuple[str, float]:
    try:
        data: Any = json.loads(raw)
    except ValueError:
        data = None
    token = data.get("token") if isinstance(data, dict) else None
    expires_at = data.get("expires_at") if isinstance(data, dict) else None
    if not isinstance(token, str) or not _TOKEN.match(token):
        raise GitHubAppError("GitHub zwrócił niepoprawny token aplikacji GitHub.")
    try:
        expires = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00")).timestamp()
    except ValueError:
        expires = now + 3600  # GitHub wydaje token na godzinę
    return token, min(expires, now + 3600)


@dataclass(frozen=True)
class Credential:
    """Skąd wziąć token do jednego repozytorium: aplikacja GitHub (odnawialny) albo stały token osobisty."""

    repo: str
    permissions: Mapping[str, str]
    app: GitHubApp | None = field(default=None, repr=False)
    static: str | None = field(default=None, repr=False)

    @property
    def renewable(self) -> bool:
        return self.app is not None

    def get(self, *, fresh: bool = False) -> str:
        if self.app is not None:
            return self.app.token(self.repo, self.permissions, fresh=fresh)
        if not self.static:
            raise GitHubAppError("Brak tokenu GitHuba.")
        return self.static


_shared: dict[tuple[str, str], GitHubApp] = {}
_shared_lock = threading.Lock()


def from_env(env: Mapping[str, str]) -> GitHubApp | None:
    """Aplikacja z `PDI_GITHUB_APP_ID` i `PDI_GITHUB_APP_PRIVATE_KEY`; `None` bez obu; `ValueError` przy błędzie.

    Ta sama konfiguracja daje ten sam obiekt w całym procesie, więc tokeny w pamięci przeżywają kolejne odczyty
    konfiguracji (MCP czyta ją przy każdym wywołaniu).
    """
    app_id = (env.get("PDI_GITHUB_APP_ID") or "").strip()
    pem = (env.get("PDI_GITHUB_APP_PRIVATE_KEY") or "").strip().replace("\\n", "\n")
    if not app_id and not pem:
        return None
    if not app_id or not pem:
        raise ValueError("Aplikacja GitHub wymaga obu: PDI_GITHUB_APP_ID i PDI_GITHUB_APP_PRIVATE_KEY.")
    if not _APP_ID.match(app_id):
        raise ValueError("PDI_GITHUB_APP_ID musi być identyfikatorem albo Client ID aplikacji GitHub.")
    key = (app_id, hashlib.sha256(pem.encode()).hexdigest())
    with _shared_lock:
        if key in _shared:
            return _shared[key]
        try:
            private_key = serialization.load_pem_private_key(pem.encode(), password=None)
        except (ValueError, TypeError):
            raise ValueError("PDI_GITHUB_APP_PRIVATE_KEY nie jest kluczem prywatnym PEM bez hasła.") from None
        if not isinstance(private_key, rsa.RSAPrivateKey):
            raise ValueError("PDI_GITHUB_APP_PRIVATE_KEY musi być kluczem RSA (klucz aplikacji GitHub).")
        _shared[key] = GitHubApp(app_id=app_id, private_key=private_key)
        return _shared[key]


def _request(method: str, url: str, headers: dict[str, str], body: bytes | None) -> tuple[int, bytes]:
    if not url.startswith(f"{API}/"):
        raise ValueError("tylko API GitHuba")
    request = urllib.request.Request(url, data=body, headers=headers, method=method)  # noqa: S310 — stały adres API
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            return int(response.status), response.read(MAX_RESPONSE)
    except urllib.error.HTTPError as e:
        return int(e.code), b""
