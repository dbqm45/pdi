"""Strony konsoli w Chromium (docs/plan-redesign-suity.md, zasada 9 i krok P2).

Testy z tego katalogu potrzebują grupy zależności `browser` (Playwright dla Pythona, axe-core) i Chromium. Zwykłe
`uv sync` jej nie instaluje i wtedy `uv run pytest` pomija ten katalog; CI ma dla niego osobne zadanie `browser`.
"""

from __future__ import annotations

import importlib.util

collect_ignore_glob = [] if importlib.util.find_spec("playwright") else ["test_*.py"]
