"""Model operacyjny dla konsoli suity (Admin Console, etap AC3; dbqm45/di-identity docs/plan-admin-console-ac3.md).

Kontrakt suity 0.36.0 (`operating-model.schema.json`): odbiornik odpowiada na `GET` i `PUT
/api/suite/operating-model?organization=<alias>` tylko z `PDI_SUITE_ADMIN_SECRET` (ten sam co
`OPERATING_MODEL_SECRET_DI_DECISION` w di-identity, co najmniej 32 znaki, inny niż `PDI_SUITE_CONNECTIONS_SECRET`) i
`PDI_SUITE_ORGANIZATION`; bez nich tras nie ma (404), a pdi niczego nie traci (DS2): jego konsola dalej zmienia model.
Podpis konsoli: `X-DI-Timestamp` i `X-DI-Signature: v1=<hex HMAC-SHA256(sekret, "<timestamp>.<METODA>.<ścieżka z
zapytaniem>.<treść>")>`, okno 5 minut. Powtórzony podpisany `PUT` odpada na `base` (409), bo zapis zmienia `updated_at`.

pdi ufa podpisowi konsoli i autorowi z podpisanej treści (decyzja 2 planu AC3): rolę `di-decision:admin` autora
sprawdza konsola. Zapis idzie przez `operating_model.save()`, jak zmiana z konsoli pdi: model sprawdzony, nieaktualny
`base` odrzucony, wpis w historii z autorem i dopiskiem „via Admin Console”. Odpowiedź (`$defs.state`) nie niesie treści
pliku przed i po ani powodu złego pliku: tylko stałe zdania z tego modułu.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any

from pdi import operating_model
from pdi.registry import Registry
from pdi.suite_connections import MIN_SECRET_LENGTH

MODEL_PATH = "/api/suite/operating-model"
VIA = " (via Admin Console)"
_ORG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
INVALID_TEXT = "The operating model file is invalid: fix it in DI Decision (pdi-records operating-model check)."
MANAGED_TEXT = "The operating model comes from PDI_OPERATING_MODEL: change it where it is managed."


@dataclass(frozen=True)
class AdminLink:
    organization: str
    secret: str = field(repr=False)

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> AdminLink | None:
        """`None` bez sekretu; błąd konfiguracji (`ValueError`) dla za krótkiego sekretu, braku organizacji albo
        sekretu równego sekretowi podsumowania połączeń (zapis to więcej niż odczyt stanu)."""
        e = os.environ if env is None else env
        secret = (e.get("PDI_SUITE_ADMIN_SECRET") or "").strip()
        organization = (e.get("PDI_SUITE_ORGANIZATION") or "").strip()
        if not secret:
            return None
        if len(secret) < MIN_SECRET_LENGTH:
            raise ValueError(f"PDI_SUITE_ADMIN_SECRET musi mieć co najmniej {MIN_SECRET_LENGTH} znaki.")
        if not _ORG.match(organization):
            raise ValueError("PDI_SUITE_ADMIN_SECRET wymaga PDI_SUITE_ORGANIZATION (alias organizacji suity).")
        if secret == (e.get("PDI_SUITE_CONNECTIONS_SECRET") or "").strip():
            raise ValueError("PDI_SUITE_ADMIN_SECRET musi być inny niż PDI_SUITE_CONNECTIONS_SECRET.")
        return cls(organization=organization, secret=secret)


class BadUpdate(Exception):
    """Odmowa zapisu z konsoli: kod HTTP, krótki powód i (przy 422) problemy modelu."""

    def __init__(self, status: int, message: str, problems: list[str] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.problems = problems or []


def _short(value: Any, limit: int) -> str:
    text = str(value or "").strip() or "?"
    return text if len(text) <= limit else text[: limit - 1] + "…"


def console_state(registry: Registry, organization: str) -> dict[str, Any]:
    """Odpowiedź dla konsoli (`$defs.state`): model albo `None`, czy da się go zmienić, znane typy i ostatnie zmiany."""
    out: dict[str, Any] = {"organization": organization, "model": None, "editable": operating_model.editable(registry)}
    try:
        out["model"] = operating_model.load(registry)
    except operating_model.InvalidModel:
        out["editable"] = False
        out["reason"] = INVALID_TEXT
    if "reason" not in out and not out["editable"]:
        out["reason"] = MANAGED_TEXT
    out["types"] = operating_model.known_types()
    out["history"] = [
        {
            "at": entry["at"],
            "by": _short((entry.get("by") or {}).get("name"), 120),
            "what": _short(entry.get("what"), 300),
        }
        for entry in operating_model.history(registry)
        if isinstance(entry.get("at"), str) and isinstance(entry.get("by"), dict)
    ]
    return out


def _person(value: Any) -> dict[str, str] | None:
    if not isinstance(value, dict) or set(value) != {"name", "id"}:
        return None
    name, sub = value["name"], value["id"]
    ok = isinstance(name, str) and isinstance(sub, str) and 0 < len(name) <= 120 and 0 < len(sub) <= 255
    return {"name": name, "id": sub} if ok else None


def console_update(registry: Registry, organization: str, body: Any) -> dict[str, Any]:
    """Zapis z konsoli (`$defs.update`); odpowiedź jak `console_state`. `BadUpdate` z kodem przy odmowie."""
    if not isinstance(body, dict) or set(body) != {"model", "base", "by", "what"}:
        raise BadUpdate(400, "The body must have exactly model, base, by and what.")
    model, base, what = body["model"], body["base"], body["what"]
    by = _person(body["by"])
    if not isinstance(model, dict):
        raise BadUpdate(400, "model: an object.")
    if not (base is None or (isinstance(base, str) and len(base) <= 40)):
        raise BadUpdate(400, "base: the updated_at that was read, or null.")
    if by is None:
        raise BadUpdate(400, "by: the person changing the model, with name and id.")
    if not isinstance(what, str) or not 0 < len(what.strip()) <= 200:
        raise BadUpdate(400, "what: a short description of the change.")
    if not operating_model.editable(registry):
        raise BadUpdate(403, MANAGED_TEXT)
    found = operating_model.problems({k: v for k, v in model.items() if k != "updated_at"})
    if found:
        raise BadUpdate(422, "The operating model is not valid.", found)
    try:
        operating_model.save(
            registry, model, by={"sub": by["id"], "name": by["name"]}, base=base, what=what.strip() + VIA
        )
    except operating_model.Conflict as e:
        raise BadUpdate(409, str(e)) from e
    except operating_model.InvalidModel as e:  # obecny plik jest zły: poprawia się go w DI Decision
        raise BadUpdate(403, INVALID_TEXT) from e
    except operating_model.NotEditable as e:
        raise BadUpdate(403, MANAGED_TEXT) from e
    return console_state(registry, organization)
