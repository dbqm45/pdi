"""Inwentarz systemów AI (AN15, kontrakt 0.39.0): plik organizacji, schemat, odwołania do katalogu usług, polecenie."""

from __future__ import annotations

import copy
import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from pdi import ai_inventory, records, service_catalog
from pdi.contract import CONTRACT_DIR
from pdi.registry import Registry

EXAMPLE = json.loads((CONTRACT_DIR / "examples" / "ai-inventory.json").read_text(encoding="utf-8"))
CATALOG = json.loads((CONTRACT_DIR / "examples" / "service-catalog.json").read_text(encoding="utf-8"))


@pytest.fixture
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Registry:
    monkeypatch.delenv(ai_inventory.ENV_PATH, raising=False)
    monkeypatch.delenv(service_catalog.ENV_PATH, raising=False)
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path / "registry"))
    return Registry(tmp_path / "registry")


def write(registry: Registry, name: str, data: Any) -> Path:
    path = registry.root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


def test_ai1_contract_example_is_valid_with_and_without_the_catalog() -> None:
    assert ai_inventory.problems(EXAMPLE) == []
    assert ai_inventory.problems(EXAMPLE, CATALOG) == []


def test_ai2_no_file_is_none_and_yaml_dates_are_read_as_text(registry: Registry) -> None:
    assert ai_inventory.load(registry) is None
    # Niecytowane daty w YAML (`updated_at`, `assessed_at`) to obiekty dat; inwentarz czyta je jako tekst kontraktu.
    text = yaml.safe_dump(EXAMPLE, allow_unicode=True).replace("'2026-12-10'", "2026-12-10")
    text = text.replace("'2026-12-15T10:00:00Z'", "2026-12-15 10:00:00+00:00")
    write(registry, ai_inventory.INVENTORY_FILE, text)

    loaded = ai_inventory.load(registry)

    assert loaded is not None and loaded["updated_at"] == "2026-12-15T10:00:00Z"
    assert loaded["systems"][0]["risk"]["assessed_at"] == "2026-12-10"


def test_ai3_a_system_in_use_needs_a_risk_class_and_may_not_be_prohibited() -> None:
    unclassified = copy.deepcopy(EXAMPLE)
    unclassified["systems"][0]["risk"] = {"class": "unclassified"}
    prohibited = copy.deepcopy(EXAMPLE)
    prohibited["systems"][1]["risk"]["class"] = "prohibited"

    assert ai_inventory.problems(unclassified)
    assert ai_inventory.problems(prohibited)


def test_ai4_reference_rules_duplicates_services_and_organization() -> None:
    twice = copy.deepcopy(EXAMPLE)
    twice["systems"].append(copy.deepcopy(EXAMPLE["systems"][0]))
    unknown = copy.deepcopy(EXAMPLE)
    unknown["systems"][1]["runs_in"]["services"] = ["no-such-service"]
    other = {**CATALOG, "organization": "other-org"}

    assert ai_inventory.problems(twice) == ["system „story-readiness-analysis” jest w inwentarzu więcej niż raz"]
    assert ai_inventory.problems(unknown, CATALOG) == [
        "system „agent-jan” działa w usłudze „no-such-service”, której nie ma w katalogu usług"
    ]
    assert ai_inventory.problems(EXAMPLE, other) == [
        "inwentarz jest organizacji „ck-global”, a katalog usług „other-org”"
    ]
    assert ai_inventory.problems([]) == ["(obiekt): oczekiwany obiekt z organization, updated_at i systems"]


def test_ai5_load_checks_services_against_the_registry_catalog(registry: Registry) -> None:
    unknown = copy.deepcopy(EXAMPLE)
    unknown["systems"][1]["runs_in"]["services"] = ["no-such-service"]
    write(registry, ai_inventory.INVENTORY_FILE, unknown)
    assert ai_inventory.load(registry) is not None  # bez katalogu usług nie ma czego porównać

    write(registry, service_catalog.CATALOG_FILE, CATALOG)
    with pytest.raises(ai_inventory.InvalidInventory, match="no-such-service"):
        ai_inventory.load(registry)
    assert ai_inventory.system_ids(registry) is None


def test_ai6_env_path_and_bad_yaml(registry: Registry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    custom = tmp_path / "elsewhere.json"
    custom.write_text(json.dumps(EXAMPLE), encoding="utf-8")
    monkeypatch.setenv(ai_inventory.ENV_PATH, str(custom))
    assert ai_inventory.inventory_path(registry) == custom
    assert ai_inventory.system_ids(registry) == {"story-readiness-analysis", "agent-jan", "dispatcher-assistant"}

    custom.write_text("systems: [", encoding="utf-8")
    with pytest.raises(ai_inventory.InvalidInventory, match="nie jest poprawny YAML"):
        ai_inventory.load(registry)


def test_ai7_cli_check_and_show(registry: Registry, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as missing:
        records.main(["inventory", "check"])
    assert missing.value.code == 2 and "brak inwentarza AI" in capsys.readouterr().err

    write(registry, ai_inventory.INVENTORY_FILE, EXAMPLE)
    records.main(["inventory", "check"])
    assert (
        "3 systemów AI organizacji ck-global, w użyciu (pilotaż albo produkcja) 2, bez klasy ryzyka 1"
        in capsys.readouterr().out
    )
    records.main(["inventory", "show"])
    assert json.loads(capsys.readouterr().out)["systems"][1]["id"] == "agent-jan"

    broken = copy.deepcopy(EXAMPLE)
    broken["systems"][2]["status"] = "production"
    write(registry, ai_inventory.INVENTORY_FILE, broken)
    with pytest.raises(SystemExit) as bad:
        records.main(["inventory", "check"])
    assert bad.value.code == 1 and "niezgodny z kontraktem" in capsys.readouterr().err


# --- Zmiana z konsoli (DO4, docs/plan-an15-edycja-inwentarza.md) ---------------------------------------------------

ADMIN = {"sub": "s-adm", "name": "Adm Test"}
NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
NEW_SYSTEM: dict[str, Any] = {
    "id": "qa-assist",
    "name": "qa scenario draft --assist",
    "kind": "feature",
    "owner": {"name": "Adm Test", "id": "s-adm"},
    "status": "planned",
    "risk": {"class": "unclassified"},
    "data": {"classes": ["internal"]},
}


@pytest.fixture
def clocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Registry:
    monkeypatch.delenv(ai_inventory.ENV_PATH, raising=False)
    monkeypatch.delenv(service_catalog.ENV_PATH, raising=False)
    return Registry(tmp_path / "registry", clock=lambda: NOW)


def test_ai8_first_save_creates_the_file_with_history(clocked: Registry) -> None:
    inventory = ai_inventory.with_system(None, NEW_SYSTEM, organization="di", new=True)

    saved, warning = ai_inventory.save(clocked, inventory, by=ADMIN, base="", what="added qa-assist")

    assert warning is None
    assert saved["organization"] == "di" and saved["updated_at"] == "2026-12-19T12:00:00Z"
    assert ai_inventory.load(clocked) == saved
    assert list(yaml.safe_load((clocked.root / ai_inventory.INVENTORY_FILE).read_text(encoding="utf-8"))) == [
        "organization",
        "updated_at",
        "systems",
    ]
    [entry] = ai_inventory.history(clocked)
    assert entry["by"] == ADMIN and entry["what"] == "added qa-assist" and entry["before"] is None
    assert "qa-assist" in entry["after"]


def test_ai9_edit_keeps_the_order_and_ids_are_fixed() -> None:
    changed = copy.deepcopy(EXAMPLE["systems"][1]) | {"status": "retired"}

    out = ai_inventory.with_system(EXAMPLE, changed, organization="other", new=False)

    assert [s["id"] for s in out["systems"]] == [s["id"] for s in EXAMPLE["systems"]]
    assert out["systems"][1]["status"] == "retired" and out["organization"] == "ck-global"
    assert "updated_at" not in out and EXAMPLE["systems"][1]["status"] == "pilot"
    with pytest.raises(ai_inventory.InvalidInventory, match="already in the inventory"):
        ai_inventory.with_system(EXAMPLE, changed, organization="ck-global", new=True)
    with pytest.raises(LookupError, match="no AI system nope"):
        ai_inventory.with_system(EXAMPLE, changed | {"id": "nope"}, organization="ck-global", new=False)


def test_ai10_conflict_and_two_saves_in_one_second(clocked: Registry) -> None:
    first, _ = ai_inventory.save(
        clocked, ai_inventory.with_system(None, NEW_SYSTEM, organization="di", new=True), by=ADMIN, base="", what="a"
    )
    second, _ = ai_inventory.save(clocked, first, by=ADMIN, base=first["updated_at"], what="b")

    assert second["updated_at"] == "2026-12-19T12:00:01Z"
    with pytest.raises(ai_inventory.Conflict, match="reload"):
        ai_inventory.save(clocked, first, by=ADMIN, base=first["updated_at"], what="c")
    with pytest.raises(ai_inventory.Conflict):
        ai_inventory.save(clocked, first, by=ADMIN, base="", what="d")
    assert [e["what"] for e in ai_inventory.history(clocked)] == ["b", "a"]


def test_ai11_invalid_inventory_bad_file_and_unknown_service_leave_the_file(clocked: Registry) -> None:
    in_use = NEW_SYSTEM | {"status": "production"}  # w użyciu bez klasy ryzyka: schemat odrzuca
    with pytest.raises(ai_inventory.InvalidInventory):
        ai_inventory.save(
            clocked, ai_inventory.with_system(None, in_use, organization="di", new=True), by=ADMIN, base="", what="x"
        )
    assert not (clocked.root / ai_inventory.INVENTORY_FILE).exists()

    write(clocked, service_catalog.CATALOG_FILE, CATALOG)
    elsewhere = NEW_SYSTEM | {"runs_in": {"services": ["no-such-service"]}}
    with pytest.raises(ai_inventory.InvalidInventory, match="no-such-service"):
        ai_inventory.save(
            clocked,
            ai_inventory.with_system(None, elsewhere, organization=CATALOG["organization"], new=True),
            by=ADMIN,
            base="",
            what="x",
        )

    write(clocked, ai_inventory.INVENTORY_FILE, "systems: [")
    with pytest.raises(ai_inventory.InvalidInventory, match="YAML"):
        ai_inventory.save(clocked, EXAMPLE, by=ADMIN, base="", what="x")
    assert (clocked.root / ai_inventory.INVENTORY_FILE).read_text(encoding="utf-8") == "systems: ["
    assert ai_inventory.history(clocked) == []


def test_ai12_file_outside_the_registry_is_read_only(
    clocked: Registry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(ai_inventory.ENV_PATH, str(tmp_path / "elsewhere.yaml"))

    assert ai_inventory.editable(clocked) is False
    with pytest.raises(ai_inventory.NotEditable, match="PDI_AI_INVENTORY"):
        ai_inventory.save(clocked, EXAMPLE, by=ADMIN, base="", what="x")


def test_ai13_changing_the_risk_class_needs_a_basis_and_dates_the_assessment() -> None:
    today = date(2026, 12, 19)
    old = EXAMPLE["systems"][0]  # minimal, oceniony 2026-12-10
    limited = copy.deepcopy(old)
    limited["risk"]["class"] = "limited"

    assert ai_inventory.check_change(old, limited, today)["risk"]["assessed_at"] == "2026-12-19"
    own_date = copy.deepcopy(limited)
    own_date["risk"]["assessed_at"] = "2026-12-18"
    assert ai_inventory.check_change(old, own_date, today)["risk"]["assessed_at"] == "2026-12-18"
    no_basis = copy.deepcopy(limited)
    del no_basis["risk"]["basis"]
    with pytest.raises(ai_inventory.InvalidInventory, match="risk.basis"):
        ai_inventory.check_change(old, no_basis, today)
    # Ta sama klasa: bez wymagań; nowy wpis bez klasy też; powrót do „unclassified” nie wymaga uzasadnienia.
    assert ai_inventory.check_change(old, copy.deepcopy(old), today) == old
    assert ai_inventory.check_change(None, NEW_SYSTEM, today) == NEW_SYSTEM
    back = copy.deepcopy(old)
    back["risk"] = {"class": "unclassified"}
    assert ai_inventory.check_change(old, back, today)["risk"] == {"class": "unclassified"}
    with pytest.raises(ai_inventory.InvalidInventory, match="risk.basis"):
        ai_inventory.check_change(None, NEW_SYSTEM | {"risk": {"class": "minimal"}}, today)


def test_ai14_a_registry_repository_gets_a_commit(clocked: Registry) -> None:
    import subprocess

    clocked.root.mkdir(parents=True)
    git = ["git", "-C", str(clocked.root)]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "config", "user.email", "t@example.invalid"], check=True)
    subprocess.run([*git, "config", "user.name", "T"], check=True)

    _, warning = ai_inventory.save(
        clocked, ai_inventory.with_system(None, NEW_SYSTEM, organization="di", new=True), by=ADMIN, base="", what="a"
    )

    assert warning is None
    log = subprocess.run([*git, "log", "--format=%s", "--name-only"], check=True, capture_output=True, text=True)
    assert "inwentarz AI: a" in log.stdout and ai_inventory.INVENTORY_FILE in log.stdout
    assert ai_inventory.HISTORY_FILE in log.stdout
