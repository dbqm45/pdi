"""Inwentarz systemów AI (AN15, kontrakt 0.39.0): plik organizacji, schemat, odwołania do katalogu usług, polecenie."""

from __future__ import annotations

import copy
import json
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
