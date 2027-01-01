import json
import os
import shutil
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from pdi import dispatch_local
from pdi.dispatch import DispatchConfig, dispatch_phase

AT = "2026-10-30T10:00:00Z"
TOKEN = "ghs_tajny_token"  # noqa: S105 — token testowy
PROBLEM = json.dumps({"title": "Tajny opis zgłoszenia", "reported_at": "2026-10-23"}, ensure_ascii=False)
S = ".claude/skills/pdi-decisions/scripts"
PR = "https://github.com/dbqm45/sklep/pull/7"


class FakeRun:
    """Podstawiony wykonawca: zapisuje polecenia, odpowiada według początku polecenia."""

    def __init__(self, responses: dict[str, Any] | None = None) -> None:
        self.responses = {
            "git ls-remote": (2, ""),
            "git diff --cached --quiet": (1, ""),
            "gh pr view": (1, "no pull requests found"),
            "gh pr create": (0, f"Creating pull request\n{PR}\n"),
        }
        self.responses.update(responses or {})
        self.calls: list[list[str]] = []
        self.envs: list[dict[str, str]] = []

    def __call__(self, argv: list[str], cwd: Path, env: Mapping[str, str]) -> tuple[int, str]:
        assert all(isinstance(a, str) for a in argv)
        self.calls.append(argv)
        self.envs.append(dict(env))
        line = " ".join(argv)
        for prefix in sorted(self.responses, key=len, reverse=True):
            if line.startswith(prefix):
                answer = self.responses[prefix]
                if isinstance(answer, list):  # kolejne odpowiedzi na to samo polecenie
                    return answer.pop(0) if len(answer) > 1 else answer[0]
                return answer
        return 0, ""


class FakeSpawn:
    """Podstawiony start procesu w tle: zapisuje opis i środowisko, opcjonalnie od razu wykonuje przebieg."""

    def __init__(self, run: FakeRun | None = None) -> None:
        self.run = run
        self.specs: list[dict[str, Any]] = []
        self.envs: list[dict[str, str]] = []

    def __call__(self, spec: dict[str, Any], env: dict[str, str]) -> None:
        self.specs.append(spec)
        self.envs.append(env)
        if self.run is not None:
            dispatch_local.finish(spec, env, run=self.run)


def make_checkout(tmp_path: Path) -> Path:
    """Klon repo produktu na potrzeby testów: katalog z `.git` i skryptami pdi-decisions."""
    repo = tmp_path / "sklep"
    (repo / ".git").mkdir(parents=True)
    (repo / S).mkdir(parents=True)
    folder = repo / "docs/project/changes/CHG-12"
    folder.mkdir(parents=True)
    for name in ("intent.md", "requirements.md", "plan.md"):
        (folder / name).write_text(f"# {name}\n", encoding="utf-8")
    return repo


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    return make_checkout(tmp_path)


def spec(checkout: Path, tmp_path: Path, **overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "change": "CHG-12",
        "phase": "requirements",
        "gate": "B1",
        "outcome": "approved",
        "decision": "DEC-0001",
        "rework": False,
        "budget_usd": None,
        "source": None,
        "reported_at": None,
        "ref": "main",
        "checkout": str(checkout),
        "log": str(tmp_path / "runs" / "CHG-12-requirements-20261030T100000Z.log"),
    }
    base.update(overrides)
    return base


# Te testy opisują kroki przebiegu z krokiem `run` na hoście (tryb jawnie bez izolacji); krok `run` w kontenerze
# (domyślny, Z8a) — tests/test_phase_sandbox.py. Pętla PR po delivery (N2) jest tu wyłączona — jej testy niżej.
HOST = {"PDI_DISPATCH_SANDBOX": "none", "PDI_PR_LOOP": "off"}


@pytest.fixture(autouse=True)
def _host_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PDI_DISPATCH_SANDBOX", "none")
    monkeypatch.setenv("PDI_PR_LOOP", "off")


def execute(s: dict[str, Any], run: FakeRun, env: dict[str, str] | None = None) -> tuple[dict[str, Any], list[str]]:
    lines: list[str] = []
    result = dispatch_local.execute(s, run=run, env={**HOST, **(env or {})}, log=lines.append)
    return result, lines


def test_intent_with_source_runs_the_workflow_steps_in_order(checkout: Path, tmp_path: Path) -> None:
    shutil.rmtree(checkout / "docs")  # nowa zmiana: folderu jeszcze nie ma
    run = FakeRun()
    s = spec(
        checkout,
        tmp_path,
        phase="intent",
        gate="triage",
        decision="DEC-0003",
        source="PRB-1",
        reported_at="2026-10-23",
        budget_usd="3",
    )

    result, _ = execute(s, run)

    assert run.calls == [
        ["git", "status", "--porcelain"],
        ["git", "fetch", "origin"],
        ["git", "switch", "main"],
        ["git", "pull", "--ff-only", "origin", "main"],
        ["git", "ls-remote", "--exit-code", "--heads", "origin", "pdi/CHG-12-intent"],
        ["git", "switch", "-C", "pdi/CHG-12-intent"],
        [
            "python3",
            f"{S}/decision_record.py",
            "change",
            "new",
            "CHG-12",
            "--source",
            "PRB-1",
            "--author",
            "pdi",
            "--source-reported-at",
            "2026-10-23",
        ],
        ["python3", f"{S}/phase_run.py", "prompt", "--change", "CHG-12", "--phase", "intent"],
        [
            "python3",
            f"{S}/decision_record.py",
            "decision",
            "gate",
            "CHG-12",
            "--gate",
            "triage",
            "--outcome",
            "approved",
            "--id",
            "DEC-0003",
        ],
        ["python3", f"{S}/phase_run.py", "run", "--change", "CHG-12", "--phase", "intent", "--budget-usd", "3"],
        ["git", "add", "-A"],
        ["git", "diff", "--cached", "--quiet"],
        ["git", "commit", "-m", "docs(CHG-12): faza intent (pdi)", "-m", "Change: CHG-12"],
        ["git", "push", "-u", "origin", "pdi/CHG-12-intent"],
        ["gh", "pr", "view", "pdi/CHG-12-intent", "--json", "url", "-q", ".url"],
        ["gh", "pr", "create", "--fill", "--head", "pdi/CHG-12-intent"],
        ["python3", f"{S}/phase_run.py", "gate", "request", "--change", "CHG-12", "--phase", "intent", "--url", PR],
    ]
    assert result["status"] == "done"
    assert result["pr"] == PR


def test_existing_change_folder_skips_change_new(checkout: Path, tmp_path: Path) -> None:
    assert (checkout / "docs/project/changes/CHG-12").is_dir()
    run = FakeRun()

    execute(spec(checkout, tmp_path, phase="intent", source="PRB-1"), run)

    assert not any("change" in c and "new" in c for c in run.calls)


def test_rework_reuses_remote_branch_and_existing_pr(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun({"git ls-remote": (0, "abc\trefs/heads/pdi/CHG-12-requirements"), "gh pr view": (0, f"{PR}\n")})
    run.responses["git diff --cached --quiet"] = (0, "")  # nic do zatwierdzenia

    result, _ = execute(spec(checkout, tmp_path, gate="B2", outcome="changes_requested", rework=True), run)

    calls = [" ".join(c) for c in run.calls]
    assert "git switch -C pdi/CHG-12-requirements origin/pdi/CHG-12-requirements" in calls
    assert (
        f"python3 {S}/phase_run.py run --change CHG-12 --phase requirements --rework --gate B2 --decision DEC-0001"
        in calls
    )
    assert not any(c.startswith("git commit") or c.startswith("gh pr create") for c in calls)
    assert not any("change new" in c for c in calls)
    assert calls[-1] == f"python3 {S}/phase_run.py gate request --change CHG-12 --phase requirements --url {PR}"
    assert result["pr"] == PR


TSK1 = "story/tsk-1-fundament"
TSK2 = "story/tsk-2-data-wdrozenia"
REFS = "git for-each-ref --format=%(refname:short) refs/heads/story/"


def delivery(checkout: Path, tmp_path: Path, run: FakeRun) -> dict[str, Any]:
    result, _ = execute(spec(checkout, tmp_path, phase="delivery", gate="approve-for-implementation"), run)
    return result


def cut_pr(branch: str) -> str:
    return f"https://github.com/dbqm45/sklep/pull/{1 if branch == TSK1 else 2}"


def test_delivery_pushes_new_cut_branches_and_opens_a_pr_for_each(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun(
        {
            REFS: [(0, "story/old\n"), (0, f"story/old\n{TSK1}\n{TSK2}\n")],
            "git rev-list --count": (0, "2\n"),
            f"git merge-base --is-ancestor {TSK1} {TSK2}": (0, ""),
            "git merge-base --is-ancestor": (1, ""),
            f"gh pr create --head {TSK1}": (0, cut_pr(TSK1) + "\n"),
            f"gh pr create --head {TSK2}": (0, cut_pr(TSK2) + "\n"),
        }
    )

    result = delivery(checkout, tmp_path, run)

    assert result == {
        "status": "done",
        "prs": [cut_pr(TSK1), cut_pr(TSK2)],
        "cuts": [{"branch": TSK1, "pr": cut_pr(TSK1)}, {"branch": TSK2, "pr": cut_pr(TSK2)}],
    }
    calls = [" ".join(c) for c in run.calls]
    persona = calls.index(f"python3 {S}/phase_run.py run --change CHG-12 --phase delivery")
    assert calls.index(REFS) < persona < calls.index(f"git push -u origin {TSK1}")
    assert f"git push -u origin {TSK2}" in calls
    assert "git push -u origin story/old" not in calls  # gałąź sprzed przebiegu zostaje
    assert any(c.startswith(f"gh pr create --head {TSK1} --base main --title ") for c in calls)
    assert any(c.startswith(f"gh pr create --head {TSK2} --base {TSK1} --title ") for c in calls)  # na poprzednim
    assert not any("phase_run.py gate" in c for c in calls)


def test_delivery_commits_the_decisions_before_the_tf_agent_starts(checkout: Path, tmp_path: Path) -> None:
    # Agent tf zaczyna od czystego drzewa (skill tf, §0), a `decision import`/`gate` dopisują decisions.md.
    run = FakeRun({REFS: [(0, ""), (0, f"{TSK1}\n")], "git rev-list --count": (0, "1")})
    s = spec(checkout, tmp_path, phase="delivery", gate="approve-for-implementation", decision_text="Tak.")

    result, _ = execute(s, run)

    assert result["status"] == "done"
    calls = [" ".join(c) for c in run.calls]
    gate = next(i for i, c in enumerate(calls) if c.startswith(f"python3 {S}/decision_record.py decision gate CHG-12"))
    commit = next(i for i, c in enumerate(calls) if c.startswith("git commit"))
    persona = calls.index(f"python3 {S}/phase_run.py run --change CHG-12 --phase delivery")
    assert gate < calls.index("git add -A docs/project/changes/CHG-12") < commit < persona
    assert calls[commit] == "git commit -m docs(CHG-12): decyzje przed realizacją (pdi) -m Change: CHG-12"
    assert "git rev-list --count pdi/CHG-12-delivery..story/tsk-1-fundament" in calls  # commit decyzji to nie cięcie


def test_delivery_skips_the_decisions_commit_when_nothing_changed(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun(
        {REFS: [(0, ""), (0, f"{TSK1}\n")], "git rev-list --count": (0, "1"), "git diff --cached --quiet": (0, "")}
    )

    result = delivery(checkout, tmp_path, run)

    assert result["status"] == "done"
    assert not any(c[:2] == ["git", "commit"] for c in run.calls)


def cut_pr_call(run: FakeRun) -> tuple[list[str], str]:
    (call,) = [c for c in run.calls if c[:3] == ["gh", "pr", "create"]]
    return call, run.bodies[0]


class BodyRun(FakeRun):
    """Zapamiętuje treść pliku opisu PR w chwili wywołania (plik jest tymczasowy)."""

    def __init__(self, responses: dict[str, Any]) -> None:
        super().__init__(responses)
        self.bodies: list[str] = []

    def __call__(self, argv: list[str], cwd: Path, env: Mapping[str, str]) -> tuple[int, str]:
        if argv[:3] == ["gh", "pr", "create"]:
            self.bodies.append(Path(argv[argv.index("--body-file") + 1]).read_text(encoding="utf-8"))
        return super().__call__(argv, cwd, env)


def test_cut_pr_takes_its_title_from_the_first_tf_agent_commit_and_its_body_from_the_report(
    checkout: Path, tmp_path: Path
) -> None:
    # PRB-34: `gh pr create --fill` z dwoma commitami dawał tytuł z nazwy gałęzi („story/tsk 1 deploy counter”).
    subjects = "feat(page): show deployments from the last 7 days\nfix(page): label\n"
    report = "# TSK-1\n\n## Odłożone do decyzji\n- p95 dla NF-004\n"
    run = BodyRun(
        {
            REFS: [(0, ""), (0, f"{TSK1}\n")],
            "git rev-list --count": (0, "2"),
            "git log --reverse --format=%s pdi/CHG-12-delivery..": (0, subjects),
            f"git show {TSK1}:docs/project/changes/CHG-12/runs/TSK-1.md": (0, report),
        }
    )

    result = delivery(checkout, tmp_path, run)

    assert result["status"] == "done"
    call, body = cut_pr_call(run)
    assert call[call.index("--title") + 1] == "feat(page): show deployments from the last 7 days"
    assert "--fill" not in call
    assert body.startswith(report) and "Change: CHG-12" in body


def test_cut_pr_without_a_report_lists_the_commits(checkout: Path, tmp_path: Path) -> None:
    run = BodyRun(
        {
            REFS: [(0, ""), (0, f"{TSK1}\n")],
            "git rev-list --count": (0, "1"),
            "git log --reverse --format=%s pdi/CHG-12-delivery..": (0, "feat(page): counter\n"),
            "git show": (128, "fatal: path does not exist"),
        }
    )

    delivery(checkout, tmp_path, run)

    _, body = cut_pr_call(run)
    assert "- feat(page): counter" in body and "TSK-1.md" in body and "Change: CHG-12" in body


def test_delivery_reuses_an_existing_cut_pr(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun(
        {
            REFS: [(0, ""), (0, f"{TSK1}\n")],
            "git rev-list --count": (0, "1"),
            f"gh pr view {TSK1}": (0, cut_pr(TSK1)),
        }
    )

    result = delivery(checkout, tmp_path, run)

    assert result["prs"] == [cut_pr(TSK1)]
    assert not any(c[:3] == ["gh", "pr", "create"] for c in run.calls)


@pytest.mark.parametrize(
    "after",
    [
        "",  # agent tf nie założył gałęzi
        f"{TSK1}\n",  # gałąź bez commitów ponad main (rev-list 0)
        "story/../main\nstory/-x\n",  # nazwy, których pdi nie wypycha
    ],
)
def test_delivery_without_cut_commits_fails_the_cuts_step(checkout: Path, tmp_path: Path, after: str) -> None:
    run = FakeRun({REFS: [(0, ""), (0, after)], "git rev-list --count": (0, "0")})

    result = delivery(checkout, tmp_path, run)

    assert (result["status"], result["step"]) == ("failed", "cuts")
    assert "story/" in result["error"]
    assert not any(c[:2] == ["git", "push"] for c in run.calls)


def test_failed_cuts_keep_what_the_persona_reported(checkout: Path, tmp_path: Path) -> None:
    # Krok run przeszedł (status done), cięć nie ma — powód jest w wyniku phase_run.py, nie tylko w logu (PRB-32).
    persona = {
        "change": "CHG-12", "phase": "delivery", "persona": "tf", "status": "done", "cost_usd": 0.72,
        "detail": "semgrep: brak zapisywalnego HOME", "permission_denials": [{"tool_name": "Bash"}],
    }  # fmt: skip
    noise = "Ignoring 1 permissions.allow entry\n"
    run = FakeRun(
        {
            REFS: [(0, ""), (0, "")],
            f"python3 {S}/phase_run.py run": (0, noise + json.dumps(persona, ensure_ascii=False, indent=2) + "\n"),
        }
    )

    result = delivery(checkout, tmp_path, run)

    assert (result["status"], result["step"]) == ("failed", "cuts")
    assert result["persona"] == {
        "status": "done",
        "cost_usd": 0.72,
        "detail": "semgrep: brak zapisywalnego HOME",
        "permission_denials": [{"tool_name": "Bash"}],
    }


def test_failed_cuts_without_a_readable_persona_result_stay_as_before(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun({REFS: [(0, ""), (0, "")], f"python3 {S}/phase_run.py run": (0, "nie json\n")})

    result = delivery(checkout, tmp_path, run)

    assert "persona" not in result


def test_settle_keeps_the_cut_prs(checkout: Path, tmp_path: Path) -> None:
    log = tmp_path / "runs" / "CHG-12-delivery.log"
    log.parent.mkdir()
    log.write_text("", encoding="utf-8")
    cuts = [{"branch": TSK1, "pr": PR}]
    outcome = {"status": "done", "prs": [PR], "cuts": cuts}
    dispatch_local.result_path(log).write_text(json.dumps(outcome), encoding="utf-8")
    running = {"mode": "local", "status": "running", "log": str(log), "phase": "delivery"}
    state = {"change": "CHG-12", "dispatch": running, "history": []}

    settled = dispatch_local.settle(state)

    assert (settled["dispatch"]["prs"], settled["dispatch"]["cuts"]) == ([PR], cuts)
    assert settled["history"][-1] == {"at": None, "what": "dispatch.done", "phase": "delivery", "cuts": cuts}


def test_source_and_problem_reach_phase_run_through_env(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun()

    execute(spec(checkout, tmp_path, phase="intent", source="PRB-1"), run, env={"PDI_PROBLEM": PROBLEM, "PATH": "/bin"})

    phase_run = run.calls.index(["python3", f"{S}/phase_run.py", "run", "--change", "CHG-12", "--phase", "intent"])
    env = run.envs[phase_run]
    assert (env["PDI_SOURCE"], env["PDI_PROBLEM"], env["PATH"]) == ("PRB-1", PROBLEM, "/bin")


@pytest.mark.parametrize(
    ("failing", "step"),
    [
        ("git fetch", "checkout"),
        ("git ls-remote", "branch"),
        (f"python3 {S}/phase_run.py prompt", "prompt"),
        (f"python3 {S}/decision_record.py decision", "decision"),
        (f"python3 {S}/phase_run.py run", "run"),
        ("git commit", "commit"),
        ("git push", "push"),
        ("gh pr create", "pr"),
        (f"python3 {S}/phase_run.py gate", "gate"),
    ],
)
def test_stops_at_first_failing_step_and_names_it(checkout: Path, tmp_path: Path, failing: str, step: str) -> None:
    run = FakeRun()
    run.responses[failing] = (128, "fatal: coś poszło nie tak")

    result, _ = execute(spec(checkout, tmp_path), run)

    assert (result["status"], result["step"]) == ("failed", step)
    assert "128" in result["error"]
    assert " ".join(run.calls[-1]).startswith(failing)


def test_dirty_checkout_fails_the_checkout_step(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun({"git status --porcelain": (0, " M README.md\n")})

    result, _ = execute(spec(checkout, tmp_path), run)

    assert (result["status"], result["step"]) == ("failed", "checkout")
    assert run.calls == [["git", "status", "--porcelain"]]


def test_prompt_output_with_the_problem_stays_out_of_the_log(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun()
    run.responses[f"python3 {S}/phase_run.py prompt"] = (0, "Treść: Tajny opis zgłoszenia")

    _, lines = execute(spec(checkout, tmp_path, phase="intent", source="PRB-1"), run, env={"PDI_PROBLEM": PROBLEM})

    log = "\n".join(lines)
    assert "Tajny opis" not in log
    assert "$ git fetch origin" in log


# --- Z3-lokalnie (A7): router linii postępu i settle z last_progress ---


def _finish(checkout: Path, tmp_path: Path, run: FakeRun, **overrides: Any) -> tuple[Path, dict[str, Any]]:
    """Pełny przebieg przez `finish(spec, env, run=run)` — tam działa router linii postępu."""
    log = tmp_path / "runs" / "CHG-12-requirements-20261030T100000Z.log"
    log.parent.mkdir(exist_ok=True)
    log.write_text("", encoding="utf-8")
    s = spec(checkout, tmp_path, **overrides)
    s["log"] = str(log)
    result = dispatch_local.finish(s, env={**HOST}, run=run)
    return log, result


PROGRESS = (
    'PDI-PROGRESS: {"phase":"requirements","status":"started","change":"CHG-12"}\n'
    'PDI-PROGRESS: {"phase":"requirements","status":"in_progress","change":"CHG-12",'
    '"message":"czyta plik docs/project/changes/CHG-12/intent.md"}\n'
    'PDI-PROGRESS: {"phase":"requirements","status":"waiting_gate","change":"CHG-12","cost_usd":0.42}\n'
    '{\n  "change": "CHG-12",\n  "phase": "requirements",\n  "persona": "ewa",\n'
    '  "gate": "B2",\n  "status": "waiting_gate",\n  "cost_usd": 0.42\n}'
)


def test_progress_lines_from_run_go_to_progress_file_not_log(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun({f"python3 {S}/phase_run.py run": (0, PROGRESS)})

    log, _ = _finish(checkout, tmp_path, run)

    progress_file = dispatch_local.progress_path(log)
    rows = [json.loads(line) for line in progress_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    statuses = [row["status"] for row in rows]
    assert statuses == ["started", "in_progress", "waiting_gate"]
    assert rows[1]["message"] == "czyta plik docs/project/changes/CHG-12/intent.md"
    log_text = log.read_text(encoding="utf-8")
    assert "PDI-PROGRESS" not in log_text
    assert '"persona": "ewa"' in log_text  # końcowy obiekt JSON wyniku zostaje w logu
    assert "czyta plik" not in log_text  # wiadomość z linii postępu nie wycieka do logu


def test_invalid_progress_lines_are_ignored(checkout: Path, tmp_path: Path) -> None:
    bad = (
        'PDI-PROGRESS: {"phase":"requirements","status":"oops"}\n'
        'PDI-PROGRESS: {"phase":"","status":"started"}\n'
        "PDI-PROGRESS: nie-json\n"
        'PDI-PROGRESS: {"phase":"requirements","status":"started","message":123}\n'
        'PDI-PROGRESS: {"phase":"requirements","status":"done","cost_usd":0.1}\n'
        "{}"
    )
    run = FakeRun({f"python3 {S}/phase_run.py run": (0, bad)})

    log, _ = _finish(checkout, tmp_path, run)

    progress_file = dispatch_local.progress_path(log)
    rows = [json.loads(line) for line in progress_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert [row["status"] for row in rows] == ["done"]


def test_settle_adds_last_progress_from_file(checkout: Path, tmp_path: Path) -> None:
    log = tmp_path / "runs" / "CHG-12-requirements.log"
    log.parent.mkdir()
    log.write_text("", encoding="utf-8")
    dispatch_local.progress_path(log).write_text(
        '{"phase":"requirements","status":"in_progress","change":"CHG-12","message":"pisze plik"}\n'
        '{"phase":"requirements","status":"waiting_gate","change":"CHG-12","cost_usd":0.5}\n',
        encoding="utf-8",
    )
    outcome = {"status": "done"}
    dispatch_local.result_path(log).write_text(json.dumps(outcome), encoding="utf-8")
    running = {"mode": "local", "status": "running", "log": str(log), "phase": "requirements"}
    state = {"change": "CHG-12", "dispatch": running, "history": []}

    settled = dispatch_local.settle(state)

    assert settled["dispatch"]["last_progress"]["status"] == "waiting_gate"
    assert settled["dispatch"]["last_progress"]["cost_usd"] == 0.5


def test_settle_without_progress_file_still_works(checkout: Path, tmp_path: Path) -> None:
    log = tmp_path / "runs" / "CHG-12-intent.log"
    log.parent.mkdir()
    log.write_text("", encoding="utf-8")
    dispatch_local.result_path(log).write_text(json.dumps({"status": "done"}), encoding="utf-8")
    running = {"mode": "local", "status": "running", "log": str(log), "phase": "intent"}

    settled = dispatch_local.settle({"change": "CHG-12", "dispatch": running, "history": []})

    assert "last_progress" not in settled["dispatch"]


def test_persona_report_still_reads_the_final_json_object_past_progress_lines() -> None:
    # Przy nieudanym delivery wyjście kroku `run` mieszane: linie postępu + końcowy obiekt wyniku persony.
    persona = {
        "change": "CHG-3",
        "phase": "delivery",
        "persona": "tf",
        "status": "done",
        "cost_usd": 0.72,
        "detail": "semgrep: brak zapisywalnego HOME",
        "permission_denials": [{"tool_name": "Bash"}],
    }
    mixed = (
        'PDI-PROGRESS: {"phase":"delivery","status":"started","change":"CHG-3"}\n'
        'PDI-PROGRESS: {"phase":"delivery","status":"in_progress","message":"uruchamia polecenie"}\n'
        + json.dumps(persona, ensure_ascii=False, indent=2)
        + "\n"
    )

    report = dispatch_local._persona_report(mixed)

    assert report == {
        "status": "done",
        "cost_usd": 0.72,
        "detail": "semgrep: brak zapisywalnego HOME",
        "permission_denials": [{"tool_name": "Bash"}],
    }


# --- start ---


def start(checkout: Path | None, tmp_path: Path, **overrides: Any) -> tuple[dict[str, Any], FakeSpawn, FakeRun]:
    run = overrides.pop("run", None) or FakeRun()
    spawn = overrides.pop("spawn", None) or FakeSpawn()
    args: dict[str, Any] = {
        "change": "CHG-12",
        "phase": "requirements",
        "gate": "B1",
        "outcome": "approved",
        "decision": "DEC-0001",
        "rework": False,
        "at": AT,
    }
    args.update(overrides)
    result = dispatch_local.start(
        runs_dir=tmp_path / "rejestr" / "runs",
        checkout=str(checkout) if checkout else None,
        ref="main",
        budget_usd="3",
        run=run,
        spawn=spawn,
        **args,
    )
    return result, spawn, run


def test_start_spawns_a_background_run_and_reports_running(checkout: Path, tmp_path: Path) -> None:
    result, spawn, run = start(checkout, tmp_path)

    log = tmp_path / "rejestr" / "runs" / "CHG-12-requirements-20261030T100000Z.log"
    assert result == {
        "status": "running",
        "mode": "local",
        "phase": "requirements",
        "rework": False,
        "at": AT,
        "log": str(log),
    }
    assert log.is_file()
    assert run.calls == [["git", "status", "--porcelain"]]
    (sent,) = spawn.specs
    assert (sent["change"], sent["phase"], sent["budget_usd"], sent["log"]) == ("CHG-12", "requirements", "3", str(log))
    assert dispatch_local.running(tmp_path / "rejestr" / "runs", "CHG-12") == log


def test_start_passes_reported_day_and_keeps_problem_only_in_env(checkout: Path, tmp_path: Path) -> None:
    result, spawn, _ = start(checkout, tmp_path, phase="intent", gate="triage", source="PRB-1", problem=PROBLEM)

    (sent,), (env,) = spawn.specs, spawn.envs
    assert (sent["source"], sent["reported_at"]) == ("PRB-1", "2026-10-23")
    assert "Tajny opis" not in json.dumps(sent) + json.dumps(result)
    assert env["PDI_PROBLEM"] == PROBLEM
    assert env["PDI_SOURCE"] == "PRB-1"


def test_background_env_has_no_pdi_tokens(checkout: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PDI_GITHUB_TOKEN", TOKEN)
    monkeypatch.setenv("PDI_SHIPSCOPE_TOKEN", TOKEN)
    monkeypatch.setenv("PDI_GITHUB_APP_PRIVATE_KEY", TOKEN)
    monkeypatch.setenv("PDI_SHIPSCOPE_SIGNING_SECRET", TOKEN)
    monkeypatch.setenv("PDI_TF_SIGNING_SECRET", "tf-sekret")
    monkeypatch.setenv("PDI_EVENTS_URL", "http://127.0.0.1:8787")
    run = FakeRun()

    result, spawn, _ = start(checkout, tmp_path, spawn=FakeSpawn(run))

    (env,) = spawn.envs
    assert TOKEN not in env.values()
    assert (env["PDI_TF_SIGNING_SECRET"], env["PDI_EVENTS_URL"]) == ("tf-sekret", "http://127.0.0.1:8787")
    log = Path(result["log"]).read_text(encoding="utf-8")
    outcome = Path(result["log"]).with_name(Path(result["log"]).stem + ".result.json").read_text(encoding="utf-8")
    assert TOKEN not in log + outcome + json.dumps(result)


@pytest.mark.parametrize(
    ("make", "fragment"),
    [
        (lambda c: None, "PDI_DISPATCH_CHECKOUT"),
        (lambda c: Path("wzgledna/sciezka"), "bezwzględn"),
        (lambda c: c / "brak", "nie istnieje"),
        (lambda c: c / S, "git"),
    ],
    ids=["brak", "wzgledna", "nie-istnieje", "nie-repo"],
)
def test_start_refuses_without_a_usable_checkout(checkout: Path, tmp_path: Path, make: Any, fragment: str) -> None:
    result, spawn, _ = start(make(checkout), tmp_path)

    assert (result["status"], result["mode"]) == ("failed", "local")
    assert fragment in result["error"]
    assert spawn.specs == []


def test_start_refuses_checkout_without_pdi_scripts(checkout: Path, tmp_path: Path) -> None:
    (checkout / S).rmdir()

    result, spawn, _ = start(checkout, tmp_path)

    assert "pdi-decisions" in result["error"] and spawn.specs == []


def test_start_refuses_a_dirty_checkout(checkout: Path, tmp_path: Path) -> None:
    result, spawn, _ = start(checkout, tmp_path, run=FakeRun({"git status --porcelain": (0, "?? nowy.txt\n")}))

    assert result["status"] == "failed"
    assert "niezatwierdzone" in result["error"]
    assert spawn.specs == []


def test_start_refuses_while_a_phase_of_the_change_runs(checkout: Path, tmp_path: Path) -> None:
    first, _, _ = start(checkout, tmp_path)

    second, spawn, _ = start(checkout, tmp_path, phase="architecture", at="2026-10-30T10:05:00Z")

    assert second["status"] == "failed"
    assert "trwa" in second["error"] and first["log"] in second["error"]
    assert spawn.specs == []


def test_finished_or_stale_run_does_not_block(checkout: Path, tmp_path: Path) -> None:
    runs = tmp_path / "rejestr" / "runs"
    done, _, _ = start(checkout, tmp_path, spawn=FakeSpawn(FakeRun()))
    assert dispatch_local.running(runs, "CHG-12") is None

    stale, _, _ = start(checkout, tmp_path, at="2026-10-30T11:00:00Z")
    old = time.time() - dispatch_local.STALE_SECONDS - 60
    os.utime(stale["log"], (old, old))

    assert dispatch_local.running(runs, "CHG-12") is None
    assert dispatch_local.running(runs, "CHG-1") is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"change": "CHG-12; rm -rf /"},
        {"change": "../CHG-1"},
        {"phase": "deploy"},
        {"gate": "B1 --evil"},
        {"outcome": "maybe"},
        {"decision": "DEC-x"},
        {"source": "PRB-1 x"},
    ],
)
def test_start_refuses_bad_inputs(checkout: Path, tmp_path: Path, overrides: dict[str, Any]) -> None:
    result, spawn, run = start(checkout, tmp_path, **overrides)

    assert result["status"] == "failed"
    assert spawn.specs == [] and run.calls == []


def test_bad_budget_is_refused(checkout: Path, tmp_path: Path) -> None:
    result = dispatch_local.start(
        runs_dir=tmp_path / "runs",
        checkout=str(checkout),
        ref="main",
        budget_usd="5; echo",
        change="CHG-12",
        phase="requirements",
        gate="B1",
        outcome="approved",
        decision="DEC-0001",
        rework=False,
        at=AT,
        run=FakeRun(),
        spawn=FakeSpawn(),
    )

    assert result["status"] == "failed" and "PDI_PHASE_BUDGET_USD" in result["error"]


# --- settle ---


def test_settle_turns_running_into_done_with_pr(checkout: Path, tmp_path: Path) -> None:
    dispatch, _, _ = start(checkout, tmp_path, spawn=FakeSpawn(FakeRun()))
    state = {"change": "CHG-12", "history": [], "dispatch": {**dispatch, "gate": "B1"}}

    settled = dispatch_local.settle(state)

    assert settled["dispatch"]["status"] == "done"
    assert settled["dispatch"]["pr"] == PR
    assert settled["dispatch"]["gate"] == "B1"
    assert settled["history"][-1]["what"] == "dispatch.done"
    assert state["dispatch"]["status"] == "running", "settle zwraca kopię"


def test_settle_records_failed_step(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun()
    run.responses["git push"] = (1, "rejected")
    dispatch, _, _ = start(checkout, tmp_path, spawn=FakeSpawn(run))

    settled = dispatch_local.settle({"change": "CHG-12", "history": [], "dispatch": dispatch})

    assert (settled["dispatch"]["status"], settled["dispatch"]["step"]) == ("failed", "push")
    assert settled["history"][-1]["what"] == "dispatch.failed"


def test_settle_fails_a_stale_run_without_result(checkout: Path, tmp_path: Path) -> None:
    dispatch, _, _ = start(checkout, tmp_path)
    old = time.time() - dispatch_local.STALE_SECONDS - 60
    os.utime(dispatch["log"], (old, old))

    settled = dispatch_local.settle({"change": "CHG-12", "history": [], "dispatch": dispatch})

    assert settled["dispatch"]["status"] == "failed"
    assert "wyniku" in settled["dispatch"]["error"]


def test_settle_leaves_other_states_alone(checkout: Path, tmp_path: Path) -> None:
    remote = {"change": "CHG-12", "history": [], "dispatch": {"status": "sent", "phase": "intent"}}
    running, _, _ = start(checkout, tmp_path)
    still = {"change": "CHG-12", "history": [], "dispatch": running}

    assert dispatch_local.settle(remote) is remote
    assert dispatch_local.settle(still) is still
    assert dispatch_local.settle({"change": "CHG-1", "history": []})["change"] == "CHG-1"


# --- dispatch_phase ---


def test_dispatch_phase_in_local_mode_needs_no_repo_or_token(checkout: Path, tmp_path: Path) -> None:
    spawn = FakeSpawn()
    cfg = DispatchConfig(repo=None, mode="local", checkout=str(checkout), budget_usd="3")

    result = dispatch_phase(
        cfg,
        change="CHG-12",
        phase="requirements",
        gate="B1",
        outcome="approved",
        decision="DEC-0001",
        rework=False,
        at=AT,
        runs_dir=tmp_path / "runs",
        spawn=spawn,
        run=FakeRun(),
    )

    assert (result["status"], result["mode"]) == ("running", "local")
    assert spawn.specs[0]["budget_usd"] == "3"


def test_unknown_dispatch_mode_is_refused(tmp_path: Path) -> None:
    cfg = DispatchConfig(repo="dbqm45/sklep", token=TOKEN, mode="cloud")

    result = dispatch_phase(
        cfg,
        change="CHG-12",
        phase="requirements",
        gate="B1",
        outcome="approved",
        decision="DEC-0001",
        rework=False,
        at=AT,
        post=lambda *_: pytest.fail("nie wysyła"),  # type: ignore[arg-type,return-value]
    )

    assert result["status"] == "failed" and "PDI_DISPATCH" in result["error"]


def test_config_reads_local_mode_from_env(monkeypatch: pytest.MonkeyPatch, checkout: Path) -> None:
    monkeypatch.setenv("PDI_DISPATCH", "local")
    monkeypatch.setenv("PDI_DISPATCH_CHECKOUT", str(checkout))

    cfg = DispatchConfig.from_env()

    assert (cfg.mode, cfg.checkout, cfg.local) == ("local", str(checkout), True)


def test_config_without_mode_is_todays(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PDI_DISPATCH", raising=False)
    monkeypatch.delenv("PDI_DISPATCH_CHECKOUT", raising=False)

    cfg = DispatchConfig.from_env()

    assert (cfg.mode, cfg.checkout, cfg.local) == (None, None, False)


def test_each_step_gets_only_its_own_secret_and_problem(checkout: Path, tmp_path: Path) -> None:
    """Jak w sdlc-phase.yml: sekret tf i adres odbiornika ma tylko `gate request`, treść zgłoszenia tylko persona."""
    run = FakeRun()
    env = {
        "PDI_TF_SIGNING_SECRET": "tf-sekret",
        "PDI_EVENTS_URL": "http://127.0.0.1:8787",
        "PDI_PROBLEM": PROBLEM,
        "PATH": "/bin",
    }

    result, _ = execute(spec(checkout, tmp_path, phase="intent", gate="triage", source="PRB-1"), run, env=env)

    assert result["status"] == "done"
    for argv, step_env in zip(run.calls, run.envs, strict=True):
        assert step_env["PATH"] == "/bin", argv
        is_gate = argv[2:4] == ["gate", "request"]
        assert ("PDI_TF_SIGNING_SECRET" in step_env, "PDI_EVENTS_URL" in step_env) == (is_gate, is_gate), argv
        reads_problem = argv[1:2] == [f"{S}/phase_run.py"] and argv[2] in ("prompt", "run")
        assert ("PDI_PROBLEM" in step_env, "PDI_SOURCE" in step_env) == (reads_problem, reads_problem), argv
    gate_env = run.envs[-1]
    assert (gate_env["PDI_TF_SIGNING_SECRET"], gate_env["PDI_EVENTS_URL"]) == ("tf-sekret", "http://127.0.0.1:8787")


def test_steps_get_only_the_variables_their_tools_need(checkout: Path, tmp_path: Path) -> None:
    """Nie całe środowisko pdi: zmienne systemowe dla każdego kroku, logowanie gh tylko dla push i PR, logowanie
    Claude tylko dla persony; inne zmienne (klucze chmury, bazy danych) do żadnego kroku nie trafiają."""
    run = FakeRun({"gh pr view": (0, PR)})
    env = {
        "PATH": "/bin",
        "HOME": "/home/x",
        "LANG": "pl_PL.UTF-8",
        "LC_ALL": "pl_PL.UTF-8",
        "HTTPS_PROXY": "http://proxy:3128",
        "SSH_AUTH_SOCK": "/run/agent.sock",
        "GIT_AUTHOR_NAME": "Ja",
        "GH_TOKEN": "gho_token_gh",
        "ANTHROPIC_API_KEY": "sk-ant-klucz",
        "CLAUDE_CONFIG_DIR": "/home/x/.claude",
        "PDI_CLAUDE_BIN": "/opt/claude",
        "PDI_SHIPSCOPE_URL": "http://localhost:3000",
        "AWS_SECRET_ACCESS_KEY": "aws-sekret",
        "DATABASE_URL": "postgres://prod",
        "SKLEP_API_KEY": "sklep-klucz",
    }

    result, _ = execute(spec(checkout, tmp_path, phase="requirements"), run, env=env)

    assert result["status"] == "done"
    system = {"PATH", "HOME", "LANG", "LC_ALL", "HTTPS_PROXY", "SSH_AUTH_SOCK", "GIT_AUTHOR_NAME"}
    for argv, step_env in zip(run.calls, run.envs, strict=True):
        assert system <= set(step_env), argv
        for name in ("AWS_SECRET_ACCESS_KEY", "DATABASE_URL", "SKLEP_API_KEY", "PDI_SHIPSCOPE_URL"):
            assert name not in step_env, (name, argv)
        github = argv[0] == "gh" or argv[:2] in (
            ["git", "fetch"],
            ["git", "pull"],
            ["git", "ls-remote"],
            ["git", "push"],
        )
        assert ("GH_TOKEN" in step_env) == github, argv
        persona = argv[2:3] == ["run"]
        for name in ("CLAUDE_CONFIG_DIR", "PDI_CLAUDE_BIN"):
            assert (name in step_env) == persona, (name, argv)
        # ANTHROPIC_API_KEY idzie do persony i — jako zapasowy dostawca same-vendor (N1, DZ12) — do kroku
        # „second-review" na hoście; w kontenerze persony Z8g i tak ma go wyprowadzić, a innych kroków nie dotyka.
        second_review = argv[:2] == ["python3", f"{S}/second_review.py"]
        assert ("ANTHROPIC_API_KEY" in step_env) == (persona or second_review), argv


def test_bedrock_or_vertex_credentials_go_to_the_persona_only_when_switched_on(checkout: Path, tmp_path: Path) -> None:
    base = {
        "PATH": "/bin",
        "AWS_PROFILE": "dev",
        "AWS_REGION": "eu-central-1",
        "GOOGLE_APPLICATION_CREDENTIALS": "/k.json",
    }

    def persona_env(env: dict[str, str]) -> dict[str, str]:
        run = FakeRun()
        execute(spec(checkout, tmp_path, phase="delivery", gate="approve-for-implementation"), run, env=env)
        return run.envs[run.calls.index(next(c for c in run.calls if c[2:3] == ["run"]))]

    assert "AWS_PROFILE" not in persona_env(base)
    bedrock = persona_env({**base, "CLAUDE_CODE_USE_BEDROCK": "1"})
    assert (bedrock["AWS_PROFILE"], bedrock["AWS_REGION"]) == ("dev", "eu-central-1")
    assert "GOOGLE_APPLICATION_CREDENTIALS" not in bedrock
    vertex = persona_env({**base, "CLAUDE_CODE_USE_VERTEX": "1"})
    assert vertex["GOOGLE_APPLICATION_CREDENTIALS"] == "/k.json" and "AWS_PROFILE" not in vertex


def test_named_variables_can_be_passed_to_every_step(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun()
    env = {
        "PATH": "/bin",
        "SKLEP_TEST_DB": "postgres://test",
        "INNE": "x",
        "PDI_DISPATCH_ENV_PASS": "SKLEP_TEST_DB, BRAK",
    }

    execute(spec(checkout, tmp_path), run, env=env)

    for step_env in run.envs:
        assert step_env.get("SKLEP_TEST_DB") == "postgres://test"
        assert "INNE" not in step_env and "BRAK" not in step_env and "PDI_DISPATCH_ENV_PASS" not in step_env


# --- wejścia fazy (PRB-2) i treść decyzji (PRB-3) ---


@pytest.mark.parametrize(
    ("phase", "missing"),
    [
        ("requirements", "intent.md"),
        ("architecture", "requirements.md"),
        ("design", "plan.md"),
        ("delivery", "plan.md"),
    ],
)
def test_phase_without_the_previous_artifact_on_ref_fails_the_inputs_step(
    checkout: Path, tmp_path: Path, phase: str, missing: str
) -> None:
    (checkout / "docs/project/changes/CHG-12" / missing).unlink()
    run = FakeRun()

    result, lines = execute(spec(checkout, tmp_path, phase=phase), run)

    assert (result["status"], result["step"]) == ("failed", "inputs")
    assert f"docs/project/changes/CHG-12/{missing}" in result["error"]
    assert "Zmerguj PR" in result["error"]
    assert not any(c[:2] == ["git", "switch"] and "-C" in c for c in run.calls)  # bez gałęzi fazy
    assert lines[-1].startswith("# błąd:")


def test_intent_needs_no_previous_artifact(checkout: Path, tmp_path: Path) -> None:
    shutil.rmtree(checkout / "docs")
    result, _ = execute(spec(checkout, tmp_path, phase="intent", gate="triage", source="PRB-3"), FakeRun())

    assert result["status"] == "done"


HELP = f"python3 {S}/decision_record.py decision gate --help"
TEXT = "Bez zmian w config/build.json. Dlaczego: DEC-0003 to rozstrzyga."


def decision_calls(run: FakeRun) -> list[list[str]]:
    return [c for c in run.calls if c[1:4] == [f"{S}/decision_record.py", "decision", "gate"] and "--help" not in c]


def test_decision_text_goes_to_tf_that_knows_why(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun({HELP: (0, "usage: ... [--why WHY]\n")})

    result, lines = execute(spec(checkout, tmp_path, decision_text=TEXT), run)

    assert result["status"] == "done"
    (call,) = decision_calls(run)
    assert call[-2:] == ["--why", TEXT]
    assert "[--why WHY]" not in "\n".join(lines)  # pomoc nie zaśmieca logu


@pytest.mark.parametrize("answer", [(0, "usage: ... [--by BY]"), (2, "error")])
def test_decision_text_is_left_out_for_older_tf(checkout: Path, tmp_path: Path, answer: tuple[int, str]) -> None:
    run = FakeRun({HELP: answer})

    result, _ = execute(spec(checkout, tmp_path, decision_text=TEXT), run)

    assert result["status"] == "done"
    (call,) = decision_calls(run)
    assert "--why" not in call


def test_without_decision_text_tf_help_is_not_asked(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun()

    execute(spec(checkout, tmp_path), run)

    assert not any("--help" in c for c in run.calls)


def test_start_passes_the_decision_text_in_the_spec(checkout: Path, tmp_path: Path) -> None:
    spawn = FakeSpawn()
    dispatch_local.start(
        runs_dir=tmp_path / "runs",
        checkout=str(checkout),
        ref="main",
        budget_usd=None,
        change="CHG-12",
        phase="requirements",
        gate="B1",
        outcome="approved",
        decision="DEC-0001",
        rework=False,
        at=AT,
        decision_text="x" * 5000,
        run=FakeRun(),
        spawn=spawn,
        environ={},
    )

    assert spawn.specs[0]["decision_text"] == "x" * dispatch_local.DECISION_TEXT_MAX


# --- Z1: odpowiedzi na pytania bramki i decyzje zmiany z rejestru (PRB-3) ---

IMPORT_HELP = f"python3 {S}/decision_record.py decision import --help"
ANSWERS = [{"question": "Czy build.json zostaje w repo?", "answer": "Nie — DEC-0003."}]
LINKED = [{"id": "DEC-0003", "statement": "config/build.json generuje build.", "why": "Powtarzalność."}]
NEW_TF = {HELP: (0, "usage: ... [--why WHY] [--answers ANSWERS]\n"), IMPORT_HELP: (0, "usage: import key --json")}


def import_calls(run: FakeRun) -> list[list[str]]:
    return [c for c in run.calls if c[1:4] == [f"{S}/decision_record.py", "decision", "import"] and "--help" not in c]


def test_answers_and_linked_decisions_go_to_tf_as_files_next_to_the_log(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun(NEW_TF)
    s = spec(checkout, tmp_path, decision_text=TEXT, answers=ANSWERS, decisions=LINKED)

    result, lines = execute(s, run)

    assert result["status"] == "done"
    (gate,) = decision_calls(run)
    answers_file = Path(gate[gate.index("--answers") + 1])
    assert json.loads(answers_file.read_text(encoding="utf-8")) == ANSWERS
    (imported,) = import_calls(run)
    assert imported[4:6] == ["CHG-12", "--json"]
    decisions_file = Path(imported[6])
    assert json.loads(decisions_file.read_text(encoding="utf-8")) == LINKED
    assert answers_file.parent == decisions_file.parent == tmp_path / "runs"  # poza klonem, klon zostaje czysty
    assert run.calls.index(imported) < run.calls.index(gate)
    assert run.calls.index(gate) < next(i for i, c in enumerate(run.calls) if "run" in c[2:3])
    assert "Powtarzalność" not in "\n".join(lines)  # treść decyzji nie trafia do logu


@pytest.mark.parametrize("answer", [(0, "usage: ... [--why WHY]"), (2, "invalid choice: 'import'")])
def test_older_tf_gets_the_phase_without_answers_and_imports(
    checkout: Path, tmp_path: Path, answer: tuple[int, str]
) -> None:
    run = FakeRun({HELP: answer, IMPORT_HELP: answer})

    result, _ = execute(spec(checkout, tmp_path, answers=ANSWERS, decisions=LINKED), run)

    assert result["status"] == "done"
    (gate,) = decision_calls(run)
    assert "--answers" not in gate
    assert import_calls(run) == []


def test_linked_decisions_are_imported_also_without_a_gate_decision(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun(NEW_TF)

    execute(spec(checkout, tmp_path, decision="", decisions=LINKED), run)

    assert decision_calls(run) == []
    assert len(import_calls(run)) == 1


def test_without_answers_and_decisions_no_new_steps(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun(NEW_TF)

    execute(spec(checkout, tmp_path), run)

    assert import_calls(run) == []
    assert not any("--help" in c for c in run.calls)
    assert not list((tmp_path / "runs").glob("*.json")) if (tmp_path / "runs").exists() else True


def test_start_passes_answers_and_decisions_in_the_spec(checkout: Path, tmp_path: Path) -> None:
    spawn = FakeSpawn()
    dispatch_local.start(
        runs_dir=tmp_path / "runs",
        checkout=str(checkout),
        ref="main",
        budget_usd=None,
        change="CHG-12",
        phase="requirements",
        gate="B1",
        outcome="approved",
        decision="DEC-0001",
        rework=False,
        at=AT,
        answers=ANSWERS,
        decisions=LINKED,
        run=FakeRun(),
        spawn=spawn,
        environ={},
    )

    assert (spawn.specs[0]["answers"], spawn.specs[0]["decisions"]) == (ANSWERS, LINKED)


def test_dispatch_phase_passes_them_in_local_mode(checkout: Path, tmp_path: Path) -> None:
    spawn = FakeSpawn()
    cfg = DispatchConfig(repo=None, mode="local", checkout=str(checkout))

    dispatch_phase(
        cfg,
        change="CHG-12",
        phase="requirements",
        gate="B1",
        outcome="approved",
        decision="DEC-0001",
        rework=False,
        at=AT,
        answers=ANSWERS,
        decisions=LINKED,
        runs_dir=tmp_path / "runs",
        spawn=spawn,
        run=FakeRun(),
    )

    assert spawn.specs[0]["decisions"] == LINKED


# --- log fazy na bieżąco (PRB-6) ---


def test_steps_stream_their_output_into_the_log_except_quiet_ones(checkout: Path, tmp_path: Path) -> None:
    streamed: list[list[str]] = []

    def stream(argv: list[str], cwd: Path, env: Mapping[str, str], on_line: Any) -> tuple[int, str]:
        streamed.append(argv)
        on_line(f"na bieżąco: {argv[0]}")
        return run(argv, cwd, env)

    run = FakeRun()
    lines: list[str] = []
    result = dispatch_local.execute(spec(checkout, tmp_path), run=run, env=HOST, log=lines.append, stream=stream)

    assert result["status"] == "done"
    assert ["python3", f"{S}/phase_run.py", "run", "--change", "CHG-12", "--phase", "requirements"] in streamed
    assert not any("prompt" in a for a in streamed), "wynik prompt (treść zgłoszenia) nie trafia do logu"
    assert "na bieżąco: python3" in lines


def test_a_long_step_leaves_a_sign_of_life_in_the_log(
    checkout: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dispatch_local, "HEARTBEAT_SECONDS", 0.05)
    fake = FakeRun()

    def slow(argv: list[str], cwd: Path, env: Mapping[str, str]) -> tuple[int, str]:
        if "run" in argv and "phase_run.py" in argv[1]:
            time.sleep(0.3)
        return fake(argv, cwd, env)

    lines: list[str] = []
    dispatch_local.execute(spec(checkout, tmp_path), run=slow, env=HOST, log=lines.append)

    alive = [line for line in lines if line.startswith("# … krok run trwa")]
    assert alive, lines
    assert lines.index(alive[0]) < lines.index("$ git add -A")


def test_stream_run_passes_each_line_as_it_comes(tmp_path: Path) -> None:
    got: list[str] = []
    script = "import sys, time\nprint('jeden', flush=True)\ntime.sleep(0.2)\nprint('dwa')\nsys.exit(3)"

    code, out = dispatch_local._stream_run([sys.executable, "-c", script], tmp_path, dict(os.environ), got.append)

    assert (code, got, out) == (3, ["jeden", "dwa"], "jeden\ndwa\n")


def test_stream_run_stops_a_step_past_its_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dispatch_local, "STEP_TIMEOUT_SECONDS", 0.3)
    got: list[str] = []
    script = "import time\nprint('start', flush=True)\ntime.sleep(30)"

    code, out = dispatch_local._stream_run([sys.executable, "-c", script], tmp_path, dict(os.environ), got.append)

    assert code == 124 and "przekroczony czas" in out and got == ["start"]


def test_stream_run_without_the_command(tmp_path: Path) -> None:
    assert dispatch_local._stream_run(["nie-ma-takiego-polecenia"], tmp_path, {}, print)[0] == 127


# Drugi przegląd (N1, DZ12): pdi dokłada osobny krok na hoście dla requirements/architecture.
# Klucz OPENAI_API_KEY widoczny tylko dla tego kroku; w kontenerze fazy (Z8a/Z8g) nigdy nie występuje.
def test_second_review_runs_for_requirements_with_provider_key_scoped_to_the_step(
    checkout: Path, tmp_path: Path
) -> None:
    run = FakeRun()
    result, _ = execute(
        spec(checkout, tmp_path, phase="requirements"),
        run,
        env={
            "OPENAI_API_KEY": "sk-x",
            "PDI_SECOND_MODEL": "openai:gpt-4o-mini",
            "PDI_EVENTS_URL": "http://127.0.0.1:8787",
            "PDI_TF_SIGNING_SECRET": "tf-secret",
            "PDI_AI_GATEWAY_KEY": "gw-key",
        },
    )

    assert result["status"] == "done"
    review_idx = next(
        i for i, call in enumerate(run.calls) if call[:3] == ["python3", f"{S}/second_review.py", "artifact"]
    )
    phase_run_idx = next(i for i, call in enumerate(run.calls) if call[:3] == ["python3", f"{S}/phase_run.py", "run"])
    gate_idx = next(
        i for i, call in enumerate(run.calls) if call[:4] == ["python3", f"{S}/phase_run.py", "gate", "request"]
    )
    assert phase_run_idx < review_idx < gate_idx
    review_env = run.envs[review_idx]
    assert review_env.get("OPENAI_API_KEY") == "sk-x"
    assert review_env.get("PDI_SECOND_MODEL") == "openai:gpt-4o-mini"
    # Klucz nie trafia do kroków sąsiednich (persona i gate request) — na hoście scope tylko dla second-review.
    assert run.envs[phase_run_idx].get("OPENAI_API_KEY") is None
    assert run.envs[gate_idx].get("OPENAI_API_KEY") is None
    # Model organizacji (AN14): adres i sekret odbiornika oraz klucz gatewaya ma krok przeglądu, persona nie.
    assert review_env.get("PDI_EVENTS_URL") == "http://127.0.0.1:8787"
    assert review_env.get("PDI_TF_SIGNING_SECRET") == "tf-secret"  # noqa: S105
    assert review_env.get("PDI_AI_GATEWAY_KEY") == "gw-key"
    for name in ("PDI_TF_SIGNING_SECRET", "PDI_AI_GATEWAY_KEY", "PDI_EVENTS_URL"):
        assert run.envs[phase_run_idx].get(name) is None, name
    assert run.envs[gate_idx].get("PDI_AI_GATEWAY_KEY") is None


def test_second_review_skipped_for_intent_design_and_delivery(checkout: Path, tmp_path: Path) -> None:
    for phase in ("intent", "design"):
        run = FakeRun()
        execute(
            spec(checkout, tmp_path, phase=phase, source="PRB-1" if phase == "intent" else None),
            run,
            env={"OPENAI_API_KEY": "sk-x"},
        )
        assert not any(c[:2] == ["python3", f"{S}/second_review.py"] for c in run.calls), phase


def test_second_review_still_runs_without_a_provider_key(checkout: Path, tmp_path: Path) -> None:
    # Bez kluczy second_review.py sam zgłosi `status: unavailable` do sidecara — i to lądowuje w prośbie o bramkę.
    run = FakeRun()
    result, _ = execute(spec(checkout, tmp_path, phase="architecture"), run, env={})

    assert result["status"] == "done"
    assert any(c[:3] == ["python3", f"{S}/second_review.py", "artifact"] for c in run.calls)


# --- ponowienie samej prośby o bramkę (CHG-4 na Macu, 2026-11-07) ---

GATE_CMD = f"python3 {S}/phase_run.py gate request"


def test_failed_gate_request_keeps_the_pr_url(checkout: Path, tmp_path: Path) -> None:
    """Odbiornik nie działał (restart stosu): PR jest, prośby o B1 nie ma — wynik musi pamiętać adres PR."""
    run = FakeRun({GATE_CMD: (1, "✗ brak połączenia z pdi ([Errno 61] Connection refused)")})

    result, _ = execute(spec(checkout, tmp_path), run)

    assert (result["status"], result["step"], result["pr"]) == ("failed", "gate", PR)


def test_request_gate_runs_only_the_gate_step(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun()
    log = tmp_path / "runs" / "CHG-12-requirements-retry.log"
    env = {**HOST, "PDI_TF_SIGNING_SECRET": "s", "PDI_EVENTS_URL": "http://127.0.0.1:8787", "GH_TOKEN": TOKEN}

    result = dispatch_local.request_gate(
        checkout=checkout, change="CHG-12", phase="requirements", url=PR, env=env, run=run, log=log
    )

    assert result == {"status": "done", "pr": PR}
    assert [" ".join(c) for c in run.calls] == [f"{GATE_CMD} --change CHG-12 --phase requirements --url {PR}"]
    step_env = run.envs[0]
    assert step_env["PDI_TF_SIGNING_SECRET"] == "s"  # noqa: S105 — sekret testowy
    assert "GH_TOKEN" not in step_env
    assert "gate request" in log.read_text(encoding="utf-8")

    failing = FakeRun({GATE_CMD: (1, "✗ brak połączenia")})
    again = dispatch_local.request_gate(
        checkout=checkout, change="CHG-12", phase="requirements", url=PR, env=env, run=failing, log=log
    )
    assert (again["status"], again["step"], again["pr"]) == ("failed", "gate", PR)


def test_retry_dispatch_after_a_failed_gate_resends_only_the_gate(checkout: Path, tmp_path: Path) -> None:
    from pdi.changes import ChangeStore
    from pdi.inbox import Inbox
    from pdi.registry import Registry

    registry = Registry(tmp_path / "rejestr")
    registry.root.mkdir(parents=True)
    failed = {"mode": "local", "status": "failed", "phase": "intent", "rework": False, "step": "gate",
              "error": "Krok gate: … kodem 1", "pr": PR, "gate": "triage", "outcome": "accepted",
              "decision": "DEC-0018", "log": str(tmp_path / "runs" / "CHG-12-intent.log")}  # fmt: skip
    ChangeStore(registry).save({"change": "CHG-12", "status": "open", "history": [], "dispatch": failed})
    spawn, run = FakeSpawn(), FakeRun()
    inbox = Inbox(
        registry,
        dispatch=DispatchConfig(repo=None, mode="local", checkout=str(checkout)),
        local_spawn=spawn,
        local_run=run,
    )

    out = inbox.retry_dispatch("CHG-12")

    assert not spawn.specs, "faza nie startuje od nowa — PR fazy jest, brakuje tylko prośby o bramkę"
    assert [" ".join(c) for c in run.calls] == [f"{GATE_CMD} --change CHG-12 --phase intent --url {PR}"]
    assert out["dispatch"]["status"] == "done" and out["dispatch"]["pr"] == PR
    stored = ChangeStore(registry).get("CHG-12")
    assert stored["dispatch"]["status"] == "done" and "step" not in stored["dispatch"]
    assert stored["history"][-1]["what"] == "dispatch.gate_retried"


# --- pętla PR po delivery (N2) ---


def test_settle_shows_the_live_pr_loop_and_keeps_the_final_one(tmp_path: Path) -> None:
    log = tmp_path / "runs" / "CHG-12-delivery.log"
    log.parent.mkdir()
    log.write_text("", encoding="utf-8")
    live = {PR: {"branch": TSK1, "round": 1, "status": "fixing", "reason": None, "rounds": [], "cost_usd": 0.1}}
    dispatch_local.pr_loop_path(log).write_text(json.dumps(live), encoding="utf-8")
    running = {"mode": "local", "status": "running", "log": str(log), "phase": "delivery"}
    state = {"change": "CHG-12", "dispatch": running, "history": []}

    during = dispatch_local.settle(state)
    assert during["dispatch"]["status"] == "running" and during["pr_loop"][PR]["status"] == "fixing"
    assert "pr_loop" not in state  # odczyt nie zmienia przekazanego stanu

    final = {PR: {**live[PR], "round": 2, "status": "green", "reason": "checki zielone, uwagi zamknięte"}}
    outcome = {
        "status": "done",
        "prs": [PR],
        "cuts": [{"branch": TSK1, "pr": PR}],
        "pr_loop": final,
        "pr_loop_cost_usd": 0.3,
    }
    dispatch_local.result_path(log).write_text(json.dumps(outcome), encoding="utf-8")
    settled = dispatch_local.settle(state)
    assert settled["pr_loop"][PR]["status"] == "green" and settled["dispatch"]["pr_loop_cost_usd"] == 0.3


def test_pr_loop_off_leaves_delivery_as_before(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun({REFS: [(0, ""), (0, f"{TSK1}\n")], "git rev-list --count": (0, "1\n")})
    result = delivery(checkout, tmp_path, run)
    assert "pr_loop" not in result
    assert not any("pr_loop.py" in " ".join(c) for c in run.calls)


def test_pr_loop_waits_for_checks_then_reads_the_failed_log(checkout: Path, tmp_path: Path) -> None:
    pending = json.dumps([{"name": "check", "bucket": "pending"}])
    red = json.dumps(
        [
            {
                "name": "check",
                "bucket": "fail",
                "workflow": "Definition check",
                "link": "https://github.com/dbqm45/sklep/actions/runs/77/job/5",
            }
        ]
    )
    green = json.dumps([{"name": "check", "bucket": "pass"}])
    review = json.dumps({"status": "ok", "review_md": "template", "cost_usd": 0.0, "findings": []})
    run = FakeRun(
        {
            REFS: [(0, ""), (0, f"{TSK1}\n")],
            "git rev-list --count": (0, "1\n"),
            f"python3 {S}/pr_loop.py review": (0, review),
            f"python3 {S}/pr_loop.py fix": (0, json.dumps({"status": "ok", "cost_usd": 0.1})),
            "gh pr checks": [(8, pending), (0, red), (0, green)],
            "gh run view 77 --log-failed": (0, "check\tRun tests\tFAILED test_badge\n"),
            "gh pr view https://": (0, "# Raport\n\nChange: CHG-12\n"),
        }
    )
    sleeps: list[float] = []
    lines: list[str] = []
    env = {**HOST, "PDI_PR_LOOP": "on", "GH_TOKEN": TOKEN, "PDI_PR_LOOP_CHECKS_INTERVAL": "5"}
    s = spec(checkout, tmp_path, phase="delivery", gate="approve-for-implementation")
    real_sleep = dispatch_local.time.sleep
    dispatch_local.time.sleep = sleeps.append  # type: ignore[assignment]
    try:
        result = dispatch_local.execute(s, run=run, env=env, log=lines.append)
    finally:
        dispatch_local.time.sleep = real_sleep  # type: ignore[assignment]

    entry = result["pr_loop"][PR]
    assert entry["status"] == "green" and entry["round"] == 2 and entry["rounds"][0]["checks"]["state"] == "red"
    calls = [" ".join(c) for c in run.calls]
    fix = next(i for i, c in enumerate(calls) if "pr_loop.py fix" in c)
    assert "FAILED test_badge" in run.envs[fix]["PDI_PR_LOOP_INPUT"]
    assert "GH_TOKEN" not in run.envs[fix]
    assert sleeps == [5]  # jedno czekanie na pending
    assert dispatch_local.pr_loop_path(Path(s["log"])).is_file()
    assert any(line.startswith(dispatch_local.PROGRESS_PREFIX) for line in lines)
    assert calls[-1] == "git switch pdi/CHG-12-delivery"


def test_the_approved_hash_goes_to_tf_that_knows_it(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun({HELP: (0, "usage: ... [--why WHY] [--artifact-sha256 ARTIFACT_SHA256]\n")})

    result, _ = execute(spec(checkout, tmp_path, artifact_sha256="ab" * 32), run)

    assert result["status"] == "done"
    (call,) = decision_calls(run)
    assert call[-2:] == ["--artifact-sha256", "ab" * 32]


def test_the_approved_hash_is_left_out_for_older_tf(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun({HELP: (0, "usage: ... [--why WHY]\n")})

    execute(spec(checkout, tmp_path, artifact_sha256="ab" * 32), run)

    (call,) = decision_calls(run)
    assert "--artifact-sha256" not in call


POLICY = {"rule": "low-risk-intent", "version": "cd" * 32, "veto_until": "2026-10-23T13:30:00Z"}


def test_the_policy_rule_goes_to_tf_that_knows_it(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun({HELP: (0, "usage: ... [--why WHY] [--policy POLICY]\n")})

    result, _ = execute(spec(checkout, tmp_path, policy=POLICY), run)

    assert result["status"] == "done"
    (call,) = decision_calls(run)
    assert call[-2] == "--policy" and json.loads(Path(call[-1]).read_text(encoding="utf-8")) == POLICY


def test_the_policy_rule_is_left_out_for_older_tf(checkout: Path, tmp_path: Path) -> None:
    run = FakeRun({HELP: (0, "usage: ... [--why WHY]\n")})

    execute(spec(checkout, tmp_path, policy=POLICY), run)

    (call,) = decision_calls(run)
    assert "--policy" not in call
