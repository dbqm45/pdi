"""P5 (docs/plan-przegladanie-decyzji.md; DP4): przegląd okresowy decyzji.

Do przeglądu: decyzja po terminie dla rodzaju (albo po `review_by`) bez przeglądu, z założeniami nośnymi bez
żadnego sygnału, z obszarem kodu, w którym potem zapadła inna decyzja. Wynik „nadal obowiązuje” to wpis w historii
przeglądów, treść decyzji się nie zmienia; „zastąp” i „wycofaj” (DR5) to nowa decyzja z `supersedes`.
"""

import json
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from pdi import review
from pdi.registry import Registry

Draft = Callable[..., dict[str, Any]]
NOW = datetime(2026, 12, 15, 9, 0, tzinfo=UTC)

ASSUMPTION = {"statement": "Ruch rośnie wolno.", "load_bearing": True, "invalidated_if": "ruch x2 w miesiąc"}


@pytest.fixture
def reg(tmp_path: Path) -> Registry:
    return Registry(tmp_path / "rejestr", clock=lambda: NOW)


def ids(found: list[dict[str, Any]]) -> list[str]:
    return [f["id"] for f in found]


def test_r01_thresholds_per_kind_with_a_file_to_change_them(reg: Registry, make_draft: Draft) -> None:
    assert review.thresholds(reg) == {"technical": 6, "product": 3, "intent": 3, "other": 12}
    old_product = reg.record(make_draft(kind="product", decided_at="2026-09-01"))
    young_tech = reg.record(make_draft(statement="Kolejka w Postgresie.", kind="technical", decided_at="2026-09-01"))
    old_process = reg.record(make_draft(statement="Przegląd co sprint.", kind="process", decided_at="2025-11-01"))

    found = review.due(reg)

    assert ids(found) == [old_process["id"], old_product["id"]]
    assert found[1]["reasons"][0]["code"] == "age" and found[1]["due_on"] == "2026-12-01"
    (reg.root / "review.yaml").write_text("months: {technical: 2}\n", encoding="utf-8")
    assert review.thresholds(reg)["technical"] == 2 and young_tech["id"] in ids(review.due(reg))


def test_r02_a_bad_threshold_file_is_refused_loudly(reg: Registry) -> None:
    reg.root.mkdir(parents=True)
    (reg.root / "review.yaml").write_text("months: {technical: 0}\n", encoding="utf-8")
    with pytest.raises(review.InvalidReviewConfig):
        review.thresholds(reg)


def test_r03_review_by_overrides_the_kind_and_superseded_ones_never_show(reg: Registry, make_draft: Draft) -> None:
    pinned = reg.record(make_draft(kind="product", decided_at="2026-12-01", review_by="2026-12-10"))
    old = reg.record(make_draft(statement="Stary próg.", kind="product", decided_at="2025-01-01"))
    reg.supersede(old["id"], make_draft(statement="Nowy próg.", kind="product", decided_at="2026-12-14"))

    found = review.due(reg)

    assert ids(found) == [pinned["id"]] and found[0]["due_on"] == "2026-12-10"


def test_r04_load_bearing_assumptions_without_any_signal_come_up_at_half_the_term(
    reg: Registry, make_draft: Draft
) -> None:
    silent = reg.record(make_draft(kind="technical", decided_at="2026-08-01", assumptions=[ASSUMPTION]))
    heard = reg.record(
        make_draft(statement="Cache w Redisie.", kind="technical", decided_at="2026-08-01", assumptions=[ASSUMPTION])
    )
    pending = reg.root / "guardian" / "pending"
    pending.mkdir(parents=True)
    entry = {"signal": {"id": "s1"}, "candidates": [{"decision": heard["id"]}], "queued_at": "2026-11-20T10:00:00Z"}
    (pending / "s1.json").write_text(json.dumps(entry), encoding="utf-8")

    [found] = review.due(reg)

    assert found["id"] == silent["id"] and [r["code"] for r in found["reasons"]] == ["silent_assumptions"]


def test_r05_a_later_decision_on_the_same_code_brings_the_earlier_one_up(reg: Registry, make_draft: Draft) -> None:
    scope = {"paths": ["services/queue/**"]}
    earlier = reg.record(make_draft(statement="Kolejka w Postgresie.", kind="technical", applies_to=scope))
    later = reg.record(
        make_draft(
            statement="Workery mają limit 4 zadań.",
            kind="technical",
            decided_at="2026-12-01",
            applies_to={"paths": ["services/queue/worker.py"]},
        )
    )

    [found] = review.due(reg)

    assert found["id"] == earlier["id"]
    assert found["reasons"] == [{"code": "area_changed", "detail": [later["id"]]}]


def test_r06_still_in_force_is_a_review_entry_and_restarts_the_term(reg: Registry, make_draft: Draft) -> None:
    reg.root.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(reg.root)], check=True)
    for key, value in (("user.name", "t"), ("user.email", "t@t")):
        subprocess.run(["git", "-C", str(reg.root), "config", key, value], check=True)
    saved = reg.record(make_draft(kind="product", decided_at="2026-09-01"))
    before = (reg.root / "decisions").rglob(f"{saved['id']}.md").__next__().read_text(encoding="utf-8")

    entry = review.confirm(reg, saved["id"], by={"name": "Ola", "sub": "s-ola"}, note="Koszt paczki bez zmian.")

    assert entry["outcome"] == "still_valid" and entry["at"] == "2026-12-15T09:00:00Z"
    assert review.due(reg) == []
    assert review.history(reg, saved["id"]) == [entry]
    after = (reg.root / "decisions").rglob(f"{saved['id']}.md").__next__().read_text(encoding="utf-8")
    assert after == before, "treść decyzji bez zmian"
    log = subprocess.run(["git", "-C", str(reg.root), "log", "-1", "--format=%s"], capture_output=True, text=True)
    assert saved["id"] in log.stdout
    with pytest.raises(review.ReviewRefused):
        review.confirm(reg, "DEC-0404", by={"name": "Ola"})


def test_r07_replace_and_withdraw_are_new_decisions_that_supersede(reg: Registry, make_draft: Draft) -> None:
    by = {"name": "Ola", "sub": "s-ola"}
    first = reg.record(make_draft(kind="product", decided_at="2026-09-01", project="sklep"))
    second = reg.record(make_draft(statement="Darmowy zwrot 30 dni.", kind="product", decided_at="2026-09-01"))

    new = review.replace(reg, first["id"], statement="Próg spada do 149 zł.", why="Przewoźnik obniżył cenę.", by=by)
    gone = review.withdraw(reg, second["id"], why="Zwroty obsługuje teraz marketplace.", by=by)

    assert new["supersedes"] == first["id"] and new["project"] == "sklep" and new["kind"] == "product"
    assert new["decided_by"] == "Ola" and new["drafted_by"] == "human" and new["decided_at"] == "2026-12-15"
    assert gone["supersedes"] == second["id"] and gone["statement"].startswith(f"Wycofujemy {second['id']}")
    assert reg.get(second["id"])["status"] == "superseded"
    assert review.due(reg) == []
    with pytest.raises(review.ReviewRefused):
        review.withdraw(reg, second["id"], why="raz jeszcze", by=by)
    with pytest.raises(review.ReviewRefused):
        review.withdraw(reg, new["id"], why=" ", by=by)


def test_r08_pdi_records_review_prints_the_list(
    reg: Registry, make_draft: Draft, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from pdi import records

    saved = reg.record(make_draft(kind="product", decided_at="2026-01-01", project="sklep"))
    reg.record(make_draft(statement="Blog bez komentarzy.", kind="product", decided_at="2026-01-01", project="blog"))
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(reg.root))
    monkeypatch.setattr(review, "_today", lambda registry: NOW.date())

    records.main(["review", "--project", "sklep"])

    out = json.loads(capsys.readouterr().out)
    assert [d["id"] for d in out["due"]] == [saved["id"]] and out["count"] == 1
    assert out["thresholds"]["product"] == 3


def test_r09_the_console_lists_them_and_a_decider_acts(
    reg: Registry, make_draft: Draft, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_ask_team import people
    from tests.test_console_suite import Console, FakeIssuer

    first = reg.record(make_draft(statement="Próg <b>199</b> zł.", kind="product", decided_at="2026-01-01"))
    second = reg.record(make_draft(statement="Zwroty 30 dni.", kind="product", decided_at="2026-01-01"))
    third = reg.record(make_draft(statement="Kolejka w Postgresie.", kind="product", decided_at="2026-01-01"))
    app = Console(reg, FakeIssuer(), monkeypatch)
    try:
        s = people(app)
        status, _, page, _ = app.request("GET", "/review", cookie=s["viewer"])
        assert status == 200 and first["id"] in page and "Próg &lt;b&gt;199" in page
        assert "/confirm" not in page and "/withdraw" not in page, "viewer nie przegląda"
        assert app.request("POST", f"/review/{first['id']}/confirm", cookie=s["viewer"], form={})[0] == 403
        _, _, page, _ = app.request("GET", "/review", cookie=s["ola"])
        assert f"/review/{first['id']}/confirm" in page and "Replace</button>" in page and "Withdraw</button>" in page

        status, _, page, _ = app.request("POST", f"/review/{first['id']}/confirm", cookie=s["ola"], form={})
        assert status == 303
        assert review.history(reg, first["id"])[0]["by"] == {"name": "Ola Test", "sub": "s-ola"}
        bad = {"statement": "", "why": ""}
        assert app.request("POST", f"/review/{second['id']}/replace", cookie=s["ola"], form=bad)[0] == 400
        form = {"statement": "Zwroty 14 dni.", "why": "Koszt zwrotów."}
        assert app.request("POST", f"/review/{second['id']}/replace", cookie=s["ola"], form=form)[0] == 303
        assert reg.get(second["id"])["status"] == "superseded"
        form = {"why": "Kolejkę przejął zespół platformy."}
        assert app.request("POST", f"/review/{third['id']}/withdraw", cookie=s["ola"], form=form)[0] == 303
        assert app.request("POST", f"/review/{third['id']}/withdraw", cookie=s["ola"], form=form)[0] == 409
        assert review.due(reg) == []
        _, _, page, _ = app.request("GET", f"/decisions/{first['id']}", cookie=s["viewer"])
        assert "Reviews" in page and "Still in force" in page and "Ola Test" in page
    finally:
        app.close()
