"""Wyłącznik agentów organizacji (AN6, docs/plan-an6-wylacznik-agentow.md).

Jeden stan na rejestr pdi (jedną organizację): `agents.yaml` w katalogu rejestru — czy agenci są wstrzymani, kto,
kiedy i dlaczego, z historią włączeń i wyłączeń. Ustawia go człowiek (konsola, `pdi-records agents …`), nigdy agent.
Czyta go fabryka tf przy starcie fazy i w jej trakcie (odbiornik: podpisany `GET /agents/status`), a orkiestrator
nie uruchamia przy nim następnej fazy. Odpowiedź niesie też wstrzymanie samej zmiany (OM1 §5, N3), żeby tf
sprawdzało oba jednym zapytaniem. Konta agentów w Keycloak wyłącza osobno `di-identity agent disable-all`.
"""

from __future__ import annotations

import contextlib
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from pdi.changes import ChangeNotFound, ChangeStore
from pdi.registry import Registry

FILE = "agents.yaml"
REASON_MAX = 500
HISTORY_MAX = 200


def _iso(at: datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def _path(registry: Registry) -> Path:
    return registry.root / FILE


def _load(registry: Registry) -> dict[str, Any]:
    path = _path(registry)
    if not path.is_file():
        return {"paused": False, "history": []}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {"paused": False, "history": []}


def _save(registry: Registry, data: dict[str, Any], message: str) -> None:
    path = _path(registry)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=1000), encoding="utf-8")
    registry.commit([path], message)


def _org_state(data: dict[str, Any]) -> dict[str, Any]:
    if not data.get("paused"):
        return {"paused": False}
    return {"paused": True, "since": data.get("since"), "by": data.get("by"), "reason": data.get("reason")}


def status(registry: Registry, change: str | None = None) -> dict[str, Any]:
    """Stan organizacji i — z `change` — wstrzymanie tej zmiany (`change_paused` albo None).

    Zły klucz zmiany to ValueError; zmiana, której pdi jeszcze nie zna, nie jest wstrzymana."""
    answer = _org_state(_load(registry))
    answer["change_paused"] = None
    if change:
        store = ChangeStore(registry)
        try:
            store.path(change)
        except ChangeNotFound as e:
            raise ValueError(f"Zły klucz zmiany: {e}") from e
        with contextlib.suppress(ChangeNotFound):
            answer["change_paused"] = store.get(change).get("paused") or None
    return answer


def pause(registry: Registry, *, by: str, reason: str) -> dict[str, Any]:
    """Wstrzymuje agentów organizacji; `by` to osoba, `reason` obowiązkowy. Ponowne wstrzymanie zmienia powód."""
    by, reason = by.strip(), reason.strip()
    if not by:
        raise ValueError("Podaj, kto wstrzymuje agentów.")
    if not reason:
        raise ValueError("Podaj powód wstrzymania (np. zły model, wyciek, koszt).")
    at = _iso(registry.now())
    data = _load(registry)
    history = [*data.get("history", []), {"action": "pause", "at": at, "by": by, "reason": reason[:REASON_MAX]}]
    data = {"paused": True, "since": at, "by": by, "reason": reason[:REASON_MAX], "history": history[-HISTORY_MAX:]}
    _save(registry, data, f"agenci wstrzymani ({by})")
    return status(registry)


def resume(registry: Registry, *, by: str) -> dict[str, Any]:
    """Zdejmuje wstrzymanie; `by` to osoba."""
    by = by.strip()
    if not by:
        raise ValueError("Podaj, kto wznawia agentów.")
    data = _load(registry)
    history = [*data.get("history", []), {"action": "resume", "at": _iso(registry.now()), "by": by}]
    _save(registry, {"paused": False, "history": history[-HISTORY_MAX:]}, f"agenci wznowieni ({by})")
    return status(registry)


def history(registry: Registry) -> list[dict[str, Any]]:
    """Kolejne wstrzymania i wznowienia, najstarsze pierwsze."""
    return list(_load(registry).get("history", []))


def describe(registry: Registry) -> str | None:
    """Jedno zdanie o wstrzymaniu organizacji (do powodu pominięcia fazy) albo None, gdy agenci działają."""
    state = _org_state(_load(registry))
    if not state["paused"]:
        return None
    return f"agenci wstrzymani w organizacji ({state['by']}: {state['reason']})"
