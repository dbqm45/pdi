"""Incydenty (AN2, kontrakt 0.41.0): rekordy `incidents/INC-n.json` w rejestrze.

Incydent przychodzi podpisanym webhookiem od monitoringu (`POST /events/monitor`, zdarzenia `incident.opened`
i `incident.resolved`, `pdi.receiver`) albo jest zapisywany ręcznie (`pdi-records incident open|resolve`). pdi nadaje
mu numer `INC-n`; ten sam `source_id` (np. fingerprint alertu) to ten sam incydent, więc powtórka niczego nie dubluje.
`incident.resolved` bez wcześniejszego otwarcia zapisuje incydent od razu jako rozwiązany (monitoring bywa szybszy
niż człowiek). Rekord niesie tylko to, co opisuje kontrakt: bez treści alertów, logów i danych osobowych.

Organizacja rekordu to `PDI_SUITE_ORGANIZATION`, bez niej organizacja katalogu usług, a bez katalogu `local`. Gdy
jest katalog usług (AN4), każda usługa incydentu i wdrożenia musi w nim być, a katalog innej organizacji niż
instalacja to błąd konfiguracji: incydent nie zostaje zapisany. Reakcję (`response`), decyzję i raport ustala
człowiek w pdi (DI4), więc monitoring ich nie przysyła; pole `incident` (numer w pdi) też wysyła tylko pdi.

Incydent sev1–sev2 otwarty (nie od razu rozwiązany) otwiera w skrzynce pozycję „Rollback czy naprawa do przodu?”
(`needs_response`, typ decyzji `incident.response`, chroniony od kontraktu 0.42.0); pozycja niesie właścicieli usług
z katalogu (`service_owners`) i stan flag z ShipScope w chwili otwarcia (`read_flags`, `flags_evidence`). Decyzja
ustawia w rekordzie `response` i `decision` (`set_response`); pdi niczego nie wycofuje samo.

MTTR liczy się od `opened_at` do `resolved_at` (`restore_minutes`, `mttr_minutes`); `detected_at` tylko się pokazuje.
Plan: docs/plan-an2-incydenty.md.
"""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from typing import Any, TypeAlias

from pdi import contract, service_catalog
from pdi.impact import Get, ShipScopeConfig, _config_problem, _get, _headers, _read_json
from pdi.registry import Registry

Incident: TypeAlias = dict[str, Any]

SENDER = "monitor"
OPENED = "incident.opened"
RESOLVED = "incident.resolved"
EVENT_TYPES = (OPENED, RESOLVED)
SEVERITIES = ("sev1", "sev2", "sev3", "sev4")
# Raport po incydencie jest wymagany przy tych ważnościach (decyzja 3 planu).
REPORT_REQUIRED = ("sev1", "sev2")
RESPONSES = ("rollback", "fix_forward", "flag_off", "none")
RESPONSE_TYPE = "incident.response"
# Co człowiek może zmienić w rekordzie po otwarciu (konsola, editor albo admin): powiązania, nie przebieg.
LINK_FIELDS = ("services", "environment", "deployment", "change")
FLAGS_SHOWN = 20
REPORT_LIMIT = 32 * 1024  # bajtów raportu: zakodowany w formularzu mieści się w MAX_BODY konsoli (128 KB)
ACTIONS_SHOWN = 20
ACTIONS_HEADING = "## Actions"
POSTMORTEM_REPORTER = "pdi (raport po incydencie)"
LOCAL_ORGANIZATION = "local"
# Pola zdarzenia, które opisują sam incydent (bez `incident`, `resolved_at`, `response`, `report`).
_OPEN_FIELDS = (
    "source_id",
    "title",
    "severity",
    "opened_at",
    "detected_at",
    "detected_by",
    "services",
    "environment",
    "deployment",
    "change",
    "url",
)
# Tego monitoring nie przysyła: numer nadaje pdi, reakcję i raport ustala człowiek.
_NOT_FROM_MONITOR = ("incident", "response", "report")
_ID = re.compile(r"^INC-([0-9]+)$")


class InvalidIncident(ValueError):
    """Incydent niezgodny z kontraktem, z katalogiem usług albo z tym, co już zapisano."""


class IncidentNotFound(LookupError):
    """W rejestrze nie ma incydentu o podanym numerze."""


def organization(registry: Registry) -> str:
    """Organizacja instalacji: `PDI_SUITE_ORGANIZATION`, inaczej katalogu usług, inaczej `local`."""
    configured = os.environ.get("PDI_SUITE_ORGANIZATION", "").strip()
    if configured:
        return configured
    try:
        catalog = service_catalog.load(registry)
    except service_catalog.InvalidCatalog:
        catalog = None
    return str(catalog["organization"]) if catalog else LOCAL_ORGANIZATION


def number(incident_id: str) -> int:
    found = _ID.match(incident_id)
    if not found:
        raise InvalidIncident(f"id: „{incident_id}” to nie numer incydentu (INC-n).")
    return int(found.group(1))


def restore_minutes(incident: Incident) -> float | None:
    """Czas przywrócenia w minutach (`opened_at` → `resolved_at`); None, gdy incydent jest otwarty."""
    if incident.get("status") != "resolved" or not incident.get("resolved_at"):
        return None
    return (_parse(incident["resolved_at"]) - _parse(incident["opened_at"])).total_seconds() / 60


def mttr_minutes(incidents: list[Incident]) -> float | None:
    """Mediana czasu przywrócenia rozwiązanych incydentów w minutach; None, gdy żadnego nie rozwiązano."""
    times = [m for i in incidents if (m := restore_minutes(i)) is not None]
    return median(times) if times else None


def needs_response(record: Incident) -> bool:
    """Czy incydent dostaje pozycję „Rollback czy naprawa do przodu?”: otwarty, sev1 albo sev2 (decyzja 6 planu)."""
    return record.get("status") == "open" and record.get("severity") in REPORT_REQUIRED


def named_services(record: Incident) -> list[str]:
    """Usługi incydentu i usługa wdrożenia, bez powtórzeń, w kolejności rekordu."""
    named = [*record.get("services", ()), *([record["deployment"]["service"]] if record.get("deployment") else [])]
    return list(dict.fromkeys(str(s) for s in named))


def service_owners(registry: Registry, record: Incident) -> list[dict[str, Any]]:
    """Właściciele (z zastępcami) usług incydentu z katalogu usług, w kolejności katalogu: `service`, `owner`,
    opcjonalnie `deputy` i `repos`. Pusto bez katalogu, przy złym katalogu albo bez usług."""
    try:
        catalog = service_catalog.load(registry)
    except service_catalog.InvalidCatalog:
        return []
    if catalog is None:
        return []
    wanted = set(named_services(record))
    rows = []
    for service in catalog["services"]:
        if service["name"] not in wanted:
            continue
        row: dict[str, Any] = {"service": service["name"], "owner": dict(service["owner"])}
        if service.get("deputy"):
            row["deputy"] = dict(service["deputy"])
        row["repos"] = [str(r["repo"]) for r in service.get("repos", [])]
        rows.append(row)
    return rows


def read_flags(config: ShipScopeConfig, *, get: Get | None = None) -> tuple[list[dict[str, Any]] | None, str | None]:
    """Flagi z ShipScope (`GET /api/service/v1/flags`): `(lista, None)` albo `(None, błąd bez tokenu)`."""
    problem = _config_problem(config)
    if problem:
        return None, problem
    assert config.url is not None and config.token is not None  # noqa: S101 — sprawdzone wyżej
    value, error = _read_json(
        get or _get, f"{config.url.rstrip('/')}/api/service/v1/flags", _headers(config.token), "flagi"
    )
    if error:
        return None, error
    flags = value.get("flags")
    if not isinstance(flags, list):
        return None, "ShipScope zwrócił flagi w nieznanym kształcie."
    return [f for f in flags if isinstance(f, dict) and isinstance(f.get("key"), str)], None


def flags_evidence(flags: list[dict[str, Any]], *, repos: list[str], change: str | None) -> list[dict[str, Any]]:
    """Flagi, które dotyczą incydentu: na repozytoriach jego usług (ShipScope nazywa usługę krótką nazwą repo albo
    `owner/name`, bez wielkości liter) albo powiązane z jego zmianą. Tylko klucz, usługi i ekspozycja na PROD;
    najwyżej `FLAGS_SHOWN`."""
    names = {r.lower() for r in repos} | {r.rsplit("/", 1)[-1].lower() for r in repos}
    out = []
    for flag in flags:
        services = [str(s) for s in flag.get("services") or [] if isinstance(s, str)]
        linked = bool(change) and change in (flag.get("itemKeys") or [])
        if not linked and not any(s.lower() in names for s in services):
            continue
        prod = flag.get("prod") if isinstance(flag.get("prod"), dict) else None
        row: dict[str, Any] = {"key": flag["key"][:128], "services": services[:10]}
        if prod is not None:
            percent = prod.get("percent")
            row["prod"] = {
                "state": str(prod.get("state") or "")[:16],
                "percent": percent if isinstance(percent, (int, float)) and not isinstance(percent, bool) else None,
            }
        out.append(row)
    return out[:FLAGS_SHOWN]


def flags_text(rows: list[dict[str, Any]]) -> str:
    """„feature-x: on 100% na PROD; legacy: off” — flagi z dowodu jednym zdaniem."""
    parts = []
    for row in rows:
        prod = row.get("prod")
        if prod is None:
            parts.append(f"{row['key']}: bez stanu na PROD")
            continue
        percent = f" {prod['percent']:g}%" if prod.get("percent") is not None and prod["state"] == "partial" else ""
        parts.append(f"{row['key']}: {prod['state']}{percent}")
    return "; ".join(parts)


def evidence(item: dict[str, Any], record: Incident) -> list[dict[str, str]]:
    """Dowody decyzji o reakcji: incydent, wdrożenie i zmiana (obserwacja z rekordu) oraz stan flag z chwili
    otwarcia, gdy był odczyt."""
    services = ", ".join(named_services(record)) or "bez usług"
    text = (
        f"pdi, incydent {record['id']} ({record['severity']}, {record.get('environment') or 'środowisko nieznane'}): "
        f"{record['title']}; usługi: {services}; otwarty {record['opened_at']}"
    )
    if record.get("deployment"):
        d = record["deployment"]
        text += f"; wdrożenie {d['service']} {d.get('version') or d.get('ref')}"
    if record.get("change"):
        text += f"; zmiana {record['change']}"
    out = [{"text": text + ".", "epistemic_status": "observation"}]
    if item.get("flags"):
        out.append(
            {"text": f"ShipScope, flagi przy otwarciu: {flags_text(item['flags'])}.", "epistemic_status": "observation"}
        )
    elif item.get("flags_error"):
        out.append({"text": f"Bez stanu flag z ShipScope: {item['flags_error']}", "epistemic_status": "observation"})
    return out


def report_name(incident_id: str) -> str:
    """Ścieżka raportu po incydencie w rejestrze, jak w polu `report` rekordu (kontrakt 0.41.0)."""
    return f"incidents/INC-{number(incident_id)}.md"


def report_template(record: Incident) -> str:
    """Szablon raportu po incydencie (decyzja 8 planu): przebieg, wpływ, przyczyna, co zadziałało, działania.
    Nagłówek z faktami rekordu; resztę pisze człowiek."""
    facts = [f"Severity: {record['severity']}", f"Opened: {record['opened_at']}"]
    if record.get("resolved_at"):
        facts.append(f"Resolved: {record['resolved_at']}")
    if record.get("services"):
        facts.append(f"Services: {', '.join(record['services'])}")
    if record.get("change"):
        facts.append(f"Change: {record['change']}")
    if record.get("response"):
        facts.append(f"Response: {record['response']} ({record.get('decision', '?')})")
    return (
        f"# {record['id']}: {record['title']}\n\n"
        + "\n".join(f"- {f}" for f in facts)
        + "\n\n## Timeline\n\n\n## Impact\n\n\n## Cause\n\n\n## What worked\n\n\n"
        + f"{ACTIONS_HEADING}\n\nOne action per line, starting with “- ”.\n\n- \n"
    )


def report_actions(text: str) -> list[str]:
    """Działania z raportu: punkty listy (`- `, `* ` albo `1. `) pod nagłówkiem `## Actions`, do następnego
    nagłówka; puste pominięte, bez powtórzeń, najwyżej `ACTIONS_SHOWN`, każde do 200 znaków."""
    actions: list[str] = []
    inside = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            inside = stripped.lower().rstrip(":") == ACTIONS_HEADING.lower()
            continue
        if not inside:
            continue
        found = re.match(r"^(?:[-*]|[0-9]{1,3}[.)])\s+(.*)$", stripped)
        if found:
            action = " ".join(found.group(1).split())[:200]
            if action and action not in actions:
                actions.append(action)
    return actions[:ACTIONS_SHOWN]


def action_marker(record: Incident, action: str) -> str:
    """Tekst dowodu PRB z działania raportu; po nim konsola poznaje, że to działanie ma już zgłoszenie."""
    return f"pdi, raport po incydencie {record['id']} ({report_name(record['id'])}), działanie: {action}"


def action_problem(problems: list[dict[str, Any]], record: Incident, action: str) -> str | None:
    """Numer zgłoszenia (PRB) założonego już z tego działania; None, gdy jeszcze go nie ma."""
    marker = action_marker(record, action)
    for p in problems:
        if any(isinstance(e, dict) and e.get("text") == marker for e in p.get("evidence") or ()):
            return str(p["id"])
    return None


def action_problem_draft(record: Incident, action: str, *, reporter: str) -> dict[str, Any]:
    """Szkic zgłoszenia problemu z działania raportu (kanał `postmortem`, jak PRB z `metric.breached`): opis
    problemu, nie rozwiązania; działanie zostaje jako proponowane rozwiązanie."""
    where = f" ({', '.join(named_services(record))})" if named_services(record) else ""
    draft: dict[str, Any] = {
        "kind": "problem",
        "title": action[:200],
        "who": f"Użytkownicy usług dotkniętych incydentem {record['id']}{where}",
        "cannot": f"Polegać na tym, że incydent {record['id']} się nie powtórzy",
        "impact": f"{record['severity']}, {record.get('environment', 'prod')}: {record['title']}"[:500],
        "proposed_solution": action,
        "reporter": reporter[:120] or POSTMORTEM_REPORTER,
        "channel": "postmortem",
        "evidence": [{"text": action_marker(record, action), "epistemic_status": "observation"}],
    }
    if record.get("url"):
        draft["source_url"] = record["url"]
    return draft


class IncidentStore:
    def __init__(self, registry: Registry) -> None:
        self._registry = registry
        self._dir = registry.root / "incidents"

    def path(self, incident_id: str) -> Path:
        return self._dir / f"INC-{number(incident_id)}.json"

    def get(self, incident_id: str) -> Incident:
        path = self.path(incident_id)
        if not path.is_file():
            raise IncidentNotFound(f"Nie ma incydentu {incident_id}.")
        data: Incident = json.loads(path.read_text(encoding="utf-8"))
        return data

    def all(self) -> list[Incident]:
        """Wszystkie incydenty, od najnowszego numeru."""
        if not self._dir.is_dir():
            return []
        found = [json.loads(p.read_text(encoding="utf-8")) for p in self._dir.glob("INC-*.json") if _ID.match(p.stem)]
        return sorted(found, key=lambda i: number(i["id"]), reverse=True)

    def by_source_id(self, source_id: str) -> Incident | None:
        return next((i for i in self.all() if i.get("source_id") == source_id), None)

    # --- zapis ---

    def open(self, draft: dict[str, Any]) -> tuple[str, Incident, Path]:
        """Otwiera incydent ze szkicu (pola zdarzenia `incident.opened`): `created` albo `duplicate` (ten sam
        `source_id`). Zwraca też ścieżkę pliku do commitu."""
        known = self.by_source_id(draft["source_id"]) if draft.get("source_id") else None
        if known is not None:
            return "duplicate", known, self.path(known["id"])
        record = self._draft(draft, status="open")
        return "created", record, self._create(record)

    def resolve(
        self,
        incident_id: str,
        *,
        resolved_at: str,
        response: str | None = None,
        report: str | None = None,
    ) -> tuple[str, Incident, Path]:
        """Rozwiązuje otwarty incydent: `resolved`, albo `duplicate`, gdy był już rozwiązany (pierwsze rozwiązanie
        zostaje)."""
        record = self.get(incident_id)
        path = self.path(incident_id)
        if record["status"] == "resolved":
            return "duplicate", record, path
        updated = {**record, "status": "resolved", "resolved_at": resolved_at, "updated_at": self._now()}
        updated.update({k: v for k, v in (("response", response), ("report", report)) if v is not None})
        self._check(updated)
        self._replace(path, updated)
        return "resolved", updated, path

    def link(self, incident_id: str, fields: dict[str, Any]) -> tuple[str, Incident, Path]:
        """Powiązania incydentu (usługi, środowisko, wdrożenie, zmiana): `updated` albo `unchanged`. Wartość None
        usuwa pole; inne pola niż `LINK_FIELDS` to błąd."""
        unknown = sorted(set(fields) - set(LINK_FIELDS))
        if unknown:
            raise InvalidIncident(f"{', '.join(unknown)}: tego nie zmienia się po otwarciu incydentu.")
        record = self.get(incident_id)
        path = self.path(incident_id)
        updated = {k: v for k, v in record.items() if not (k in fields and fields[k] is None)}
        updated.update({k: v for k, v in fields.items() if v is not None})
        if updated == record:
            return "unchanged", record, path
        updated["updated_at"] = self._now()
        self._check(updated)
        self._replace(path, updated)
        return "updated", updated, path

    def set_response(self, incident_id: str, response: str, decision: str) -> tuple[Incident, Path]:
        """Reakcja wybrana decyzją człowieka (`incident.response`) i numer tej decyzji; incydent otwarty albo
        rozwiązany. Nowsza decyzja (np. zastępująca) nadpisuje starszą."""
        record = self.get(incident_id)
        path = self.path(incident_id)
        updated = {**record, "response": response, "decision": decision, "updated_at": self._now()}
        self._check(updated)
        self._replace(path, updated)
        return updated, path

    def apply(self, event: dict[str, Any]) -> tuple[str, Incident, Path]:
        """Zdarzenie incydentu od monitoringu, sprawdzone już względem kontraktu: `created`, `resolved` albo
        `duplicate`."""
        payload = event["payload"]
        sent = [k for k in _NOT_FROM_MONITOR if k in payload]
        if event["source"] == SENDER and sent:
            raise InvalidIncident(
                f"{', '.join(sent)}: tego monitoring nie przysyła — numer nadaje pdi, a reakcję i raport ustala "
                "człowiek w pdi."
            )
        draft = {k: payload[k] for k in _OPEN_FIELDS if k in payload}
        if event["type"] == OPENED:
            return self.open(draft)
        known = self.by_source_id(payload["source_id"])
        if known is not None:
            return self.resolve(known["id"], resolved_at=payload["resolved_at"])
        record = self._draft({**draft, "resolved_at": payload["resolved_at"]}, status="resolved")
        return "created", record, self._create(record)

    # --- wnętrze ---

    def _draft(self, draft: dict[str, Any], *, status: str) -> Incident:
        """Rekord bez numeru (numer nadaje `_create`), sprawdzony poza numerem."""
        record: Incident = {
            "id": "INC-0",
            "organization": organization(self._registry),
            **{k: draft[k] for k in (*_OPEN_FIELDS, "resolved_at") if draft.get(k) is not None},
            "status": status,
            "updated_at": self._now(),
        }
        self._check(record)
        return record

    def _check(self, record: Incident) -> None:
        errors = contract.rules_broken("incident", record)
        if errors:
            raise InvalidIncident("Incydent niezgodny z kontraktem: " + "; ".join(errors))
        if record.get("resolved_at") and _parse(record["resolved_at"]) < _parse(record["opened_at"]):
            raise InvalidIncident("resolved_at: rozwiązanie przed otwarciem incydentu.")
        self._check_services(record)

    def _check_services(self, record: Incident) -> None:
        try:
            catalog = service_catalog.load(self._registry)
        except service_catalog.InvalidCatalog as e:
            raise InvalidIncident(f"Katalog usług jest zły, więc usług incydentu nie da się sprawdzić: {e}") from e
        if catalog is None:
            return
        if catalog["organization"] != record["organization"]:
            raise InvalidIncident(
                f"organization: katalog usług jest organizacji „{catalog['organization']}”, a ta instalacja "
                f"„{record['organization']}” (PDI_SUITE_ORGANIZATION)."
            )
        known = {s["name"] for s in catalog["services"]}
        unknown = sorted({s for s in named_services(record) if s not in known})
        if unknown:
            raise InvalidIncident(f"services: spoza katalogu usług: {', '.join(unknown)}.")

    def report_path(self, incident_id: str) -> Path:
        return self._dir / f"INC-{number(incident_id)}.md"

    def read_report(self, incident_id: str) -> str | None:
        """Treść raportu po incydencie albo None, gdy go jeszcze nie ma."""
        path = self.report_path(incident_id)
        return path.read_text(encoding="utf-8") if path.is_file() else None

    def write_report(self, incident_id: str, text: str) -> tuple[str, Incident, list[Path]]:
        """Zapisuje raport `incidents/INC-n.md` i wpisuje go w pole `report` rekordu: `updated` albo `unchanged`.
        Końce linii jako LF; pusty albo dłuższy niż `REPORT_LIMIT` bajtów to błąd. Zwraca pliki do commitu."""
        record = self.get(incident_id)
        body = text.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not body:
            raise InvalidIncident("Raport jest pusty.")
        body += "\n"
        if len(body.encode("utf-8")) > REPORT_LIMIT:
            raise InvalidIncident(f"Raport jest dłuższy niż {REPORT_LIMIT // 1024} KB.")
        md, path = self.report_path(incident_id), self.path(incident_id)
        if self.read_report(incident_id) == body and record.get("report") == report_name(incident_id):
            return "unchanged", record, [md, path]
        updated = {**record, "report": report_name(incident_id), "updated_at": self._now()}
        self._check(updated)
        tmp = md.with_suffix(".md.tmp")
        tmp.write_text(body, encoding="utf-8")
        os.replace(tmp, md)
        self._replace(path, updated)
        return "updated", updated, [md, path]

    def _create(self, record: Incident) -> Path:
        """Zapisuje rekord pod następnym wolnym numerem (plik tworzony wyłącznie, więc dwa zapisy naraz nie dostaną
        tego samego numeru)."""
        self._dir.mkdir(parents=True, exist_ok=True)
        n = max((number(i["id"]) for i in self.all()), default=0) + 1
        while True:
            record["id"] = f"INC-{n}"
            path = self.path(record["id"])
            try:
                with path.open("x", encoding="utf-8") as f:
                    f.write(_dump(record))
            except FileExistsError:
                n += 1
                continue
            return path

    def _replace(self, path: Path, record: Incident) -> None:
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(_dump(record), encoding="utf-8")
        os.replace(tmp, path)

    def _now(self) -> str:
        return self._registry.now().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def commit_message(status: str, record: Incident) -> str:
    what = {"created": "opened", "resolved": "resolved"}.get(status, status)
    if status == "created" and record["status"] == "resolved":
        what = "recorded as resolved"
    return f"incident {record['id']}: {what} ({record['severity']})"


def _dump(record: Incident) -> str:
    return json.dumps(record, ensure_ascii=False, indent=2) + "\n"


def _parse(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
