"""Sprawdzenie stron w przeglądarce (tests/browser/, docs/plan-redesign-suity.md, krok P2): wersje i miejsca, które
muszą zostać zgodne, czytane jako tekst. Same strony sprawdza zadanie `browser` w CI."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
LOCK = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")
BROWSER = PROJECT["dependency-groups"]["browser"]


def _pinned(name: str) -> str:
    pins = [d.split("==")[1] for d in BROWSER if d.startswith(f"{name}==")]
    assert len(pins) == 1, f"grupa browser przypina {name} dokładną wersją"
    return pins[0]


def test_br01_the_ci_image_has_the_playwright_version_the_project_pins() -> None:
    # Playwright szuka Chromium w wydaniu dla własnej wersji; obraz z inną wersją nie ma tej przeglądarki.
    version = _pinned("playwright")
    assert re.findall(r"mcr\.microsoft\.com/playwright/python:v([0-9.]+)-noble", CI) == [version]
    locked = {p["name"]: p["version"] for p in LOCK["package"]}
    assert locked["playwright"] == version and locked["axe-playwright-python"] == _pinned("axe-playwright-python")


def test_br02_playwright_and_axe_stay_out_of_the_package_the_default_sync_and_the_image() -> None:
    runtime = " ".join(PROJECT["project"]["dependencies"] + PROJECT["dependency-groups"]["dev"])
    assert "playwright" not in runtime and "axe" not in runtime
    assert "browser" not in PROJECT.get("tool", {}).get("uv", {}).get("default-groups", [])
    assert "--group" not in DOCKERFILE and "--all-groups" not in DOCKERFILE


def test_br03_the_browser_job_installs_the_group_runs_the_directory_and_keeps_the_screenshots() -> None:
    job = CI.split("\n  browser:\n")[1].split("\n  image:\n")[0]
    assert "uv sync --locked --group browser" in job
    assert "uv run pytest tests/browser" in job
    assert "path: tests/browser/screenshots/" in job
    assert "tests/browser/screenshots/" in (ROOT / ".gitignore").read_text(encoding="utf-8")


def test_br04_without_the_group_the_directory_is_skipped_not_failed() -> None:
    conftest = (ROOT / "tests" / "browser" / "conftest.py").read_text(encoding="utf-8")
    assert 'collect_ignore_glob = [] if importlib.util.find_spec("playwright") else ["test_*.py"]' in conftest
