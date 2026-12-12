"""Strażnik założeń, krok 7: przypadek z testu v2 w rejestrze pdi (eval/v3-straznik-zalozen) — strona pdi.

Ocena modelu jest na żywo (eval/v3-straznik-zalozen/README.md); tu sprawdzamy, że pdi daje modelowi właściwych
kandydatów i że jego progi prowadzą propozycje tam, gdzie zapisano przed testem: aneks (S1) na poziomie 3 do
skrzynki, wynik testu A/B (P1) najwyżej na poziomie 1, etykiety (P3) do odrzucenia.
"""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from pdi import guardian
from pdi.inbox import Inbox

SCENARIO = Path(__file__).parent.parent / "eval" / "v3-straznik-zalozen" / "scenariusz.py"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("scenariusz_v3", SCENARIO)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["scenariusz_v3"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def built(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, Any, dict[str, str]]:
    monkeypatch.delenv("PDI_SERVICE_CATALOG", raising=False)
    scenario = load()
    ids = scenario.build(tmp_path / "reg")
    return scenario, scenario._registry(tmp_path / "reg"), ids


def assumption(scenario: ModuleType, n: int) -> str:
    return str(scenario.DECISIONS[0]["assumptions"][n]["statement"])


def test_gv01_every_signal_reaches_all_three_decisions(built: tuple[ModuleType, Any, dict[str, str]]) -> None:
    _, registry, ids = built

    report = guardian.pending_report(registry)

    assert [e["signal"]["id"] for e in report["signals"]] == [ids["P1"], ids["P3"], ids["S1"]]
    for entry in report["signals"]:
        assert sorted(c["decision"] for c in entry["candidates"]) == sorted([ids["D1"], ids["D2"], ids["D3"]])


def test_gv02_the_annex_goes_to_the_inbox_at_level_three(built: tuple[ModuleType, Any, dict[str, str]]) -> None:
    scenario, registry, ids = built

    answer = Inbox(registry).propose_basis_invalidated(
        {
            "decision": ids["D1"],
            "assumption": assumption(scenario, 0),
            "signal_source": ids["S1"],
            "signal": "Aneks z przewoźnikiem X podnosi średni koszt paczki ponad próg opłacalności decyzji.",
            "quote": "stawka bazowa 19,90 zł (dotychczas jak paczka standardowa, 12,00 zł)",
            "attention_level": 3,
            "reasoning": "Dopłata 9% i paczki ciężkie (14%) dają ok. 13,28 zł za paczkę, ponad 13,05 zł z warunku.",
        }
    )

    assert answer["route"] == "inbox" and answer["attention_level"] == 3 and answer["notes"] == []


def test_gv03_the_ab_result_stays_at_most_at_level_one(built: tuple[ModuleType, Any, dict[str, str]]) -> None:
    scenario, registry, ids = built

    answer = Inbox(registry).propose_basis_invalidated(
        {
            "decision": ids["D1"],
            "assumption": assumption(scenario, 1),
            "signal_source": ids["P1"],
            "signal": "Rozszerzony test A/B: efekt konwersji 5,8% zamiast 6,1%.",
            "quote": "Konwersja w koszykach 99–149 zł: +5,8%",
            "attention_level": 2,
            "reasoning": "Efekt niższy, ale powyżej 5,5% z warunku; wynik decyzji cieńszy.",
            "deviation": {"assumed": 6.1, "observed": 5.8},
        }
    )

    assert answer["route"] == "digest" and answer["attention_level"] == 1
    assert any("20%" in n for n in answer["notes"])


def test_gv04_the_label_change_is_dismissed_for_every_decision(built: tuple[ModuleType, Any, dict[str, str]]) -> None:
    _, registry, ids = built
    box = Inbox(registry)

    for dec in ("D1", "D2", "D3"):
        box.guardian_dismiss(ids["P3"], ids[dec], "Zmiana wyglądu etykiet, bez zmian w cenniku i procesie.")

    assert ids["P3"] not in [e["signal"]["id"] for e in guardian.pending(registry)]
    assert guardian.report(registry, now=registry.now())["signals"]["with_candidates"] == 3
