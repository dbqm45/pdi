"""Katalog usług i właścicieli (AN4, kontrakt 0.33.0): plik organizacji, sprawdzenie, właściciel zmiany przy bramce."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from pdi import console, context, records, service_catalog, team_notify
from pdi.contract import CONTRACT_DIR
from pdi.inbox import Inbox
from pdi.registry import Registry
from pdi.waiting import ChannelsConfig
from tests.test_inbox import gate_event

EXAMPLE = json.loads((CONTRACT_DIR / "examples" / "service-catalog.json").read_text(encoding="utf-8"))


@pytest.fixture
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Registry:
    monkeypatch.delenv(service_catalog.ENV_PATH, raising=False)
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path / "registry"))
    return Registry(tmp_path / "registry")


@pytest.fixture
def inbox(registry: Registry) -> Inbox:
    return Inbox(registry)


def write_catalog(registry: Registry, data: Any, name: str = service_catalog.CATALOG_FILE) -> Path:
    path = registry.root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


def run_started(change: str = "CHG-12", repo: str = "ck-global/charging-app", run: str = "run-1") -> dict[str, Any]:
    return {
        "id": f"evt-{run}",
        "type": "run.started",
        "occurred_at": "2026-12-06T09:00:00Z",
        "source": "tf",
        "contract_version": "0.33.0",
        "payload": {
            "run": run,
            "change": change,
            "phase": "delivery",
            "trigger": "manual",
            "repo": repo,
            "started_by": {"name": "Ola", "kind": "human"},
        },
    }


# --- plik i sprawdzenie ---


def test_sc01_the_contract_example_is_a_valid_catalog_in_yaml(registry: Registry) -> None:
    write_catalog(registry, EXAMPLE)

    catalog = service_catalog.load(registry)

    assert catalog is not None
    assert catalog["updated_at"] == "2026-12-06T12:00:00Z"  # YAML-owa data wraca jako tekst kontraktu
    assert [s["name"] for s in catalog["services"]] == ["charging-app", "charging-sessions", "document-processing"]


def test_sc02_no_file_means_no_catalog_and_the_env_path_wins(registry: Registry, tmp_path: Path,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    assert service_catalog.load(registry) is None
    elsewhere = tmp_path / "org" / "catalog.json"
    elsewhere.parent.mkdir()
    elsewhere.write_text(json.dumps(EXAMPLE), encoding="utf-8")
    monkeypatch.setenv(service_catalog.ENV_PATH, str(elsewhere))

    assert service_catalog.catalog_path(registry) == elsewhere
    assert service_catalog.load(registry) is not None


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda c: c["services"][0].update(depends_on=["no-such-service"]), "której nie ma w katalogu"),
        (lambda c: c["services"][0].update(depends_on=["charging-app"]), "zależy od siebie"),
        (lambda c: c["services"].append(copy.deepcopy(c["services"][0])), "więcej niż raz"),
        (lambda c: c["services"][0]["owner"].update(email="anna@example.com"), "email"),
        (lambda c: c["services"][0].update(name="Charging App"), "services.0.name"),
    ],
    ids=["unknown-dependency", "own-dependency", "duplicate", "e-mail", "bad-name"],
)
def test_sc03_a_broken_catalog_is_refused_with_its_problem(registry: Registry, change: Any, problem: str) -> None:
    data = copy.deepcopy(EXAMPLE)
    change(data)
    write_catalog(registry, data)

    with pytest.raises(service_catalog.InvalidCatalog, match=problem):
        service_catalog.load(registry)


def test_sc04_rules_are_the_same_as_in_di_contract() -> None:
    assert service_catalog.problems(EXAMPLE) == []
    assert service_catalog.problems([1]) and service_catalog.problems("x")


# --- właściciel zmiany ---


def test_sc05_owner_of_a_change_comes_from_the_repo_of_its_tf_runs(inbox: Inbox, registry: Registry) -> None:
    write_catalog(registry, EXAMPLE)
    inbox.receive(run_started(repo="CK-Global/Charging-App"))  # wielkość liter jak w GitHubie bez znaczenia
    inbox.receive(run_started(change="CHG-99", repo="ck-global/ev-platform", run="run-2"))

    found = service_catalog.owners_of_change(registry, "CHG-12")

    assert found["repos"] == ["CK-Global/Charging-App"]
    [row] = found["services"]
    assert row["service"] == "charging-app" and row["owner"]["name"] == "Anna" and row["deputy"]["name"] == "Marek"
    assert found["note"] == service_catalog.NOTE and "nie uprawnienie" in found["note"]
    assert service_catalog.owner_line(row) == "charging-app: Anna (zastępca: Marek)"


def test_sc06_a_repo_with_several_services_gives_all_of_them(inbox: Inbox, registry: Registry) -> None:
    write_catalog(registry, EXAMPLE)
    inbox.receive(run_started(repo="ck-global/ev-platform"))

    rows = service_catalog.owners_of_change(registry, "CHG-12")["services"]

    assert [r["service"] for r in rows] == ["charging-sessions", "document-processing"]
    assert service_catalog.owner_line(rows[1]) == "document-processing [wycofywana]: Ewa"


@pytest.mark.parametrize(
    ("setup", "reason"),
    [
        ("no-catalog", "organizacja nie ma katalogu usług"),
        ("bad-catalog", "katalog usług jest niepoprawny"),
        ("no-run", "pdi nie zna repozytorium zmiany"),
        ("other-repo", "nie należy do żadnej usługi"),
    ],
)
def test_sc07_when_the_owner_is_unknown_pdi_says_why(inbox: Inbox, registry: Registry, setup: str, reason: str) -> None:
    if setup != "no-catalog":
        write_catalog(registry, "services: [" if setup == "bad-catalog" else EXAMPLE)
    if setup in ("no-catalog", "bad-catalog", "other-repo"):
        inbox.receive(run_started(repo="acme/elsewhere" if setup == "other-repo" else "ck-global/charging-app"))

    found = service_catalog.owners_of_change(registry, "CHG-12")

    assert found["services"] == [] and reason in found["missing"]


# --- gdzie pdi go pokazuje ---


def _card(registry: Registry) -> str:
    page = console._inbox_body(console.Deps(registry, checkout=None), "tok")
    return page.split("evt-gate-1", 1)[1]


def test_sc08_the_gate_card_and_the_change_page_show_the_owner(inbox: Inbox, registry: Registry) -> None:
    write_catalog(registry, EXAMPLE)
    inbox.receive(gate_event(change="CHG-12"))
    inbox.receive(run_started())

    card = _card(registry)
    page = console._trace_body(console.Deps(registry, checkout=None), "CHG-12", "tok")

    for html in (card, page):
        assert "Właściciel usługi (katalog usług):" in html
        assert "<li>charging-app: Anna (zastępca: Marek)</li>" in html
        assert "informacja, nie uprawnienie" in html


def test_sc09_no_catalog_shows_nothing_and_an_unknown_owner_says_why(inbox: Inbox, registry: Registry) -> None:
    inbox.receive(gate_event(change="CHG-12"))
    assert "Właściciel usługi" not in _card(registry)

    write_catalog(registry, EXAMPLE)
    assert "Właściciel usługi: nieznany — pdi nie zna repozytorium zmiany" in _card(registry)


def test_sc10_names_from_the_catalog_are_escaped(inbox: Inbox, registry: Registry) -> None:
    data = copy.deepcopy(EXAMPLE)
    data["services"][0]["owner"]["name"] = "<script>alert(1)</script>"
    write_catalog(registry, data)
    inbox.receive(gate_event(change="CHG-12"))
    inbox.receive(run_started())

    card = _card(registry)

    assert "<script>" not in card and "&lt;script&gt;alert(1)&lt;/script&gt;" in card


def test_sc11_change_context_for_agents_carries_the_owners(inbox: Inbox, registry: Registry) -> None:
    write_catalog(registry, EXAMPLE)
    inbox.receive(gate_event(change="CHG-12"))
    inbox.receive(run_started())

    owners = context.reconstruct(registry, "CHG-12")["owners"]

    assert owners["repos"] == ["ck-global/charging-app"]
    assert owners["services"][0]["owner"] == {"name": "Anna", "id": "3f1c2a9e-5b7d-4e21-9c4a-0d8e6f1b2a37"}


def test_sc12_the_approver_digest_row_names_the_owners(inbox: Inbox, registry: Registry) -> None:
    write_catalog(registry, EXAMPLE)
    inbox.receive(gate_event(change="CHG-12"))
    inbox.receive(gate_event("evt-gate-2", change="CHG-99"))
    inbox.receive(run_started())
    cfg = ChannelsConfig(url="http://localhost:3100", secret="s", console_url="http://127.0.0.1:8788")  # noqa: S106

    digest, _, _ = team_notify.collect(registry, cfg, now=datetime(2026, 12, 7, 9, 0, tzinfo=UTC))

    assert digest is not None
    rows = {r["item"]: r for r in digest["waiting"]["items"]}
    assert rows["evt-gate-1"]["owners"] == ["charging-app: Anna (zastępca: Marek)"]
    assert "owners" not in rows["evt-gate-2"]


# --- polecenie ---


def test_sc13_cli_check_and_show(registry: Registry, inbox: Inbox, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as missing:
        records.main(["catalog", "check"])
    assert missing.value.code == 2 and "brak katalogu usług" in capsys.readouterr().err

    write_catalog(registry, EXAMPLE)
    records.main(["catalog", "check"])
    assert "3 usług organizacji ck-global, właściciel z identyfikatorem suity przy 2" in capsys.readouterr().out

    inbox.receive(run_started())
    records.main(["catalog", "show", "--change", "CHG-12"])
    assert json.loads(capsys.readouterr().out)["services"][0]["service"] == "charging-app"

    broken = copy.deepcopy(EXAMPLE)
    broken["services"][0]["depends_on"] = ["nope"]
    write_catalog(registry, broken)
    with pytest.raises(SystemExit) as bad:
        records.main(["catalog", "check"])
    assert bad.value.code == 1 and "„nope”, której nie ma w katalogu" in capsys.readouterr().err
