"""Skąd konsola czyta pliki zmiany (`docs/project/changes/<CHG>/`) i diff cięcia: z lokalnego klonu albo z GitHuba.

Lokalnie (`sdlc up`, `PDI_DISPATCH_CHECKOUT`) — `git ls-tree`/`cat-file`/`diff` w klonie produktu, jak dotąd. Konsola
jako usługa (DA4 krok 2, docs/plan-da4-konsola-uslugi.md) nie ma klonu: czyta te same gałęzie fazy z API GitHuba
(Contents API, Git Blobs, Compare) repozytorium `PDI_DISPATCH_REPO`: tokenem aplikacji GitHub DI Decision
(`pdi.github_app`, tylko odczyt treści i PR-ów tego repozytorium), a bez niej `PDI_GITHUB_READ_TOKEN` albo
`PDI_GITHUB_TOKEN`. Białą listę nazw, limit rozmiaru i odrzucanie symlinków robi
konsola dla obu źródeł tak samo; tutaj tylko odczyt. Token nigdy nie trafia do wyniku ani do komunikatu błędu.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol

from pdi import github_app
from pdi.github_app import Credential, GitHubAppError

PHASES_NEWEST_FIRST = ("delivery", "design", "architecture", "requirements", "intent")
REPO = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
TIMEOUT_SECONDS = 10
MAX_RESPONSE = 2_000_000
API = "https://api.github.com"

Git = Callable[[list[str], Path], tuple[int, str]]
Get = Callable[[str, dict[str, str]], tuple[int, bytes]]
# (tryb jak w `git ls-tree`: 100644/100755 plik, 120000 symlink, inne — katalog itp.; sha blobu; nazwa pliku)
Entry = tuple[str, str, str]


class ChangeFiles(Protocol):
    def refs(self, change: str) -> list[str]:
        """Gałęzie, na których szukać plików zmiany: od najnowszej fazy do `main`."""
        ...

    def list(self, ref: str, folder: str) -> list[Entry] | None:
        """Wpisy katalogu `folder` na gałęzi `ref`; None, gdy gałęzi albo katalogu nie ma."""
        ...

    def size(self, sha: str) -> int | None: ...

    def blob(self, sha: str) -> bytes | None: ...

    def diff(self, base: str, head: str) -> str:
        """`base...head` jako tekst diffu; przy błędzie tekst w nawiasie zamiast diffu."""
        ...


def _phase_refs(change: str) -> list[str]:
    return [f"pdi/{change}-{phase}" for phase in PHASES_NEWEST_FIRST]


class LocalGit:
    """Klon produktu na tym komputerze (konsola lokalna)."""

    def __init__(self, checkout: Path, git: Git) -> None:
        self.checkout = checkout
        self.git = git

    def refs(self, change: str) -> list[str]:
        local = _phase_refs(change)
        return [*local, *(f"origin/{ref}" for ref in local), "main", "origin/main"]

    def list(self, ref: str, folder: str) -> list[Entry] | None:
        code, out = self.git(["ls-tree", ref, folder], self.checkout)
        if code != 0:
            return None
        entries: list[Entry] = []
        for line in out.splitlines():
            meta, _, path = line.partition("\t")
            parts = meta.split()
            if len(parts) == 3:
                entries.append((parts[0], parts[2], path.rsplit("/", 1)[-1]))
        return entries

    def size(self, sha: str) -> int | None:
        code, out = self.git(["cat-file", "-s", sha], self.checkout)
        return int(out.strip()) if code == 0 and out.strip().isdigit() else None

    def blob(self, sha: str) -> bytes | None:
        code, out = self.git(["cat-file", "blob", sha], self.checkout)
        return out.encode("utf-8") if code == 0 else None

    def diff(self, base: str, head: str) -> str:
        code, out = self.git(["diff", f"{base}...{head}"], self.checkout)
        return out if code == 0 else f"(git zwrócił kod {code})\n{out}"


class GitHubFiles:
    """Te same gałęzie z API GitHuba (konsola jako usługa, bez klonu)."""

    def __init__(self, repo: str, token: str | Credential, *, get: Get | None = None) -> None:
        if not REPO.match(repo):
            raise ValueError("PDI_DISPATCH_REPO musi mieć postać właściciel/repo.")
        self.repo = repo
        self.credential = (
            token if isinstance(token, Credential) else Credential(repo, github_app.READ_PERMISSIONS, static=token)
        )
        self.get = get or _get
        self._sizes: dict[str, int] = {}

    def _call(self, path: str, accept: str = "application/vnd.github+json") -> tuple[int, bytes]:
        url = f"{API}/repos/{self.repo}/{path}"
        try:
            status, body = self.get(url, self._headers(accept, self.credential.get()))
            if status == 401 and self.credential.renewable:  # token z pamięci mógł zostać odwołany: jeden nowy
                status, body = self.get(url, self._headers(accept, self.credential.get(fresh=True)))
            return status, body
        except GitHubAppError:
            return 0, b""
        except (OSError, ValueError):
            return 0, b""  # treść wyjątku może nieść nagłówki — nie przepisujemy jej

    @staticmethod
    def _headers(accept: str, token: str) -> dict[str, str]:
        return {"accept": accept, "authorization": f"Bearer {token}", "x-github-api-version": "2022-11-28"}

    def refs(self, change: str) -> list[str]:
        return [*_phase_refs(change), "main"]

    def list(self, ref: str, folder: str) -> list[Entry] | None:
        path = urllib.parse.quote(folder.rstrip("/"), safe="/")
        status, body = self._call(f"contents/{path}?ref={urllib.parse.quote(ref, safe='')}")
        if status != 200:
            return None
        try:
            data: Any = json.loads(body)
        except ValueError:
            return None
        if not isinstance(data, list):
            return None
        entries: list[Entry] = []
        for item in data:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("sha"), str)
                or not isinstance(item.get("name"), str)
            ):
                continue
            kind = item.get("type")
            mode = "100644" if kind == "file" else "120000" if kind == "symlink" else "040000"
            if isinstance(item.get("size"), int):
                self._sizes[item["sha"]] = item["size"]
            entries.append((mode, item["sha"], item["name"]))
        return entries

    def size(self, sha: str) -> int | None:
        return self._sizes.get(sha)

    def blob(self, sha: str) -> bytes | None:
        if not re.match(r"^[0-9a-f]{40,64}$", sha):
            return None
        status, body = self._call(f"git/blobs/{sha}")
        if status != 200:
            return None
        try:
            data: Any = json.loads(body)
            if not isinstance(data, dict) or data.get("encoding") != "base64":
                return None
            return base64.b64decode(str(data.get("content") or ""), validate=False)
        except (ValueError, binascii.Error):
            return None

    def diff(self, base: str, head: str) -> str:
        spec = f"{urllib.parse.quote(base, safe='/')}...{urllib.parse.quote(head, safe='/')}"
        status, body = self._call(f"compare/{spec}", accept="application/vnd.github.diff")
        if status != 200:
            return f"(API GitHuba odpowiada {status or 'błędem połączenia'})"
        return body.decode("utf-8", "replace")


def from_env(env: Mapping[str, str], *, checkout: Path | None, git: Git) -> ChangeFiles | None:
    """Lokalny klon, gdy jest; inaczej GitHub z `PDI_DISPATCH_REPO` i aplikacją albo tokenem; bez nich — None."""
    if checkout is not None:
        return LocalGit(checkout, git)
    repo = (env.get("PDI_DISPATCH_REPO") or "").strip()
    try:
        app = github_app.from_env(env)
    except ValueError:
        app = None  # zły klucz aplikacji: konsola zostaje przy tokenie, a błąd pokazuje uruchomienie fazy
    if repo and app is not None:
        return GitHubFiles(repo, Credential(repo, github_app.READ_PERMISSIONS, app=app))
    token = (env.get("PDI_GITHUB_READ_TOKEN") or env.get("PDI_GITHUB_TOKEN") or "").strip()
    if repo and token:
        return GitHubFiles(repo, token)
    return None


def _get(url: str, headers: dict[str, str]) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers=headers)  # noqa: S310 — stały adres https API GitHuba
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            return int(response.status), response.read(MAX_RESPONSE)
    except urllib.error.HTTPError as e:
        return int(e.code), b""
