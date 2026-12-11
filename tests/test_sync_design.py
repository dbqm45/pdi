"""tools/sync_design.py: src/pdi/console_assets/design/ is a pinned copy of the suite's look (local copies only)."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "sync_design.py"
DESIGN = ROOT / "src" / "pdi" / "console_assets" / "design"


def run(cmd: str, source: Path, target: Path = DESIGN) -> subprocess.CompletedProcess[str]:
    args = [sys.executable, str(TOOL), cmd, "--source", str(source), "--target", str(target)]
    return subprocess.run(args, capture_output=True, text=True)


def test_the_pin_names_a_commit_of_di_contract() -> None:
    pin = json.loads((ROOT / "tools" / "design-pin.json").read_text(encoding="utf-8"))

    assert set(pin) == {"repo", "commit"} and pin["repo"] == "dbqm45/di-contract"
    assert len(pin["commit"]) == 40 and set(pin["commit"]) <= set("0123456789abcdef")


def test_the_copy_holds_exactly_the_files_the_console_takes() -> None:
    have = sorted(p.relative_to(DESIGN).as_posix() for p in DESIGN.rglob("*") if p.is_file())

    assert have == sorted([
        "components.css", "tokens.css", "fonts/OFL.txt", "fonts/inter-latin-ext.woff2", "fonts/inter-latin.woff2",
        *(f"marks/{m}.svg" for m in ("di-admin", "di-channels", "di-decision", "di-definition", "di-quality",
                                     "di-release", "di-release-control", "sprintdeck")),
        "icons/chevron.svg", "icons/grid.svg", "icons/menu.svg", "icons/neutral.svg",
        "icons/ok.svg", "icons/problem.svg", "icons/progress.svg", "icons/spark.svg", "icons/waiting.svg",
    ])  # fmt: skip


def test_an_identical_source_passes(tmp_path: Path) -> None:
    shutil.copytree(DESIGN, tmp_path / "design")

    r = run("check", tmp_path / "design")

    assert r.returncode == 0, r.stdout


def test_a_changed_missing_extra_or_unpinned_file_is_named(tmp_path: Path) -> None:
    src, copy = tmp_path / "design", tmp_path / "copy"
    shutil.copytree(DESIGN, src)
    shutil.copytree(DESIGN, copy)
    (src / "tokens.css").write_text(":root{}\n", encoding="utf-8")
    (copy / "icons" / "ok.svg").unlink()
    (copy / "extra.css").write_text("\n", encoding="utf-8")
    (src / "fonts" / "OFL.txt").unlink()

    r = run("check", src, copy)

    assert r.returncode == 1
    assert "differs: tokens.css" in r.stdout
    assert "missing: icons/ok.svg" in r.stdout
    assert "not in design/: extra.css" in r.stdout
    assert "not pinned: design/fonts/OFL.txt" in r.stdout


def test_sync_writes_the_listed_files_and_removes_the_rest(tmp_path: Path) -> None:
    src, copy = tmp_path / "design", tmp_path / "copy"
    shutil.copytree(DESIGN, src)
    (src / "components.html").write_text("<p>not for the console</p>\n", encoding="utf-8")
    copy.mkdir()
    (copy / "old.css").write_text("\n", encoding="utf-8")

    assert run("sync", src, copy).returncode == 0

    assert not (copy / "old.css").exists() and not (copy / "components.html").exists()
    assert run("check", src, copy).returncode == 0


def test_sync_refuses_a_source_that_lacks_a_listed_file(tmp_path: Path) -> None:
    src, copy = tmp_path / "design", tmp_path / "copy"
    shutil.copytree(DESIGN, src)
    shutil.copytree(DESIGN, copy)
    (src / "marks" / "di-decision.svg").unlink()

    r = run("sync", src, copy)

    assert r.returncode == 2 and "marks/di-decision.svg" in r.stdout
    assert (copy / "marks" / "di-decision.svg").is_file()  # the copy stays as it was


def test_a_source_without_tokens_is_refused(tmp_path: Path) -> None:
    assert run("check", tmp_path).returncode == 2
