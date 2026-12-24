"""Próba wielodostępności na kopii rejestru (docs/plan-wielodostepnosc.md, krok 7, „Dane obecnej organizacji”).

Na danych przykładowych albo na kopii z produkcji (`pdi-registry.tar` i `pdi-registries.tar` z `scripts/backup.sh`
w di-deploy). Wejścia nigdy nie są zmieniane: wszystko dzieje się na kopii w katalogu roboczym, który na końcu
znika (`--keep` go zostawia). Kopia nie trafia do repozytorium.

    uv run python tools/tenancy_rehearsal.py --registry DIR [--registries DIR] --organization ALIAS \\
        [--old-src ../pdi-old/src] [--second rehearsal] [--keep]

Kroki:

1. sumy SHA-256 wszystkich plików rejestru domyślnego i liczby (decyzje, otwarte pozycje, problemy, incydenty,
   skrót eksportu) policzone nowym kodem;
2. start `pdi-receiver`, `pdi-mcp --http` i `pdi-console` nowego kodu z `PDI_REGISTRIES_PATH` i kluczem
   `PDI_CONNECTIONS_KEY` (z otoczenia, inaczej losowy na czas próby); każdy musi odpowiedzieć;
3. druga organizacja (`--second`): rejestr jak przy pierwszym logowaniu, decyzja, sekret tf w jej pliku połączeń
   i zdarzenie do działającego odbiornika z polem `organization`; zdarzenie z polem organizacji domyślnej podpisane
   jej sekretem dostaje 403;
4. sumy rejestru domyślnego: zmienić mogą się tylko pliki w `.console/` (sesje, połączenia);
5. z `--old-src` (katalog `src` starszej wersji, np. `git worktree add ../pdi-old <commit>`): te same liczby
   policzone starym kodem na tej samej kopii po próbie, czyli powrót do starego obrazu.

Wynik: JSON na wyjściu i kod 0, gdy wszystko się zgadza, 1 przy rozbieżności. Bez treści decyzji, sekretów i klucza.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

# Te same liczby dla nowego i starego kodu: tylko interfejsy, które istniały przed planem wielodostępności.
MEASURE = r"""
import hashlib, json, sys
from pathlib import Path
from pdi import export
from pdi.incidents import IncidentStore
from pdi.inbox import Inbox
from pdi.problems import ProblemStore
from pdi.registry import Registry
r = Registry(Path(sys.argv[1]))
print(json.dumps({
    "decisions": len(r.decisions()),
    "open_items": len(Inbox(r).items(status="open")),
    "problems": len(ProblemStore(r).all()),
    "incidents": len(IncidentStore(r).all()),
    "export_sha256": hashlib.sha256(export.markdown(r).encode("utf-8")).hexdigest(),
}))
"""


def sums(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file() and ".git" not in p.relative_to(root).parts
    }


def measure(src: Path, registry: Path, env: dict[str, str]) -> dict[str, Any]:
    """Liczby rejestru policzone kodem spod `src` (osobny proces, żeby stary kod nie mieszał się z nowym)."""
    run_env = {**env, "PYTHONPATH": str(src), "PDI_REGISTRY_PATH": str(registry)}
    run_env.pop("PDI_REGISTRIES_PATH", None)
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", MEASURE, str(registry)], env=run_env, capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        return {"error": done.stderr.strip().splitlines()[-1] if done.stderr.strip() else "measure failed"}
    return json.loads(done.stdout)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def get(url: str, headers: dict[str, str] | None = None) -> tuple[int, str]:
    request = urllib.request.Request(url, headers=headers or {})  # noqa: S310 — lokalny proces próby
    try:
        with urllib.request.urlopen(request, timeout=3) as response:  # noqa: S310
            return int(response.status), response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return int(e.code), e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError):
        return 0, ""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def sign(secret: str, timestamp: str, body: bytes) -> str:
    return "v1=" + hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


def post_event(port: int, secret: str, event: dict[str, Any]) -> tuple[int, str]:
    body = json.dumps(event).encode()
    timestamp = str(int(time.time()))
    request = urllib.request.Request(  # noqa: S310 — lokalny proces próby
        f"http://127.0.0.1:{port}/events/tf",
        data=body,
        method="POST",
        headers={"content-type": "application/json", "x-pdi-timestamp": timestamp,
                 "x-pdi-signature": sign(secret, timestamp, body), "x-pdi-event": event["type"]},
    )  # fmt: skip
    try:
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
            return int(response.status), response.read().decode()
    except urllib.error.HTTPError as e:
        return int(e.code), e.read().decode()


def gate(event_id: str, organization: str | None) -> dict[str, Any]:
    event: dict[str, Any] = {
        "id": event_id, "type": "gate.requested", "occurred_at": "2026-12-24T10:00:00Z", "source": "tf",
        "contract_version": "0.44.0",
        "payload": {"change": "CHG-900001", "gate": "B1", "summary": "Próba wielodostępności", "artifact": "intent"},
    }  # fmt: skip
    if organization is not None:
        event["organization"] = organization
    return event


def start(env: dict[str, str]) -> tuple[list[subprocess.Popen[bytes]], dict[str, int], dict[str, Any]]:
    """Trzy procesy nowego kodu jak w compose.yaml; każdy musi odpowiedzieć jak w dymnym teście CI."""
    ports = {"receiver": free_port(), "mcp": free_port(), "console": free_port()}
    base = {**env, "PYTHONPATH": str(ROOT / "src")}
    commands = {
        "receiver": ({"PDI_RECEIVER_PORT": str(ports["receiver"])}, "from pdi.receiver import main; main()"),
        "mcp": ({"PDI_MCP_PORT": str(ports["mcp"]), "PDI_MCP_PUBLIC_URL": "https://mcp.rehearsal.invalid",
                 "PDI_MCP_LISTEN": "127.0.0.1"}, "import sys; from pdi.mcp_server import main; main(['--http'])"),
        "console": ({"PDI_CONSOLE_PORT": str(ports["console"]),
                     "PDI_CONSOLE_PUBLIC_URL": "https://decide.rehearsal.invalid"},
                    "from pdi.console import main; main()"),
    }  # fmt: skip
    procs = [
        subprocess.Popen(  # noqa: S603
            [sys.executable, "-c", code], env={**base, **extra}, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE
        )
        for extra, code in commands.values()
    ]
    answered: dict[str, Any] = {}
    opener = urllib.request.build_opener(NoRedirect)
    for _ in range(60):
        answered["receiver"] = get(f"http://127.0.0.1:{ports['receiver']}/")[0] == 405
        answered["mcp"] = '"resource":"https://mcp.rehearsal.invalid/mcp"' in get(
            f"http://127.0.0.1:{ports['mcp']}/.well-known/oauth-protected-resource/mcp",
            {"host": "mcp.rehearsal.invalid"},
        )[1].replace(" ", "")
        try:
            opener.open(
                urllib.request.Request(  # noqa: S310
                    f"http://127.0.0.1:{ports['console']}/board", headers={"host": "decide.rehearsal.invalid"}
                ),
                timeout=3,
            )
            answered["console"] = False
        except urllib.error.HTTPError as e:
            answered["console"] = e.code == 302 and e.headers.get("location") == "/login"
        except (urllib.error.URLError, OSError):
            answered["console"] = False
        if all(answered.values()) or any(p.poll() is not None for p in procs):
            break
        time.sleep(0.5)
    for name, proc in zip(commands, procs, strict=True):
        if proc.poll() is not None:
            tail = proc.stderr.read().decode().strip()[-300:] if proc.stderr else ""
            answered[name] = f"exited {proc.returncode}: {tail}"
    return procs, ports, answered


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tenancy_rehearsal", description=__doc__.split("\n\n")[0])
    parser.add_argument("--registry", type=Path, required=True, help="kopia rejestru organizacji domyślnej")
    parser.add_argument("--registries", type=Path, help="kopia katalogu rejestrów innych organizacji (może być pusty)")
    parser.add_argument("--organization", required=True, help="alias organizacji domyślnej (PDI_SUITE_ORGANIZATION)")
    parser.add_argument("--second", default="rehearsal", help="alias organizacji próbnej (nie może już istnieć)")
    parser.add_argument("--old-src", type=Path, help="katalog src starszej wersji pdi do porównania")
    parser.add_argument("--keep", action="store_true", help="zostaw katalog roboczy z kopią po próbie")
    args = parser.parse_args(argv)

    work = Path(tempfile.mkdtemp(prefix="pdi-rehearsal-"))
    default, others = work / "registry", work / "registries"
    shutil.copytree(args.registry, default, symlinks=True)
    if args.registries is not None and args.registries.is_dir():
        shutil.copytree(args.registries, others, symlinks=True)
    else:
        others.mkdir()
    key = os.environ.get("PDI_CONNECTIONS_KEY") or base64.b64encode(secrets.token_bytes(32)).decode()
    tf_default = secrets.token_urlsafe(24)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PDI_")}
    env.update({
        "PDI_REGISTRY_PATH": str(default), "PDI_REGISTRIES_PATH": str(others),
        "PDI_SUITE_ORGANIZATION": args.organization,
        "PDI_CONNECTIONS_KEY": key, "PDI_TF_SIGNING_SECRET": tf_default,
        "PDI_SUITE_ISSUER": "https://id.rehearsal.invalid/realms/suite", "PDI_SUITE_CLIENT_SECRET": "rehearsal",
    })  # fmt: skip
    report: dict[str, Any] = {"key": "from environment" if os.environ.get("PDI_CONNECTIONS_KEY") else "generated"}
    problems: list[str] = []
    new_src = ROOT / "src"

    before = sums(default)
    report["files"] = len(before)
    report["new_before"] = measure(new_src, default, env)
    if before != sums(default):
        problems.append("counting with the new code changed files of the default registry")
    if (others / args.second).exists():
        parser.error(f"--second {args.second}: this organization already has a registry in the copy")

    procs, ports, answered = start(env)
    report["started"] = answered
    problems += [f"{name} did not start: {state}" for name, state in answered.items() if state is not True]
    try:
        if not problems:
            sys.path.insert(0, str(new_src))
            os.environ.update(env)
            from pdi import tenancy  # noqa: PLC0415 — dopiero z otoczeniem próby

            tenants = tenancy.Tenants.from_env()
            second = tenants.create(args.second)  # jak pierwsze logowanie osoby z rolą w tej organizacji
            second.record({
                "statement": "Próba wielodostępności: decyzja organizacji próbnej.", "why": "Próba przed wdrożeniem.",
                "decided_by": "próba", "decided_at": "2026-12-24", "kind": "product", "drafted_by": "human",
                "source": {"kind": "claude-cli", "excerpt": "próba"},
            })  # fmt: skip
            tf_second = secrets.token_urlsafe(24)
            tenants.store(args.second).set("senders", {}, {"tf": tf_second})
            tenants.check()
            own = post_event(ports["receiver"], tf_second, gate("evt-rehearsal-1", args.second))
            wrong = post_event(ports["receiver"], tf_second, gate("evt-rehearsal-2", args.organization))
            report["second"] = {"event": own[0], "wrong_organization": wrong[0],
                                "decisions": len(second.decisions())}  # fmt: skip
            if own[0] != 202:
                problems.append(f"the event of the second organization got {own[0]}")
            if wrong[0] != 403 or args.organization in wrong[1] or args.second in wrong[1]:
                problems.append("an event signed by the second organization as the default one was not refused")
            if not (second.root / "inbox" / "evt-rehearsal-1.yaml").exists():
                problems.append("the event of the second organization is not in its registry")
    finally:
        for proc in procs:
            proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()

    after = sums(default)
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    report["default_changed"] = changed
    outside = [k for k in changed if not k.startswith(".console/")]
    if outside:
        problems.append(f"files of the default registry changed outside .console/: {len(outside)}")
    report["new_after"] = measure(new_src, default, env)
    if report["new_after"] != report["new_before"]:
        problems.append("the counts of the default registry changed")
    if args.old_src is not None:
        report["old_after"] = measure(args.old_src, default, env)
        if report["old_after"] != report["new_before"]:
            problems.append("the old code counts differently on the same copy")
    report["problems"] = problems
    if args.keep:
        report["work"] = str(work)
    else:
        shutil.rmtree(work, ignore_errors=True)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
