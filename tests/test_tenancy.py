"""Organizacje i ich rejestry (docs/plan-wielodostepnosc.md, krok 2): jedno miejsce, które wie, co do kogo należy."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from pdi import ai_inventory, incidents, operating_model, service_catalog, tenancy
from pdi.registry import InvalidDecision, Registry

SRC = Path(tenancy.__file__).parent
# Połączenia i ustawienia, które należą do organizacji, a nie do procesu.
OWNED = {
    "PDI_REGISTRY_PATH": "",
    "PDI_REGISTRIES_PATH": "",
    "PDI_SUITE_ORGANIZATION": "acme",
    "PDI_OPERATING_MODEL": "/etc/acme/model.yaml",
    "PDI_SERVICE_CATALOG": "/etc/acme/catalog.yaml",
    "PDI_AI_INVENTORY": "/etc/acme/inventory.yaml",
    "PDI_DECIDED_BY": "Ada z acme",
    "PDI_DISPATCH_REPO": "acme/product",
    "PDI_GITHUB_TOKEN": "gh-acme",
    "PDI_CI_FOR_SDLC_URL": "https://definition.acme.example",
    "PDI_CI_FOR_SDLC_SIGNING_SECRET": "definition-acme",
    "PDI_NOTIFY_URL": "https://notify.acme.example",
    "PDI_NOTIFY_SIGNING_SECRET": "notify-acme",
    "PDI_SHIPSCOPE_URL": "https://shipscope.acme.example",
    "PDI_SHIPSCOPE_TOKEN": "shps-acme",
    "PDI_CHANNELS_URL": "https://channels.acme.example",
    "PDI_CHANNELS_SIGNING_SECRET": "channels-acme",
    "PDI_SPRINTDECK_URL": "https://sprintdeck.acme.example",
    "PDI_SPRINTDECK_SECRET": "sprintdeck-acme",
}


@pytest.fixture
def two(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Instalacja acme (domyślna) z kompletem połączeń i katalogiem na rejestry innych firm; zwraca ten katalog."""
    for name, value in OWNED.items():
        monkeypatch.setenv(name, value)
    registries = tmp_path / "registries"
    registries.mkdir()
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path / "registry"))
    monkeypatch.setenv("PDI_REGISTRIES_PATH", str(registries))
    return registries


def test_te01_without_registries_path_only_the_default_registry_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path))
    monkeypatch.delenv("PDI_REGISTRIES_PATH", raising=False)
    monkeypatch.delenv("PDI_SUITE_ORGANIZATION", raising=False)

    found = tenancy.Tenants.from_env()

    assert (found.default.root, found.default.organization, found.default.is_default) == (tmp_path, None, True)
    assert found.existing() == [found.default]
    with pytest.raises(tenancy.UnknownOrganization):
        found.of("globex")


def test_te02_the_default_organization_keeps_its_registry_and_others_get_their_own(two: Path) -> None:
    (two / "globex").mkdir()

    found = tenancy.Tenants.from_env()

    assert found.of("acme") is found.default
    assert found.default.root == two.parent / "registry"
    globex = found.of("globex")
    assert (globex.root, globex.organization, globex.is_default) == (two / "globex", "globex", False)
    assert [r.organization for r in found.existing()] == ["acme", "globex"]


@pytest.mark.parametrize("alias", ["", ".", "..", "../registry", "a/b", "/etc", "Globex", "-x", "globex\n", "a" * 64])
def test_te03_an_alias_never_leaves_the_directory(two: Path, alias: str) -> None:
    with pytest.raises(tenancy.UnknownOrganization):
        tenancy.Tenants.from_env().of(alias)


def test_te04_a_missing_registry_is_unknown_and_reading_creates_nothing(two: Path) -> None:
    with pytest.raises(tenancy.UnknownOrganization) as refused:
        tenancy.Tenants.from_env().of("globex")

    assert "globex" not in str(refused.value)
    assert list(two.iterdir()) == []


def test_te05_a_link_or_a_file_is_not_a_registry(two: Path) -> None:
    (two / "globex").symlink_to(two.parent, target_is_directory=True)
    (two / "initech").write_text("x", encoding="utf-8")
    (two / "lost+found").mkdir()

    found = tenancy.Tenants.from_env()

    assert [r.organization for r in found.existing()] == ["acme"]
    for alias in ("globex", "initech"):
        with pytest.raises(tenancy.UnknownOrganization):
            found.of(alias)


def test_te06_a_second_registry_of_the_default_organization_stops_the_start(two: Path) -> None:
    (two / "acme").mkdir()

    with pytest.raises(tenancy.TenancyError, match="acme"):
        tenancy.Tenants.from_env()


@pytest.mark.parametrize("path", [".", "globex", ".."])
def test_te07_the_default_registry_and_the_others_do_not_overlap(
    two: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(two / path))

    with pytest.raises(tenancy.TenancyError, match="PDI_REGISTRIES_PATH"):
        tenancy.Tenants.from_env()


@pytest.mark.parametrize("alias", ["", "Acme Corp"])
def test_te08_other_registries_need_the_alias_of_the_default_organization(
    two: Path, monkeypatch: pytest.MonkeyPatch, alias: str
) -> None:
    monkeypatch.setenv("PDI_SUITE_ORGANIZATION", alias)

    with pytest.raises(tenancy.TenancyError, match="PDI_SUITE_ORGANIZATION"):
        tenancy.Tenants.from_env()


def test_te09_the_default_organization_uses_the_connections_of_the_installation(two: Path) -> None:
    links = tenancy.connections(tenancy.default())

    assert (links.dispatch.repo, links.dispatch.token) == ("acme/product", "gh-acme")
    assert (links.notify.url, links.notify.secret) == ("https://definition.acme.example", "definition-acme")
    assert (links.reporters.url, links.reporters.secret) == ("https://notify.acme.example", "notify-acme")
    assert (links.shipscope.url, links.shipscope.token) == ("https://shipscope.acme.example", "shps-acme")
    assert (links.channels.secret, links.channels.organization) == ("channels-acme", "acme")
    assert (links.sprintdeck.secret, links.sprintdeck.organization) == ("sprintdeck-acme", "acme")


def test_te10_another_organization_never_inherits_a_connection(two: Path) -> None:
    (two / "globex").mkdir()
    links = tenancy.connections(tenancy.Tenants.from_env().of("globex"))

    every = [links.dispatch, links.notify, links.reporters, links.shipscope, links.channels, links.sprintdeck]
    values = [v for config in every for v in vars(config).values()]

    assert not [v for v in values if isinstance(v, str) and "acme" in v]
    assert not links.dispatch.connected
    assert (links.channels.organization, links.sprintdeck.organization) == ("globex", "globex")


def test_te11_a_wrong_setting_fails_where_it_is_used_not_everywhere(two: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PDI_SPRINTDECK_URL", "ftp://sprintdeck")
    links = tenancy.connections(tenancy.default())

    assert links.shipscope.url == "https://shipscope.acme.example"
    with pytest.raises(ValueError, match="PDI_SPRINTDECK_URL"):
        _ = links.sprintdeck


def test_te12_files_outside_the_registry_belong_to_the_default_organization(two: Path) -> None:
    (two / "globex").mkdir()
    acme, globex = tenancy.default(), tenancy.Tenants.from_env().of("globex")

    assert str(operating_model.model_path(acme)) == "/etc/acme/model.yaml"
    assert str(service_catalog.catalog_path(acme)) == "/etc/acme/catalog.yaml"
    assert str(ai_inventory.inventory_path(acme)) == "/etc/acme/inventory.yaml"
    assert not operating_model.editable(acme) and not ai_inventory.editable(acme)
    assert operating_model.model_path(globex) == globex.root / operating_model.MODEL_FILE
    assert service_catalog.catalog_path(globex) == globex.root / service_catalog.CATALOG_FILE
    assert ai_inventory.inventory_path(globex) == globex.root / ai_inventory.INVENTORY_FILE
    assert operating_model.editable(globex) and ai_inventory.editable(globex)


def test_te13_organization_and_default_decider_come_from_the_registry(two: Path, make_draft) -> None:  # type: ignore[no-untyped-def]
    (two / "globex").mkdir()
    globex = tenancy.Tenants.from_env().of("globex")
    unsigned = make_draft()
    del unsigned["decided_by"]

    assert incidents.organization(tenancy.default()) == "acme"
    assert incidents.organization(globex) == "globex"
    with pytest.raises(InvalidDecision, match="decided_by"):
        globex.record(unsigned)
    assert tenancy.default().record(unsigned)["decided_by"] == "Ada z acme"


def test_te14_a_registry_of_another_organization_needs_its_alias(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="organiz"):
        Registry(tmp_path, is_default=False)


def _owned_reads(path: Path) -> list[str]:
    """Miejsca, w których plik sam bierze ustawienia organizacji: `Config.from_env()` albo zmienna z OWNED."""
    configs = {"Registry", "DispatchConfig", "NotifyConfig", "ReporterNotifyConfig", "ShipScopeConfig"}
    configs |= {"ChannelsConfig", "SprintdeckConfig", "ConnectionsConfig"}
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Attribute) and node.attr == "from_env":
            owner = node.value.attr if isinstance(node.value, ast.Attribute) else getattr(node.value, "id", "")
            if owner in configs:
                found.append(f"{path.name}:{node.lineno} {owner}.from_env")
        key = None
        if isinstance(node, ast.Call) and ast.unparse(node.func) in ("os.environ.get", "os.getenv") and node.args:
            key = node.args[0]
        if isinstance(node, ast.Subscript) and ast.unparse(node.value) == "os.environ":
            key = node.slice
        if key is not None and (ast.unparse(key).strip("'\"") in OWNED or ast.unparse(key).endswith("ENV_PATH")):
            found.append(f"{path.name}:{node.lineno} {ast.unparse(key)}")
    return found


def test_te15_only_tenancy_reads_what_belongs_to_an_organization() -> None:
    # Definicje `from_env` czytają swoje zmienne; `registry.py` i `tenancy.py` decydują, czyje to ustawienia.
    definitions = {"tenancy.py", "registry.py", "dispatch.py", "notify.py", "impact.py", "waiting.py"}
    # „Kto” przy lokalnym stdio i konsoli z tokenem: zawsze organizacja domyślna.
    local = {("mcp_server.py", "'PDI_DECIDED_BY'"), ("console.py", "'PDI_DECIDED_BY'")}
    reads = [r for f in sorted(SRC.glob("*.py")) if f.name not in definitions for r in _owned_reads(f)]

    assert [r for r in reads if (r.split(":")[0], r.split(" ")[1]) not in local] == []
    # W plikach z definicjami też nikt nie woła cudzego `from_env` (poza `tenancy.py`).
    calls = [r for name in sorted(definitions - {"tenancy.py"}) for r in _owned_reads(SRC / name)]
    assert [r for r in calls if r.endswith(".from_env")] == []
