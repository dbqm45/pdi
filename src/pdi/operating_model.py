"""Operating model w konfiguracji (N1 planu budowy suity §3b; `docs/16-operating-model.md`, OM3).

Plik `operating-model.yaml` w katalogu rejestru (obok `autonomy.yaml` i `service-catalog.yaml`) albo pod ścieżką
z `PDI_OPERATING_MODEL` mówi, kto decyduje przy każdym typie decyzji (typy jak w decyzji: `gate.b1`, `gate.b3`,
`flag.stage_advance`, `triage`, `outcome.assessment`, …), kto go zastępuje, czy zastępca może po terminie, czy
właściciel usługi z katalogu (AN4) może zatwierdzać i jaki termin ma typ, gdy inny niż w OM1:

    updated_at: 2026-12-07T09:00:00Z
    decider: {name: Ola, id: <sub w usłudze tożsamości suity>}   # domyślny decydent każdego typu
    deputy: {name: Marek, id: <sub>}                              # opcjonalnie
    deputy_after_deadline: true                                   # domyślnie true
    types:                                                        # opcjonalnie: wyjątki per typ
      gate.b3: {decider: {...}, deputy: null, business_days: 5, service_owner: may}
      gate.b5: {deputy_protected: true}

Bez pliku pdi działa jak przed N1: decyduje każdy z rolą `editor` albo `admin`, decyzja nie dostaje `authority`.
Z plikiem decyzję na pozycji skrzynki może podjąć tylko (pole `authority` w decyzji, kontrakt 0.34.0):

- `escalation` — adresat eskalacji (OM2; sprawdza `pdi.escalate`, pierwszeństwo przed resztą);
- `decider` — decydent typu;
- `deputy` — zastępca typu w czasie zapisanej nieobecności decydenta (`absences.json`) albo od terminu pozycji
  (`deputy_after_deadline`); przy typie chronionym tylko z `deputy_protected: true`;
- `service_owner` — właściciel albo zastępca usługi zmiany z katalogu usług (AN4), gdy typ ma
  `service_owner: may`; nigdy przy typie chronionym. `must` (drugie zatwierdzenie) świadomie nie istnieje: wymaga
  zatwierdzeń wieloosobowych w kontrakcie i w tf, wraca przy pierwszym drugim zespole (OM §9).

Reakcja na incydent (`incident.response`, AN2) bez własnej reguły w `types` idzie do właściciela pierwszej usługi
incydentu z katalogu, który ma `id`, a do jego zastępcy tylko w czasie zapisanej nieobecności właściciela (decyzja 6
planu AN2); bez takiego właściciela do decydenta domyślnego. Bez pliku decyduje każdy z rolą decydującą, ale
powiadomienie idzie do tego samego właściciela.

Osoby wskazuje `id` (`sub` z DI Identity): bez niego nie da się sprawdzić, kto klika w konsoli. Rola `editor` albo
`admin` w DI Decision jest dalej potrzebna (konsola odmawia wcześniej); plik jej nie nadaje.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, TypeAlias

import yaml
from jsonschema import Draft202012Validator

from pdi import contract, escalate, guardian, service_catalog
from pdi.consult import _write_json
from pdi.registry import Registry

MODEL_FILE = "operating-model.yaml"
ENV_PATH = "PDI_OPERATING_MODEL"
ABSENCES_FILE = "absences.json"
AUTHORITIES = ("decider", "deputy", "escalation", "service_owner")
SERVICE_OWNER = ("inform", "may")
_ONE_SECOND = timedelta(seconds=1)

Model: TypeAlias = dict[str, Any]

_PERSON = {
    "type": "object",
    "additionalProperties": False,
    "required": ["name", "id"],
    "properties": {
        "name": {"type": "string", "minLength": 1, "maxLength": 120},
        "id": {"type": "string", "minLength": 1, "maxLength": 255},
    },
}
_RULE_FIELDS = {
    "decider": _PERSON,
    "deputy": {"oneOf": [_PERSON, {"type": "null"}]},
    "deputy_protected": {"type": "boolean"},
    "service_owner": {"enum": list(SERVICE_OWNER)},
    "business_days": {"type": "integer", "minimum": 1, "maximum": 20},
}
SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": ["decider"],
    "properties": {
        "updated_at": {"type": "string", "pattern": r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$"},
        "deputy_after_deadline": {"type": "boolean"},
        **_RULE_FIELDS,
        "types": {
            "type": "object",
            "maxProperties": 100,
            "propertyNames": {"pattern": r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$", "maxLength": 80},
            "additionalProperties": {"type": "object", "additionalProperties": False, "properties": _RULE_FIELDS},
        },
    },
}


class InvalidModel(ValueError):
    """Operating model niezgodny ze schematem albo z regułami, których schemat nie wyraża."""


class NotYours(PermissionError):
    """Tej osobie operating model nie pozwala zdecydować o tej pozycji; komunikat mówi, kto decyduje."""


@dataclass(frozen=True)
class Rule:
    """Reguła jednego typu decyzji: wartości z `types.<typ>` nałożone na wartości domyślne pliku."""

    decision_type: str | None
    decider: dict[str, str]
    deputy: dict[str, str] | None
    deputy_after_deadline: bool
    deputy_protected: bool
    service_owner: str
    business_days: int | None
    protected: bool


def model_path(registry: Registry) -> Path:
    """`PDI_OPERATING_MODEL`, gdy ustawiona, inaczej `operating-model.yaml` w katalogu rejestru."""
    custom = os.environ.get(ENV_PATH, "").strip()
    return Path(custom) if custom else registry.root / MODEL_FILE


def _plain(value: Any) -> Any:
    if isinstance(value, datetime):
        at = value if value.tzinfo else value.replace(tzinfo=UTC)
        return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def _deputy(model: Model, own: dict[str, Any]) -> dict[str, str] | None:
    """Zastępca typu: `types.<typ>.deputy` (także `null` = bez zastępcy), inaczej domyślny."""
    deputy = own["deputy"] if "deputy" in own else model.get("deputy")
    return dict(deputy) if deputy else None


def problems(data: Any) -> list[str]:
    """Wszystko, co jest nie tak z plikiem (pusta lista = poprawny): schemat, potem zastępca różny od decydenta."""
    if not isinstance(data, dict):
        return ["(obiekt): oczekiwany obiekt z co najmniej `decider`"]
    found = []
    for e in sorted(Draft202012Validator(SCHEMA).iter_errors(data), key=lambda e: list(e.absolute_path)):
        where = ".".join(str(p) for p in e.absolute_path) or "(obiekt)"
        found.append(f"{where}: {e.message}")
    if found:
        return found
    rules = [("(domyślnie)", data), *((f"types.{t}", own) for t, own in (data.get("types") or {}).items())]
    for where, own in rules:
        decider = own.get("decider") or data["decider"]
        deputy = _deputy(data, own)
        if deputy and deputy["id"] == decider["id"]:
            found.append(f"{where}: zastępca to ta sama osoba co decydent")
    return found


def load(registry: Registry) -> Model | None:
    """Operating model organizacji; None, gdy pliku nie ma. Zły plik to `InvalidModel` ze wszystkimi problemami."""
    path = model_path(registry)
    if not path.is_file():
        return None
    try:
        data = _plain(yaml.safe_load(path.read_text(encoding="utf-8")))
    except yaml.YAMLError as e:
        raise InvalidModel(f"{path.name}: to nie jest poprawny YAML ani JSON ({e.__class__.__name__}).") from e
    found = problems(data)
    if found:
        raise InvalidModel(f"{path.name}: " + "; ".join(found))
    model: Model = data
    return model


def decision_type_of(item: dict[str, Any]) -> str | None:
    """Typ decyzji pozycji skrzynki, ten sam, który dostanie decyzja (`Inbox._decision_type`)."""
    from pdi.inbox import _decision_type  # skrzynka importuje ten moduł

    gate = str(item.get("gate") or "") if item.get("kind") == "gate" else ""
    if gate.startswith("stage:"):
        return "flag.stage_advance"
    return _decision_type({**item, "event": item.get("event") or {"type": ""}}, gate)


def is_protected(item: dict[str, Any], decision_type: str | None) -> bool:
    """Typ chroniony: z polityki autonomii kontraktu (DA2) albo z OM1 §2 (triaż, ocena skutku, B5)."""
    return escalate.protected(item) or decision_type in contract.settings()["autonomy"]["protected_types"]


def rule_for(model: Model, item: dict[str, Any]) -> Rule:
    """Reguła typu decyzji pozycji: `types.<typ>` nałożone na domyślne. Przegląd podstawy decyzji (strażnik
    założeń) bez własnej reguły `decision.basis_review` idzie do decydenta typu przeglądanej decyzji."""
    dtype = decision_type_of(item)
    types = model.get("types") or {}
    reviewed = item.get("reviewed_type") if item.get("kind") == guardian.KIND else None
    if reviewed and dtype not in types and reviewed in types:
        dtype = str(reviewed)
    own = types.get(dtype or "", {})
    owner = _incident_owner(item) if dtype not in types else None
    if owner is not None:  # AN2: bez reguły typu decyduje właściciel usługi incydentu, zastępca tylko pod nieobecność
        return Rule(
            decision_type=dtype,
            decider=owner["owner"],
            deputy=owner.get("deputy"),
            deputy_after_deadline=False,
            deputy_protected=True,
            service_owner="inform",
            business_days=model.get("business_days"),
            protected=is_protected(item, dtype),
        )
    return Rule(
        decision_type=dtype,
        decider=dict(own.get("decider") or model["decider"]),
        deputy=_deputy(model, own),
        deputy_after_deadline=bool(model.get("deputy_after_deadline", True)),
        deputy_protected=bool(own.get("deputy_protected", model.get("deputy_protected", False))),
        service_owner=str(own.get("service_owner", model.get("service_owner", "inform"))),
        business_days=own.get("business_days", model.get("business_days")),
        protected=is_protected(item, dtype),
    )


def _incident_owner(item: dict[str, Any]) -> dict[str, Any] | None:
    """Właściciel (i zastępca) pierwszej usługi incydentu z `id` w suicie, z katalogu zapisanego w pozycji."""
    if item.get("kind") != "incident":
        return None
    for row in item.get("owners") or []:
        owner = row.get("owner") if isinstance(row, dict) else None
        if isinstance(owner, dict) and owner.get("id"):
            deputy = row.get("deputy")
            pick = {"owner": {"name": str(owner.get("name") or owner["id"]), "id": str(owner["id"])}}
            if isinstance(deputy, dict) and deputy.get("id") and deputy["id"] != owner["id"]:
                pick["deputy"] = {"name": str(deputy.get("name") or deputy["id"]), "id": str(deputy["id"])}
            return pick
    return None


# --- nieobecności (OM1 §5.3: zapisywane, nie domyślane) ---


def _iso(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Absences:
    """Zapisane nieobecności decydentów: `absences.json` w rejestrze. W tym czasie decyduje zastępca typu."""

    MAX_DAYS = 90
    MAX_NOTE = 300

    def __init__(self, root: Path, *, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.path = root / ABSENCES_FILE
        self.now = now
        self._lock = threading.Lock()

    def _load(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        data = json.loads(self.path.read_text(encoding="utf-8"))
        return [a for a in data if isinstance(a, dict)] if isinstance(data, list) else []

    def all(self) -> list[dict[str, Any]]:
        return self._load()

    def add(
        self, *, person: dict[str, str], start: date, end: date, by: dict[str, str], note: str = ""
    ) -> dict[str, Any]:
        """Nieobecność osoby od `start` do `end` włącznie (daty w UTC); zapisuje ją sama osoba albo admin."""
        note = " ".join(str(note or "").split())
        today = self.now().astimezone(UTC).date()
        if end < start:
            raise ValueError("the absence ends before it starts")
        if end < today:
            raise ValueError("the absence is already over")
        if (end - start).days + 1 > self.MAX_DAYS:
            raise ValueError(f"at most {self.MAX_DAYS} days at a time")
        if len(note) > self.MAX_NOTE:
            raise ValueError(f"the note is too long (up to {self.MAX_NOTE} characters)")
        with self._lock:
            entries = self._load()
            entry = {
                "id": f"abs-{len(entries) + 1}",
                "person": {"sub": person["sub"], "name": person["name"]},
                "from": start.isoformat(),
                "to": end.isoformat(),
                "by": {"sub": by["sub"], "name": by["name"]},
                "at": _iso(self.now()),
            }
            if note:
                entry["note"] = note
            _write_json(self.path, [*entries, entry])
            return entry

    def cancel(self, absence_id: str, *, by: dict[str, str], admin: bool) -> None:
        """Odwołanie nieobecności: przez tę osobę albo admina."""
        with self._lock:
            entries = self._load()
            for a in entries:
                if a.get("id") == absence_id and not a.get("cancelled_at"):
                    if a["person"]["sub"] != by["sub"] and not admin:
                        raise PermissionError("only the absent person or an admin cancels an absence")
                    a["cancelled_at"] = _iso(self.now())
                    a["cancelled_by"] = {"sub": by["sub"], "name": by["name"]}
                    _write_json(self.path, entries)
                    return
        raise LookupError("no such absence")

    def away(self, sub: str, at: datetime | None = None) -> bool:
        """Czy osoba ma zapisaną nieobecność w dniu `at` (UTC)."""
        day = (at or self.now()).astimezone(UTC).date().isoformat()
        return any(
            a["person"]["sub"] == sub and a["from"] <= day <= a["to"] and not a.get("cancelled_at")
            for a in self._load()
        )

    def current(self, at: datetime | None = None) -> list[dict[str, Any]]:
        """Nieobecności trwające albo przyszłe, nieodwołane."""
        day = (at or self.now()).astimezone(UTC).date().isoformat()
        return [a for a in self._load() if a["to"] >= day and not a.get("cancelled_at")]


# --- kto decyduje ---


def _overdue_at(item: dict[str, Any]) -> datetime | None:
    from pdi import waiting

    if not item.get("received_at"):
        return None
    return dict(waiting.stages(item)).get("overdue")


def _owner_ids(registry: Registry, item: dict[str, Any]) -> list[dict[str, str]]:
    """Właściciele i zastępcy usług zmiany z katalogu (AN4), z `id`."""
    if not item.get("change"):
        return []
    out = []
    for row in service_catalog.owners_of_change(registry, str(item["change"]))["services"]:
        for role in ("owner", "deputy"):
            person = row.get(role)
            if person and person.get("id"):
                out.append({"name": person["name"], "id": person["id"]})
    return out


def deputy_may(rule: Rule, item: dict[str, Any], absences: Absences, now: datetime) -> str | None:
    """Dlaczego zastępca może teraz zdecydować (`absence` / `overdue`), albo None."""
    if rule.deputy is None or (rule.protected and not rule.deputy_protected):
        return None
    if absences.away(rule.decider["id"], now):
        return "absence"
    overdue = _overdue_at(item)
    if rule.deputy_after_deadline and overdue is not None and now >= overdue:
        return "overdue"
    return None


def authority(registry: Registry, item: dict[str, Any], sub: str | None) -> str | None:
    """Z jakiego tytułu osoba `sub` może zdecydować o pozycji: `decider`, `deputy`, `service_owner`; None bez
    operating modelu (decyduje każdy z rolą decydującą). Eskalację sprawdza wcześniej skrzynka.

    Raises:
        NotYours: operating model wskazuje kogoś innego; komunikat mówi kogo.
        InvalidModel: plik jest zły — nikt nie decyduje, dopóki go nie poprawią (bezpieczniej niż zgadywać).
    """
    model = load(registry)
    if model is None:
        return None
    rule = rule_for(model, item)
    if sub and sub == rule.decider["id"]:
        return "decider"
    now = registry.now()
    absences = Absences(registry.root, now=registry.now)
    if sub and rule.deputy and sub == rule.deputy["id"] and deputy_may(rule, item, absences, now):
        return "deputy"
    owners = _owner_ids(registry, item) if sub and rule.service_owner == "may" and not rule.protected else []
    if any(p["id"] == sub for p in owners):
        return "service_owner"
    raise NotYours(refusal(rule, item, absences, now))


def refusal(rule: Rule, item: dict[str, Any], absences: Absences, now: datetime) -> str:
    """„Decides here: …” — kto i kiedy może zdecydować o tej pozycji (dla konsoli, po angielsku jak jej komunikaty)."""
    who = f"Decides here: {rule.decider['name']} (operating model, {rule.decision_type or 'this item'})"
    if rule.deputy is None:
        tail = "; no deputy."
    elif rule.protected and not rule.deputy_protected:
        tail = f"; the deputy {rule.deputy['name']} does not decide protected decisions."
    elif deputy_may(rule, item, absences, now):
        tail = f"; now also the deputy {rule.deputy['name']}."
    else:
        when = "during a recorded absence" + (" or after the deadline" if rule.deputy_after_deadline else "")
        tail = f"; the deputy {rule.deputy['name']} {when}."
    if rule.service_owner == "may" and not rule.protected:
        tail += " Owners of the change's services may approve too."
    return who + tail


def check(registry: Registry, item: dict[str, Any], draft: dict[str, Any]) -> dict[str, Any]:
    """Szkic decyzji z `authority`, gdy operating model jest; bez niego bez zmian. `NotYours`, gdy to nie ta osoba."""
    if draft.get("escalation") and not draft["escalation"].get("returned_at"):
        return {**draft, "authority": "escalation"} if load(registry) is not None else draft
    found = authority(registry, item, draft.get("decided_by_id"))
    return {**draft, "authority": found} if found else draft


def recipients(registry: Registry, item: dict[str, Any], now: datetime | None = None) -> list[dict[str, str]]:
    """Komu „decydujesz” o tej pozycji teraz (N5 + N1): decydent typu, a zastępca też w czasie nieobecności
    decydenta albo od terminu (`deputy_after_deadline`); adresat eskalacji zamiast nich. Pusto bez operating modelu
    albo przy złym pliku (wtedy DI Channels wysyła zatwierdzającemu jak dotąd)."""
    holder = escalate.Escalations(registry.root, now=registry.now).view(str(item.get("id") or ""))
    if holder and not holder.get("returned_at"):
        return [{"id": holder["to"]["sub"], "name": holder["to"]["name"]}]
    try:
        model = load(registry)
    except InvalidModel:
        return []
    if model is None:
        return _author(item) or _owner_now(registry, item, now)
    rule = rule_for(model, item)
    out = [dict(rule.decider)]
    if rule.deputy and deputy_may(rule, item, Absences(registry.root, now=registry.now), now or registry.now()):
        out.append(dict(rule.deputy))
    return out


def _author(item: dict[str, Any]) -> list[dict[str, str]]:
    """Bez operating modelu przegląd podstawy decyzji idzie do autora decyzji, gdy ma on `sub` w suicie."""
    if item.get("kind") != guardian.KIND or not item.get("decider_id"):
        return []
    return [{"id": str(item["decider_id"]), "name": str(item.get("decider") or item["decider_id"])}]


def _owner_now(registry: Registry, item: dict[str, Any], now: datetime | None) -> list[dict[str, str]]:
    """Bez operating modelu reakcja na incydent idzie do właściciela usługi, a pod jego nieobecność do zastępcy."""
    found = _incident_owner(item)
    if found is None:
        return []
    away = Absences(registry.root, now=registry.now).away(found["owner"]["id"], now or registry.now())
    return [dict(found["deputy"] if away and found.get("deputy") else found["owner"])]


def business_days(registry: Registry, item: dict[str, Any]) -> int | None:
    """Termin typu z operating modelu (dni robocze), gdy plik go podaje; None — termin z OM1."""
    try:
        model = load(registry)
    except InvalidModel:
        return None
    return rule_for(model, item).business_days if model is not None else None


def summary(model: Model) -> list[dict[str, Any]]:
    """Wiersze „typ → decydent, zastępca, termin, właściciel usługi” do pokazania (konsola, `show`)."""
    rows = [{"type": "(default)", **_row(model, model)}]
    for dtype, own in sorted((model.get("types") or {}).items()):
        rows.append({"type": dtype, **_row(model, own)})
    return rows


def _row(model: Model, own: dict[str, Any]) -> dict[str, Any]:
    deputy = _deputy(model, own)
    return {
        "decider": (own.get("decider") or model["decider"])["name"],
        "deputy": deputy["name"] if deputy else None,
        "deputy_protected": bool(own.get("deputy_protected", model.get("deputy_protected", False))),
        "service_owner": own.get("service_owner", model.get("service_owner", "inform")),
        "business_days": own.get("business_days", model.get("business_days")),
    }


# --- edycja w konsoli (krok 1 edycji, przyjęty 2026-12-07; docelowo Admin Console, AC3) ---

HISTORY_FILE = "operating-model-history.jsonl"
HISTORY_SHOWN = 20


class Conflict(RuntimeError):
    """Plik zmienił się od chwili, gdy osoba otworzyła formularz; trzeba przeładować stronę."""


class NotEditable(RuntimeError):
    """Pliku nie zmienia się w konsoli: leży poza rejestrem (`PDI_OPERATING_MODEL`)."""


def known_types() -> list[str]:
    """Typy decyzji, które pdi nadaje pozycjom skrzynki (podpowiedzi w formularzu; inne nazwy też wolno)."""
    from pdi.inbox import _DECISION_TYPE

    gates = [f"gate.b{n}" for n in range(1, 6)] + ["gate.design_review"]
    return sorted({*gates, "flag.stage_advance", *_DECISION_TYPE.values()})


def editable(registry: Registry) -> bool:
    """Konsola zmienia tylko plik w rejestrze; plik spod `PDI_OPERATING_MODEL` zmienia ten, kto nim zarządza."""
    return not os.environ.get(ENV_PATH, "").strip()


def with_rule(model: Model | None, decision_type: str | None, rule: dict[str, Any]) -> Model:
    """Nowy model z regułą domyślną (`decision_type` None) albo typu zastąpioną przez `rule`.

    Reguła domyślna: `decider` (wymagany), `deputy` (osoba albo None), `deputy_after_deadline`, `deputy_protected`,
    `service_owner`, `business_days` (None = OM1). Reguła typu: tylko pola, które typ zmienia; brak pola = jak
    domyślnie, `deputy: None` = typ bez zastępcy. Wynik sprawdza dopiero `save()`."""
    out: Model = json.loads(json.dumps(model or {}))
    out.pop("updated_at", None)
    if decision_type is None:
        for key in ("decider", "deputy", "deputy_after_deadline", "deputy_protected", "service_owner", "business_days"):
            out.pop(key, None)
        out["decider"] = rule["decider"]
        if rule.get("deputy"):
            out["deputy"] = rule["deputy"]
        if rule.get("deputy_after_deadline") is False:
            out["deputy_after_deadline"] = False
        if rule.get("deputy_protected"):
            out["deputy_protected"] = True
        if rule.get("service_owner", "inform") != "inform":
            out["service_owner"] = rule["service_owner"]
        if rule.get("business_days") is not None:
            out["business_days"] = rule["business_days"]
        return out
    if not out.get("decider"):
        raise InvalidModel("set the default decider first")
    types = dict(out.get("types") or {})
    types[decision_type] = {k: v for k, v in rule.items() if k in _RULE_FIELDS}
    out["types"] = dict(sorted(types.items()))
    return out


def without_type(model: Model, decision_type: str) -> Model:
    """Nowy model bez wyjątku dla typu (typ wraca do reguły domyślnej)."""
    out: Model = json.loads(json.dumps(model))
    out.pop("updated_at", None)
    types = dict(out.get("types") or {})
    if types.pop(decision_type, None) is None:
        raise LookupError(f"no rule for {decision_type}")
    if types:
        out["types"] = types
    else:
        out.pop("types", None)
    return out


_save_lock = threading.Lock()


def save(registry: Registry, model: Model, *, by: dict[str, str], base: str | None, what: str) -> Model:
    """Zapis modelu z konsoli: sprawdzony jak `check`, z nowym `updated_at` i wpisem w historii (kto, kiedy, co,
    plik przed i po). `base` to `updated_at` pliku, który osoba widziała (pusty, gdy pliku nie było).

    Raises:
        NotEditable: plik spod `PDI_OPERATING_MODEL`.
        Conflict: ktoś zmienił plik w międzyczasie.
        InvalidModel: obecny albo nowy model jest zły (plik zostaje bez zmian).
    """
    if not editable(registry):
        raise NotEditable(f"the operating model comes from {ENV_PATH}; change it where it is managed")
    path = model_path(registry)
    with _save_lock:
        before = load(registry)  # zły plik poprawia się ręcznie (`check` mówi co); konsola go nie nadpisuje
        old_text = path.read_text(encoding="utf-8") if path.is_file() else None
        current = (before or {}).get("updated_at")
        if before is not None and not current:
            current = "unstamped"  # plik bez `updated_at`, pisany ręcznie
        if (base or None) != current:
            raise Conflict("the operating model changed since you opened the page; reload it")
        stamp = _iso(registry.now())
        if current not in (None, "unstamped") and stamp <= current:  # dwie zmiany w jednej sekundzie muszą się różnić
            stamp = _iso(datetime.strptime(current, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC) + _ONE_SECOND)
        new: Model = {"updated_at": stamp, **{k: v for k, v in model.items() if k != "updated_at"}}
        found = problems(new)
        if found:
            raise InvalidModel("; ".join(found))
        text = yaml.safe_dump(new, allow_unicode=True, sort_keys=False)
        _write_text(path, text)
        entry = {"at": stamp, "by": {"sub": by["sub"], "name": by["name"]}, "what": what,
                 "before": old_text, "after": text}  # fmt: skip
        with (registry.root / HISTORY_FILE).open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return new


def history(registry: Registry, limit: int = HISTORY_SHOWN) -> list[dict[str, Any]]:
    """Ostatnie zmiany modelu z konsoli, najnowsze pierwsze."""
    path = registry.root / HISTORY_FILE
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, dict):
            out.append(entry)
    return out[::-1][:limit]


def _write_text(path: Path, text: str) -> None:
    import tempfile

    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
