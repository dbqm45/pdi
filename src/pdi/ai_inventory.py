"""Inwentarz systemów AI organizacji (AN15, kontrakt 0.39.0; plan budowy suity §3c).

Plik `ai-inventory.yaml` w katalogu rejestru (obok `service-catalog.yaml`) albo pod ścieżką z `PDI_AI_INVENTORY`:
lista wpisów `ai-system` w kształcie `contract/ai-inventory.schema.json` (YAML albo JSON). Schemat pilnuje, że system
w pilotażu albo na produkcji ma klasę ryzyka według Aktu o AI i nie jest zakazany. pdi sprawdza poza nim te same
reguły odwołań co `inventory_problems` w `tools/check_contract.py` di-contract: identyfikatory unikalne, a usługi
z `runs_in.services` tylko z katalogu usług organizacji, gdy katalog jest (`pdi.service_catalog`), i ta sama
organizacja co w katalogu.

DI Decision trzyma inwentarz, dopóki nie powstanie DI AI Registry (R1 planu programu), który go przejmie; dziennik
działań agentów, który na niego wskazuje (`ai_system`), jest w `pdi.agent_audit`.

Zmiana z konsoli (decyzja DO4, docs/plan-an15-edycja-inwentarza.md): tylko admin organizacji, wpis po wpisie
(`with_system`, reguły ponad schematem w `check_change`), zapis przez `save` jak w operating modelu — sprawdzony
całością, z konfliktem przez `updated_at`, historią w `ai-inventory-history.jsonl` i commitem rejestru. Plik spod
`PDI_AI_INVENTORY` konsola tylko czyta. Wpisów się nie usuwa (etap `retired`), a identyfikator po dodaniu jest stały,
bo wskazuje go dziennik agentów.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, TypeAlias

import yaml

from pdi import contract, service_catalog
from pdi.registry import Registry

INVENTORY_FILE = "ai-inventory.yaml"
HISTORY_FILE = "ai-inventory-history.jsonl"
HISTORY_SHOWN = 20
ENV_PATH = "PDI_AI_INVENTORY"

Inventory: TypeAlias = dict[str, Any]


class InvalidInventory(ValueError):
    """Inwentarz AI niezgodny z kontraktem albo z regułami odwołań."""


class Conflict(RuntimeError):
    """Inwentarz zmienił się od chwili, gdy admin otworzył formularz; trzeba przeładować stronę."""


class NotEditable(RuntimeError):
    """Inwentarza nie zmienia się w konsoli: leży poza rejestrem (`PDI_AI_INVENTORY`)."""


def inventory_path(registry: Registry) -> Path:
    """`PDI_AI_INVENTORY`, gdy ustawiona, inaczej `ai-inventory.yaml` w katalogu rejestru."""
    custom = registry.own_setting(ENV_PATH)
    return Path(custom) if custom else registry.root / INVENTORY_FILE


def _plain(value: Any) -> Any:
    """YAML zamienia niecytowane daty na obiekty; kontrakt chce tekstu: `RRRR-MM-DDTGG:MM:SSZ` albo `RRRR-MM-DD`."""
    if isinstance(value, datetime):
        at = value if value.tzinfo else value.replace(tzinfo=UTC)
        return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def reference_problems(inventory: Inventory, catalog: dict[str, Any] | None) -> list[str]:
    """Reguły poza schematem: identyfikatory unikalne; z katalogiem usług — tylko jego usługi i ta sama organizacja."""
    systems = [s for s in inventory.get("systems", []) if isinstance(s, dict)]
    ids = [s.get("id") for s in systems]
    out = [f"system „{i}” jest w inwentarzu więcej niż raz" for i in sorted({str(i) for i in ids if ids.count(i) > 1})]
    if catalog is None:
        return out
    if catalog.get("organization") != inventory.get("organization"):
        out.append(
            f"inwentarz jest organizacji „{inventory.get('organization')}”, a katalog usług "
            f"„{catalog.get('organization')}”"
        )
    services = {s["name"] for s in catalog.get("services", [])}
    for system in systems:
        for name in system.get("runs_in", {}).get("services", []):
            if name not in services:
                out.append(f"system „{system.get('id')}” działa w usłudze „{name}”, której nie ma w katalogu usług")
    return out


def problems(data: Any, catalog: dict[str, Any] | None = None) -> list[str]:
    """Wszystko, co jest nie tak z inwentarzem: najpierw schemat, potem odwołania (pusta lista = poprawny)."""
    if not isinstance(data, dict):
        return ["(obiekt): oczekiwany obiekt z organization, updated_at i systems"]
    return contract.errors("ai_inventory", data) or reference_problems(data, catalog)


def load(registry: Registry) -> Inventory | None:
    """Inwentarz organizacji; None, gdy pliku nie ma. Zły plik albo zły katalog usług to `InvalidInventory`."""
    path = inventory_path(registry)
    if not path.is_file():
        return None
    try:
        data = _plain(yaml.safe_load(path.read_text(encoding="utf-8")))
    except yaml.YAMLError as e:
        raise InvalidInventory(f"{path.name}: to nie jest poprawny YAML ani JSON ({e.__class__.__name__}).") from e
    try:
        catalog = service_catalog.load(registry)
    except service_catalog.InvalidCatalog as e:
        raise InvalidInventory(f"{path.name}: nie da się sprawdzić usług, bo katalog usług jest zły ({e}).") from e
    found = problems(data, catalog)
    if found:
        raise InvalidInventory(f"{path.name} niezgodny z kontraktem: " + "; ".join(found))
    inventory: Inventory = data
    return inventory


def system_ids(registry: Registry) -> set[str] | None:
    """Identyfikatory systemów z inwentarza; None bez inwentarza albo przy złym (dziennik i tak przyjmuje wpis)."""
    try:
        inventory = load(registry)
    except InvalidInventory:
        return None
    return None if inventory is None else {s["id"] for s in inventory["systems"]}


def summary(inventory: Inventory) -> dict[str, Any]:
    """Liczby do linii `inventory check`: systemy według etapu i klasy ryzyka, ile bez klasy."""
    by_status: dict[str, int] = {}
    by_class: dict[str, int] = {}
    for system in inventory["systems"]:
        by_status[system["status"]] = by_status.get(system["status"], 0) + 1
        by_class[system["risk"]["class"]] = by_class.get(system["risk"]["class"], 0) + 1
    return {"systems": len(inventory["systems"]), "by_status": by_status, "by_class": by_class}


def editable(registry: Registry) -> bool:
    """Konsola zmienia tylko plik w rejestrze; plik spod `PDI_AI_INVENTORY` zmienia ten, kto nim zarządza."""
    return not registry.own_setting(ENV_PATH)


def check_change(old: dict[str, Any] | None, new: dict[str, Any], today: date) -> dict[str, Any]:
    """Reguły formularza ponad schematem; zwraca wpis do zapisu (kopię).

    Zmiana klasy ryzyka (także pierwsza klasa inna niż `unclassified`) wymaga uzasadnienia `risk.basis`; data oceny
    `risk.assessed_at` ustawia się wtedy na dziś, gdy jej nie podano albo została z poprzedniej oceny.

    Raises:
        InvalidInventory: zmiana klasy bez uzasadnienia.
    """
    out: dict[str, Any] = json.loads(json.dumps(new))
    risk = out.get("risk")
    if not isinstance(risk, dict):
        return out
    before = (old or {}).get("risk") or {}
    was = before.get("class", "unclassified")
    now = risk.get("class")
    if now == was:
        return out
    if now != "unclassified" and not str(risk.get("basis") or "").strip():
        raise InvalidInventory(f"risk.basis: say why the risk class is {now}")
    if now != "unclassified" and risk.get("assessed_at") in (None, "", before.get("assessed_at")):
        risk["assessed_at"] = today.isoformat()
    return out


def with_system(inventory: Inventory | None, system: dict[str, Any], *, organization: str, new: bool) -> Inventory:
    """Nowy inwentarz z dodanym (`new`) albo zamienionym wpisem; kolejność wpisów zostaje, nowy idzie na koniec.

    Bez pliku powstaje inwentarz organizacji `organization`. Wynik sprawdza dopiero `save()`.

    Raises:
        InvalidInventory: dodanie identyfikatora, który już jest.
        LookupError: zmiana wpisu, którego nie ma.
    """
    out: Inventory = json.loads(json.dumps(inventory or {"organization": organization, "systems": []}))
    out.pop("updated_at", None)
    systems = [s for s in out.get("systems", []) if isinstance(s, dict)]
    ids = [s.get("id") for s in systems]
    sid = system.get("id")
    entry = json.loads(json.dumps(system))
    if new:
        if sid in ids:
            raise InvalidInventory(f"id: an AI system {sid} is already in the inventory")
        systems.append(entry)
    else:
        if sid not in ids:
            raise LookupError(f"no AI system {sid} in the inventory")
        systems[ids.index(sid)] = entry
    out["systems"] = systems
    return out


_save_lock = threading.Lock()
_ONE_SECOND = timedelta(seconds=1)


def _iso(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def save(
    registry: Registry, inventory: Inventory, *, by: dict[str, str], base: str | None, what: str
) -> tuple[Inventory, str | None]:
    """Zapis inwentarza z konsoli: sprawdzony jak `inventory check` (schemat i katalog usług), z nowym `updated_at`,
    wpisem w historii (kto, kiedy, co, plik przed i po) i commitem rejestru. `base` to `updated_at` pliku, który admin
    widział (pusty, gdy pliku nie było). Zwraca zapisany inwentarz i ostrzeżenie, gdy commit git się nie udał.

    Raises:
        NotEditable: plik spod `PDI_AI_INVENTORY`.
        Conflict: ktoś zmienił plik w międzyczasie.
        InvalidInventory: obecny albo nowy inwentarz jest zły (plik zostaje bez zmian).
    """
    if not editable(registry):
        raise NotEditable(f"the AI inventory comes from {ENV_PATH}; change it where it is managed")
    path = inventory_path(registry)
    with _save_lock:
        before = load(registry)  # zły plik poprawia się ręcznie (`inventory check` mówi co); konsola go nie nadpisuje
        old_text = path.read_text(encoding="utf-8") if path.is_file() else None
        current = (before or {}).get("updated_at")
        if (base or None) != current:
            raise Conflict("the AI inventory changed since you opened the page; reload it")
        stamp = _iso(registry.now())
        if current is not None and stamp <= current:  # dwie zmiany w jednej sekundzie muszą się różnić
            stamp = _iso(datetime.strptime(current, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC) + _ONE_SECOND)
        new: Inventory = {
            "organization": inventory.get("organization"),
            "updated_at": stamp,
            **{k: v for k, v in inventory.items() if k not in ("organization", "updated_at")},
        }
        try:
            catalog = service_catalog.load(registry)
        except service_catalog.InvalidCatalog as e:
            raise InvalidInventory(f"the service catalog is invalid, so services cannot be checked ({e})") from e
        found = problems(new, catalog)
        if found:
            raise InvalidInventory("; ".join(found))
        text = yaml.safe_dump(new, allow_unicode=True, sort_keys=False)
        _write_text(path, text)
        entry = {"at": stamp, "by": {"sub": by["sub"], "name": by["name"]}, "what": what,
                 "before": old_text, "after": text}  # fmt: skip
        history_path = registry.root / HISTORY_FILE
        with history_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        failure = registry.commit([path, history_path], f"inwentarz AI: {what[:60]}")
    return new, (f"Saved, but the git commit failed: {failure}" if failure else None)


def history(registry: Registry, limit: int = HISTORY_SHOWN) -> list[dict[str, Any]]:
    """Ostatnie zmiany inwentarza z konsoli, najnowsze pierwsze."""
    path = registry.root / HISTORY_FILE
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, dict):
            out.append(entry)
    return out[::-1][:limit]


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
