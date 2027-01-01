"""Uruchomienie fazy tf po decyzji na bramce (F4): `workflow_dispatch` szablonu fazy przez API GitHuba.

Na produkcji pdi nie uruchamia agentów u siebie (dokument 13, R4): stan jest w pdi, wykonanie w GitHub Actions.
Jedyny wyjątek to `PDI_DISPATCH=local` (decyzja DL1, rozwój i próby): wtedy pdi wykonuje te same kroki co szablon
fazy w lokalnym klonie repo produktu (`PDI_DISPATCH_CHECKOUT`, `pdi.dispatch_local`). Bez `PDI_DISPATCH` zachowanie
jest takie jak przed L2. Błąd nie cofa decyzji — zapisuje się w stanie zmiany, a `retry_dispatch` ponawia. Token
nigdy nie trafia do wyniku. Token to krótki token instalacji aplikacji GitHub DI Decision (`pdi.github_app`, tylko
`actions: write` w `PDI_DISPATCH_REPO`), a bez niej token osobisty `PDI_GITHUB_TOKEN`.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pdi import dispatch_local, github_app
from pdi.github_app import Credential, GitHubApp, GitHubAppError

Post = Callable[[str, dict[str, str], bytes], int]
API = "https://api.github.com"
TIMEOUT_SECONDS = 10
_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_WORKFLOW = re.compile(r"^[A-Za-z0-9_.-]+\.ya?ml$")
_REF = re.compile(r"^[A-Za-z0-9_./-]{1,200}$")
# Z1: wejścia z decyzjami zmiany; szablon sprzed Z1 ich nie zna (GitHub odpowiada wtedy 422) i dostaje fazę bez nich.
Z1_INPUTS = ("decision_text", "answers", "decisions")
# Kontrakt 0.21.0: skrót zatwierdzonej wersji artefaktu — tf nie zaczyna następnej fazy na zmienionym artefakcie.
PIN_INPUTS = ("artifact_sha256",)
# Kontrakt 0.48.0 (krok 5 DV2): reguła polityki bramek, która przepuściła bramkę — tf zapisuje ją w decisions.md.
POLICY_INPUTS = ("policy",)
# Górna granica długości jednego wejścia z JSON-em (łączny limit wejść workflow_dispatch jest większy, §4 planu Z1).
INPUT_MAX = 20_000


@dataclass(frozen=True)
class DispatchConfig:
    repo: str | None
    workflow: str = "sdlc-phase.yml"
    ref: str = "main"
    token: str | None = field(default=None, repr=False)
    budget_usd: str | None = None
    # PDI_DISPATCH: brak — workflow_dispatch (Actions); "local" — przebieg w klonie PDI_DISPATCH_CHECKOUT (DL1).
    mode: str | None = None
    checkout: str | None = None
    # Aplikacja GitHub DI Decision (PDI_GITHUB_APP_ID, PDI_GITHUB_APP_PRIVATE_KEY); ma pierwszeństwo przed tokenem.
    app: GitHubApp | None = field(default=None, repr=False, compare=False)
    # Błąd ustawień aplikacji (np. zły klucz): faza nie rusza, a konsola suity widzi błąd zamiast cichego tokenu.
    app_error: str | None = None

    @property
    def local(self) -> bool:
        return self.mode == "local"

    @property
    def connected(self) -> bool:
        """Czy pdi ma czym rozmawiać z GitHubem: aplikację albo token osobisty."""
        return self.app is not None or bool(self.token)

    def credential(self, repo: str, permissions: dict[str, str]) -> Credential | None:
        """Token dla `repo`: z aplikacji (zawężony do `permissions`), inaczej `PDI_GITHUB_TOKEN`, inaczej `None`."""
        if self.app is not None:
            return Credential(repo, permissions, app=self.app)
        if self.token:
            return Credential(repo, permissions, static=self.token)
        return None

    @classmethod
    def from_env(cls) -> DispatchConfig:
        app: GitHubApp | None = None
        app_error: str | None = None
        try:
            app = github_app.from_env(os.environ)
        except ValueError as e:
            app_error = str(e)
        return cls(
            repo=os.environ.get("PDI_DISPATCH_REPO") or None,
            workflow=os.environ.get("PDI_DISPATCH_WORKFLOW") or "sdlc-phase.yml",
            ref=os.environ.get("PDI_DISPATCH_REF") or "main",
            token=os.environ.get("PDI_GITHUB_TOKEN") or None,
            budget_usd=os.environ.get("PDI_PHASE_BUDGET_USD") or None,
            mode=os.environ.get("PDI_DISPATCH") or None,
            checkout=os.environ.get("PDI_DISPATCH_CHECKOUT") or None,
            app=app,
            app_error=app_error,
        )


def dispatch_phase(
    config: DispatchConfig,
    *,
    change: str,
    phase: str,
    gate: str,
    outcome: str,
    decision: str,
    rework: bool,
    at: str,
    post: Post | None = None,
    source: str | None = None,
    problem: str | None = None,
    decision_text: str | None = None,
    answers: list[dict[str, str]] | None = None,
    decisions: list[dict[str, Any]] | None = None,
    artifact_sha256: str | None = None,
    policy: dict[str, str] | None = None,
    runs_dir: Path | None = None,
    spawn: dispatch_local.Spawn | None = None,
    run: dispatch_local.Run | None = None,
) -> dict[str, Any]:
    """Uruchamia fazę `phase` dla `change`; wynik `{"status": sent | skipped | failed, …}` do zapisu w stanie.

    `source` (PRB) i `problem` (JSON zgłoszenia) idą tylko przy przyjęciu do budowy (F3, faza `intent`); szablon fazy
    bez tych wejść ich nie dostaje. `decision_text`, `answers` (odpowiedzi na pytania bramki) i `decisions` (decyzje
    zmiany z rejestru) idą tylko, gdy są (Z1); szablon sprzed Z1 dostaje fazę bez nich, z ostrzeżeniem. `policy`
    (`{rule, version, veto_until}`, jak `gate.decided.policy`) idzie tylko po przejściu bramki regułą polityki bramek
    (kontrakt 0.48.0); szablon sprzed 0.48.0 dostaje fazę bez niego, z ostrzeżeniem. W trybie
    lokalnym wynik ma `mode: local` i `status: running | failed`, a log przebiegu trafia do `runs_dir`
    (`$PDI_REGISTRY_PATH/runs`).
    """
    result: dict[str, Any] = {"status": "failed", "phase": phase, "rework": rework, "at": at}
    if config.mode and not config.local:
        return {**result, "error": f"PDI_DISPATCH: dozwolone tylko „local” (albo brak), jest „{config.mode[:40]}”."}
    if config.local:
        if runs_dir is None:
            return {**result, "mode": "local", "error": "Brak katalogu przebiegów (runs) — błąd konfiguracji pdi."}
        return dispatch_local.start(
            runs_dir=runs_dir,
            checkout=config.checkout,
            ref=config.ref,
            budget_usd=config.budget_usd,
            change=change,
            phase=phase,
            gate=gate,
            outcome=outcome,
            decision=decision,
            rework=rework,
            at=at,
            source=source,
            problem=problem,
            decision_text=decision_text,
            answers=answers,
            decisions=decisions,
            artifact_sha256=artifact_sha256,
            policy=policy,
            run=run,
            spawn=spawn,
        )
    if not config.repo:
        return {**result, "status": "skipped", "error": "Brak PDI_DISPATCH_REPO — faza nie została uruchomiona."}
    result.update(repo=config.repo, workflow=config.workflow)
    if not _REPO.match(config.repo) or ".." in config.repo:
        return {**result, "error": "PDI_DISPATCH_REPO musi mieć postać właściciel/repo."}
    if not _WORKFLOW.match(config.workflow) or ".." in config.workflow:
        return {**result, "error": "PDI_DISPATCH_WORKFLOW musi być nazwą pliku .yml albo .yaml."}
    if not _REF.match(config.ref):
        return {**result, "error": "PDI_DISPATCH_REF nie jest poprawną nazwą gałęzi."}
    if config.app_error:
        return {**result, "error": config.app_error}
    credential = config.credential(config.repo, github_app.DISPATCH_PERMISSIONS)
    if credential is None:
        return {**result, "error": "Brak PDI_GITHUB_TOKEN ani aplikacji GitHub — faza nie została uruchomiona."}

    inputs = {
        "change": change,
        "phase": phase,
        "gate": gate,
        "outcome": outcome,
        "decision": decision,
        "rework": "true" if rework else "false",
    }
    if config.budget_usd:
        inputs["budget_usd"] = config.budget_usd
    if source:
        inputs["source"] = source
    if problem:
        inputs["problem"] = problem
    if decision_text:
        inputs["decision_text"] = decision_text[: dispatch_local.DECISION_TEXT_MAX]
    if answers:
        inputs["answers"] = _capped(answers)
    if decisions:
        inputs["decisions"] = _capped(decisions)
    if artifact_sha256:
        inputs["artifact_sha256"] = artifact_sha256
    if policy:
        inputs["policy"] = json.dumps(policy, separators=(",", ":"))
    url = f"{API}/repos/{config.repo}/actions/workflows/{config.workflow}/dispatches"

    def send(body: dict[str, str]) -> int:
        status = _send(post or _post, url, _headers(credential.get()), config.ref, body)
        if status == 401 and credential.renewable:  # token z pamięci mógł zostać odwołany: jeden nowy
            status = _send(post or _post, url, _headers(credential.get(fresh=True)), config.ref, body)
        return status

    try:
        status = send(inputs)
        # Starszy szablon odrzuca nieznane wejścia (422): najpierw bez reguły polityki (szablon sprzed 0.48.0), potem
        # bez skrótu artefaktu (sprzed 0.21.0), potem bez wejść Z1 (sprzed Z1) — faza rusza, a ostrzeżenie mówi,
        # czego zabrakło.
        dropped: tuple[str, ...] = ()
        for stage in (POLICY_INPUTS, POLICY_INPUTS + PIN_INPUTS, POLICY_INPUTS + PIN_INPUTS + Z1_INPUTS):
            if status != 422 or not set(stage) & set(inputs) or set(stage) <= set(dropped):
                continue
            dropped = stage
            status = send({k: v for k, v in inputs.items() if k not in stage})
        if dropped and 200 <= status < 300:
            missing = [k for k in dropped if k in inputs]
            what = (
                "bez decyzji zmiany"
                if set(Z1_INPUTS) & set(missing)
                else "bez skrótu zatwierdzonego artefaktu"
                if set(PIN_INPUTS) & set(missing)
                else "bez reguły polityki bramek"
            )
            return {
                **result,
                "status": "sent",
                "warning": f"{config.workflow} w {config.repo} nie zna wejść {', '.join(missing)} (starszy szablon) — "
                f"faza ruszyła {what}; zaktualizuj szablon: phase_run.py workflow install --force.",
            }
    except GitHubAppError as e:
        return {**result, "error": str(e)}
    except OSError:
        # Treść wyjątku może zawierać nagłówki albo adres z tokenem — nie przepisujemy jej.
        return {**result, "error": "Nie udało się nawiązać połączenia z GitHubem."}
    if not 200 <= status < 300:
        return {**result, "error": f"GitHub odpowiedział {status} na workflow_dispatch."}
    return {**result, "status": "sent"}


def _headers(token: str) -> dict[str, str]:
    return {
        "authorization": f"Bearer {token}",
        "accept": "application/vnd.github+json",
        "x-github-api-version": "2022-11-28",
        "content-type": "application/json",
    }


def _send(post: Post, url: str, headers: dict[str, str], ref: str, inputs: dict[str, str]) -> int:
    return post(url, headers, json.dumps({"ref": ref, "inputs": inputs}).encode())


def _capped(items: list[dict[str, Any]]) -> str:
    """JSON listy nie dłuższy niż INPUT_MAX: przy nadmiarze odpadają najstarsze pozycje."""
    kept = list(items)
    text = json.dumps(kept, ensure_ascii=False)
    while len(text) > INPUT_MAX and kept:
        kept = kept[1:]
        text = json.dumps(kept, ensure_ascii=False)
    return text


def _post(url: str, headers: dict[str, str], body: bytes) -> int:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")  # noqa: S310 — stały https API
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            return int(response.status)
    except urllib.error.HTTPError as e:
        return int(e.code)
