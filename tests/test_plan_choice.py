"""„Choice” w plan.md wobec odrzuconych opcji decyzji zmiany (pdi.plan_choice; tf#493: sprawdza tylko pdi)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from pdi import console, plan_choice
from pdi.registry import Registry
from tests.conftest import draft
from tests.test_console import _commit_on, _git, _write_inbox_gate

PLAN = """# Plan of change CHG-1

| Slice | Kind |
|---|---|

## Options considered

### Option A — Postgres with row-level security

- Pros: one database

### Option B — SQLite per tenant

- Pros: simple

**Choice:** Option {choice} — fewer moving parts for the pilot.

## Decisions

| Decision | Cuts | Requirement | How |
|---|---|---|---|
| CHG-1/D1 | TSK-1 | US-1 | Option B is mentioned here too |
"""


def _plan(choice: str = "B") -> str:
    return PLAN.replace("{choice}", choice)


def _decision(registry: Registry, *, change: str = "CHG-1", chosen: str = "Postgres with RLS",
              rejected: str = "SQLite per tenant", **extra: Any) -> dict[str, Any]:  # fmt: skip
    return registry.record(
        draft(
            statement="Dane najemców trzymamy w jednym Postgresie z RLS.",
            links={"chg": change},
            options=[{"option": chosen, "chosen": True}, {"option": rejected, "chosen": False}],
            **extra,
        )
    )


# --- czytanie planu ------------------------------------------------------------------


def test_the_chosen_option_is_read_from_its_heading() -> None:
    assert plan_choice.plan_choice(_plan("B")) == plan_choice.PlanChoice("B", "SQLite per tenant")
    assert plan_choice.plan_choice(_plan("a")) == plan_choice.PlanChoice("A", "Postgres with row-level security")


@pytest.mark.parametrize(
    "text",
    [
        "# plan\n",  # bez sekcji
        _plan().replace("**Choice:** Option B — fewer moving parts for the pilot.\n", ""),  # bez wiersza
        _plan("C"),  # opcja bez nagłówka
        _plan().replace("### Option B — SQLite per tenant", "### Option B — <name>"),  # szablon
        _plan().replace("### Option B — SQLite per tenant", "### Option B"),  # bez nazwy
    ],
)
def test_no_choice(text: str) -> None:
    assert plan_choice.plan_choice(text) is None


def test_a_choice_outside_the_section_does_not_count() -> None:
    text = _plan().replace("**Choice:** Option B — fewer moving parts for the pilot.\n", "")
    text += "\n## Notes\n\n**Choice:** Option B — later\n"
    assert plan_choice.plan_choice(text) is None


# --- porównanie z decyzjami ------------------------------------------------------------


def test_a_rejected_option_is_a_conflict(registry: Registry) -> None:
    decision = _decision(registry)
    choice = plan_choice.PlanChoice("B", "SQLite per tenant")

    [found] = plan_choice.conflicts(choice, registry.decisions(), "CHG-1")

    assert (found.decision, found.rejected) == (decision["id"], "SQLite per tenant")


@pytest.mark.parametrize(
    ("name", "rejected", "conflict"),
    [
        ("SQLite per tenant", "sqlite  per-tenant", True),  # wielkość liter, interpunkcja
        ("SQLite per tenant", "Option B — SQLite per tenant", True),  # przedrostek opcji
        ("SQLite", "SQLite per tenant (one file each)", True),  # zawarta jako całe słowa
        ("Postgres", "Postgres with RLS", True),
        ("SQL", "SQLite per tenant", False),  # część słowa
        ("DB", "a DB per tenant", False),  # za krótka, żeby wystarczyła zawartość
        ("Redis", "SQLite per tenant", False),
    ],
)
def test_names_are_compared_loosely(registry: Registry, name: str, rejected: str, conflict: bool) -> None:
    _decision(registry, rejected=rejected)
    found = plan_choice.conflicts(plan_choice.PlanChoice("B", name), registry.decisions(), "CHG-1")
    assert bool(found) is conflict


def test_only_decisions_of_the_change_in_force_count(registry: Registry) -> None:
    _decision(registry, change="CHG-2")
    old = _decision(registry)
    registry.supersede(
        old["id"],
        draft(statement="Jednak SQLite na pilotaż.", links={"chg": "CHG-1"},
              options=[{"option": "SQLite per tenant", "chosen": True}, {"option": "Postgres", "chosen": False}]),
    )  # fmt: skip
    choice = plan_choice.PlanChoice("B", "SQLite per tenant")
    assert plan_choice.conflicts(choice, registry.decisions(), "CHG-1") == []


def test_the_chosen_option_of_a_decision_is_no_conflict(registry: Registry) -> None:
    _decision(registry)
    choice = plan_choice.PlanChoice("A", "Postgres with RLS")
    assert plan_choice.conflicts(choice, registry.decisions(), "CHG-1") == []


# --- konsola ----------------------------------------------------------------------------


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    co = tmp_path / "sklep"
    co.mkdir()
    _git(co, "init", "-q", "-b", "main")
    (co / "README.md").write_text("produkt\n", encoding="utf-8")
    _git(co, "add", "-A")
    _git(co, "commit", "-q", "-m", "init")
    return co


@pytest.fixture
def console_registry(tmp_path: Path) -> Registry:
    r = Registry(tmp_path / "registry")
    r.root.mkdir(parents=True, exist_ok=True)
    return r


def _card(deps: console.Deps) -> str:
    return console._inbox_body(deps, "tok").split("evt-1", 1)[1]


def test_the_gate_card_and_the_change_page_warn(console_registry: Registry, checkout: Path) -> None:
    decision = _decision(console_registry)
    _commit_on(checkout, "pdi/CHG-1-design", {"plan.md": _plan("B").encode()})
    _write_inbox_gate(console_registry, gate="B3")
    deps = console.Deps(console_registry, checkout=checkout)

    card = _card(deps)
    page = console._trace_body(deps, "CHG-1", "tok")

    for html in (card, page):
        assert "The plan chooses option B “SQLite per tenant”, which a decision of this change rejected:" in html
        assert f"<code>{decision['id']}</code>" in html and "rejected “SQLite per tenant”" in html


def test_no_warning_when_the_plan_follows_the_decision(console_registry: Registry, checkout: Path) -> None:
    _decision(console_registry, chosen="Postgres with row-level security")
    _commit_on(checkout, "pdi/CHG-1-design", {"plan.md": _plan("A").encode()})
    _write_inbox_gate(console_registry, gate="B3")
    deps = console.Deps(console_registry, checkout=checkout)

    assert "Plan wybiera" not in _card(deps)
    assert "Plan wybiera" not in console._trace_body(deps, "CHG-1", "tok")


def test_no_warning_without_a_checkout_or_a_plan(console_registry: Registry, checkout: Path) -> None:
    _decision(console_registry)
    _write_inbox_gate(console_registry, gate="B3")

    assert "Plan wybiera" not in _card(console.Deps(console_registry, checkout=None))
    assert "Plan wybiera" not in _card(console.Deps(console_registry, checkout=checkout))  # brak plan.md


def test_names_from_the_plan_and_the_decision_are_escaped(console_registry: Registry, checkout: Path) -> None:
    evil = "SQLite <script>alert(1)</script>"
    _decision(console_registry, rejected=evil)
    plan = _plan("B").replace("### Option B — SQLite per tenant", f"### Option B — {evil}")
    _commit_on(checkout, "pdi/CHG-1-design", {"plan.md": plan.encode()})
    _write_inbox_gate(console_registry, gate="B3")

    card = _card(console.Deps(console_registry, checkout=checkout))

    assert "<script>" not in card
    assert "SQLite &lt;script&gt;alert(1)&lt;/script&gt;" in card
