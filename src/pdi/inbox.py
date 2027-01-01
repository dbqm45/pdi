"""Skrzynka bramek: pliki `inbox/<ID zdarzenia>.yaml` w katalogu rejestru (G1.5, F4).

Co trafia do skrzynki: `gate.requested` z tf i ci_for_sdlc, `readiness.changed: ready` z ci_for_sdlc (bramka
„Approve for implementation”), `release.stage_changed` z ShipScope (bramka etapu flagi) i `feature.released` z
`release: R1`, który planuje ocenę skutku MVP; `open_due_reviews()` otwiera ją po terminie z danymi z ShipScope
(`pdi.impact`). Każde zdarzenie aktualizuje też stan zmiany (`pdi.changes`, reguły w `pdi.flow`). Decyzja na bramce
zapisuje się w rejestrze, przesuwa stan, zostawia `gate.decided` w `outbox/` i uruchamia następną fazę tf
(`pdi.dispatch`). Propozycje zmiany poziomu autonomii (A3, `pdi.autonomy`) też są pozycjami skrzynki; zatwierdzenie
zmienia politykę `autonomy.yaml`. Tak samo propozycje zmiany polityki bramek (DV2 część 2, `pdi.gate_policy`):
zatwierdzenie zmienia `gate-policy.yaml`, a przy każdej prośbie o bramkę skrzynka zapisuje werdykt reguł w cieniu
(`policy_shadow`), bez wpływu na bramkę. `decision.recorded` z ci_for_sdlc (A2b, kontrakt 0.7.0) nie tworzy pozycji: to
decyzja już podjęta u nadawcy, więc trafia wprost do rejestru (licznik akceptacji z A3 ją liczy). Przebiegi agentów
(`run.started` / `run.progress` / `run.finished` z tf, kontrakt 0.15.0) też nie tworzą pozycji: trafiają do
`agent-runs/` (`pdi.runs`) dla tablicy DI Team. Wyniki testów (`tests.completed` z DI Quality, kontrakt 0.28.0)
też nie: trafiają do `test-results/` (`pdi.di_quality`) i są pokazywane przy bramce zmiany jako dowód, bez
blokowania. Incydenty od monitoringu (`incident.opened` / `incident.resolved`, kontrakt 0.41.0, AN2) też nie
(na razie): trafiają do `incidents/` (`pdi.incidents`). Plany:
docs/plan-g15-pdi.md, docs/plan-f4-pdi.md, docs/plan-f5-ocena-skutku.md, docs/plan-a3-licznik-akceptacji.md,
docs/plan-a2b-pdi.md.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from datetime import UTC, date, datetime, timedelta
from importlib import metadata
from pathlib import Path
from typing import Any, TypeAlias

import yaml

from pdi import (
    agents_pause,
    autonomy,
    capture,
    channel_problems,
    contract,
    di_quality,
    dispatch_local,
    escalate,
    flow,
    forecast,
    gate_policy,
    guardian,
    impact,
    incidents,
    operating_model,
    phase_decisions,
    process,
    quality,
    reading,
    run_review,
    runs,
    value,
    value_store,
    waiting,
)
from pdi import pr_state as pr_state_mod
from pdi.changes import ChangeNotFound, ChangeStore
from pdi.dispatch import DispatchConfig, Post, dispatch_phase
from pdi.notify import NotifyConfig, ReporterNotifyConfig, notify_ci_for_sdlc
from pdi.problems import ProblemStore
from pdi.registry import CannotSupersede, Decision, DecisionNotFound, InvalidDecision, Registry

Item: TypeAlias = dict[str, Any]

# Kto może przysłać który typ zdarzenia.
ACCEPTED = {
    "shipscope": ("release.stage_changed", "feature.released", "decision.recorded"),
    "tf": ("gate.requested", "metric.breached", "run.started", "run.progress", "run.finished", "decision.recorded"),
    "ci_for_sdlc": ("gate.requested", "readiness.changed", "decision.recorded"),
    di_quality.SENDER: (di_quality.EVENT_TYPE,),
    channel_problems.SENDER: (channel_problems.EVENT_TYPE, "decision.recorded"),
    incidents.SENDER: incidents.EVENT_TYPES,
}
# `decision.recorded` bez pola `origin` (kontrakt sprzed 0.16.0) przyjmujemy tylko od nadawców, którzy wysyłali
# je wcześniej; nowi nadawcy podają pochodzenie (D2, contract/decision-record.md §8).
ORIGIN_OPTIONAL = ("ci_for_sdlc",)
# Pola pochodzenia, których zmiana nie jest nową wersją decyzji (przeniesienie pliku, nowy commit, inny link).
_ORIGIN_NOT_CONTENT = ("path", "commit", "url")
GATE_OUTCOMES = flow.OUTCOMES
IMPACT_OUTCOMES = impact.OUTCOMES
PROBLEM_OUTCOMES = ("accepted", "rejected")
AUTONOMY_OUTCOMES = ("approved", "rejected")
CAPTURE_OUTCOMES = ("approved", "rejected")
VALUE_OUTCOMES = ("approved", "rejected")
INCIDENT_OUTCOMES = incidents.RESPONSES
_PROJECT = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
# PR cięcia agenta tf po pętli PR (N2): pozycja informacyjna, zamykana bez wpisu w rejestrze (decyzję o scaleniu
# podejmuje człowiek w GitHubie).
PR_READY_OUTCOMES = ("reviewed",)
PR_READY_STATUSES = ("green", "needs_human")
SIGNATURE_TOLERANCE_SECONDS = 300
MVP_RELEASE = "R1"
SEEN_EVENTS_KEPT = 200
# ID zdarzenia staje się nazwą pliku, więc tylko bezpieczne znaki i bez „..”.
_EVENT_ID = re.compile(r"^(?!.*\.\.)[A-Za-z0-9._-]{1,128}$")
_DECISION_KIND = {
    "gate": "gate",
    "impact_review": "product",
    "problem": "triage",
    "autonomy": "process",
    "process": "process",
    "value": "process",
    "incident": "technical",
    gate_policy.KIND: "process",
}
# Typ decyzji (kontrakt 0.5.0) nadawany przez skrzynkę, gdy szkic go nie podaje; bramki: zob. _decision_type.
_DECISION_TYPE = {
    "impact_review": "outcome.assessment",
    "problem": "triage",
    "autonomy": autonomy.LEVEL_CHANGE_TYPE,
    "process": process.GATE_CHANGE_TYPE,
    "value": value.BASELINE_TYPE,
    "incident": incidents.RESPONSE_TYPE,
    guardian.KIND: guardian.DECISION_TYPE,
    gate_policy.KIND: gate_policy.DECISION_TYPE,
}


class BadSignature(ValueError):
    """Podpis ShipScope się nie zgadza albo znacznik czasu jest za stary."""


class InvalidEvent(ValueError):
    """Zdarzenie niezgodne z kontraktem albo spoza tego, co skrzynka przyjmuje."""


class ItemNotFound(LookupError):
    """W skrzynce nie ma pozycji o podanym ID."""


class ItemClosed(ValueError):
    """Pozycja jest już zamknięta decyzją."""


def verify_signature(
    secret: str,
    timestamp: str | None,
    body: bytes,
    signature: str | None,
    *,
    now: datetime,
    tolerance: int = SIGNATURE_TOLERANCE_SECONDS,
) -> None:
    """Sprawdza `X-ShipScope-Signature: v1=<hex HMAC-SHA256(secret, "<timestamp>.<body>")>`; rzuca BadSignature.

    Znacznik czasu (sekundy Unix) może się różnić od `now` najwyżej o `tolerance` sekund, w obie strony.
    """
    if not timestamp or not timestamp.isdigit():
        raise BadSignature("Brak albo zły nagłówek X-ShipScope-Timestamp.")
    if abs(now.timestamp() - int(timestamp)) > tolerance:
        raise BadSignature("Znacznik czasu podpisu jest za stary albo z przyszłości.")
    if not signature or not signature.startswith("v1="):
        raise BadSignature("Brak podpisu v1= w nagłówku X-ShipScope-Signature.")
    expected = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature[3:].encode(), expected.encode()):
        raise BadSignature("Podpis się nie zgadza.")


class Inbox:
    def __init__(
        self,
        registry: Registry,
        *,
        dispatch: DispatchConfig | None = None,
        post: Post | None = None,
        notify: NotifyConfig | None = None,
        notify_post: Post | None = None,
        shipscope: impact.ShipScopeConfig | None = None,
        shipscope_get: impact.Get | None = None,
        reporters: ReporterNotifyConfig | None = None,
        reporter_post: Post | None = None,
        local_spawn: dispatch_local.Spawn | None = None,
        local_run: dispatch_local.Run | None = None,
        pr_state: pr_state_mod.Check | None = None,
        channels: waiting.ChannelsConfig | None = None,
        channels_post: Post | None = None,
    ) -> None:
        self.registry = registry
        self.changes = ChangeStore(registry)
        self.runs = runs.RunStore(registry)
        self.test_results = di_quality.ResultStore(registry)
        self.channel_reports = channel_problems.ReportStore(registry)
        self.incidents = incidents.IncidentStore(registry)
        self._dir = registry.root / "inbox"
        self._outbox = registry.root / "outbox"
        self._dispatch = dispatch or DispatchConfig(repo=None)
        self._post = post
        self._notify = notify or NotifyConfig(url=None)
        self._notify_post = notify_post
        self._shipscope = shipscope or impact.ShipScopeConfig(url=None)
        self._shipscope_get = shipscope_get
        self._local_spawn = local_spawn
        self._local_run = local_run
        self._pr_state = pr_state
        # „Czeka na Ciebie” do DI Channels (krok 17): tylko gdy PDI_CHANNELS_URL jest ustawiony.
        self._channels = channels or waiting.ChannelsConfig(url=None)
        self._channels_post = channels_post
        # Zgłaszający zmiany dostaje powiadomienie o jej wydaniu i ocenie skutku (F5).
        self.problems = ProblemStore(
            registry,
            notify=reporters,
            post=reporter_post,
            dispatch=self._dispatch,
            dispatch_post=post,
            local_spawn=local_spawn,
            local_run=local_run,
        )

    # --- przyjęcie ---

    def receive(self, event: dict[str, Any]) -> dict[str, Any]:
        """Przyjmuje zdarzenie: `created` (nowa pozycja), `duplicate`, `scheduled` (zaplanowana ocena skutku MVP)
        albo `recorded` (tylko stan zmiany)."""
        _check_event(event)
        if event["type"] == "decision.recorded":
            return self._record_decision(event)
        if event["type"] in runs.EVENT_TYPES:
            return self._record_run(event)
        if event["type"] == di_quality.EVENT_TYPE:
            return self._record_tests(event)
        if event["type"] == channel_problems.EVENT_TYPE:
            return self._record_reported_problem(event)
        if event["type"] in incidents.EVENT_TYPES:
            return self._record_incident(event)
        payload = event["payload"]
        if self._known(event["id"]):
            return {"status": "duplicate", "item": self.get(event["id"])}
        if event["type"] == "metric.breached":
            return self._receive_problem(event)
        change = payload["change"]
        at = _iso(self.registry.now())
        state = self.changes.load(change)
        gate = _gate_of(event)
        if event["type"] == "readiness.changed":
            state = flow.readiness_changed(
                state, payload["readiness"], at=at, targets_status=payload.get("targets_status")
            )
        if event["type"] == "feature.released":
            state = flow.feature_released(
                state, payload.get("release"), payload["released_at"], at=at, tasks=payload.get("tasks")
            )
            state = self._settle(state, self.registry.now().date(), at)

        if gate is None:
            # Bez pozycji w skrzynce duplikat rozpoznaje się po ID zapisanym w stanie zmiany.
            seen = state.setdefault("seen_events", [])
            if event["id"] in seen:
                return {"status": "duplicate", "item": None}
            state["seen_events"] = [*seen, event["id"]][-SEEN_EVENTS_KEPT:]
            status, extra = "recorded", {}
            mvp = event["type"] == "feature.released" and payload.get("release") == MVP_RELEASE
            if mvp and "impact_review" not in state:
                state = flow.impact_scheduled(state, self._plan_review(change, payload["released_at"]), at=at)
                status, extra = "scheduled", {"impact_review": state["impact_review"]}
            path = self.changes.save(state)
            warning = self.registry.commit([path], f"{change}: {event['type']} ({event['source']})")
            if event["type"] == "feature.released":
                sent = self.problems.change_released(change, payload.get("release"), payload["released_at"])
                if sent:
                    extra["notifications"] = sent
            return {"status": status, "item": None, **extra, **({"warning": warning} if warning else {})}

        item: Item = {
            "id": event["id"],
            "kind": "gate",
            "status": "open",
            "change": change,
            "source": event["source"],
            "release": payload.get("release"),
            "summary": _summary(event),
            "received_at": at,
            "event": event,
        }
        missing = flow.missing_before(state, gate)
        item.update(gate=gate, missing_before=missing)
        for key in (
            "artifact",
            "url",
            "questions",
            "targets",
            "second_review",
            "reversibility",
            "closes_at",
            "default_option",
            "asked",
            "risk",
            "artifact_sha256",
            "artifact_commit",
        ):  # 0.19.0 (N2), risk: 0.20.0 (DV2, doradcza ocena ryzyka zmiany)
            if key in payload:
                item[key] = payload[key]
        repo = self._change_repo(change)
        if repo:
            item["repo"] = repo  # z przebiegów zmiany (run.started); reguły z `repos` i bezpieczniki go potrzebują
        try:  # DV2 część 2: werdykt każdej reguły (cień) i przejście włączonej reguły po oknie weta (krok 4)
            loaded = gate_policy.load(self.registry)
            shadow = gate_policy.shadow(loaded, gate, payload.get("risk"), repo)
            planned = gate_policy.pending_pass(loaded, item, self._policy_suspensions(loaded), self.registry.now())
        except gate_policy.InvalidPolicy as e:
            shadow, planned = {"error": str(e)}, None
        if shadow is not None:
            item["policy_shadow"] = shadow
        if planned is not None:
            item["policy_pass"] = planned
            item["summary"] += (
                f" (przejdzie regułą {planned['rule']} polityki bramek o {planned['veto_until']}, "
                "chyba że zdecydujesz wcześniej)"
            )
        if missing:
            item["summary"] += f" (poza kolejnością: brak {', '.join(missing)})"
        # Sygnał dla człowieka na „approve-for-implementation” (Z7b-1a, DZ7): cele się zmieniły od B3.
        if gate == flow.BASELINE_GATE and flow.targets_changed_since_b3(state, payload.get("targets")):
            item["targets_changed_since_b3"] = True
            item["summary"] += " (cele zmiany po B3 — rozważ supersede decyzji B3)"
        state = flow.gate_requested(state, gate, at=at)
        touched = self._supersede(change, gate, by=item["id"])
        self._dir.mkdir(parents=True, exist_ok=True)
        try:
            self._write(item, overwrite=False)
        except FileExistsError:
            return {"status": "duplicate", "item": self.get(item["id"])}
        touched += [self._path(item["id"]), self.changes.save(state)]
        warning = self.registry.commit(touched, f"inbox {item['id']}: {item['summary']}")
        return {"status": "created", "item": item, **({"warning": warning} if warning else {})}

    def _record_run(self, event: dict[str, Any]) -> dict[str, Any]:
        """Przebieg agenta (DI Team T1, kontrakt 0.15.0): plik `agent-runs/<run>.yaml`, bez pozycji w skrzynce.

        Start i koniec idą do gita rejestru; postęp tylko nadpisuje plik (przychodzi często), a trafia do historii
        z następnym commitem tego przebiegu. `run.progress` bez `run` (sprzed 0.15.0) nie ma do czego się przypisać.
        """
        if "run" not in event["payload"]:
            raise InvalidEvent("run: run.progress bez identyfikatora przebiegu — od kontraktu 0.15.0 wymagane tutaj.")
        status, run, path = self.runs.apply(event)
        warning = None
        if status == "recorded" and event["type"] != "run.progress":
            what = f"{run['run']} {event['type']}" + (f" ({run['status']})" if event["type"] == "run.finished" else "")
            warning = self.registry.commit([path], f"run {what}")
        return {"status": status, "item": None, "run": run, **({"warning": warning} if warning else {})}

    def _record_tests(self, event: dict[str, Any]) -> dict[str, Any]:
        """Wynik testów z DI Quality (kontrakt 0.28.0): plik `test-results/<execution_id>.yaml`, bez pozycji.

        Tylko dowód przy bramce: nie zmienia stanu zmiany, bramek, gotowości ani uruchamiania faz.
        """
        try:
            status, result, path = self.test_results.apply(event)
        except ValueError as e:
            raise InvalidEvent(str(e)) from e
        warning = None
        if status == "recorded":
            what = result.get("change") or result["subject"]["repo"]
            touched = [path, *self._guardian_watch(event)]
            warning = self.registry.commit(touched, f"tests {result['execution_id']}: {result['outcome']} ({what})")
        answer = {"status": status, "item": None, "execution_id": result["execution_id"]}
        return {**answer, **({"warning": warning} if warning else {})}

    def _record_reported_problem(self, event: dict[str, Any]) -> dict[str, Any]:
        """Zgłoszenie z komunikatora (kontrakt 0.31.0): PRB `new`; ten sam `id` zdarzenia drugi raz to duplikat."""
        try:
            status, problem, warning = self.channel_reports.apply(event, self.problems)
        except ValueError as e:
            raise InvalidEvent(str(e)) from e
        answer = {"status": status, "item": None, "problem": problem["id"]}
        return {**answer, **({"warning": warning} if warning else {})}

    def _record_incident(self, event: dict[str, Any]) -> dict[str, Any]:
        """Incydent od monitoringu (AN2, kontrakt 0.41.0): plik `incidents/INC-n.json`, a dla otwartego sev1–sev2
        pozycja „Rollback czy naprawa do przodu?” (`propose_incident_response`).

        `created`, `resolved` albo `duplicate` (ten sam `source_id`); odpowiedź niesie numer `INC-n` i pozycję.
        """
        try:
            status, record, path = self.incidents.apply(event)
        except ValueError as e:
            raise InvalidEvent(str(e)) from e
        return self._incident_recorded(status, record, path)

    def open_incident(self, draft: dict[str, Any]) -> dict[str, Any]:
        """Incydent zapisany przez człowieka (konsola, `pdi-records incident open`) albo agenta przez MCP: jak od
        monitoringu, z pozycją dla sev1–sev2. `InvalidIncident`, gdy szkic jest zły."""
        status, record, path = self.incidents.open(draft)
        return self._incident_recorded(status, record, path)

    def _incident_recorded(self, status: str, record: incidents.Incident, path: Path) -> dict[str, Any]:
        touched, item = [path], None
        if status == "created" and incidents.needs_response(record):
            item = self._incident_item(record)
            touched.append(self._path(item["id"]))
        warning = None
        if status != "duplicate":
            warning = self.registry.commit(touched, incidents.commit_message(status, record))
        answer = {"status": status, "item": item, "incident": record["id"]}
        return {**answer, **({"warning": warning} if warning else {})}

    def _incident_item(self, record: incidents.Incident) -> Item:
        """Pozycja „Rollback czy naprawa do przodu? (INC-n)” (decyzja 6 planu AN2): właściciele usług z katalogu
        i stan flag z ShipScope z chwili otwarcia jako dowody; powiadomienie decydenta jak przy innych bramkach."""
        item: Item = {
            "id": f"incident-{record['id']}",
            "kind": "incident",
            "status": "open",
            "change": record.get("change"),
            "source": "pdi",
            "release": None,
            "received_at": _iso(self.registry.now()),
            "decision_type": incidents.RESPONSE_TYPE,
            "incident": record["id"],
            "severity": record["severity"],
            "services": incidents.named_services(record),
            "owners": [
                {k: v for k, v in row.items() if k != "repos"}
                for row in incidents.service_owners(self.registry, record)
            ],
            "summary": f"Rollback czy naprawa do przodu? ({record['id']}, {record['severity']}: {record['title']})"[
                :300
            ],
        }
        if self._shipscope.url:
            flags, error = incidents.read_flags(self._shipscope, get=self._shipscope_get)
            if flags is None:
                item["flags_error"] = error
            else:
                repos = [r for row in incidents.service_owners(self.registry, record) for r in row["repos"]]
                item["flags"] = incidents.flags_evidence(flags, repos=repos, change=record.get("change"))
        self._dir.mkdir(parents=True, exist_ok=True)
        self._write(item, overwrite=False)
        return item

    def _record_decision(self, event: dict[str, Any]) -> dict[str, Any]:
        """Decyzja podjęta u nadawcy → rejestr: `recorded` albo `duplicate` (to samo zdarzenie) z numerem `DEC`."""
        p, sender = event["payload"], event["source"]
        decision_type, ref = p["decision_type"], p["ref"]
        origin = p.get("origin")
        if origin is None and sender not in ORIGIN_OPTIONAL:
            raise InvalidEvent(f"origin: {sender} podaje pochodzenie decyzji (app, scope, local_id; kontrakt 0.16.0).")
        if origin is not None and origin["app"] != sender:
            raise InvalidEvent(
                f"origin.app: {origin['app']} ≠ source {sender} — aplikacja publikuje tylko swoje decyzje."
            )
        if "automation" in p and decision_type in contract.settings()["autonomy"]["protected_types"]:
            raise InvalidEvent(f"{decision_type} to typ chroniony (DA2): decyduje człowiek, bez automation.")
        seen = self.registry.find(tags=[f"event:{event['id']}"], limit=1)
        if seen:
            return {"status": "duplicate", "item": None, "decision": seen[0]["id"]}
        content = _content_tag(p)
        previous = self._latest_by_origin(origin) if origin is not None else None
        if previous is not None and content in previous.get("tags", ()):
            return {"status": "duplicate", "item": None, "decision": previous["id"]}

        tags = [sender, f"ref:{ref}", f"event:{event['id']}", f"typ:{decision_type}", content]
        if origin is not None:
            tags.insert(1, f"origin:{sender}")
        warnings = []
        if "automation" in p:
            policy_level = autonomy.level_of(self.registry, decision_type)
            if p["automation"]["level"] < policy_level:
                tags.append("autonomy:outside-policy")
                warnings.append(
                    f"{decision_type}: automat na poziomie {p['automation']['level']}, a polityka pdi ma poziom "
                    f"{policy_level} — zapisane ze znacznikiem autonomy:outside-policy."
                )
        draft: Decision = {
            "statement": p["statement"],
            "why": p.get("why") or f"Decyzja z {sender} ({decision_type}) dla {ref}.",
            "decided_by": p["decided_by"],
            "decided_at": event["occurred_at"][:10],
            "kind": p.get("kind", "other"),
            "decision_type": decision_type,
            "drafted_by": p["drafted_by"],
            "source": {"kind": sender, "url": (origin or {}).get("url") or p.get("url") or ref, "excerpt": ref},
            "tags": tags,
        }
        if origin is not None:
            draft["origin"] = origin
        for key in (
            "decided_by_id",
            "consulted",
            "escalation",
            "authority",
            "draft_edited",
            "automation",
            "applies_to",
            "reversibility",
            "provisional",
        ):
            if key in p:
                draft[key] = p[key]
        if p.get("evidence"):
            draft["evidence"] = [{**e, "epistemic_status": "observation"} for e in p["evidence"]]
        links = {k: p[f] for k, f in (("chg", "change"), ("prb", "problem")) if f in p}
        if links:
            draft["links"] = links
        try:
            if previous is not None:
                # Ta sama decyzja u właściciela ze zmienioną treścią: nowa wersja zastępuje poprzednią w indeksie.
                if p.get("supersedes", previous["id"]) != previous["id"]:
                    raise InvalidEvent(f"supersedes: poprzednia wersja tej decyzji to {previous['id']}.")
                decision = self.registry.supersede(previous["id"], draft)
            elif "supersedes" in p:
                self._check_superseded(p["supersedes"], sender, ref)
                decision = self.registry.supersede(p["supersedes"], draft)
            else:
                decision = self.registry.record(draft)
        except (InvalidDecision, CannotSupersede) as e:
            raise InvalidEvent(str(e)) from e
        if decision.get("warning"):
            warnings.append(decision["warning"])
        status = "duplicate" if decision.get("duplicate") else "recorded"
        result: dict[str, Any] = {"status": status, "item": None, "decision": decision["id"]}
        return {**result, "warning": " ".join(warnings)} if warnings else result

    def _latest_by_origin(self, origin: dict[str, Any]) -> Decision | None:
        """Obowiązująca wersja decyzji o tym kluczu pochodzenia (app + scope + local_id) albo None."""
        key = (origin["app"], origin["scope"], origin["local_id"])
        found = [
            d
            for d in self.registry.decisions()
            if d["status"] == "recorded"
            and (d.get("origin") or {}).get("app") == key[0]
            and (d.get("origin") or {}).get("scope") == key[1]
            and (d.get("origin") or {}).get("local_id") == key[2]
        ]
        return found[-1] if found else None

    def _check_superseded(self, old_id: str, sender: str, ref: str) -> None:
        """Nadawca zastępuje tylko własną decyzję o tym samym `ref` (np. ponowne otwarcie pytania)."""
        try:
            old = self.registry.get(old_id)
        except DecisionNotFound as e:
            raise InvalidEvent(f"supersedes: nie ma decyzji {old_id}.") from e
        if old["source"].get("kind") != sender or f"ref:{ref}" not in old.get("tags", ()):
            raise InvalidEvent(f"supersedes: {old_id} nie jest decyzją {sender} dla {ref}.")

    def _dismiss_capture(self, item: Item, draft: Decision) -> dict[str, Any]:
        """Odrzucony szkic z rozmowy („to nie była decyzja”): pozycja zamknięta, bez wpisu w rejestrze."""
        at = _iso(self.registry.now())
        item = {**item, "status": "decided", "outcome": "rejected", "decision": None, "decided_at": at}
        if draft.get("why"):
            item["rejection_reason"] = draft["why"]
        self._write(item, overwrite=True)
        warning = self.registry.commit([self._path(item["id"])], f"inbox {item['id']}: szkic odrzucony")
        return {"item": item, "decision": None, "change": None, **({"warning": warning} if warning else {})}

    def _close_pr_ready(self, item: Item, draft: Decision) -> dict[str, Any]:
        """Człowiek przejrzał PR cięcia: pozycja zamknięta, bez wpisu w rejestrze (scalenie zostaje w GitHubie)."""
        at = _iso(self.registry.now())
        item = {**item, "status": "decided", "outcome": "reviewed", "decision": None, "decided_at": at}
        if draft.get("why"):
            item["note"] = draft["why"]
        self._write(item, overwrite=True)
        touched = [self._path(item["id"])]
        resumed = self._resume_change(item, None)
        if resumed is not None:
            touched.append(self.changes.save(resumed))
        warning = self.registry.commit(touched, f"inbox {item['id']}: PR przejrzany")
        return {"item": item, "decision": None, "change": resumed, **({"warning": warning} if warning else {})}

    # --- pętla PR (N2) ---

    def open_ready_prs(self) -> list[Item]:
        """„PR gotowy do Twojego przeglądu” — pozycja dla PR-ów cięć, których pętla PR skończyła się zielonymi
        checkami albo przekazaniem człowiekowi (`needs_human`, np. limit rund). PR w toku pozycji nie ma."""
        opened: list[Item] = []
        for state in self.changes.all(status=None):
            loop = state.get("pr_loop") or {}
            for url, entry in loop.items() if isinstance(loop, dict) else []:
                if not isinstance(entry, dict) or entry.get("status") not in PR_READY_STATUSES:
                    continue
                number = re.search(r"/pull/([0-9]+)", str(url))
                item_id = f"pr-ready-{state['change']}-{number.group(1) if number else len(opened) + 1}"
                if self._known(item_id):
                    continue
                at = _iso(self.registry.now())
                verdict = "zielone CI, uwagi zamknięte" if entry["status"] == "green" else str(entry.get("reason"))
                item: Item = {
                    "id": item_id,
                    "kind": "pr_ready",
                    "status": "open",
                    "change": state["change"],
                    "source": "pdi",
                    "release": None,
                    "summary": (
                        f"PR gotowy do Twojego przeglądu: {state['change']} PR #{number.group(1) if number else '?'}"
                        f" ({entry.get('branch')}) — {verdict[:200]}"
                    ),
                    "received_at": at,
                    "url": url,
                    "pr_loop": {k: entry.get(k) for k in ("status", "round", "max_rounds", "reason", "cost_usd")},
                    # nie `questions`: tamto pole to pytania bramki z odpowiedziami w decyzji (Z1)
                    "open_questions": [q.get("text") for q in entry.get("questions") or [] if isinstance(q, dict)],
                }
                self._dir.mkdir(parents=True, exist_ok=True)
                try:
                    self._write(item, overwrite=False)
                except FileExistsError:
                    continue
                warning = self.registry.commit([self._path(item_id)], f"inbox {item_id}: {item['summary']}")
                opened.append({**item, **({"warning": warning} if warning else {})})
        return opened

    def _plan_review(self, change: str, released_at: str) -> dict[str, Any]:
        intent = impact.intent_decision(self.registry, change)
        due, basis = impact.due_date(released_at, intent)
        return {"due": due, "basis": basis, "intent": intent["id"] if intent else None, "released_at": released_at}

    # --- ocena skutku (F5) ---

    def flow_quality(self) -> dict[str, Any]:
        """G7: kolejka bramek obok jakości wydań (`quality.report`), metryki PROD z ShipScope, jeśli ustawiony."""
        now = self.registry.now()
        start, end = quality.window(now)
        days, error = impact.read_metrics(self._shipscope, start, end, get=self._shipscope_get)
        return quality.report(
            self.changes.all(status=None),
            self.problems.all(),
            days,
            now=now,
            shipscope_error=error,
            incidents=self.incidents.all(),
        )

    def open_due_reviews(self, *, today: date | None = None) -> list[Item]:
        """Otwiera oceny skutku, których termin minął: dane z ShipScope i szkic wniosku (`pdi.impact`)."""
        day = today or self.registry.now().astimezone(UTC).date()
        opened: list[Item] = []
        for state in self.changes.all(status=None):
            plan = state.get("impact_review") or {}
            if plan.get("status") != "scheduled" or plan["due"] > day.isoformat():
                continue
            change = state["change"]
            intent = self._decision_or_none(plan.get("intent"))
            metric = intent.get("success_metric") if intent else None
            data = impact.collect(self._shipscope, change, plan["released_at"], day, get=self._shipscope_get)
            draft = impact.draft_verdict(metric, data)
            at = _iso(self.registry.now())
            what = f"{metric['metric']}, cel {metric['target']}" if metric else "brak metryki sukcesu"
            item: Item = {
                "id": f"impact-{change}-{MVP_RELEASE}",
                "kind": "impact_review",
                "status": "open",
                "change": change,
                "source": "pdi",
                "release": MVP_RELEASE,
                "summary": (
                    f"{change}: ocena skutku MVP ({MVP_RELEASE}, u ludzi od {plan['released_at']}) — {what}; "
                    f"szkic: {draft['verdict']}."
                ),
                "received_at": at,
                "intent": intent["id"] if intent else None,
                "metric": metric,
                "draft": draft,
                "data": data,
            }
            self._dir.mkdir(parents=True, exist_ok=True)
            try:
                self._write(item, overwrite=False)
            except FileExistsError:
                continue
            state = flow.impact_opened(state, item["id"], at=at)
            paths = [self._path(item["id"]), self.changes.save(state)]
            warning = self.registry.commit(paths, f"inbox {item['id']}: {item['summary']}")
            opened.append({**item, **({"warning": warning} if warning else {})})
        return opened

    def _decision_or_none(self, decision_id: str | None) -> Decision | None:
        if not decision_id:
            return None
        try:
            return self.registry.get(decision_id)
        except DecisionNotFound:
            return None

    def _receive_problem(self, event: dict[str, Any]) -> dict[str, Any]:
        """Pasmo kontrolne tf przekroczone (F5): pozycja „nowy problem do triażu”, bez zmiany stanu żadnej zmiany."""
        p = event["payload"]
        where = f" ({p['service']})" if p.get("service") else ""
        window = f", {p['window']}" if p.get("window") else ""
        item: Item = {
            "id": event["id"],
            "kind": "problem",
            "status": "open",
            "change": p.get("change"),
            "source": event["source"],
            "release": None,
            "summary": (
                f"Metryka {p['metric']}{where}: {p['value']} wobec progu {p['threshold']}{window} — nowy problem "
                f"do triażu (przyjąć jako zgłoszenie?)."
            ),
            "received_at": _iso(self.registry.now()),
            "metric": p,
            "event": event,
        }
        self._dir.mkdir(parents=True, exist_ok=True)
        try:
            self._write(item, overwrite=False)
        except FileExistsError:
            return {"status": "duplicate", "item": self.get(item["id"])}
        touched = [self._path(item["id"]), *self._guardian_watch(event)]
        warning = self.registry.commit(touched, f"inbox {item['id']}: {item['summary']}")
        return {"status": "created", "item": item, **({"warning": warning} if warning else {})}

    def _guardian_watch(self, event: dict[str, Any]) -> list[Path]:
        """Sygnał dla strażnika założeń (`pdi.guardian`): plik kolejki do commita razem z przyjętym zdarzeniem."""
        signal = guardian.signal_from_event(event)
        path = guardian.watch(self.registry, signal) if signal else None
        return [path] if path else []

    def _known(self, item_id: str) -> bool:
        return self._path(item_id).is_file()

    def _supersede(self, change: str, gate: str, *, by: str) -> list[Path]:
        """Starsze otwarte prośby o tę samą bramkę tej zmiany ustępują nowej."""
        touched = []
        for old in self.items():
            if old["change"] == change and old.get("gate") == gate:
                self._write({**old, "status": "superseded", "superseded_by": by}, overwrite=True)
                touched.append(self._path(old["id"]))
        return touched

    # --- strażnik założeń (docs/plan-straznik-zalozen.md, krok 3) ---

    def propose_basis_invalidated(self, proposal: dict[str, Any]) -> dict[str, Any]:
        """Propozycja modelu „podstawa decyzji unieważniona” po sprawdzeniu (`guardian.check_proposal`).

        Poziom 2–3 otwiera pozycję `basis_invalidated` dla decydenta i wysyła `decision.basis_invalidated` do
        `outbox/`; para już otwarta dostaje sygnał jako dowód; poziom 1 i wyczerpany budżet idą do skrótu, poziom 0
        tylko do logu. Odmowa to `guardian.ProposalRefused` — nic się wtedy nie zapisuje.
        """
        signal_id = str(proposal.get("signal_source") or "")
        entry = guardian.entry(self.registry, signal_id)
        try:
            decision: Decision | None = self.registry.get(str(proposal.get("decision") or ""))
        except DecisionNotFound:
            decision = None
        open_items = [i for i in self.items() if i["kind"] == guardian.KIND]
        checked = guardian.check_proposal(
            proposal,
            entry=entry,
            decision=decision,
            open_pairs={(i["decision"], i["assumption"]["statement"]): i["id"] for i in open_items},
            recent_for_decider=self._guardian_recent(str((decision or {}).get("decided_by") or "")),
            stopped=guardian.stop_reason(guardian.items(self.registry), guardian.read_log(self.registry)),
        )
        assert entry is not None and decision is not None  # noqa: S101 — sprawdzone w check_proposal
        at = _iso(self.registry.now())
        signal = guardian.signal_record(checked, entry, at=at)
        route = checked["route"]
        touched: list[Path] = []
        answer: dict[str, Any] = {
            "route": route,
            "attention_level": checked["attention_level"],
            "notes": checked["notes"],
        }
        if route == "inbox":
            item = guardian.new_item(checked, decision, signal, at=at)
            event = guardian.basis_invalidated_event(item, at=at, version=contract.CONTRACT_VERSION)
            errors = contract.errors("event", event)
            if errors:  # błąd programu, nie danych z zewnątrz
                raise RuntimeError("decision.basis_invalidated niezgodne z kontraktem: " + "; ".join(errors))
            self._dir.mkdir(parents=True, exist_ok=True)
            self._write(item, overwrite=False)
            touched += [self._path(item["id"]), self._write_outbox(event)]
            answer |= {"item": item, "event": event}
        elif route == "attach":
            item = guardian.attach(self.get(checked["attach_to"]), signal)
            self._write(item, overwrite=True)
            touched.append(self._path(item["id"]))
            answer["item"] = item
        line = {
            "at": at,
            "signal_source": signal_id,
            "decision": decision["id"],
            "assumption": checked["assumption"]["statement"],
            "route": route,
            "attention_level": checked["attention_level"],
            "requested_level": checked["requested_level"],
            "notes": checked["notes"],
            **({"item": answer["item"]["id"]} if "item" in answer else {}),
        }
        touched += [
            guardian.mark_handled(self.registry, signal_id, decision["id"], route, at=at),
            guardian.append_log(self.registry, line),
        ]
        warning = self.registry.commit(touched, f"guardian {signal_id} → {decision['id']}: {route}")
        return {**answer, **({"warning": warning} if warning else {})}

    def guardian_dismiss(self, signal_id: str, decision: str, reason: str) -> dict[str, Any]:
        """Model uznał, że sygnał nie dotyczy założeń tej decyzji: tylko log (do pomiaru), bez pozycji."""
        entry = guardian.entry(self.registry, signal_id)
        guardian.check_dismissal(entry, signal_id, decision, reason)
        at = _iso(self.registry.now())
        line = {"at": at, "signal_source": signal_id, "decision": decision, "route": "dismissed", "reason": reason}
        touched = [
            guardian.mark_handled(self.registry, signal_id, decision, "dismissed", at=at),
            guardian.append_log(self.registry, line),
        ]
        warning = self.registry.commit(touched, f"guardian {signal_id} → {decision}: dismissed")
        return {"route": "dismissed", **({"warning": warning} if warning else {})}

    def guardian_resume(self, reason: str) -> dict[str, Any]:
        """Wznowienie strażnika po przeglądzie metody (DM9): wpis `resumed` w logu; kryterium zatrzymania liczy
        od tej chwili. Tylko człowiek (`pdi-records guardian resume`), nie narzędzie MCP."""
        reason = " ".join(str(reason or "").split())
        if not reason:
            raise ValueError("Wznowienie strażnika wymaga powodu (co zmieniono w metodzie).")
        at = _iso(self.registry.now())
        path = guardian.append_log(self.registry, {"at": at, "route": "resumed", "reason": reason[:300]})
        warning = self.registry.commit([path], "guardian: wznowiony")
        return {"resumed_at": at, **({"warning": warning} if warning else {})}

    def _guardian_recent(self, decider: str) -> int:
        """Pozycje strażnika wysłane decydentowi w ostatnim tygodniu (budżet DM9)."""
        since = _iso(self.registry.now() - timedelta(days=guardian.WEEK_DAYS))
        return sum(
            1
            for i in self.items(status=None)
            if i["kind"] == guardian.KIND and i.get("decider") == decider and i["received_at"] >= since
        )

    # --- autonomia (A3) ---

    def propose_captures(
        self, source: dict[str, Any], text: str, candidates: list[dict[str, Any]]
    ) -> dict[str, list[Any]]:
        """Szkice decyzji z wątku albo transkrypcji (A5) → pozycje `kind: capture`.

        Kandydatura bez cytatu obecnego w tekście wraca w `refused` z powodem; ta sama drugi raz — w `duplicates`.
        Tekst rozmowy nie jest zapisywany.
        """
        capture.check_source(source, text)
        at = _iso(self.registry.now())
        created: list[Item] = []
        refused: list[dict[str, str]] = []
        duplicates: list[str] = []
        for candidate in candidates:
            problem = capture.candidate_problem(candidate, text)
            if problem:
                refused.append({"statement": str(candidate.get("statement") or ""), "reason": problem})
                continue
            item = capture.item(source, candidate, item_id=capture.item_id(source, candidate, at[:10]), at=at)
            self._dir.mkdir(parents=True, exist_ok=True)
            try:
                self._write(item, overwrite=False)
            except FileExistsError:
                duplicates.append(item["id"])
                continue
            warning = self.registry.commit([self._path(item["id"])], f"inbox {item['id']}: {item['summary'][:60]}")
            created.append({**item, **({"warning": warning} if warning else {})})
        return {"items": created, "refused": refused, "duplicates": duplicates}

    def propose_process_changes(self) -> list[Item]:
        """Pozycje „uprościć bramkę X?” dla bramek, które w pełnym oknie decyzji prawie nie zatrzymują zmian (DV1),
        i „zmniejszyć liczbę pytań w bramce X?” dla bramek zatwierdzanych szybciej, niż da się przeczytać (AN8).

        Najwyżej jedna otwarta na bramkę; po decyzji następna dopiero po pełnym nowym oknie decyzji tej bramki.
        Decyduje człowiek (`decide`, outcome approved albo rejected); przebiegu pdi nie zmienia samo.
        """
        now = self.registry.now()
        found = process.proposals(self.changes.all(status=None), now=now)
        earlier = [i for i in self.items(status=None) if i["kind"] == "process"]
        at = _iso(now)
        day = at[:10].replace("-", "")
        created: list[Item] = []
        for proposal in found:
            mine = [i for i in earlier if i.get("gate") == proposal["gate"]]
            if any(i["status"] == "open" for i in mine):
                continue
            last = max((int(i["measurement"]["decided"]) for i in mine), default=None)
            if last is not None and proposal["measurement"]["decided"] < last + proposal["measurement"]["window"]:
                continue
            item: Item = {
                "id": f"process-{proposal['gate']}-{day}-{proposal['measurement']['decided']}",
                "kind": "process",
                "status": "open",
                "change": None,
                "source": "pdi",
                "release": None,
                "received_at": at,
                **proposal,
            }
            self._dir.mkdir(parents=True, exist_ok=True)
            try:
                self._write(item, overwrite=False)
            except FileExistsError:
                continue
            warning = self.registry.commit([self._path(item["id"])], f"inbox {item['id']}: {item['summary'][:60]}")
            created.append({**item, **({"warning": warning} if warning else {})})
        return created

    def propose_autonomy_changes(self) -> list[Item]:
        """Pozycje „zmienić poziom autonomii typu X?” dla rekomendacji z licznika akceptacji szkiców.

        Najwyżej jedna otwarta propozycja na typ decyzji; o zmianie decyduje człowiek (`decide`).
        """
        try:
            found = autonomy.proposals(self.registry)
        except autonomy.InvalidPolicy as e:
            raise InvalidDecision(str(e)) from e
        open_types = {i.get("decision_type") for i in self.items() if i["kind"] == "autonomy"}
        at = _iso(self.registry.now())
        day = at[:10].replace("-", "")
        created: list[Item] = []
        for proposal in found:
            if proposal["decision_type"] in open_types:
                continue
            item: Item = {
                "id": f"autonomy-{proposal['decision_type']}-to{proposal['to_level']}-{day}",
                "kind": "autonomy",
                "status": "open",
                "change": None,
                "source": "pdi",
                "release": None,
                "received_at": at,
                **proposal,
            }
            self._dir.mkdir(parents=True, exist_ok=True)
            try:
                self._write(item, overwrite=False)
            except FileExistsError:
                continue
            warning = self.registry.commit([self._path(item["id"])], f"inbox {item['id']}: {item['summary']}")
            created.append({**item, **({"warning": warning} if warning else {})})
        return created

    # --- polityka bramek (DV2 część 2) ---

    def gate_policy_report(self) -> dict[str, Any]:
        """Polityka bramek, pomiar cienia i działanie reguł włączonych (`pdi.gate_policy.report`)."""
        rounds = run_review.RunReviewStore(self.registry).all()
        return gate_policy.report(self.registry, self.items(status=None), rounds)

    def propose_gate_policy(self, text: str) -> Item:
        """Pozycja „przyjąć nową wersję polityki bramek?” z tekstu YAML; decyduje człowiek (`policy.gates`)."""
        try:
            proposal = gate_policy.replacement(self.registry, text)
        except gate_policy.InvalidPolicy as e:
            raise InvalidDecision(str(e)) from e
        digest = gate_policy.version_of(json.dumps(proposal["policy"], sort_keys=True))[:8]
        return self._open_gate_policy(proposal, f"gate-policy-{{day}}-{digest}")

    def propose_gate_policy_activations(self) -> list[Item]:
        """Pozycje „włączyć regułę X?” dla reguł, które w cieniu spełniają progi decyzji 5."""
        try:
            found = gate_policy.activation_proposals(self.registry, self.items(status=None))
        except gate_policy.InvalidPolicy as e:
            raise InvalidDecision(str(e)) from e
        created: list[Item] = []
        for proposal in found:
            try:
                created.append(self._open_gate_policy(proposal, f"gate-policy-activate-{proposal['rule']}-{{day}}"))
            except InvalidDecision:
                break  # najwyżej jedna otwarta propozycja polityki naraz: każda zmienia ten sam plik
        return created

    def propose_gate_policy_resume(self, rule: str) -> Item:
        """Pozycja „wznowić regułę X?” po zawieszeniu przez bezpiecznik (weto, pytanie, którego agent nie zadał)."""
        try:
            proposal = gate_policy.resume_proposal(
                self.registry, self.items(status=None), run_review.RunReviewStore(self.registry).all(), rule
            )
        except gate_policy.InvalidPolicy as e:
            raise InvalidDecision(str(e)) from e
        return self._open_gate_policy(proposal, f"gate-policy-resume-{rule}-{{day}}")

    def _open_gate_policy(self, proposal: dict[str, Any], pattern: str) -> Item:
        waiting_item = next((i for i in self.items() if i["kind"] == gate_policy.KIND), None)
        if waiting_item is not None:
            raise InvalidDecision(
                f"Propozycja polityki bramek {waiting_item['id']} czeka na decyzję — najpierw ją rozstrzygnij."
            )
        at = _iso(self.registry.now())
        item: Item = {
            "id": pattern.format(day=at[:10].replace("-", "")),
            "kind": gate_policy.KIND,
            "status": "open",
            "change": None,
            "source": "pdi",
            "release": None,
            "received_at": at,
            **proposal,
        }
        self._dir.mkdir(parents=True, exist_ok=True)
        try:
            self._write(item, overwrite=False)
        except FileExistsError as e:
            raise InvalidDecision(f"Pozycja {item['id']} już jest w skrzynce.") from e
        warning = self.registry.commit([self._path(item["id"])], f"inbox {item['id']}: {item['summary'][:60]}")
        return {**item, **({"warning": warning} if warning else {})}

    # --- pomiar wartości (AN3) ---

    def value_report(self, project: str | None = None, *, now: datetime | None = None) -> dict[str, Any]:
        """Miary wartości M1–M11 (`pdi.value`) dla ośmiu tygodni do chwili `now`, z ShipScope, jeśli ustawiony."""
        moment = now or self.registry.now()
        start, end = value.window(moment)
        flow_data, flow_error = forecast.read_flow(
            self._shipscope, date.fromisoformat(start), date.fromisoformat(end), get=self._shipscope_get
        )
        days, days_error = impact.read_metrics(self._shipscope, start, end, get=self._shipscope_get)
        return value.report(
            self.registry.decisions(),
            self.changes.all(status=None),
            self.runs.list(),
            flow_data,
            days,
            now=moment,
            project=project,
            # nieustawiony ShipScope to nie błąd odczytu: strona mówi „ShipScope not set”, a nie „No data”
            shipscope_error=(flow_error or days_error) if self._shipscope.url else None,
            incidents=self.incidents.all(),
        )

    def propose_value_baseline(self, project: str | None = None) -> list[Item]:
        """Pozycja „zamrozić baseline wartości?” z miarami ośmiu pełnych tygodni przed dzisiaj (DW1, DW5).

        Najwyżej jedna otwarta (na organizację albo projekt) i jedna na dzień; plik baseline'u zapisuje dopiero
        decyzja człowieka (`decide`, approved), automat nigdy (DW2).
        """
        if project is not None and not _PROJECT.match(project):
            raise InvalidDecision(f"„{project}” nie jest nazwą projektu (małe litery, cyfry i myślniki).")
        now = self.registry.now()
        at = _iso(now)
        frozen_on = at[:10]
        if any(i["kind"] == "value" and i.get("project") == project for i in self.items()):
            return []
        if value_store.path(self.registry.root, frozen_on, project).exists():
            return []
        measured = self.value_report(project, now=value.freeze_moment(now))
        scope = f" projektu {project}" if project else ""
        item: Item = {
            "id": f"value-baseline-{frozen_on.replace('-', '')}{f'-{project}' if project else ''}",
            "kind": "value",
            "status": "open",
            "change": None,
            "source": "pdi",
            "release": None,
            "received_at": at,
            "decision_type": value.BASELINE_TYPE,
            "frozen_on": frozen_on,
            "project": project,
            "measurement": measured,
            # krótko: liczby są w dowodzie decyzji (`value.evidence`) i w tabeli na stronie bramki
            "summary": f"Zamrozić baseline wartości{scope} ({value.span(measured)})?",
        }
        self._dir.mkdir(parents=True, exist_ok=True)
        try:
            self._write(item, overwrite=False)
        except FileExistsError:
            return []
        warning = self.registry.commit([self._path(item["id"])], f"inbox {item['id']}: baseline wartości{scope}")
        return [{**item, **({"warning": warning} if warning else {})}]

    # --- terminy (N3, operating model OM1 §4–§5) ---

    @property
    def channels(self) -> waiting.ChannelsConfig:
        """Ustawienia DI Channels tej skrzynki (krok 17, T6): adres, sekret podpisu i adres konsoli do linków."""
        return self._channels

    def check_deadlines(self, *, now: datetime | None = None) -> list[dict[str, Any]]:
        """Przypomnienia i skutki terminu dla otwartych pozycji; do uruchamiania często (`pdi-deadlines`, co godzinę).

        Dla każdej pozycji bierze najświeższy osiągnięty etap, którego jeszcze nie zapisała (`deadline_notices`), i
        wysyła go do DI Channels (gdy `PDI_CHANNELS_URL`); wcześniejsze pominięte etapy zapisuje jako `superseded`,
        żeby nie zasypać zatwierdzającego po przerwie. „paused” wstrzymuje zmianę (nowa faza się nie uruchomi, dopóki
        pozycja nie dostanie decyzji), „review” stawia pozycję na liście do przeglądu. Bramka nie zatwierdza się sama
        z powodu terminu; przepuścić ją może tylko włączona reguła polityki bramek (`settle_policy_passes`).
        """
        moment = (now or self.registry.now()).astimezone(UTC)
        at = _iso(moment)
        done: list[dict[str, Any]] = []
        for item in self.items(status="open"):
            if not item.get("received_at"):
                continue
            notices: dict[str, Any] = dict(item.get("deadline_notices") or {})
            reached = [s for s, when in waiting.stages(item) if when <= moment and s not in notices]
            if not reached:
                continue
            for skipped in reached[:-1]:
                notices[skipped] = {"status": "superseded", "at": at}
            stage = reached[-1]
            to = operating_model.recipients(self.registry, item, moment)
            notices[stage] = (
                waiting.notify(self._channels, item, at=at, post=self._channels_post, stage=stage, to=to)
                if self._channels.url
                else {"status": "recorded", "at": at}
            )
            item = {**item, "deadline_notices": notices}
            touched = [self._path(item["id"])]
            if "paused" in reached and item.get("change"):
                item["paused_at"] = at
                paused = self._pause_change(item["change"], item["id"], at)
                if paused is not None:
                    touched.append(paused)
            if "review" in reached:
                item["needs_review"] = True
            self._write(item, overwrite=True)
            self.registry.commit(touched, f"inbox {item['id']}: termin — {stage}")
            done.append({"item": item["id"], "change": item.get("change"), "stage": stage, "notice": notices[stage]})
        return done

    # --- polityka bramek: przejście po oknie weta (DV2 część 2, krok 4) ---

    def _change_repo(self, change: str) -> str | None:
        """Repozytorium zmiany z jej przebiegów, gdy jest jedno; inaczej None (reguła z `repos` = człowiek)."""
        repos = {str(r["repo"]) for r in self.runs.list() if r.get("change") == change and r.get("repo")}
        return repos.pop() if len(repos) == 1 else None

    def _policy_suspensions(self, loaded: dict[str, Any] | None) -> list[dict[str, Any]]:
        if loaded is None:
            return []
        rounds = run_review.RunReviewStore(self.registry).all()
        return gate_policy.suspensions(self.registry, self.items(status=None), rounds, loaded)

    def policy_suspensions(self) -> list[dict[str, Any]]:
        """Zawieszenia włączonych reguł polityki bramek (weto, pytanie, którego agent nie zadał)."""
        try:
            return self._policy_suspensions(gate_policy.load(self.registry))
        except gate_policy.InvalidPolicy:
            return []

    def settle_policy_passes(self, *, now: datetime | None = None) -> list[dict[str, Any]]:
        """Bramki, którym minęło okno weta: reguła sprawdzona jeszcze raz przepuszcza je decyzją z `authority: policy`
        (i `gate.decided` z `policy`); gdy reguła już nie przepuszcza, pozycja zostaje u człowieka z powodem
        (`policy_pass.dropped`). Uruchamiane często: wątek odbiornika co minutę, `pdi-records gate-policy settle`."""
        moment = (now or self.registry.now()).astimezone(UTC)
        at = _iso(moment)
        due = [
            i
            for i in self.items(status="open")
            if i.get("kind") == "gate"
            and isinstance(i.get("policy_pass"), dict)
            and not i["policy_pass"].get("dropped")
            and str(i["policy_pass"].get("veto_until") or "9999") <= at
        ]
        if not due:
            return []
        error: str | None = None
        try:
            loaded = gate_policy.load(self.registry)
        except gate_policy.InvalidPolicy as e:
            loaded, error = None, f"plik polityki niepoprawny: {e}"
        found = self._policy_suspensions(loaded)
        escalations = escalate.Escalations(self.registry.root, now=self.registry.now)
        done: list[dict[str, Any]] = []
        for item in due:
            reason = error or gate_policy.drop_reason(loaded, item, found)
            if reason is None and escalations.holder(item["id"]) is not None:
                reason = "pozycja eskalowana"
            if reason is None:
                try:
                    result = self.decide(item["id"], gate_policy.pass_draft(item), outcome="approved", by_policy=True)
                except (InvalidDecision, ItemClosed) as e:
                    reason = f"decyzja odrzucona: {e}"
                else:
                    done.append(
                        {"item": item["id"], "change": item.get("change"), "gate": item.get("gate"),
                         "rule": item["policy_pass"]["rule"], "decision": result["decision"]["id"]}
                    )  # fmt: skip
                    continue
            item = {**item, "policy_pass": {**item["policy_pass"], "dropped": {"at": at, "reason": reason}}}
            self._write(item, overwrite=True)
            self.registry.commit([self._path(item["id"])], f"inbox {item['id']}: polityka bramek — bez przejścia")
            done.append({"item": item["id"], "change": item.get("change"), "gate": item.get("gate"), "dropped": reason})
        return done

    def _pause_change(self, change: str, item_id: str, at: str) -> Path | None:
        """Stan „wstrzymana” w zmianie (OM1 §5): kto wstrzymał i od kiedy; brak stanu zmiany — nic."""
        try:
            state = self.changes.get(change)
        except ChangeNotFound:
            return None
        if state.get("paused"):
            return None
        state["paused"] = {"since": at, "item": item_id, "reason": "decyzja po 2 × terminie (OM1)"}
        return self.changes.save(state)

    def agents_paused(self) -> str | None:
        """Powód wstrzymania agentów organizacji (AN6) albo None, gdy działają."""
        return agents_pause.describe(self.registry)

    def _resume_change(self, item: Item, state: dict[str, Any] | None) -> dict[str, Any] | None:
        """Decyzja na pozycji, która wstrzymała zmianę, zdejmuje wstrzymanie; zwraca stan do zapisu albo None."""
        change = item.get("change")
        if not change:
            return None
        if state is None:
            try:
                state = self.changes.get(change)
            except ChangeNotFound:
                return None
        paused = state.get("paused")
        if not isinstance(paused, dict) or paused.get("item") != item["id"]:
            return None
        return {k: v for k, v in state.items() if k != "paused"}

    # --- odczyt ---

    def get(self, item_id: str) -> Item:
        path = self._path(item_id) if _EVENT_ID.match(item_id) else None
        if path is None or not path.is_file():
            raise ItemNotFound(f"W skrzynce nie ma pozycji {item_id} — sprawdź ID przez list_inbox.")
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ItemNotFound(f"{path.name}: uszkodzona pozycja skrzynki.")
        return data

    def items(self, status: str | None = "open") -> list[Item]:
        """Pozycje skrzynki (domyślnie otwarte), od najstarszej."""
        if not self._dir.is_dir():
            return []
        found = [self.get(p.stem) for p in self._dir.glob("*.yaml")]
        if status:
            found = [i for i in found if i["status"] == status]
        return sorted(found, key=lambda i: (i["received_at"], i["id"]))

    # --- decyzja ---

    def decide(
        self,
        item_id: str,
        draft: Decision,
        *,
        outcome: str | None = None,
        accuracy: str | None = None,
        read: dict[str, int] | None = None,
        by_policy: bool = False,
    ) -> dict[str, Any]:
        """Zamyka pozycję decyzją zapisaną w rejestrze; rodzaj i `links.chg` nadaje skrzynka.

        Bramka wymaga `outcome` (approved / changes_requested / rejected), ocena skutku — wyniku potwierdzonego przez
        człowieka (met / not_met / unknown). Po decyzji na bramce stan zmiany się przesuwa, `gate.decided` trafia do
        `outbox/`, a następna faza tf jest uruchamiana. Decyzja z oceny skutku zależy od decyzji o intencji i dostaje
        odczyty z ShipScope jako dowody.

        `read` (AN8): czas od pierwszego pokazania formularza decyzji do zapisu i słowa artefaktu; trafia do pozycji
        i do wpisu `gate.decided` w historii zmiany, nigdy do rejestru decyzji ani do zdarzenia.

        `by_policy` (DV2 część 2, krok 4) tylko z `settle_policy_passes`: bramkę przepuszcza reguła polityki po oknie
        weta, szkic z `gate_policy.pass_draft` ma `authority: policy`, a `gate.decided` dostaje `policy`. Decyzja
        człowieka „changes requested” albo „rejected” przed końcem okna to weto (`policy_veto` w pozycji).
        """
        try:
            read = reading.checked(read)
        except reading.InvalidReading as e:
            raise InvalidDecision(str(e)) from e
        item = self.get(item_id)
        if item["status"] == "superseded":
            raise ItemClosed(f"Pozycję {item_id} zastąpiła nowsza prośba {item['superseded_by']}.")
        if item["status"] != "open":
            raise ItemClosed(f"Pozycja {item_id} jest już zamknięta decyzją {item.get('decision')}.")
        # T7 / OM2: sprawa eskalowana — decyduje tylko adresat; decyzja niesie `escalation` (kontrakt 0.27.0).
        policy_pass = item.get("policy_pass") if item["kind"] == "gate" else None
        if by_policy and not (isinstance(policy_pass, dict) and not policy_pass.get("dropped")):
            raise InvalidDecision(f"Pozycja {item_id} nie ma przejścia regułą polityki bramek.")
        escalations = escalate.Escalations(self.registry.root, now=self.registry.now)
        holder = escalations.holder(item_id)
        if by_policy and holder is not None:
            raise ItemClosed(f"Pozycja {item_id} jest eskalowana — reguła polityki jej nie przepuszcza.")
        if holder is not None and draft.get("decided_by_id") != holder:
            to = (escalations.view(item_id) or {}).get("to", {}).get("name", holder)
            raise ItemClosed(f"This item was escalated to {to}; only they decide (OM2).")
        escalation = escalations.field(item_id)
        if escalation is not None:
            draft = {**draft, "escalation": escalation}
        # N1: operating model — decyduje decydent typu, zastępca (nieobecność, po terminie) albo właściciel usługi;
        # decyzja niesie `authority` (kontrakt 0.34.0). Bez pliku jak dotąd.
        try:
            draft = draft if by_policy else operating_model.check(self.registry, item, draft)
        except operating_model.InvalidModel as e:
            raise InvalidDecision(f"{e} — popraw plik (pdi-records operating-model check).") from e
        if by_policy and outcome != "approved":
            raise InvalidDecision("Reguła polityki bramek tylko przepuszcza bramkę (outcome approved).")
        if not by_policy and draft.get("authority") == "policy":
            raise InvalidDecision("authority: policy nadaje tylko reguła polityki bramek po oknie weta.")
        if item["kind"] == "gate" and outcome not in GATE_OUTCOMES:
            raise InvalidDecision(f"Bramka wymaga outcome: jednego z {', '.join(GATE_OUTCOMES)}.")
        if item["kind"] == "impact_review" and outcome not in IMPACT_OUTCOMES:
            raise InvalidDecision(f"Ocena skutku wymaga outcome: jednego z {', '.join(IMPACT_OUTCOMES)}.")
        if item["kind"] == "problem" and outcome not in PROBLEM_OUTCOMES:
            raise InvalidDecision(f"Triaż problemu wymaga outcome: jednego z {', '.join(PROBLEM_OUTCOMES)}.")
        if item["kind"] == "autonomy" and outcome not in AUTONOMY_OUTCOMES:
            raise InvalidDecision(f"Propozycja autonomii wymaga outcome: {' albo '.join(AUTONOMY_OUTCOMES)}.")
        if item["kind"] == "process" and outcome not in AUTONOMY_OUTCOMES:
            raise InvalidDecision(f"Propozycja uproszczenia bramki wymaga outcome: {' albo '.join(AUTONOMY_OUTCOMES)}.")
        if item["kind"] == "value":
            if outcome not in VALUE_OUTCOMES:
                raise InvalidDecision(f"Baseline wartości wymaga outcome: {' albo '.join(VALUE_OUTCOMES)}.")
            if draft.get("automation"):
                raise InvalidDecision("Baseline wartości zamraża człowiek, nie automat (DW2) — bez pola automation.")
            if (
                outcome == "approved"
                and value_store.path(self.registry.root, item["frozen_on"], item["project"]).exists()
            ):
                raise InvalidDecision(f"Baseline z {item['frozen_on']} już jest zapisany; plik się nie zmienia.")
        incident_record = None
        if item["kind"] == "incident":
            if outcome not in INCIDENT_OUTCOMES:
                raise InvalidDecision(f"Reakcja na incydent wymaga outcome: jednego z {', '.join(INCIDENT_OUTCOMES)}.")
            if draft.get("automation"):
                raise InvalidDecision(
                    "O reakcji na incydent decyduje człowiek, nie automat (DI4) — bez pola automation."
                )
            try:
                incident_record = self.incidents.get(item["incident"])
            except incidents.IncidentNotFound as e:
                raise InvalidDecision(str(e)) from e
        if item["kind"] == gate_policy.KIND:
            if outcome not in gate_policy.OUTCOMES:
                raise InvalidDecision(
                    f"Propozycja polityki bramek wymaga outcome: {' albo '.join(gate_policy.OUTCOMES)}."
                )
            if draft.get("automation"):
                raise InvalidDecision(
                    "Politykę bramek zmienia człowiek (policy.gates, typ chroniony) — bez pola automation."
                )
        if item["kind"] == guardian.KIND and outcome not in guardian.OUTCOMES:
            raise InvalidDecision(f"Przegląd podstawy decyzji wymaga outcome: {' albo '.join(guardian.OUTCOMES)}.")
        if item["kind"] == guardian.KIND and accuracy not in guardian.ACCURACY:
            raise InvalidDecision(f"Przegląd podstawy decyzji wymaga accuracy: {', '.join(guardian.ACCURACY)}.")
        if item["kind"] == "capture" and outcome not in CAPTURE_OUTCOMES:
            raise InvalidDecision(f"Szkic z rozmowy wymaga outcome: {' albo '.join(CAPTURE_OUTCOMES)}.")
        if item["kind"] == "capture" and outcome == "rejected":
            return self._dismiss_capture(item, draft)
        if item["kind"] == "pr_ready":
            if outcome not in PR_READY_OUTCOMES:
                raise InvalidDecision("PR gotowy do przeglądu zamyka outcome: reviewed (bez wpisu w rejestrze).")
            return self._close_pr_ready(item, draft)
        if "answers" in draft:
            checked = _checked_answers(item, draft["answers"])
            draft = {k: v for k, v in draft.items() if k != "answers"} | ({"answers": checked} if checked else {})
        new_policy = None
        if item["kind"] == gate_policy.KIND and outcome == "approved" and item.get("action") == "resume":
            loaded = gate_policy.load(self.registry)
            if (loaded["version"] if loaded else None) != item.get("base_version"):
                raise InvalidDecision(
                    "Polityka bramek zmieniła się od tej propozycji — odrzuć ją i zaproponuj wznowienie od nowa."
                )
        elif item["kind"] == gate_policy.KIND and outcome == "approved":
            try:  # najpierw sprawdzenie (wersja bazowa, schemat, przykłady), żeby nie zapisać decyzji bez polityki
                gate_policy.policy_after(self.registry, item, decision="DEC-0", at=_iso(self.registry.now()))
            except gate_policy.InvalidPolicy as e:
                raise InvalidDecision(str(e)) from e
        if item["kind"] == "autonomy" and outcome == "approved":
            try:  # najpierw sprawdzenie polityki, żeby nie zapisać decyzji, której kontrakt nie przyjmie
                new_policy = autonomy.policy_after(self.registry, item)
            except autonomy.InvalidPolicy as e:
                raise InvalidDecision(str(e)) from e
        links = dict(draft.get("links") or {})
        if item["change"] and links.get("chg", item["change"]) != item["change"]:
            raise InvalidDecision(f"Pozycja dotyczy {item['change']} — links.chg nie może wskazywać innej zmiany.")
        if item["change"]:
            links["chg"] = item["change"]
        state = self.changes.load(item["change"]) if item["kind"] in ("gate", "impact_review") else None
        at = _iso(self.registry.now())
        # Pozycje z G1.5 sprzed F4 nie mają pola gate — bramkę odtwarza się ze zdarzenia.
        gate: str = (item.get("gate") or _gate_of(item["event"]) or "") if item["kind"] == "gate" else ""
        if item["kind"] == "gate" and state is not None:
            try:  # najpierw sprawdzenie przejścia, żeby nie zapisać decyzji, której stan nie przyjmie
                _, planned = flow.gate_decided(state, gate, outcome or "", "DEC-0", at=at, targets=item.get("targets"))
            except flow.InvalidTransition as e:
                raise InvalidDecision(str(e)) from e
            if planned:
                self._refuse_if_running(item["change"])
        pr_warning = self._check_pr(item) if item["kind"] == "gate" and outcome == "approved" else None
        tags = list(draft.get("tags") or [])
        tags += [t for t in _tags(item, gate, outcome) if t not in tags]
        if by_policy and policy_pass:
            tags += [t for t in ("gate-policy:pass", f"regula:{policy_pass['rule']}") if t not in tags]
        extra: dict[str, Any] = {}
        if item["kind"] == "impact_review":
            extra = _impact_fields(item, draft)
        if item["kind"] == "problem":
            extra = _problem_fields(item, draft)
        if item["kind"] == "autonomy":
            extra = {"evidence": [*(draft.get("evidence") or []), autonomy.evidence(item)]}
        if item["kind"] == "process":
            extra = {"evidence": [*(draft.get("evidence") or []), process.evidence(item)]}
        if item["kind"] == "value":
            extra = {"evidence": [*(draft.get("evidence") or []), value.evidence(item["measurement"])]}
        if item["kind"] == gate_policy.KIND:
            extra = {"evidence": [*(draft.get("evidence") or []), gate_policy.evidence(item)]}
        if incident_record is not None:
            extra = {
                "evidence": [*(draft.get("evidence") or []), *incidents.evidence(item, incident_record)],
                "options": [{"option": r, "chosen": r == outcome} for r in INCIDENT_OUTCOMES],
            }
        if item["kind"] == "capture":
            extra = capture.decision_fields(item, draft)
        if item["kind"] == guardian.KIND:
            extra = guardian.decision_fields(item, draft)
            tags.append(f"accuracy:{accuracy}")
        decision_type = draft.get("decision_type") or _decision_type(item, gate)
        if item["kind"] == "autonomy":
            decision_type = autonomy.LEVEL_CHANGE_TYPE
        if item["kind"] == "process":
            decision_type = process.GATE_CHANGE_TYPE
        if item["kind"] == "value":
            decision_type = value.BASELINE_TYPE
        if item["kind"] == "incident":
            decision_type = incidents.RESPONSE_TYPE
        if item["kind"] == gate_policy.KIND:
            decision_type = gate_policy.DECISION_TYPE
        record = {
            **draft,
            **extra,
            "kind": _DECISION_KIND.get(item["kind"], extra.get("kind")),
            "links": links,
            "tags": tags,
        }
        if decision_type:
            record["decision_type"] = decision_type
        decision = self.registry.record(record)

        result: dict[str, Any] = {}
        touched = [self._path(item_id)]
        if item["kind"] == "gate":
            assert outcome is not None and state is not None  # noqa: S101 — zawężenie typu, sprawdzone wyżej
            state, run = flow.gate_decided(
                state, gate, outcome, decision["id"], at=at, targets=item.get("targets"), read=read
            )
            policy = None
            if by_policy and policy_pass:
                policy = {k: policy_pass[k] for k in ("rule", "version", "veto_until")}
            event = _gate_decided_event(
                item_id, item["change"], gate, outcome, decision["id"], at, item.get("artifact_sha256"), policy
            )
            touched.append(self._write_outbox(event))
            result["event"] = event
            paused_by = (state.get("paused") or {}).get("item")
            org_paused = self.agents_paused() if run else None
            if org_paused:
                # AN6: wstrzymani agenci organizacji nie zaczynają następnej fazy żadnej zmiany.
                state["dispatch"] = {"status": "skipped", "at": at, "error": org_paused}
            elif run and paused_by and paused_by != item_id:
                # OM1 §5: wstrzymana zmiana nie zaczyna następnej fazy, dopóki zaległa pozycja nie dostanie decyzji.
                state["dispatch"] = {"status": "skipped", "at": at, "error": f"zmiana wstrzymana przez {paused_by}"}
            elif run:
                state["dispatch"] = self._run(
                    state["change"], run, gate, outcome, decision["id"], at, item.get("artifact_sha256")
                )
            if gate == flow.BASELINE_GATE:
                # „Approve for implementation” ustawia baseline historyjek w ci_for_sdlc (F4).
                state["ci_for_sdlc"] = notify_ci_for_sdlc(self._notify, event, at=at, post=self._notify_post)
                if outcome == "approved" and self._shipscope.url:
                    # Baseline planu to chwila prognozy (G3): cięcia z planu × czas przepływu z ShipScope.
                    state = self._forecast(state, self.registry.now().date(), at)
        elif state is not None:
            state = flow.impact_reviewed(state, decision["id"], at=at, outcome=outcome)
            result["notifications"] = self.problems.impact_reviewed(item["change"], outcome or "", decision["id"])
        if item["kind"] == guardian.KIND and outcome == "reconsider":
            # DM10: „rozważyć ponownie” od razu zakłada zgłoszenie; strażnik go nie paruje (to jego własny wniosek).
            result["problem"] = self.problems.record(guardian.problem_draft(item, decision["id"]), watch=False)
        if item["kind"] == "value" and outcome == "approved":
            document = value.baseline_document(
                item["measurement"],
                frozen_on=item["frozen_on"],
                decision=decision["id"],
                decided_at=at,
                version=_version(),
            )
            written = value_store.write(self.registry.root, document)
            touched.append(written)
            result["baseline"] = written.relative_to(self.registry.root).as_posix()
        if incident_record is not None:
            assert outcome is not None  # noqa: S101 — sprawdzone wyżej
            _, incident_path = self.incidents.set_response(item["incident"], outcome, decision["id"])
            touched.append(incident_path)
            result["incident"] = item["incident"]
        if item["kind"] == gate_policy.KIND and outcome == "approved" and item.get("action") == "resume":
            touched.append(
                gate_policy.record_resume(
                    self.registry, item, decision=decision["id"], at=at, by=str(draft.get("decided_by") or "")
                )
            )
            result["gate_policy"] = {"resumed": item["rule"]}
        elif item["kind"] == gate_policy.KIND and outcome == "approved":
            loaded = gate_policy.load(self.registry)
            document, text = gate_policy.policy_after(self.registry, item, decision=decision["id"], at=at)
            touched += gate_policy.write_policy(
                self.registry,
                text,
                before=loaded["version"] if loaded else None,
                decision=decision["id"],
                at=at,
                by=str(draft.get("decided_by") or ""),
                item=item,
            )
            result["gate_policy"] = document
        if new_policy is not None:
            touched.append(autonomy.write_policy(self.registry, new_policy, decision=decision["id"], at=at))
            result["policy"] = new_policy
        resumed = self._resume_change(item, state)
        if resumed is not None:
            state = resumed
        if state is not None:
            touched.append(self.changes.save(state))

        if item["kind"] == guardian.KIND:
            item = {**item, "reviewed_decision": item["decision"]}  # `decision` dostaje niżej id przeglądu
        item = {**item, "status": "decided", "decision": decision["id"], "decided_at": at}
        if by_policy and policy_pass:
            item["policy_passed"] = {k: policy_pass[k] for k in ("rule", "version", "veto_until")}
        elif (
            isinstance(policy_pass, dict)
            and not policy_pass.get("dropped")
            and outcome in gate_policy.VETO_OUTCOMES
            and at < str(policy_pass.get("veto_until") or "")
        ):  # weto decydenta w oknie weta: bezpiecznik reguły (decyzja 4)
            item["policy_veto"] = {
                "rule": policy_pass["rule"], "version": policy_pass["version"], "at": at, "outcome": outcome
            }  # fmt: skip
        if outcome is not None:
            item["outcome"] = outcome
        if accuracy is not None:
            item["accuracy"] = accuracy
        if read is not None:
            item["read"] = read
        self._write(item, overwrite=True)
        warning = self.registry.commit(touched, f"inbox {item_id}: zamknięta decyzją {decision['id']}")
        warning = " ".join(w for w in (pr_warning, warning) if w) or None
        return {
            "item": item,
            "decision": decision,
            "change": state,
            **result,
            **({"warning": warning} if warning else {}),
        }

    # --- prognoza (G3) ---

    def make_forecast(self, change: str, *, today: date | None = None) -> dict[str, Any]:
        """Liczy prognozę zmiany od nowa (np. po poprawie planu) i zapisuje ją w stanie zmiany."""
        at = _iso(self.registry.now())
        state = self._forecast(self.changes.get(change), today or self.registry.now().date(), at)
        self.registry.commit([self.changes.save(state)], f"{change}: prognoza")
        return dict(state["forecast"])

    def settle_forecasts(self, *, today: date | None = None) -> list[dict[str, Any]]:
        """Przebieg dzienny (`pdi-forecast`): wynik dla dostarczonych zmian, nowa próba nieudanych prognoz."""
        if not self._shipscope.url:
            return []
        day, at = today or self.registry.now().date(), _iso(self.registry.now())
        changed, touched = [], []
        for state in self.changes.all(status=None):
            new = self._settle(state, day, at)
            if new is state:
                continue
            touched.append(self.changes.save(new))
            made = new.get("forecast") or {}
            entry = {"change": new["change"], "forecast": made.get("status"), "actual": made.get("actual")}
            if "flow" in new and "flow" not in state:
                entry["flow_days"] = new["flow"]["actual_days"]
            changed.append(entry)
        if touched:
            self.registry.commit(touched, f"prognozy: {', '.join(c['change'] for c in changed)}")
        return changed

    def _forecast(self, state: flow.State, today: date, at: str) -> flow.State:
        change = state["change"]
        tasks, error = forecast.read_tasks(self._shipscope, change, get=self._shipscope_get)
        history = None
        if tasks is not None:
            start = today - timedelta(days=forecast.HISTORY_DAYS - 1)
            history, error = forecast.read_flow(self._shipscope, start, today, get=self._shipscope_get)
        made: dict[str, Any]
        if tasks is None or history is None:
            made = {"status": "failed", "made_at": at, "error": error}
        else:
            made = {"status": "ok", "made_at": at, **forecast.estimate(tasks, history)}
        return flow.forecast_made(state, made, at=at)

    def _settle(self, state: flow.State, today: date, at: str) -> flow.State:
        """Stan z wynikiem prognozy i rzeczywistym czasem przepływu, z ponowioną nieudaną prognozą albo ten sam obiekt.

        Rzeczywisty czas przepływu (`flow`) dostaje każda wydana zmiana, także bez prognozy albo z nieudaną (PRB-22).
        """
        if not self._shipscope.url:
            return state
        raw = state.get("forecast")
        made: dict[str, Any] | None = raw if isinstance(raw, dict) else None
        # Nieudana prognoza: ponowiona, dopóki zmiana jest otwarta i niewydana. Po pierwszym wydaniu byłaby już
        # częściowo wynikiem — zostaje nieudana; zamkniętej zmiany też nie prognozuje się od nowa.
        if made is not None and made["status"] != "ok" and state["status"] == "open" and not state.get("releases"):
            return self._forecast(state, today, at)
        forecast_open = made is not None and made["status"] == "ok" and "actual" not in made
        flow_open = "flow" not in state and bool(state.get("releases"))
        if not forecast_open and not flow_open:
            return state
        history_at = [h.get("at") for h in state.get("history") or [] if isinstance(h, dict) and h.get("at")]
        since = str(made["made_at"] if made else (history_at[0] if history_at else _iso(self.registry.now())))
        start = max(date.fromisoformat(since[:10]), today - timedelta(days=impact.MAX_WINDOW_DAYS - 1))
        history, _ = forecast.read_flow(self._shipscope, min(start, today), today, get=self._shipscope_get)
        delivered = next(
            (c for c in (history or {}).get("changes", []) if isinstance(c, dict) and c.get("key") == state["change"]),
            None,
        )
        days = (delivered or {}).get("flowDays")
        if not isinstance(days, int | float) or isinstance(days, bool):
            return state
        new = state
        if forecast_open:
            assert made is not None  # noqa: S101 — zawężenie typu
            new = flow.forecast_settled(new, forecast.compare(made, float(days)), at=at)
        if "flow" not in new:
            new = flow.flow_measured(new, float(days), at=at)
        return new

    def retry_dispatch(self, change: str) -> dict[str, Any]:
        """Ponawia nieudane albo pominięte uruchomienie fazy i nieudaną wysyłkę decyzji do ci_for_sdlc."""
        state = self.changes.get(change)
        last: dict[str, Any] = state.get("dispatch") or {}
        sent_ci: dict[str, Any] = state.get("ci_for_sdlc") or {}
        if last.get("status") == "running":
            self._refuse_if_running(change)
        redo_run = bool(last) and last["status"] in ("failed", "skipped")
        redo_ci = bool(sent_ci) and sent_ci["status"] != "sent"
        if not redo_run and not redo_ci:
            raise InvalidDecision(f"{change}: nie ma uruchomienia fazy ani wysyłki do ci_for_sdlc do ponowienia.")
        at = _iso(self.registry.now())
        out: dict[str, Any] = {"change": change}
        gate_only = (
            redo_run and self._dispatch.local and self._dispatch.checkout
            and last.get("step") == "gate" and isinstance(last.get("pr"), str)
        )  # fmt: skip
        if gate_only:
            log = Path(last.get("log") or self.registry.root / "runs" / f"{change}-{last['phase']}-gate.log")
            result = dispatch_local.request_gate(
                checkout=Path(str(self._dispatch.checkout)),
                change=change,
                phase=last["phase"],
                url=last["pr"],
                env=os.environ,
                run=self._local_run or dispatch_local.default_run,
                log=log,
            )
            state = self.changes.get(change)  # odbiornik mógł właśnie zapisać prośbę o bramkę
            kept = {k: v for k, v in (state.get("dispatch") or last).items() if k not in ("step", "error")}
            state["dispatch"] = {**kept, **result}
            state["history"].append({"at": at, "what": "dispatch.gate_retried", "status": result["status"]})
            out["dispatch"] = state["dispatch"]
            redo_run = False
        if redo_run:
            run = {
                "phase": last["phase"],
                "rework": last["rework"],
                "source": last.get("source"),
                "problem": last.get("problem"),
            }
            if (
                self._dispatch.local and run["source"] and not run["problem"]
            ):  # lokalnie treści zgłoszenia nie ma w stanie
                run["problem"] = self.problems.phase_problem(self.problems.get(run["source"]))
            pinned = next(  # 0.21.0: ponowienie niesie skrót artefaktu z pozycji, którą zamknęła ta decyzja
                (i.get("artifact_sha256") for i in self.items(status=None) if i.get("decision") == last["decision"]),
                None,
            )
            state["dispatch"] = self._run(change, run, last["gate"], last["outcome"], last["decision"], at, pinned)
            state["history"].append({"at": at, "what": "dispatch.retried", "status": state["dispatch"]["status"]})
            out["dispatch"] = state["dispatch"]
        if redo_ci:
            event = json.loads((self._outbox / f"{sent_ci['event']}.json").read_text(encoding="utf-8"))
            state["ci_for_sdlc"] = notify_ci_for_sdlc(self._notify, event, at=at, post=self._notify_post)
            state["history"].append({"at": at, "what": "ci_for_sdlc.retried", "status": state["ci_for_sdlc"]["status"]})
            out["ci_for_sdlc"] = state["ci_for_sdlc"]
        path = self.changes.save(state)
        warning = self.registry.commit([path], f"{change}: ponowione uruchomienie fazy lub wysyłka do ci_for_sdlc")
        return {**out, **({"warning": warning} if warning else {})}

    def _run(
        self,
        change: str,
        run: dict[str, Any],
        gate: str,
        outcome: str,
        decision: str,
        at: str,
        artifact_sha256: str | None = None,
    ) -> dict[str, Any]:
        result = dispatch_phase(
            self._dispatch,
            change=change,
            phase=run["phase"],
            gate=gate,
            outcome=outcome,
            decision=decision,
            rework=run["rework"],
            at=at,
            post=self._post,
            source=run.get("source"),
            problem=run.get("problem"),
            decision_text=self._decision_text(decision),
            answers=self._answers(decision),
            decisions=phase_decisions.linked(self.registry, change, exclude=decision),
            artifact_sha256=artifact_sha256 if outcome == "approved" else None,
            policy=self._policy(decision) if outcome == "approved" else None,
            runs_dir=self.registry.root / "runs",
            spawn=self._local_spawn,
            run=self._local_run,
        )
        kept = ("source",) if self._dispatch.local else ("source", "problem")
        extra = {k: run[k] for k in kept if run.get(k)}
        return {**result, "gate": gate, "outcome": outcome, "decision": decision, **extra}

    def _policy(self, decision: str) -> dict[str, str] | None:
        """Reguła polityki bramek, która przepuściła bramkę (`authority: policy`), w kształcie `gate.decided.policy`.

        Idzie do tf (wejście `policy`), żeby `decisions.md` mówił, która reguła i która wersja polityki zdecydowała
        (kontrakt 0.48.0, krok 5 DV2); decyzja człowieka nie ma reguły.
        """
        try:
            d = self.registry.get(decision)
        except DecisionNotFound:
            return None
        auto = d.get("automation") or {}
        if d.get("authority") != "policy" or not all(auto.get(k) for k in ("rule", "policy_version", "veto_until")):
            return None
        return {"rule": auto["rule"], "version": auto["policy_version"], "veto_until": auto["veto_until"]}

    def _decision_text(self, decision: str) -> str | None:
        """Ustalenie i uzasadnienie decyzji z rejestru — dla `decisions.md` w repo produktu (PRB-3)."""
        try:
            d = self.registry.get(decision)
        except DecisionNotFound:
            return None
        return phase_decisions.text(d)

    def _answers(self, decision: str) -> list[dict[str, str]] | None:
        """Odpowiedzi decyzji na pytania bramki — do wpisu `## Bramka …` w `decisions.md` (Z1)."""
        try:
            return phase_decisions.answers(self.registry.get(decision))
        except DecisionNotFound:
            return None

    def _check_pr(self, item: Item) -> str | None:
        """Odmawia zatwierdzenia bramki z niezmergowanym PR-em fazy (PRB-2); stan nieznany daje ostrzeżenie."""
        url = item.get("url")
        if self._pr_state is None or not isinstance(url, str) or not pr_state_mod.is_pr_url(url):
            return None
        found = self._pr_state(url)
        if found["state"] == "merged":
            return None
        if found["state"] in ("open", "closed"):
            how = "jest otwarty" if found["state"] == "open" else "zamknięto bez merge'u"
            raise InvalidDecision(
                f"PR fazy {url} {how} — następna faza startuje od aktualnego main, więc najpierw zrób merge "
                "i zatwierdź ponownie albo wybierz changes_requested."
            )
        return f"Nie sprawdzono, czy PR {url} jest zmergowany ({found.get('reason', 'brak powodu')}) — upewnij się sam."

    def _refuse_if_running(self, change: str) -> None:
        busy = dispatch_local.running(self.registry.root / "runs", change)
        if busy is not None:
            raise InvalidDecision(f"{change}: trwa poprzednia faza (log {busy}) — poczekaj na jej koniec i ponów.")

    # --- pliki ---

    def _path(self, item_id: str) -> Path:
        return self._dir / f"{item_id}.yaml"

    def _write(self, item: Item, *, overwrite: bool) -> None:
        if not overwrite and item.get("status") == "open":
            days = operating_model.business_days(self.registry, item)  # N1: termin typu z operating modelu
            if days is not None and not item.get("business_days"):
                item["business_days"] = days
        if not overwrite and item.get("status") == "open" and self._channels.url:
            if self._path(item["id"]).exists():
                raise FileExistsError(item["id"])
            item["waiting_notice"] = waiting.notify(
                self._channels,
                item,
                at=_iso(self.registry.now()),
                post=self._channels_post,
                to=operating_model.recipients(self.registry, item),
            )
        text = yaml.safe_dump(item, sort_keys=False, allow_unicode=True, width=1000)
        with self._path(item["id"]).open("w" if overwrite else "x", encoding="utf-8") as f:
            f.write(text)

    def _write_outbox(self, event: dict[str, Any]) -> Path:
        self._outbox.mkdir(parents=True, exist_ok=True)
        path = self._outbox / f"{event['id']}.json"
        path.write_text(json.dumps(event, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return path


def _check_event(event: dict[str, Any]) -> None:
    errors = contract.rules_broken("event", event)
    if errors:
        raise InvalidEvent("Zdarzenie niezgodne z kontraktem: " + "; ".join(errors))
    allowed = ACCEPTED.get(event["source"])
    if allowed is None:
        raise InvalidEvent(f"source: skrzynka nie przyjmuje zdarzeń od {event['source']}.")
    if event["type"] not in allowed:
        raise InvalidEvent(f"type: {event['type']} nie jest przyjmowane od source {event['source']}.")
    if not _EVENT_ID.match(event["id"]):
        raise InvalidEvent("id: dozwolone litery, cyfry, „.”, „_” i „-” (do 128 znaków, bez „..”).")


def _checked_answers(item: Item, answers: Any) -> list[dict[str, str]] | None:
    """Odpowiedzi na pytania pozycji bramki: każde pytanie dosłownie z `questions`, raz, z niepustą odpowiedzią."""
    if not answers:
        return None
    if item["kind"] != "gate":
        raise InvalidDecision("answers: odpowiedzi na pytania przyjmuje tylko bramka (kind gate).")
    asked = [str(q).strip() for q in item.get("questions") or []]
    if not asked:
        raise InvalidDecision(f"answers: pozycja {item['id']} nie ma pytań z artefaktu — pomiń answers.")
    out: list[dict[str, str]] = []
    for a in answers:
        question, answer = str(a.get("question") or "").strip(), str(a.get("answer") or "").strip()
        if question not in asked:
            listed = "; ".join(f"„{q}”" for q in asked)
            raise InvalidDecision(f"answers: pytania „{question}” nie ma wśród pytań pozycji ({listed}).")
        if any(o["question"] == question for o in out):
            raise InvalidDecision(f"answers: odpowiedź na „{question}” podana dwa razy.")
        if not answer:
            raise InvalidDecision(f"answers: pusta odpowiedź na „{question}”.")
        out.append({"question": question, "answer": answer})
    return out


def _content_tag(payload: dict[str, Any]) -> str:
    """Znacznik treści decyzji z `decision.recorded`: skrót pól bez tych, które nie zmieniają decyzji (§8)."""
    origin = {k: v for k, v in (payload.get("origin") or {}).items() if k not in _ORIGIN_NOT_CONTENT}
    content = {**{k: v for k, v in payload.items() if k not in ("origin", "supersedes")}, "origin": origin}
    digest = hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return f"content:{digest[:12]}"


def _gate_of(event: dict[str, Any]) -> str | None:
    """Bramka, o którą prosi zdarzenie, albo None."""
    p = event["payload"]
    if event["type"] == "gate.requested":
        return str(p["gate"])
    if event["type"] == "readiness.changed" and p["readiness"] == "ready":
        return flow.BASELINE_GATE
    if event["type"] == "release.stage_changed":
        return f"stage:{p['flag']}:{p['to_stage']}"
    return None


def _summary(event: dict[str, Any]) -> str:
    p = event["payload"]
    if event["type"] == "gate.requested":
        return str(p["summary"])
    if event["type"] == "readiness.changed":
        questions = p.get("open_questions")
        left = f", otwarte pytania: {questions}" if questions is not None else ""
        return f"{p['change']}: ci_for_sdlc — gotowe do implementacji{left}. Approve for implementation?"
    where = f"{p['change']} {p['release']}" if p.get("release") else p["change"]
    step = f"z etapu {p['from_stage']} na {p['to_stage']}" if p.get("from_stage") else f"na etap {p['to_stage']}"
    rollout = f" (udostępnienie {p['rollout']}%)" if p.get("rollout") is not None else ""
    return f"{where}: flaga {p['flag']} przeszła {step}{rollout}. Przejść dalej?"


def _impact_fields(item: Item, draft: Decision) -> dict[str, Any]:
    """Zależność od decyzji o intencji i odczyt z ShipScope jako dowód (tylko gdy pdi coś zmierzył)."""
    out: dict[str, Any] = {}
    intent = item.get("intent")
    deps = list(draft.get("dependencies") or [])
    if intent and intent not in deps:
        out["dependencies"] = [*deps, intent]
    observed = (item.get("draft") or {}).get("observed")
    if observed is not None:
        reading = {"text": f"ShipScope: {item['draft']['reason']}", "epistemic_status": "observation"}
        out["evidence"] = [*(draft.get("evidence") or []), reading]
    return out


def _problem_fields(item: Item, draft: Decision) -> dict[str, Any]:
    """Odczyt pasma kontrolnego tf jako dowód decyzji z triażu."""
    p = item["metric"]
    text = f"tf, pasma kontrolne: {p['metric']} = {p['value']} wobec progu {p['threshold']}"
    text += f" ({p['window']})" if p.get("window") else ""
    text += f". {p['diagnosis']}" if p.get("diagnosis") else "."
    return {"evidence": [*(draft.get("evidence") or []), {"text": text, "epistemic_status": "observation"}]}


def _version() -> str:
    """Wersja pdi do pliku baseline'u (z pakietu; obraz z poza instalacji — „unknown”)."""
    try:
        return metadata.version("pdi")
    except metadata.PackageNotFoundError:
        return "unknown"


def _decision_type(item: Item, gate: str) -> str | None:
    """Typ decyzji z pozycji skrzynki: bramka etapu flagi → flag.stage_advance, inna bramka → gate.<bramka>.

    Szkic z rozmowy (A5) nie ma typu, chyba że poda go człowiek."""
    if item["kind"] != "gate":
        return _DECISION_TYPE.get(item["kind"])
    if item["event"]["type"] == "release.stage_changed":
        return "flag.stage_advance"
    slug = re.sub(r"[^a-z0-9]+", "_", gate.lower()).strip("_")
    return f"gate.{slug}" if slug[:1].isalpha() else f"gate.g{slug}"


def _tags(item: Item, gate: str, outcome: str | None) -> list[str]:
    if item["kind"] == "capture":
        return ["capture", f"capture:{item['source']['kind']}"]
    if item["kind"] == "autonomy":
        return ["autonomy", f"autonomy:{outcome}", f"typ:{item['decision_type']}"]
    if item["kind"] == "process":
        return ["process", f"process:{outcome}", f"bramka:{item['gate']}"]
    if item["kind"] == "value":
        return ["value", f"value:{outcome}", *([f"projekt:{item['project']}"] if item.get("project") else [])]
    if item["kind"] == "incident":
        return ["incident", f"incident:{outcome}", f"incydent:{item['incident']}", f"severity:{item['severity']}"]
    if item["kind"] == guardian.KIND:
        return ["guardian", f"guardian:{outcome}", f"decyzja:{item['decision']}"]
    if item["kind"] == gate_policy.KIND:
        rule = [f"regula:{item['rule']}"] if item.get("rule") else []
        return ["gate-policy", f"gate-policy:{outcome}", f"gate-policy:{item.get('action')}", *rule]
    if item["kind"] == "problem":
        return ["metric-breached", f"problem:{outcome}", f"metric:{item['metric']['metric']}"]
    if item["kind"] != "gate":
        return ["mvp-impact", f"impact:{outcome}"]
    tags = [f"gate:{outcome}", f"bramka:{gate}"]
    if item["event"]["type"] == "release.stage_changed":
        tags.insert(0, "release-stage")
    return tags


def _gate_decided_event(
    item_id: str,
    change: str,
    gate: str,
    outcome: str,
    decision: str,
    at: str,
    artifact_sha256: str | None = None,
    policy: dict[str, str] | None = None,
) -> dict[str, Any]:
    event = {
        "id": f"gate.decided-{item_id}",
        "type": "gate.decided",
        "occurred_at": at,
        "source": "pdi",
        "contract_version": contract.CONTRACT_VERSION,
        "payload": {
            "change": change,
            "gate": gate,
            "outcome": outcome,
            "decision": decision,
            **({"artifact_sha256": artifact_sha256} if artifact_sha256 else {}),  # 0.21.0: zatwierdzona wersja
            **({"policy": policy} if policy else {}),  # 0.48.0: bramkę przepuściła reguła polityki, nie człowiek
        },
    }
    errors = contract.errors("event", event)
    if errors:  # błąd programu, nie danych z zewnątrz
        raise RuntimeError("gate.decided niezgodne z kontraktem: " + "; ".join(errors))
    return event


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
