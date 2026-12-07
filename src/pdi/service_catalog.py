"""Katalog usług i właścicieli organizacji (AN4, kontrakt 0.33.0; plan budowy suity §3c).

Plik `service-catalog.yaml` w katalogu rejestru (obok `autonomy.yaml`) albo pod ścieżką z `PDI_SERVICE_CATALOG`:
usługa → właściciel i zastępca → zależności → repozytoria, w kształcie `contract/service-catalog.schema.json`
(YAML albo JSON). pdi sprawdza go schematem i regułami odwołań, których schemat nie wyraża (te same co
`catalog_reference_problems` w `tools/check_contract.py` di-contract): nazwy unikalne, zależność tylko do usługi
z katalogu i nigdy do siebie.

Właściciel jest informacją przy bramce, nie uprawnieniem; zatwierdzać może tylko tam, gdzie operating model daje typowi
`service_owner: may` (N1, `pdi.operating_model`).
pdi zna repozytoria zmiany tylko z przebiegów tf (`run.started` niesie `change` i `repo`), więc usługi zmiany to
usługi z tymi repozytoriami; `path` usługi nie zawęża wyniku, bo pdi nie zna zmienionych plików — przy kilku
usługach w jednym repozytorium pokazuje wszystkie.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeAlias

import yaml

from pdi import contract
from pdi.registry import Registry
from pdi.runs import RunStore

CATALOG_FILE = "service-catalog.yaml"
ENV_PATH = "PDI_SERVICE_CATALOG"
NOTE = "Właściciel z katalogu usług (AN4) — informacja, nie uprawnienie, chyba że operating model daje `may` (N1)."

Catalog: TypeAlias = dict[str, Any]


class InvalidCatalog(ValueError):
    """Katalog usług niezgodny z kontraktem albo z regułami odwołań."""


def catalog_path(registry: Registry) -> Path:
    """`PDI_SERVICE_CATALOG`, gdy ustawiona, inaczej `service-catalog.yaml` w katalogu rejestru."""
    custom = os.environ.get(ENV_PATH, "").strip()
    return Path(custom) if custom else registry.root / CATALOG_FILE


def _plain(value: Any) -> Any:
    """YAML zamienia niecytowaną datę na `datetime`; kontrakt chce tekstu `YYYY-MM-DDThh:mm:ssZ`."""
    if isinstance(value, datetime):
        at = value if value.tzinfo else value.replace(tzinfo=UTC)
        return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def reference_problems(catalog: Catalog) -> list[str]:
    """Reguły odwołań poza schematem: nazwy unikalne, `depends_on` tylko do usług z katalogu i nigdy do siebie."""
    services = [s for s in catalog.get("services", []) if isinstance(s, dict)]
    names = [s.get("name") for s in services]
    twice = sorted({str(n) for n in names if names.count(n) > 1})
    out = [f"usługa „{n}” jest w katalogu więcej niż raz" for n in twice]
    known = set(names)
    for service in services:
        for dep in service.get("depends_on", []):
            if dep == service.get("name"):
                out.append(f"usługa „{dep}” zależy od siebie")
            elif dep not in known:
                out.append(f"usługa „{service.get('name')}” zależy od „{dep}”, której nie ma w katalogu")
    return out


def problems(data: Any) -> list[str]:
    """Wszystko, co jest nie tak z katalogiem: najpierw schemat, potem odwołania (pusta lista = poprawny)."""
    if not isinstance(data, dict):
        return ["(obiekt): oczekiwany obiekt z organization, updated_at i services"]
    return contract.errors("service_catalog", data) or reference_problems(data)


def load(registry: Registry) -> Catalog | None:
    """Katalog organizacji; None, gdy pliku nie ma. Zły plik to `InvalidCatalog` ze wszystkimi problemami."""
    path = catalog_path(registry)
    if not path.is_file():
        return None
    try:
        data = _plain(yaml.safe_load(path.read_text(encoding="utf-8")))
    except yaml.YAMLError as e:
        raise InvalidCatalog(f"{path.name}: to nie jest poprawny YAML ani JSON ({e.__class__.__name__}).") from e
    found = problems(data)
    if found:
        raise InvalidCatalog(f"{path.name} niezgodny z kontraktem: " + "; ".join(found))
    catalog: Catalog = data
    return catalog


def change_repos(registry: Registry, change: str) -> list[str]:
    """Repozytoria zmiany z przebiegów tf (`run.started`), bez powtórzeń, w kolejności nazw."""
    return sorted({str(r["repo"]) for r in RunStore(registry).list() if r.get("change") == change and r.get("repo")})


def _owner_row(service: dict[str, Any]) -> dict[str, Any]:
    row: dict[str, Any] = {"service": service["name"], "owner": dict(service["owner"])}
    for key in ("title", "team", "status"):
        if service.get(key):
            row[key] = service[key]
    if service.get("deputy"):
        row["deputy"] = dict(service["deputy"])
    return row


def owners_for_repos(catalog: Catalog, repos: list[str]) -> list[dict[str, Any]]:
    """Usługi z tymi repozytoriami (wielkość liter w `owner/name` bez znaczenia, jak w GitHubie), w kolejności
    katalogu: `service`, `owner`, opcjonalnie `deputy`, `title`, `team`, `status`."""
    wanted = {r.lower() for r in repos}
    return [
        _owner_row(s) for s in catalog["services"] if any(str(r["repo"]).lower() in wanted for r in s.get("repos", []))
    ]


def owners_of_change(registry: Registry, change: str) -> dict[str, Any]:
    """Właściciele zmiany: `{repos, services, note}` albo `{repos, services: [], missing}` z powodem, gdy nie da
    się ich wskazać (brak katalogu, zły katalog, brak przebiegów z repozytorium, repozytorium spoza katalogu)."""
    repos = change_repos(registry, change)
    out: dict[str, Any] = {"repos": repos, "services": []}
    try:
        catalog = load(registry)
    except InvalidCatalog:
        return {**out, "missing": "katalog usług jest niepoprawny (pdi-records catalog check)"}
    if catalog is None:
        return {**out, "missing": "organizacja nie ma katalogu usług"}
    if not repos:
        return {**out, "missing": "pdi nie zna repozytorium zmiany (żaden przebieg tf go nie zgłosił)"}
    out["services"] = owners_for_repos(catalog, repos)
    if not out["services"]:
        return {**out, "missing": "repozytorium zmiany nie należy do żadnej usługi z katalogu"}
    return {**out, "note": NOTE}


def person_text(person: dict[str, Any]) -> str:
    return str(person.get("name", "")).strip() or "?"


def owner_line(row: dict[str, Any]) -> str:
    """`charging-app: Anna (zastępca: Marek)` — jedna usługa w tekście."""
    deputy = f" (zastępca: {person_text(row['deputy'])})" if row.get("deputy") else ""
    status = " [wycofywana]" if row.get("status") == "deprecated" else ""
    return f"{row['service']}{status}: {person_text(row['owner'])}{deputy}"
