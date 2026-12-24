"""Połączenia i sekrety organizacji innej niż domyślna (docs/plan-wielodostepnosc.md, krok 5; decyzje 6 i 7)."""

from __future__ import annotations

import base64
import io
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from pdi import connections, records, tenancy, waiting
from pdi.registry import Registry
from tests.conftest import draft

KEY = base64.b64encode(b"k" * 32).decode()
OTHER_KEY = base64.b64encode(b"o" * 32).decode()
SECRET = "znacznik-sekret-globex-0123456789"  # noqa: S105 — sekret testowy


@pytest.fixture
def two(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tenancy.Tenants:
    monkeypatch.setenv("PDI_SUITE_ORGANIZATION", "acme")
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path / "registry"))
    monkeypatch.setenv("PDI_REGISTRIES_PATH", str(tmp_path / "registries"))
    monkeypatch.setenv(connections.KEY_ENV, KEY)
    monkeypatch.setenv("PDI_CHANNELS_SIGNING_SECRET", "kanaly-acme-0123456789")
    monkeypatch.setenv("PDI_GITHUB_TOKEN", "gh-acme-token")
    (tmp_path / "registries").mkdir()
    found = tenancy.Tenants.from_env()
    found.default.root.mkdir(parents=True)
    found.create("globex")
    found.create("initech")
    return found


def run(argv: list[str], stdin: str = "") -> tuple[int, str, str]:
    """`pdi-records` w procesie: kod, wyjście i błędy."""
    out, err = io.StringIO(), io.StringIO()
    import contextlib
    import sys

    old = sys.stdin
    sys.stdin = io.StringIO(stdin)
    code = 0
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            records.main(argv)
    except SystemExit as e:
        code = int(e.code or 0) if not isinstance(e.code, str) else 1
        if isinstance(e.code, str):
            err.write(e.code)
    finally:
        sys.stdin = old
    return code, out.getvalue(), err.getvalue()


def set_channels(alias: str, secret: str = SECRET) -> tuple[int, str, str]:
    return run(
        ["connections", "set", "channels", "--organization", alias, "--field", f"url=https://channels.{alias}.example",
         "--secret", "secret"],
        stdin=secret + "\n",
    )  # fmt: skip


def test_co01_a_secret_is_stored_sealed_and_read_back_for_its_organization(two: tenancy.Tenants) -> None:
    code, out, err = set_channels("globex")
    assert code == 0, err
    assert SECRET not in out + err
    store = two.store("globex")
    raw = store.path.read_bytes()
    assert SECRET.encode() not in raw and b"channels.globex.example" in raw
    assert os.stat(store.path).st_mode & 0o777 == 0o600
    assert (store.path.parent / ".gitignore").read_text(encoding="utf-8") == "*\n"
    assert store.get("channels") == {"url": "https://channels.globex.example", "secret": SECRET}

    links = tenancy.connections(two.of("globex")).channels
    assert (links.url, links.secret, links.organization) == ("https://channels.globex.example", SECRET, "globex")
    code, out, _ = run(["connections", "show", "--organization", "globex"])
    assert code == 0 and json.loads(out) == {"channels": {"url": "https://channels.globex.example", "secret": "set"}}


def test_co02_a_file_copied_to_another_organization_does_not_open(two: tenancy.Tenants) -> None:
    set_channels("globex")
    source = two.store("globex").path
    target = two.store("initech").path
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(source, target)
    with pytest.raises(connections.ConnectionsError, match="nie należy"):
        two.store("initech").load()
    # Nawet z poprawionym aliasem w pliku: alias jest w danych uwierzytelnianych szyfru.
    data = json.loads(target.read_text(encoding="utf-8"))
    target.write_text(json.dumps({**data, "organization": "initech"}), encoding="utf-8")
    with pytest.raises(connections.ConnectionsError, match="nie otwiera"):
        two.store("initech").load()
    assert tenancy.connections(two.of("initech")).channels.url is None  # zły wpis daje puste połączenie
    with pytest.raises(tenancy.TenancyError):
        two.check()  # a start procesu się zatrzymuje


def test_co03_another_key_or_no_key_does_not_open_and_a_bad_key_stops_the_start(
    two: tenancy.Tenants, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_channels("globex")
    monkeypatch.setenv(connections.KEY_ENV, OTHER_KEY)
    with pytest.raises(tenancy.TenancyError, match="nie otwiera"):
        two.check()
    monkeypatch.delenv(connections.KEY_ENV)
    with pytest.raises(tenancy.TenancyError, match=connections.KEY_ENV):
        two.check()
    monkeypatch.setenv(connections.KEY_ENV, "krotki")
    with pytest.raises(tenancy.TenancyError, match="32"):
        two.check()


def test_co04_the_same_secret_in_two_organizations_is_refused_on_save_and_at_start(two: tenancy.Tenants) -> None:
    assert set_channels("globex")[0] == 0
    before = two.store("initech").path.exists()

    code, out, err = set_channels("initech")
    assert code == 1 and "Ten sam sekret" in err and SECRET not in out + err
    assert two.store("initech").path.exists() is before  # zapis cofnięty
    code, _, err = set_channels("initech", "kanaly-acme-0123456789")  # sekret z PDI_CHANNELS_SIGNING_SECRET
    assert code == 1 and "PDI_CHANNELS_SIGNING_SECRET" in err and "kanaly-acme" not in err

    # Plik wstawiony obok narzędzia (kopia z tym samym sekretem) zatrzymuje start.
    other = connections.Store(two.of("initech").root, "initech", connections.key_from_env())
    other.set("channels", {}, {"secret": SECRET})
    with pytest.raises(tenancy.TenancyError, match="Ten sam sekret"):
        two.check()
    assert run(["connections", "check"])[0] == 1


def test_co05_a_random_secret_is_shown_once_and_never_again(two: tenancy.Tenants) -> None:
    code, out, _ = run(["connections", "set", "sprintdeck", "--organization", "globex",
                        "--field", "url=https://sprintdeck.example", "--random", "secret"])  # fmt: skip
    drawn = json.loads(out)["secret"]
    assert code == 0 and len(drawn) >= 40
    code, out, err = run(["connections", "show", "--organization", "globex"])
    assert drawn not in out + err
    assert tenancy.connections(two.of("globex")).sprintdeck.secret == drawn


def test_co06_the_default_organization_keeps_its_environment(two: tenancy.Tenants) -> None:
    code, _, err = run(["connections", "set", "channels", "--organization", "acme", "--field", "url=https://x.example"])
    assert code == 1 and "zmiennych" in err
    assert run(["connections", "show"])[0] == 2  # bez --organization


@pytest.mark.parametrize(
    "url", ["http://channels.example", "https://user:pass@channels.example", "ftp://channels.example", "https://"]
)
def test_co07_only_https_addresses_without_a_login(two: tenancy.Tenants, url: str) -> None:
    code, _, err = run(["connections", "set", "channels", "--organization", "globex", "--field", f"url={url}"])
    assert code == 1 and "https" in err


def test_co08_phases_of_another_organization_use_its_own_repository_never_the_token(
    two: tenancy.Tenants, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert tenancy.connections(two.of("globex")).dispatch.repo is None
    run(["connections", "set", "dispatch", "--organization", "globex", "--field", "repo=globex/runs",
         "--field", "workflow=phase.yml"])  # fmt: skip
    assert run(["connections", "set", "dispatch", "--organization", "globex", "--field", "repo=../x"])[0] == 1
    config = tenancy.connections(two.of("globex")).dispatch
    assert (config.repo, config.workflow, config.ref, config.token) == ("globex/runs", "phase.yml", "main", None)
    assert not config.connected  # bez aplikacji GitHub suity nie ma czym rozmawiać z GitHubem
    assert tenancy.connections(two.of("globex")).files is None
    assert tenancy.connections(two.default).dispatch.token == "gh-acme-token"  # noqa: S105 — token testowy


def test_co09_connections_never_reach_git(two: tenancy.Tenants) -> None:
    root = two.of("globex").root
    subprocess.run(["git", "init", "-q", str(root)], check=True)  # noqa: S603, S607
    set_channels("globex")
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)  # noqa: S603, S607
    staged = subprocess.run(  # noqa: S603
        ["git", "-C", str(root), "diff", "--cached", "--name-only"],  # noqa: S607
        check=True, capture_output=True, text=True,
    ).stdout  # fmt: skip
    assert ".console" not in staged


def test_co10_commands_take_an_organization(two: tenancy.Tenants, capsys: pytest.CaptureFixture[str]) -> None:
    two.of("globex").record(draft(statement="Próg dostawy globex"))
    code, out, _ = run(["changes", "--organization", "globex"])
    assert code == 0 and "Próg dostawy globex" in out
    code, out, _ = run(["changes"])
    assert code == 0 and "globex" not in out
    assert run(["changes", "--organization", "nieznana"])[0] == 2

    waiting.main(["--organization", "globex"])
    assert json.loads(capsys.readouterr().out) == {"stages": []}
    with pytest.raises(SystemExit):
        waiting.main(["--organization", "nieznana"])


def test_co11_without_registries_path_nothing_reads_a_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PDI_REGISTRIES_PATH", raising=False)
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path))
    monkeypatch.setenv(connections.KEY_ENV, "zly-klucz")  # bez innych organizacji klucz nie jest nawet czytany
    tenancy.Tenants.from_env().check()
    assert tenancy.connections(Registry(tmp_path)).channels.secret is None
