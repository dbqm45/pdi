"""Pliki zmiany z GitHuba dla konsoli jako usługi (pdi.change_files, DA4 krok 2, docs/plan-da4-konsola-uslugi.md)."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from pdi import change_files, console
from pdi.registry import Registry
from tests.test_plan_choice import _decision, _plan

TOKEN = "dummy-read-token"  # noqa: S105 — fałszywy token w teście
REPO = "acme/shop"
PLAN = _plan("B").encode()
PLAN_SHA = hashlib.sha1(PLAN).hexdigest()  # noqa: S324 — sha blobu jak w gicie, nie do bezpieczeństwa
LINK_SHA = "a" * 40
BIG_SHA = "b" * 40


class FakeGitHub:
    """Contents API, Git Blobs i Compare dla jednej gałęzi fazy zmiany CHG-1; zapisuje każde żądanie."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.branch = "pdi/CHG-1-design"

    def __call__(self, url: str, headers: dict[str, str]) -> tuple[int, bytes]:
        self.calls.append((url, headers))
        base = f"https://api.github.com/repos/{REPO}/"
        assert url.startswith(base)
        path = url[len(base) :]
        folder = "contents/docs/project/changes/CHG-1?ref="
        if path == folder + self.branch.replace("/", "%2F"):
            return 200, json.dumps([
                {"type": "file", "name": "plan.md", "sha": PLAN_SHA, "size": len(PLAN)},
                {"type": "symlink", "name": "intent.md", "sha": LINK_SHA, "size": 10},
                {"type": "file", "name": "design.md", "sha": BIG_SHA, "size": 10_000_000},
                {"type": "file", "name": ".env", "sha": "c" * 40, "size": 3},
                {"oops": True},
            ]).encode()  # fmt: skip
        if path.startswith("contents/"):
            return 404, b""
        if path == f"git/blobs/{PLAN_SHA}":
            return 200, json.dumps({"encoding": "base64", "content": base64.b64encode(PLAN).decode()}).encode()
        if path == f"compare/main...{self.branch}":
            assert headers["accept"] == "application/vnd.github.diff"
            return 200, b"diff --git a/x b/x\n+nowa linia\n"
        return 404, b""


@pytest.fixture
def github() -> FakeGitHub:
    return FakeGitHub()


@pytest.fixture
def files(github: FakeGitHub) -> change_files.GitHubFiles:
    return change_files.GitHubFiles(REPO, TOKEN, get=github)


def test_branches_and_entries_come_from_the_api(files: change_files.GitHubFiles, github: FakeGitHub) -> None:
    assert files.refs("CHG-1") == [
        "pdi/CHG-1-delivery", "pdi/CHG-1-design", "pdi/CHG-1-architecture", "pdi/CHG-1-requirements",
        "pdi/CHG-1-intent", "main",
    ]  # fmt: skip
    assert files.list("pdi/CHG-1-delivery", "docs/project/changes/CHG-1/") is None
    entries = files.list("pdi/CHG-1-design", "docs/project/changes/CHG-1/")
    assert (
        entries is not None
        and ("100644", PLAN_SHA, "plan.md") in entries
        and ("120000", LINK_SHA, "intent.md") in entries
    )
    assert files.size(PLAN_SHA) == len(PLAN) and files.blob(PLAN_SHA) == PLAN
    assert files.blob("../etc") is None  # tylko sha
    headers = github.calls[0][1]
    assert headers["authorization"] == f"Bearer {TOKEN}" and headers["x-github-api-version"] == "2022-11-28"


def test_a_failing_api_gives_nothing_and_never_the_token(files: change_files.GitHubFiles) -> None:
    def broken(url: str, headers: dict[str, str]) -> tuple[int, bytes]:
        raise OSError(f"boom {headers['authorization']}")

    files.get = broken
    assert files.list("main", "docs/project/changes/CHG-1/") is None
    assert files.blob(PLAN_SHA) is None
    message = files.diff("main", "pdi/CHG-1-design")
    assert TOKEN not in message and "błędem połączenia" in message


def test_from_env_prefers_the_checkout_then_github(tmp_path: Path) -> None:
    def git(argv: list[str], cwd: Path) -> tuple[int, str]:
        return 0, ""

    env = {"PDI_DISPATCH_REPO": REPO, "PDI_GITHUB_TOKEN": "dispatch", "PDI_GITHUB_READ_TOKEN": "read"}
    assert isinstance(change_files.from_env(env, checkout=tmp_path, git=git), change_files.LocalGit)
    found = change_files.from_env(env, checkout=None, git=git)
    assert isinstance(found, change_files.GitHubFiles) and found.credential.static == "read"  # noqa: S105
    found = change_files.from_env({**env, "PDI_GITHUB_READ_TOKEN": ""}, checkout=None, git=git)
    assert isinstance(found, change_files.GitHubFiles) and found.credential.static == "dispatch"  # noqa: S105
    assert change_files.from_env({"PDI_DISPATCH_REPO": REPO}, checkout=None, git=git) is None
    with pytest.raises(ValueError, match="właściciel/repo"):
        change_files.from_env({**env, "PDI_DISPATCH_REPO": "shop"}, checkout=None, git=git)


# --- konsola bez klonu ---


@pytest.fixture
def registry(tmp_path: Path) -> Registry:
    r = Registry(tmp_path / "registry")
    r.root.mkdir(parents=True, exist_ok=True)
    return r


def test_the_console_reads_change_files_from_github(registry: Registry, files: change_files.GitHubFiles) -> None:
    deps = console.Deps(registry, checkout=None, files=files)

    page = console._files_section(deps, "CHG-1", "tok")
    assert "plan.md" in page and "intent.md" in page
    assert console._read_artifact(deps, "CHG-1", "plan.md") == PLAN
    with pytest.raises(console.Refused, match="symlink"):
        console._read_artifact(deps, "CHG-1", "intent.md")
    with pytest.raises(console.Refused, match="too large"):
        console._read_artifact(deps, "CHG-1", "design.md")
    with pytest.raises(console.Refused, match="not on the allowlist"):
        console._read_artifact(deps, "CHG-1", ".env")

    state: dict[str, Any] = {"dispatch": {"ref": "main", "cuts": [{"branch": "pdi/CHG-1-design"}]}}
    assert "+nowa linia" in console._diff_of_current_cut(state, files)


def test_the_choice_check_works_without_a_checkout(registry: Registry, files: change_files.GitHubFiles) -> None:
    _decision(registry)
    deps = console.Deps(registry, checkout=None, files=files)
    assert "The plan chooses option B" in console._choice_html(deps, "CHG-1")


@pytest.mark.parametrize(
    "extra", [{"PDI_DISPATCH": "local"}, {"PDI_DISPATCH_CHECKOUT": "/srv/shop"}]
)  # fmt: skip
def test_behind_the_proxy_local_runs_and_checkouts_stop_the_start(
    registry: Registry, monkeypatch: pytest.MonkeyPatch, extra: dict[str, str]
) -> None:
    env = {
        "PDI_REGISTRY_PATH": str(registry.root),
        "PDI_SUITE_ISSUER": "https://id.example.test/realms/suite",
        "PDI_SUITE_CLIENT_SECRET": "dummy",
        "PDI_SUITE_ORGANIZATION": "acme",
        "PDI_CONSOLE_PUBLIC_URL": "https://decide.example.test",
        **extra,
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    with pytest.raises(SystemExit, match="PDI_DISPATCH=local"):
        console.main()
