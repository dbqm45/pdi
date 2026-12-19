"""AN3 krok 2: pliki baseline'u wartości `value/baseline-<data>.yaml` w katalogu rejestru (decyzja DW2).

Plik powstaje tylko po decyzji człowieka w skrzynce (`Inbox.decide` na pozycji `kind: value`) i nigdy się nie zmienia:
kolejny baseline to nowy plik z inną datą. Treść składa `value.baseline_document` (same liczby, bez nazwisk).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

DIR = "value"
_NAME = re.compile(r"^baseline-(\d{4}-\d{2}-\d{2})(?:-([a-z0-9][a-z0-9_-]*))?\.yaml$")


def name(frozen_on: str, project: str | None = None) -> str:
    """Nazwa pliku baseline'u z dnia zamrożenia (i projektu, gdy baseline jest dla jednego projektu)."""
    return f"baseline-{frozen_on}{f'-{project}' if project else ''}.yaml"


def path(root: Path, frozen_on: str, project: str | None = None) -> Path:
    return root / DIR / name(frozen_on, project)


def write(root: Path, document: dict[str, Any]) -> Path:
    """Zapisuje nowy baseline; rzuca FileExistsError, gdy plik z tego dnia (i projektu) już jest."""
    target = path(root, str(document["baseline"]), document.get("project"))
    target.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(document, sort_keys=False, allow_unicode=True)
    with target.open("x", encoding="utf-8") as f:
        f.write(text)
    return target


def latest(root: Path, project: str | None = None) -> dict[str, Any] | None:
    """Najnowszy baseline (całej organizacji albo projektu) albo None, gdy żadnego nie zamrożono."""
    folder = root / DIR
    if not folder.is_dir():
        return None
    found = []
    for p in folder.glob("baseline-*.yaml"):
        match = _NAME.match(p.name)
        if match and match.group(2) == project:
            found.append((match.group(1), p))
    for _, p in sorted(found, reverse=True):
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    return None
