"""Dziennik działań agentów (AN15, kontrakt 0.39.0; plan budowy suity §3c, T7 planu programu).

Wpis `agent-audit-event` (`contract/agent-audit-event.schema.json`) to jedno działanie agenta: kto, czyj, jakim
modelem i narzędziem, co zmienił, kto zatwierdził. Fabryka (tf) wysyła paczkę wpisów na `POST /audit/tf` odbiornika
(podpis sekretem tf jak przy zdarzeniach, `pdi.receiver`), a eksport z pliku wczytuje `pdi-records audit import`.

Wpisy leżą w katalogu rejestru w `agent-audit/RRRR-MM.jsonl` (miesiąc z pola `at`), dopisywane na końcu i nigdy
nieprzepisywane, jak przebiegi w `agent-runs/` bez commitu git. Znany już `id` jest pomijany, więc ponowne wysłanie
tej samej paczki niczego nie dubluje. Wpis niezgodny ze schematem albo innej organizacji niż `PDI_SUITE_ORGANIZATION`
jest odrzucany z powodem, w którym nie ma wartości z wpisu. Wpis wskazujący system spoza inwentarza AI
(`pdi.ai_inventory`) jest przyjmowany — dziennik zapisuje, co się stało — i liczony jako `unknown_ai_system`.

DI AI Registry przejmie dziennik, gdy powstanie (R3); do tego czasu pliki są eksportem gotowym do przeniesienia.
"""

from __future__ import annotations

import fcntl
import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from pdi import ai_inventory, contract
from pdi.registry import Registry

AUDIT_DIR = "agent-audit"
LOCK_FILE = ".lock"
MAX_BATCH = 200
SHOW_LIMIT = 200


class BadBatch(ValueError):
    """Paczka wpisów, której nie da się przyjąć w całości (zły kształt, za duża)."""


def audit_dir(registry: Registry) -> Path:
    return registry.root / AUDIT_DIR


def _month_file(registry: Registry, record: dict[str, Any]) -> Path:
    return audit_dir(registry) / f"{record['at'][:7]}.jsonl"


def _ids_in(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    out = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.add(str(json.loads(line)["id"]))
        except (ValueError, KeyError, TypeError):
            continue  # uszkodzony wiersz nie blokuje przyjmowania nowych
    return out


def refusal(record: Any, organization: str | None) -> str | None:
    """Powód odrzucenia wpisu bez wartości z niego (pusta wartość = wpis do przyjęcia)."""
    if not isinstance(record, dict):
        return "(obiekt): wpis musi być obiektem JSON"
    broken = contract.rules_broken("agent_audit_event", record)
    if broken:
        return "; ".join(broken[:5])
    if organization and record["organization"] != organization:
        return "organization: ta instalacja DI Decision obsługuje inną organizację"
    return None


def record_batch(registry: Registry, records: Any, *, organization: str | None) -> dict[str, Any]:
    """Zapisuje paczkę: `accepted`, `duplicates`, `unknown_ai_system` i `refused` (`index`, `reason`).

    Każdy wpis jest oceniany osobno: zły wpis nie zatrzymuje pozostałych, a nadawca wie, których nie ponawiać.
    """
    if not isinstance(records, list):
        raise BadBatch("records: oczekiwana lista wpisów")
    if len(records) > MAX_BATCH:
        raise BadBatch(f"records: najwyżej {MAX_BATCH} wpisów w paczce")
    known_systems = ai_inventory.system_ids(registry)
    accepted = duplicates = unknown = 0
    refused: list[dict[str, Any]] = []
    folder = audit_dir(registry)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / LOCK_FILE).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        seen: dict[Path, set[str]] = {}
        for index, record in enumerate(records):
            reason = refusal(record, organization)
            if reason:
                refused.append({"index": index, "reason": reason})
                continue
            path = _month_file(registry, record)
            ids = seen.setdefault(path, _ids_in(path))
            if record["id"] in ids:
                duplicates += 1
                continue
            with path.open("a", encoding="utf-8") as out:
                out.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
            ids.add(record["id"])
            accepted += 1
            if record.get("ai_system") and known_systems is not None and record["ai_system"] not in known_systems:
                unknown += 1
    return {"accepted": accepted, "duplicates": duplicates, "unknown_ai_system": unknown, "refused": refused}


def read_lines(text: str) -> list[Any]:
    """Wiersze eksportu JSON Lines jako lista; pusty wiersz pomija, zły wiersz zostaje tekstem (odrzuci go schemat)."""
    out: list[Any] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except ValueError:
            out.append(None)
    return out


def records(registry: Registry) -> Iterator[dict[str, Any]]:
    """Wszystkie wpisy dziennika, od najstarszego miesiąca; uszkodzony wiersz pomija."""
    folder = audit_dir(registry)
    if not folder.is_dir():
        return
    for path in sorted(folder.glob("[0-9][0-9][0-9][0-9]-[0-9][0-9].jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict):
                yield record


def show(
    registry: Registry,
    *,
    agent: str | None = None,
    change: str | None = None,
    month: str | None = None,
    limit: int = SHOW_LIMIT,
) -> list[dict[str, Any]]:
    """Najnowsze wpisy (od najnowszego), zawężone do agenta (nazwa albo `sub`), zmiany albo miesiąca `RRRR-MM`."""
    found = [
        r
        for r in records(registry)
        if (agent is None or agent in (r["agent"].get("name"), r["agent"].get("id")))
        and (change is None or r.get("change") == change)
        and (month is None or str(r.get("at", "")).startswith(month))
    ]
    found.sort(key=lambda r: str(r.get("at", "")), reverse=True)
    return found[: max(limit, 0)]


def organization_from_env() -> str | None:
    """Organizacja tej instalacji (`PDI_SUITE_ORGANIZATION`); bez niej dziennik nie sprawdza organizacji wpisu."""
    return os.environ.get("PDI_SUITE_ORGANIZATION", "").strip() or None
