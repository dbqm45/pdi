"""N1: operating model w konfiguracji — decydent i zastępca per typ decyzji, nieobecności, właściciel usługi (AN4),
`authority` w decyzji (kontrakt 0.34.0), terminy typu i adresaci „decydujesz” (docs/16-operating-model.md, OM3)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from pdi import consult, escalate, operating_model, records, waiting
from pdi.inbox import Inbox, InvalidDecision
from pdi.registry import Registry
from tests.test_ask_team import sign_in
from tests.test_console_suite import Console, FakeIssuer, _write_inbox_gate
from tests.test_service_catalog import EXAMPLE, run_started, write_catalog

T_RECEIVED = datetime(2026, 11, 6, 10, 0, tzinfo=UTC)  # piątek: termin B2 (2 dni robocze) — wtorek 10.11 10:00
BEFORE_DEADLINE = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)
AFTER_DEADLINE = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
OLA = {"name": "Ola Test", "id": "s-ola"}
ADM = {"name": "Adm Test", "id": "s-adm"}
ANNA = "3f1c2a9e-5b7d-4e21-9c4a-0d8e6f1b2a37"  # właścicielka charging-app w przykładzie katalogu


class Clock:
    def __init__(self, at: datetime) -> None:
        self.at = at

    def __call__(self) -> datetime:
        return self.at


@pytest.fixture
def clock() -> Clock:
    return Clock(BEFORE_DEADLINE)


@pytest.fixture
def registry(tmp_path: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch) -> Registry:
    monkeypatch.delenv(operating_model.ENV_PATH, raising=False)
    monkeypatch.delenv("PDI_SERVICE_CATALOG", raising=False)
    monkeypatch.setenv("PDI_REGISTRY_PATH", str(tmp_path / "registry"))
    r = Registry(tmp_path / "registry", clock=clock)
    r.root.mkdir(parents=True, exist_ok=True)
    return r


def write_model(registry: Registry, data: Any) -> Path:
    path = registry.root / operating_model.MODEL_FILE
    path.write_text(data if isinstance(data, str) else yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


def draft(person: dict[str, str] | None = None) -> dict[str, Any]:
    who = person or OLA
    return {"statement": "Poprawki przed B2.", "why": "Za mało testów.", "decided_by": who["name"],
            "decided_by_id": who["id"], "decided_at": "2026-11-09", "drafted_by": "human", "kind": "other",
            "source": {"kind": "console", "url": "http://127.0.0.1/inbox", "excerpt": "x"}}  # fmt: skip


def gate(name: str = "B2", **extra: Any) -> dict[str, Any]:
    return {"id": "evt-1", "kind": "gate", "status": "open", "change": "CHG-1", "gate": name,
            "received_at": "2026-11-06T10:00:00Z", "event": {"type": "gate.requested"}, **extra}  # fmt: skip


# --- plik ---


def test_om01_no_file_keeps_the_behaviour_from_before_n1(registry: Registry) -> None:
    item = _write_inbox_gate(registry)
    assert operating_model.load(registry) is None
    assert operating_model.authority(registry, item, "anyone") is None
    assert operating_model.recipients(registry, item) == []
    result = Inbox(registry).decide("evt-1", draft(), outcome="changes_requested")
    assert "authority" not in registry.get(result["decision"]["id"])


def test_om02_the_file_is_checked_and_a_bad_one_stops_decisions(registry: Registry) -> None:
    assert operating_model.problems({"decider": {"name": "Ola"}})[0].startswith("decider: 'id' is a required")
    assert operating_model.problems({"decider": OLA, "deputy": OLA}) == [
        "(domyślnie): zastępca to ta sama osoba co decydent"
    ]
    assert operating_model.problems({"decider": OLA, "types": {"gate.b3": {"decider": ADM, "deputy": ADM}}}) == [
        "types.gate.b3: zastępca to ta sama osoba co decydent"
    ]
    assert operating_model.problems({"decider": OLA, "types": {"gate.b3": {"service_owner": "must"}}})
    assert operating_model.problems({"decider": OLA, "types": {"Gate B3": {}}})
    assert operating_model.problems({"decider": OLA, "deputy": None, "types": {"gate.b3": {"deputy": None}}}) == []
    _write_inbox_gate(registry)
    write_model(registry, "decider: [nie: zamknięte")
    with pytest.raises(operating_model.InvalidModel, match="YAML"):
        operating_model.load(registry)
    with pytest.raises(InvalidDecision, match="pdi-records operating-model check"):
        Inbox(registry).decide("evt-1", draft(), outcome="changes_requested")


def test_om03_the_env_path_wins_and_yaml_dates_come_back_as_contract_text(
    registry: Registry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    elsewhere = tmp_path / "om.yaml"
    elsewhere.write_text("updated_at: 2026-12-07T09:00:00Z\ndecider: {name: Ola Test, id: s-ola}\n", encoding="utf-8")
    monkeypatch.setenv(operating_model.ENV_PATH, str(elsewhere))
    model = operating_model.load(registry)
    assert model is not None and model["updated_at"] == "2026-12-07T09:00:00Z"


# --- kto decyduje ---


def test_om04_only_the_decider_decides_and_the_decision_says_so(registry: Registry) -> None:
    _write_inbox_gate(registry)
    write_model(registry, {"decider": OLA, "deputy": ADM})
    box = Inbox(registry)
    with pytest.raises(operating_model.NotYours, match=r"Decides here: Ola Test \(operating model, gate\.b2\)"):
        box.decide("evt-1", draft(ADM), outcome="changes_requested")
    without_id = {k: v for k, v in draft().items() if k != "decided_by_id"}
    with pytest.raises(operating_model.NotYours):
        box.decide("evt-1", without_id, outcome="changes_requested")
    result = box.decide("evt-1", draft(), outcome="changes_requested")
    decision = registry.get(result["decision"]["id"])
    assert decision["authority"] == "decider"
    assert decision["contract_version"] == "0.38.0"


def test_om05_a_type_has_its_own_decider_and_deputy(registry: Registry) -> None:
    write_model(registry, {"decider": OLA, "deputy": ADM, "types": {"gate.b3": {"decider": ADM, "deputy": None}}})
    model = operating_model.load(registry)
    assert model is not None
    b3 = operating_model.rule_for(model, gate("B3"))
    assert (b3.decision_type, b3.decider["id"], b3.deputy) == ("gate.b3", "s-adm", None)
    b2 = operating_model.rule_for(model, gate("B2"))
    assert (b2.decider["id"], b2.deputy) == ("s-ola", ADM)
    assert operating_model.authority(registry, gate("B3"), "s-adm") == "decider"
    with pytest.raises(operating_model.NotYours, match="no deputy"):
        operating_model.authority(registry, gate("B3"), "s-ola")
    stage = operating_model.rule_for(model, gate("stage:dark-mode:prod"))
    assert stage.decision_type == "flag.stage_advance"
    triage = operating_model.rule_for(model, {"id": "PRB-1", "kind": "problem"})
    assert (triage.decision_type, triage.protected) == ("triage", True)


def test_om06_the_deputy_decides_after_the_deadline_or_during_a_recorded_absence(
    registry: Registry, clock: Clock
) -> None:
    write_model(registry, {"decider": OLA, "deputy": ADM})
    with pytest.raises(operating_model.NotYours, match="the deputy Adm Test during a recorded absence or after"):
        operating_model.authority(registry, gate(), "s-adm")
    clock.at = AFTER_DEADLINE
    assert operating_model.authority(registry, gate(), "s-adm") == "deputy"
    write_model(registry, {"decider": OLA, "deputy": ADM, "deputy_after_deadline": False})
    with pytest.raises(operating_model.NotYours, match="during a recorded absence.$"):
        operating_model.authority(registry, gate(), "s-adm")
    clock.at = BEFORE_DEADLINE
    absences = operating_model.Absences(registry.root, now=registry.now)
    absences.add(person={"sub": "s-ola", "name": "Ola Test"}, start=date(2026, 11, 9), end=date(2026, 11, 13),
                 by={"sub": "s-ola", "name": "Ola Test"}, note="Urlop")  # fmt: skip
    assert operating_model.authority(registry, gate(), "s-adm") == "deputy"
    assert operating_model.authority(registry, gate(), "s-ola") == "decider", "the decider may still decide"


def test_om07_a_protected_decision_goes_to_the_deputy_only_where_the_file_says_so(
    registry: Registry, clock: Clock
) -> None:
    clock.at = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)  # dawno po terminie
    write_model(registry, {"decider": OLA, "deputy": ADM})
    with pytest.raises(operating_model.NotYours, match="does not decide protected decisions"):
        operating_model.authority(registry, gate("B5"), "s-adm")
    with pytest.raises(operating_model.NotYours, match="does not decide protected"):
        operating_model.authority(registry, {"id": "PRB-1", "kind": "problem", "received_at": "2026-11-06T10:00:00Z"},
                                  "s-adm")  # fmt: skip
    write_model(registry, {"decider": OLA, "deputy": ADM, "types": {"gate.b5": {"deputy_protected": True}}})
    assert operating_model.authority(registry, gate("B5"), "s-adm") == "deputy"


def test_om08_a_service_owner_may_approve_where_the_type_allows_it_but_never_a_protected_one(
    registry: Registry,
) -> None:
    write_catalog(registry, EXAMPLE)
    Inbox(registry).receive(run_started(change="CHG-1"))  # CHG-1 dotyka ck-global/charging-app (Anna, zastępca Marek)
    write_model(registry, {"decider": OLA, "types": {"gate.b2": {"service_owner": "may"}}})
    assert operating_model.authority(registry, gate("B2"), ANNA) == "service_owner"
    with pytest.raises(operating_model.NotYours, match="Owners of the change's services may approve too"):
        operating_model.authority(registry, gate("B2"), "s-someone")
    with pytest.raises(operating_model.NotYours):
        operating_model.authority(registry, gate("B3"), ANNA)  # typ bez `may`: tylko informacja (AN4)
    write_model(registry, {"decider": OLA, "service_owner": "may"})
    with pytest.raises(operating_model.NotYours):
        operating_model.authority(registry, gate("B5"), ANNA)
    assert operating_model.authority(registry, gate("B4"), ANNA) == "service_owner"


def test_om09_an_escalated_item_is_decided_by_the_addressee_as_escalation(registry: Registry) -> None:
    item = _write_inbox_gate(registry)
    write_model(registry, {"decider": OLA})
    people = consult.People(registry.root, now=registry.now)
    people.seen(consult.Person("s-adm", "Adm Test"), decides=True, admin=True)
    escalate.Escalations(registry.root, now=registry.now).escalate(
        item, by=consult.Person("s-ola", "Ola Test"), to=consult.Person("s-adm", "Adm Test"), reason="Ryzyko.",
        people=people,
    )  # fmt: skip
    assert operating_model.recipients(registry, item) == [{"id": "s-adm", "name": "Adm Test"}]
    result = Inbox(registry).decide("evt-1", draft(ADM), outcome="changes_requested")
    assert registry.get(result["decision"]["id"])["authority"] == "escalation"


# --- nieobecności ---


def test_om10_absences_are_recorded_checked_and_cancelled(registry: Registry) -> None:
    store = operating_model.Absences(registry.root, now=registry.now)
    ola, adm = {"sub": "s-ola", "name": "Ola Test"}, {"sub": "s-adm", "name": "Adm Test"}
    with pytest.raises(ValueError, match="ends before"):
        store.add(person=ola, start=date(2026, 11, 12), end=date(2026, 11, 10), by=ola)
    with pytest.raises(ValueError, match="already over"):
        store.add(person=ola, start=date(2026, 11, 1), end=date(2026, 11, 2), by=ola)
    with pytest.raises(ValueError, match="at most 90 days"):
        store.add(person=ola, start=date(2026, 11, 9), end=date(2027, 3, 1), by=ola)
    entry = store.add(person=ola, start=date(2026, 11, 9), end=date(2026, 11, 13), by=ola, note="  Urlop  ")
    assert (entry["id"], entry["note"]) == ("abs-1", "Urlop")
    assert store.away("s-ola") and not store.away("s-adm")
    assert not store.away("s-ola", datetime(2026, 11, 14, 9, 0, tzinfo=UTC))
    with pytest.raises(PermissionError):
        store.cancel("abs-1", by={"sub": "s-3", "name": "Trzecia"}, admin=False)
    store.cancel("abs-1", by=adm, admin=True)
    assert not store.away("s-ola") and store.current() == []
    with pytest.raises(LookupError):
        store.cancel("abs-1", by=ola, admin=False)


# --- terminy i adresaci ---


def test_om11_the_type_deadline_is_stamped_on_a_new_item_and_drives_the_stages(registry: Registry) -> None:
    write_model(registry, {"decider": OLA, "types": {"gate.b2": {"business_days": 5}}})
    item = gate("B2")
    box = Inbox(registry)
    (registry.root / "inbox").mkdir(parents=True, exist_ok=True)
    box._write(item, overwrite=False)
    stored = box.get("evt-1")
    assert stored["business_days"] == 5
    assert waiting.deadline_days(stored) == 5
    assert dict(waiting.stages(stored))["overdue"] == datetime(2026, 11, 13, 10, 0, tzinfo=UTC)
    assert waiting.deadline_days(gate("B2")) == 2, "without the stamp: OM1"


def test_om12_you_decide_goes_to_the_decider_and_to_the_deputy_once_they_may_decide(
    registry: Registry, clock: Clock
) -> None:
    write_model(registry, {"decider": OLA, "deputy": ADM})
    assert operating_model.recipients(registry, gate()) == [OLA]
    clock.at = AFTER_DEADLINE
    assert operating_model.recipients(registry, gate()) == [OLA, ADM]
    assert operating_model.recipients(registry, gate("B5")) == [OLA], "protected: not the deputy"
    msg = waiting.message(gate(), waiting.ChannelsConfig(url=None), "overdue", [OLA, ADM])
    assert "to" not in msg, "only suite ids (UUID) go to DI Channels"
    anna = {"name": "Anna", "id": ANNA}
    msg = waiting.message(gate(), waiting.ChannelsConfig(url=None), "overdue", [anna, OLA, anna])
    assert msg["to"] == [ANNA]
    assert "to" not in waiting.message(gate(), waiting.ChannelsConfig(url=None))
    write_model(registry, "decider: [")
    assert operating_model.recipients(registry, gate()) == [], "a bad file: DI Channels sends as before"


def test_om13_check_deadlines_sends_the_recipients_to_di_channels(
    registry: Registry, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_inbox_gate(registry)
    write_model(registry, {"decider": OLA, "deputy": ADM})
    sent: list[dict[str, Any]] = []

    def notify(config: Any, item: Any, **kw: Any) -> dict[str, Any]:
        sent.append(kw)
        return {"status": "sent", "at": kw["at"]}

    monkeypatch.setattr(waiting, "notify", notify)
    box = Inbox(registry, channels=waiting.ChannelsConfig(url="http://channels.local", secret="s" * 32))
    box.check_deadlines(now=AFTER_DEADLINE)
    assert sent[-1]["stage"] == "overdue"
    assert sent[-1]["to"] == [OLA, ADM]


# --- konsola ---


@pytest.fixture
def app(registry: Registry, monkeypatch: pytest.MonkeyPatch) -> Any:
    console = Console(registry, FakeIssuer(), monkeypatch)
    yield console
    console.close()


def suite_people(app: Console) -> dict[str, str]:
    return {
        "adm": sign_in(app, "s-adm", "Adm Test", ["admin"]),
        "ola": sign_in(app, "s-ola", "Ola Test", ["editor"]),
    }


def decide(app: Console, session: str, item: dict[str, Any]) -> tuple[int, str]:
    form = {"loaded_at": item["received_at"], "statement": "Poprawki przed B2.", "why": "Za mało testów.",
            "outcome": "changes_requested"}  # fmt: skip
    status, _, body, _ = app.request("POST", "/inbox/evt-1/decide", cookie=session, form=form)
    return status, body


def test_om14_the_console_refuses_anyone_but_the_decider_and_says_who_decides(app: Console, registry: Registry) -> None:
    item = _write_inbox_gate(registry)
    write_model(registry, {"decider": OLA, "deputy": ADM})
    s = suite_people(app)
    _, _, page, _ = app.request("GET", "/inbox", cookie=s["adm"])
    assert "Decides here: Ola Test (operating model, gate.b2)" in page
    status, body = decide(app, s["adm"], item)
    assert status == 403 and "Decides here: Ola Test" in body
    assert decide(app, s["ola"], item)[0] == 200
    decision = registry.get(Inbox(registry).items(status="decided")[0]["decision"])
    assert (decision["decided_by_id"], decision["authority"]) == ("s-ola", "decider")


def test_om14b_the_gate_page_names_the_decider_and_hides_the_button_from_a_viewer(
    app: Console, registry: Registry
) -> None:
    _write_inbox_gate(registry)
    write_model(registry, {"decider": OLA, "deputy": ADM})
    s = suite_people(app)
    status, _, page, _ = app.request("GET", "/gate/evt-1", cookie=s["adm"])
    assert status == 200
    decides = page.split("<dt>Decides</dt>")[1].split("</dd>")[0]
    assert "Ola Test" in decides and '<span class="dis-avatar dd-avatar" aria-hidden="true">OT</span>' in decides
    assert '<span class="dis-tag">gate.b2</span>' in decides
    assert "Decides here: Ola Test (operating model, gate.b2)" in page
    # w trybie suity strona nie nosi tokenu: formularz i odsyłacze bez `?t=`, sesja jest w ciasteczku
    assert '<form id="dd-gate" method="post" action="/inbox/evt-1/decide?t=">' in page
    assert '<a class="dis-btn" href="/inbox">Cancel</a>' in page and '<a href="/trace/CHG-1">CHG-1</a>' in page
    viewer = sign_in(app, "s-wid", "Wid Test", ["viewer"])
    status, _, page, _ = app.request("GET", "/gate/evt-1", cookie=viewer)
    # widz czyta stronę bramki; przycisk i formularz chowa arkusz klasą na <body>, a zapis i tak odrzuca serwer
    assert status == 200 and '<body class="dis-app dd-read-only">' in page
    assert 'class="dis-btn--primary dd-decide-only"' in page
    form = {"loaded_at": "2026-11-06T10:00:00Z", "statement": "Tak.", "why": "Bo tak.", "outcome": "approved"}
    assert app.request("POST", "/inbox/evt-1/decide", cookie=viewer, form=form)[0] == 403
    assert app.request("GET", "/gate/evt-1")[0] == 302  # bez sesji: do logowania, jak każda strona
    status, headers, _, _ = app.request("GET", "/inbox/evt-1", cookie=s["ola"])
    assert status == 302 and headers["location"] == "/gate/evt-1"


def test_om15_the_operating_model_page_and_recording_an_absence(app: Console, registry: Registry) -> None:
    s = suite_people(app)
    _, _, page, _ = app.request("GET", "/operating-model", cookie=s["ola"])
    assert "No <code>operating-model.yaml</code>" in page
    write_model(registry, {"decider": OLA, "deputy": ADM, "types": {"gate.b3": {"business_days": 5}}})
    _, _, page, _ = app.request("GET", "/operating-model", cookie=s["ola"])
    assert "<code>gate.b3</code>" in page and "5 working days" in page and "Record absence" in page
    assert 'name="person"' not in page, "only an admin records someone else's absence"
    form = {"from": "2026-11-09", "to": "2026-11-13", "note": "Urlop"}
    assert app.request("POST", "/operating-model/absences", cookie=s["ola"], form=form)[0] == 303
    assert app.request("POST", "/operating-model/absences", cookie=s["ola"], form={**form, "person": "s-adm"})[0] == 403
    assert app.request("POST", "/operating-model/absences", cookie=s["ola"], form={"from": "x", "to": "y"})[0] == 400
    _, _, page, _ = app.request("GET", "/operating-model", cookie=s["adm"])
    assert "Ola Test: 2026-11-09 – 2026-11-13 · Urlop" in page and 'name="person"' in page
    item = _write_inbox_gate(registry)
    assert decide(app, s["adm"], item)[0] == 200, "the deputy decides while the decider is away"
    decision = registry.get(Inbox(registry).items(status="decided")[0]["decision"])
    assert decision["authority"] == "deputy"
    assert app.request("POST", "/operating-model/absences/abs-1/cancel", cookie=s["ola"], form={})[0] == 303
    assert operating_model.Absences(registry.root, now=registry.now).current() == []


def test_om16_triage_follows_the_operating_model(app: Console, registry: Registry) -> None:
    write_model(registry, {"decider": OLA, "deputy": ADM})
    s = suite_people(app)
    form = {"outcome": "accepted", "statement": "Robimy.", "why": "Częsty problem."}
    status, _, body, _ = app.request("POST", "/problems/PRB-1/triage", cookie=s["adm"], form=form)
    assert status == 403 and "operating model, triage" in body


# --- polecenie ---


def test_om17_records_check_and_show(registry: Registry, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as missing:
        records.main(["operating-model", "check"])
    assert missing.value.code == 2
    write_model(registry, {"decider": OLA, "deputy": ADM, "types": {"gate.b3": {"business_days": 5}}})
    records.main(["operating-model", "check"])
    assert "decydent Ola Test, zastępca Adm Test, wyjątków dla typów: 1" in capsys.readouterr().out
    records.main(["operating-model", "show"])
    shown = json.loads(capsys.readouterr().out)
    assert [r["type"] for r in shown["types"]] == ["(default)", "gate.b3"]
    assert shown["absences"] == []
    write_model(registry, {"decider": {"name": "Ola"}})
    with pytest.raises(SystemExit) as bad:
        records.main(["operating-model", "check"])
    assert bad.value.code == 1


# --- edycja w konsoli ---


def page(app: Console, session: str, query: str = "") -> str:
    status, _, body, _ = app.request("GET", f"/operating-model{query}", cookie=session)
    assert status == 200
    return body


def post_rule(app: Console, session: str, form: dict[str, str], remove: bool = False) -> tuple[int, str]:
    path = "/operating-model/rule/remove" if remove else "/operating-model/rule"
    status, _, body, _ = app.request("POST", path, cookie=session, form=form)
    return status, body


def test_om18_an_admin_creates_the_model_in_the_console_and_the_change_is_kept(
    app: Console, registry: Registry
) -> None:
    s = suite_people(app)
    assert "Save default rule" not in page(app, s["ola"]), "only an admin edits"
    assert "Save default rule" in page(app, s["adm"])
    assert post_rule(app, s["ola"], {"base": "", "decider": "s-ola"})[0] == 403
    form = {"base": "", "decider": "s-ola", "deputy": "s-adm", "after": "1", "service_owner": "may"}
    assert post_rule(app, s["adm"], form)[0] == 303
    model = operating_model.load(registry)
    assert model is not None
    assert (model["decider"], model["deputy"], model["service_owner"]) == (OLA, ADM, "may")
    assert model["updated_at"] == "2026-11-09T12:00:00Z" and "deputy_after_deadline" not in model
    entry = operating_model.history(registry)[0]
    assert entry["by"] == {"sub": "s-adm", "name": "Adm Test"} and entry["before"] is None
    assert entry["what"].startswith("set the default rule: decider Ola Test, deputy Adm Test")
    assert "set the default rule" in page(app, s["adm"])
    item = _write_inbox_gate(registry)
    assert decide(app, s["adm"], item)[0] == 403, "the new model decides at once"


def test_om19_a_type_rule_is_set_edited_and_removed(app: Console, registry: Registry) -> None:
    s = suite_people(app)
    write_model(registry, {"updated_at": "2026-11-01T00:00:00Z", "decider": OLA})
    form = {"base": "2026-11-01T00:00:00Z", "type": "gate.b3", "decider": "s-adm", "deputy": "-",
            "protected": "", "service_owner": "", "business_days": "5"}  # fmt: skip
    assert post_rule(app, s["adm"], form)[0] == 303
    model = operating_model.load(registry)
    assert model is not None
    assert model["types"] == {"gate.b3": {"decider": ADM, "deputy": None, "business_days": 5}}
    body = page(app, s["adm"], "?type=gate.b3")
    assert 'value="gate.b3"' in body and '<option value="-" selected>none</option>' in body
    assert '<a href="/operating-model?type=gate.b3">Edit</a>' in body
    gone = {"base": model["updated_at"], "type": "gate.b3"}
    assert post_rule(app, s["adm"], gone, remove=True)[0] == 303
    model = operating_model.load(registry)
    assert model is not None and "types" not in model
    assert post_rule(app, s["adm"], {**gone, "base": model["updated_at"]}, remove=True)[0] == 404
    assert [e["what"] for e in operating_model.history(registry)][:2] == [
        "removed the rule for gate.b3",
        "set the rule for gate.b3: decider Adm Test, deputy none, business days 5",
    ]


def test_om20_a_stale_page_a_bad_rule_or_an_unknown_person_changes_nothing(app: Console, registry: Registry) -> None:
    s = suite_people(app)
    path = write_model(registry, {"decider": OLA})
    before = path.read_text(encoding="utf-8")
    status, body = post_rule(app, s["adm"], {"base": "", "decider": "s-adm"})
    assert status == 409 and "reload" in body, "a hand-written file without updated_at needs its own base"
    assert post_rule(app, s["adm"], {"base": "unstamped", "decider": "s-x"})[0] == 400
    status, body = post_rule(app, s["adm"], {"base": "unstamped", "decider": "s-ola", "deputy": "s-ola"})
    assert status == 400 and "zastępca to ta sama osoba" in body
    assert post_rule(app, s["adm"], {"base": "unstamped", "type": "Bad Type", "decider": "s-adm"})[0] == 400
    assert post_rule(app, s["adm"], {"base": "unstamped", "decider": "s-ola", "business_days": "x"})[0] == 400
    assert path.read_text(encoding="utf-8") == before and operating_model.history(registry) == []
    write_model(registry, "decider: 1\n")
    assert post_rule(app, s["adm"], {"base": "unstamped", "decider": "s-ola"})[0] == 400, "a bad file is fixed by hand"


def test_om21_a_model_from_the_env_path_is_read_only_here(
    app: Console, registry: Registry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = suite_people(app)
    elsewhere = tmp_path / "om.yaml"
    elsewhere.write_text(yaml.safe_dump({"decider": OLA}), encoding="utf-8")
    monkeypatch.setenv(operating_model.ENV_PATH, str(elsewhere))
    assert "Save default rule" not in page(app, s["adm"])
    status, body = post_rule(app, s["adm"], {"base": "unstamped", "decider": "s-adm"})
    assert status == 409 and operating_model.ENV_PATH in body


def test_om22_two_saves_in_one_second_get_different_versions(registry: Registry) -> None:
    by = {"sub": "s-adm", "name": "Adm Test"}
    first = operating_model.save(registry, {"decider": OLA}, by=by, base="", what="a")
    second = operating_model.save(registry, {"decider": ADM}, by=by, base=first["updated_at"], what="b")
    assert second["updated_at"] > first["updated_at"]
    with pytest.raises(operating_model.Conflict):
        operating_model.save(registry, {"decider": OLA}, by=by, base=first["updated_at"], what="c")
    with pytest.raises(operating_model.InvalidModel, match="set the default decider first"):
        operating_model.with_rule(None, "gate.b3", {})
