"""Edycja inwentarza AI w konsoli tylko przez admina (decyzja DO4, docs/plan-an15-edycja-inwentarza.md, krok 2)."""

from __future__ import annotations

import copy
import json
import urllib.parse
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from pdi import ai_inventory, ai_views, service_catalog
from pdi.contract import CONTRACT_DIR
from pdi.registry import Registry
from tests.test_ask_team import sign_in
from tests.test_console_suite import Console, FakeIssuer

EXAMPLE = json.loads((CONTRACT_DIR / "examples" / "ai-inventory.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)


@pytest.fixture
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Registry:
    monkeypatch.delenv(ai_inventory.ENV_PATH, raising=False)
    monkeypatch.delenv(service_catalog.ENV_PATH, raising=False)
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path / "registry"))
    r = Registry(tmp_path / "registry", clock=lambda: NOW)
    r.root.mkdir(parents=True, exist_ok=True)
    return r


@pytest.fixture
def app(registry: Registry, monkeypatch: pytest.MonkeyPatch) -> Iterator[Console]:
    console = Console(registry, FakeIssuer(), monkeypatch)
    yield console
    console.close()


def people(app: Console) -> dict[str, str]:
    return {
        "adm": sign_in(app, "s-adm", "Adm Test", ["admin"]),
        "viewer": sign_in(app, "s-3", "Trzecia Osoba", ["viewer"]),
        "ola": sign_in(app, "s-ola", "Ola Test", ["editor"]),
    }


def get(app: Console, session: str, path: str) -> tuple[int, str]:
    status, _, body, _ = app.request("GET", path, cookie=session)
    return status, body


def post(app: Console, session: str, path: str, form: dict[str, Any], **kw: Any) -> tuple[int, dict[str, str], str]:
    # Pola wielokrotne (klasy danych) jadą jak z przeglądarki: `data_classes=a&data_classes=b`.
    flat = {k: v for k, v in form.items() if not isinstance(v, list)}
    status, headers, body, _ = app.request("POST", path, cookie=session, form=flat, **kw)
    return status, headers, body


def post_many(app: Console, session: str, path: str, form: dict[str, Any]) -> tuple[int, dict[str, str], str]:
    import http.client

    conn = http.client.HTTPConnection("127.0.0.1", app.port, timeout=5)
    body = urllib.parse.urlencode(form, doseq=True)
    headers = {"cookie": session, "content-type": "application/x-www-form-urlencoded", "origin": app.site}
    conn.request("POST", path, body=body, headers=headers)
    response = conn.getresponse()
    text = response.read().decode("utf-8")
    out = (response.status, {k.lower(): v for k, v in response.getheaders()}, text)
    conn.close()
    return out


def form(**extra: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "base": "",
        "id": "qa-assist",
        "name": "qa scenario draft --assist",
        "kind": "feature",
        "owner": "s-adm",
        "status": "planned",
        "risk_class": "unclassified",
        "data_classes": ["internal"],
        "applications": "di-quality",
    }
    return base | extra


def test_ai_c1_only_an_admin_sees_the_buttons_and_may_open_or_send_the_form(app: Console, registry: Registry) -> None:
    s = people(app)
    for who in ("viewer", "ola"):
        status, body = get(app, s[who], "/ai")
        assert status == 200 and "Add AI system" not in body
        assert "Only an admin of the organization changes the inventory" in body
        assert get(app, s[who], "/ai/systems/new")[0] == 403
    status, body = get(app, s["adm"], "/ai")
    assert status == 200 and 'href="/ai/systems/new"' in body and "Add the first AI system" in body
    assert post_many(app, s["viewer"], "/ai/systems", form())[0] == 403  # viewer nie zmienia niczego
    status, _, body = post_many(app, s["ola"], "/ai/systems", form())
    assert status == 403 and "Only an admin" in body
    assert not (registry.root / ai_inventory.INVENTORY_FILE).exists()


def test_ai_c2_an_admin_adds_the_first_system_and_everyone_sees_the_change(app: Console, registry: Registry) -> None:
    s = people(app)
    status, body = get(app, s["adm"], "/ai/systems/new")
    assert status == 200 and 'action="/ai/systems"' in body and 'name="id"' in body
    assert '<option value="s-ola">Ola Test</option>' in body and 'name="base" value=""' in body

    status, headers, body = post_many(app, s["adm"], "/ai/systems", form())

    assert status == 303, body[body.find("Not saved") :][:400]
    assert headers["location"] == "/ai#system-qa-assist"
    inventory = ai_inventory.load(registry)
    assert inventory is not None and inventory["organization"] == "acme"
    assert inventory["updated_at"] == "2026-12-19T12:00:00Z"
    assert inventory["systems"] == [
        {
            "id": "qa-assist",
            "name": "qa scenario draft --assist",
            "kind": "feature",
            "owner": {"name": "Adm Test", "id": "s-adm"},
            "status": "planned",
            "runs_in": {"applications": ["di-quality"]},
            "risk": {"class": "unclassified"},
            "data": {"classes": ["internal"]},
        }
    ]
    status, body = get(app, s["viewer"], "/ai/changes")
    assert status == 200 and "added qa-assist" in body and "Adm Test" in body
    status, body = get(app, s["adm"], "/ai")
    assert '<a href="/ai/systems/qa-assist">Edit</a>' in body


def test_ai_c3_an_edit_checks_the_contract_and_the_risk_basis_and_keeps_typed_values(
    app: Console, registry: Registry
) -> None:
    s = people(app)
    assert post_many(app, s["adm"], "/ai/systems", form())[0] == 303
    base = ai_inventory.load(registry)["updated_at"]  # type: ignore[index]
    path = "/ai/systems/qa-assist"

    status, _, body = post_many(app, s["adm"], path, form(base=base, status="pilot", name="Typed name"))
    assert status == 400 and "Not saved." in body and 'value="Typed name"' in body, "in use without a class"
    status, _, body = post_many(app, s["adm"], path, form(base=base, status="pilot", risk_class="minimal"))
    assert status == 400 and "risk.basis" in body
    assert ai_inventory.load(registry)["systems"][0]["status"] == "planned"  # type: ignore[index]

    before = datetime.now(UTC).date().isoformat()
    status, _, _ = post_many(
        app, s["adm"], path, form(base=base, status="pilot", risk_class="minimal", risk_basis="Team tool only.")
    )
    after = datetime.now(UTC).date().isoformat()
    assert status == 303
    system = ai_inventory.load(registry)["systems"][0]  # type: ignore[index]
    assert system["status"] == "pilot" and system["risk"]["class"] == "minimal"
    assert system["risk"]["assessed_at"] in {before, after}
    what = ai_inventory.history(registry)[0]["what"]
    assert what == "changed qa-assist: risk, status (stage planned → pilot) (risk class unclassified → minimal)"


def test_ai_c4_a_stale_page_an_unknown_person_or_a_taken_id_change_nothing(app: Console, registry: Registry) -> None:
    s = people(app)
    assert post_many(app, s["adm"], "/ai/systems", form())[0] == 303
    text = (registry.root / ai_inventory.INVENTORY_FILE).read_text(encoding="utf-8")

    status, _, body = post_many(app, s["adm"], "/ai/systems/qa-assist", form(base="2026-01-01T00:00:00Z"))
    assert status == 409 and "reload" in body
    status, _, body = post_many(app, s["adm"], "/ai/systems/qa-assist", form(base="", owner="s-nobody"))
    assert status == 400 and "owner: choose a person from the list" in body
    status, _, body = post_many(app, s["adm"], "/ai/systems", form(base=""))
    assert status in (400, 409)
    base = ai_inventory.load(registry)["updated_at"]  # type: ignore[index]
    status, _, body = post_many(app, s["adm"], "/ai/systems", form(base=base))
    assert status == 400 and "already in the inventory" in body
    assert get(app, s["adm"], "/ai/systems/no-such")[0] == 404
    assert post_many(app, s["adm"], "/ai/systems/no-such", form(base=base))[0] == 404
    assert (registry.root / ai_inventory.INVENTORY_FILE).read_text(encoding="utf-8") == text
    assert len(ai_inventory.history(registry)) == 1


def test_ai_c5_values_are_escaped_and_the_change_needs_this_site(app: Console, registry: Registry) -> None:
    s = people(app)
    evil = '<script>alert("x")</script>'
    status, _, body = post_many(app, s["adm"], "/ai/systems", form(name=evil, status="production"))
    assert status == 400 and evil not in body and "&lt;script&gt;" in body
    assert post_many(app, s["adm"], "/ai/systems", form(name=evil))[0] == 303
    status, body = get(app, s["viewer"], "/ai")
    assert evil not in body and "&lt;script&gt;" in body
    status, _, _ = post(app, s["adm"], "/ai/systems/qa-assist", form(), origin=False)
    assert status == 403
    status, _, _ = post(app, s["adm"], "/ai/systems/qa-assist", form(), origin_value="https://evil.example")
    assert status == 403


def test_ai_c6_sources_from_the_file_stay_and_an_entry_is_retired_not_removed(app: Console, registry: Registry) -> None:
    s = people(app)
    (registry.root / ai_inventory.INVENTORY_FILE).write_text(yaml.safe_dump(EXAMPLE), encoding="utf-8")
    jan = EXAMPLE["systems"][1]
    status, body = get(app, s["adm"], "/ai/systems/agent-jan")
    assert status == 200 and "knowledge sources recorded for this system (1)" in body
    assert f'<option value="{jan["owner"]["id"]}" selected>Marek</option>' in body, "owner from the file is kept"

    edit = {
        "base": EXAMPLE["updated_at"],
        "name": jan["name"],
        "kind": "agent",
        "version": jan["version"],
        "agent_id": jan["agent_id"],
        "owner": jan["owner"]["id"],
        "status": "retired",
        "services": "\n".join(jan["runs_in"]["services"]),
        "repos": "\n".join(jan["runs_in"]["repos"]),
        "risk_class": "minimal",
        "risk_role": "deployer",
        "risk_assessed_at": jan["risk"]["assessed_at"],
        "risk_decision": jan["risk"]["decision"],
        "data_classes": ["internal"],
    }
    status, _, _ = post_many(app, s["adm"], "/ai/systems/agent-jan", edit)

    assert status == 303
    saved = ai_inventory.load(registry)
    assert saved is not None and [x["id"] for x in saved["systems"]] == [x["id"] for x in EXAMPLE["systems"]]
    expected = copy.deepcopy(jan) | {"status": "retired"}
    assert saved["systems"][1] == expected
    assert ai_inventory.history(registry)[0]["what"] == "changed agent-jan: status (stage pilot → retired)"


def test_ai_c7_a_file_from_the_env_path_or_a_broken_file_is_read_only(
    app: Console, registry: Registry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = people(app)
    (registry.root / ai_inventory.INVENTORY_FILE).write_text("systems: [", encoding="utf-8")
    status, body = get(app, s["adm"], "/ai/systems/new")
    assert status == 409 and "YAML" in body
    assert post_many(app, s["adm"], "/ai/systems", form())[0] == 409
    assert (registry.root / ai_inventory.INVENTORY_FILE).read_text(encoding="utf-8") == "systems: ["

    elsewhere = tmp_path / "inventory.yaml"
    elsewhere.write_text(yaml.safe_dump(EXAMPLE), encoding="utf-8")
    monkeypatch.setenv(ai_inventory.ENV_PATH, str(elsewhere))
    status, body = get(app, s["adm"], "/ai")
    assert status == 200 and "Add AI system" not in body and "Edit</a>" not in body
    assert "Read only: the inventory comes from" in body
    status, body = get(app, s["adm"], "/ai/systems/agent-jan")
    assert status == 409 and ai_inventory.ENV_PATH in body
    assert post_many(app, s["adm"], "/ai/systems/agent-jan", form(base=EXAMPLE["updated_at"]))[0] == 409


def test_ai_c8_describe_change_names_fields_not_values() -> None:
    old = EXAMPLE["systems"][0]
    assert ai_views.describe_change(None, old) == "added story-readiness-analysis"
    assert ai_views.describe_change(old, copy.deepcopy(old)) == "saved story-readiness-analysis without changes"
    changed = copy.deepcopy(old) | {"description": "secret-ish text"}
    assert ai_views.describe_change(old, changed) == "changed story-readiness-analysis: description"
