"""Zgłoszenia problemów z komunikatorów (kontrakt 0.31.0, `problem.reported`): zapis PRB i ślad idempotencji.

DI Channels wysyła zdarzenie po tym, jak człowiek opisał problem w oknie w komunikatorze. pdi zapisuje zgłoszenie
jak każde inne (`ProblemStore.record`, status `new`, kanał z zdarzenia) — bez własnej ścieżki zapisu i bez zgadywania
treści. Powtórka tego samego `id` zdarzenia (ponowienie po przerwie w łączności, drugi klik) nie tworzy drugiego PRB:
numer pierwszego wraca w odpowiedzi.

Ślad: `problem-reports/<id zdarzenia>.yaml` z numerem PRB. Powstaje przed zapisem zgłoszenia (`problem: null`), więc
przerwanie między krokami nie gubi ani nie dubluje zgłoszenia — ponowienie dokończy zapis i uzupełni numer.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from pdi.problems import Problem, ProblemStore
from pdi.registry import Registry

EVENT_TYPE = "problem.reported"
SENDER = "di-channels"


class ReportStore:
    def __init__(self, registry: Registry) -> None:
        self._dir = registry.root / "problem-reports"
        self._registry = registry

    def path(self, event_id: str) -> Path:
        if not event_id or event_id.startswith(".") or "/" in event_id or "\\" in event_id:
            raise ValueError(f"id: „{event_id}” nie nadaje się na nazwę pliku.")
        return self._dir / f"{event_id}.yaml"

    def get(self, event_id: str) -> dict[str, Any] | None:
        path = self.path(event_id)
        if not path.is_file():
            return None
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None

    def _write(self, event_id: str, problem: str | None, *, create: bool) -> Path:
        path = self.path(event_id)
        self._dir.mkdir(parents=True, exist_ok=True)
        text = yaml.safe_dump({"event": event_id, "problem": problem}, allow_unicode=True, sort_keys=False)
        with path.open("x" if create else "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def apply(self, event: dict[str, Any], problems: ProblemStore) -> tuple[str, Problem, str | None]:
        """Zapisuje zgłoszenie ze zdarzenia sprawdzonego już względem kontraktu.

        Zwraca (`created` albo `duplicate`, zgłoszenie PRB, ostrzeżenie z zapisu w rejestrze).
        """
        event_id = event["id"]
        known = self.get(event_id)
        if known and known.get("problem"):
            return "duplicate", problems.get(known["problem"]), None
        path = self._write(event_id, None, create=known is None)
        draft: Problem = dict(event["payload"])
        saved = problems.record(draft)
        path = self._write(event_id, saved["id"], create=False)
        warning = self._registry.commit([path], f"problem-report {event_id}: {saved['id']}")
        return "created", saved, saved.get("warning") or warning
