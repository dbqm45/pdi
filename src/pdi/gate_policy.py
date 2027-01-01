"""Polityka bramek organizacji (DV2 część 2, kontrakt 0.48.0; plan: docs/plan-dv2-polityka-bramek.md).

Plik `gate-policy.yaml` w katalogu rejestru (`contract/gate-policy.schema.json`) mówi, które bramki reguła może
przepuścić po oknie weta. Zmienia go tylko decyzja człowieka typu chronionego `policy.gates` w skrzynce
(`Inbox.propose_gate_policy`, `Inbox.propose_gate_policy_activations`, `Inbox.decide`); każda wersja ma skrót SHA-256
pliku z końcami linii LF, a historia zmian leży w `gate-policy-history.jsonl`.

Cień (krok 3 planu): przy każdym `gate.requested` pdi liczy werdykt każdej reguły (`verdict`, czysta funkcja nad
bramką, oceną `tf risk` i repozytorium) i zapisuje go obok pozycji. `report` liczy, ile werdyktów „przepuść” człowiek
zatwierdził, a `activation_proposals` proponuje włączenie reguły, gdy ostatnie `autonomy.lower_when.last_decisions`
takich bramek mają co najmniej `min_unedited_share` zatwierdzonych i żadnej odrzuconej (decyzja 5).

Reguły włączone (krok 4): gdy włączona reguła przepuszcza prośbę, pozycja dostaje `policy_pass` (`pending_pass`)
z końcem okna weta. Do tej chwili decydent decyduje jak zwykle; „changes requested” albo „rejected” to weto
(`policy_veto` w pozycji). Po końcu okna `Inbox.settle_policy_passes` sprawdza regułę jeszcze raz (`drop_reason`:
ta sama wersja polityki, reguła dalej włączona, ten sam werdykt, brak zawieszenia) i zapisuje decyzję bramki
z `authority: policy` (`pass_draft`). Bezpieczniki (decyzja 4): weto albo notatka przeglądu przebiegów „agent
powinien był zapytać” (AN10) przy bramce zawieszają regułę dla tej bramki i repozytorium (`suspensions`); wraca ona
dopiero decyzją człowieka (`resume_proposal`).

Werdykt jest domyślnie zamknięty: brak oceny, ocena bez `base`, poziom albo pozycja `high`, kategoria z listy stałej
suity (`contract.json` → `gate_policy.human_categories`) albo z `exclude_categories` reguły, bramka spoza
`gate_policy.gates` albo spoza reguły i repozytorium spoza `repos` — człowiek. Te same wyniki daje wzorcowa
implementacja kontraktu (`contract/fixtures/gate-policy/cases.json`). Niezależnie od pliku każda reguła musi zostawić
u człowieka przykłady z `SUITE_MUST_STAY_HUMAN` (decyzja 6 A).
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from pdi import contract
from pdi.registry import Registry

POLICY_FILE = "gate-policy.yaml"
HISTORY_FILE = "gate-policy-history.jsonl"
DECISION_TYPE = "policy.gates"
KIND = "gate_policy"
OUTCOMES = ("approved", "rejected")
PASS, HUMAN = "pass", "human"
ACTIVE = "active"
VETO_OUTCOMES = ("changes_requested", "rejected")
_DURATION = re.compile(r"^P(?:([0-9]+)D)?(?:T(?:([0-9]+)H)?(?:([0-9]+)M)?(?:([0-9]+)S)?)?$")
GATE_KINDS = ("gate",)
# Bramki, których nie obniży żaden plik polityki (decyzja 2 A): stały zestaw suity sprawdzany przy każdej regule.
ALWAYS_HUMAN_GATES = ("B3", "approve-for-implementation", "B4", "B5")
_PLACEHOLDER_DECISION = "DEC-0"


class InvalidPolicy(ValueError):
    """Polityka bramek niezgodna z kontraktem albo reguła, która przepuściłaby przykład „musi zostać u człowieka”."""


def settings() -> dict[str, Any]:
    gate_policy: dict[str, Any] = contract.settings()["gate_policy"]
    return gate_policy


def _thresholds() -> dict[str, Any]:
    lower: dict[str, Any] = contract.settings()["autonomy"]["lower_when"]
    return lower


def _low(items: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"level": "low", "items": items or [], "files": 1, "base": "origin/main"}


def _suite_examples() -> list[dict[str, Any]]:
    examples: list[dict[str, Any]] = [
        {"gate": gate, "risk": _low(), "why": f"{gate} zawsze u człowieka"} for gate in ALWAYS_HUMAN_GATES
    ]
    for gate in settings()["gates"]:
        examples += [
            {"gate": gate, "why": "prośba bez oceny ryzyka"},
            {"gate": gate, "risk": {"level": "low", "items": [], "files": 1}, "why": "ocena bez base"},
            {"gate": gate, "risk": {**_low(), "level": "high"}, "why": "poziom high"},
            {
                "gate": gate,
                "risk": _low([{"level": "high", "category": "other", "file": "x", "reason": "high"}]),
                "why": "pozycja high",
            },
        ]
        for category in settings()["human_categories"]:
            item = {"level": "low", "category": category, "file": "x", "reason": category}
            examples.append({"gate": gate, "risk": _low([item]), "why": f"kategoria {category}"})
    return examples


SUITE_MUST_STAY_HUMAN: list[dict[str, Any]] = _suite_examples()


def policy_path(registry: Registry) -> Path:
    return registry.root / POLICY_FILE


def history_path(registry: Registry) -> Path:
    return registry.root / HISTORY_FILE


def version_of(text: str) -> str:
    """Wersja polityki: SHA-256 pliku z końcami linii LF (CRLF → LF), jak `artifact_sha256`."""
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def verdict(rule: dict[str, Any], gate: str, risk: Any, repo: str | None) -> str:
    """`pass`, gdy reguła przepuszcza bramkę, inaczej `human` (tryb reguły nie zmienia werdyktu, tylko jego skutek)."""
    when = rule["when"]
    if gate not in settings()["gates"] or gate not in rule["gates"]:
        return HUMAN
    if not isinstance(risk, dict) or not risk.get("base") or risk.get("level") not in when["levels"]:
        return HUMAN
    held = set(settings()["human_categories"]) | set(when.get("exclude_categories") or [])
    for item in risk.get("items") or []:
        if not isinstance(item, dict) or item.get("level") == "high" or item.get("category") in held:
            return HUMAN
    repos = when.get("repos")
    if repos is not None and (not repo or repo.lower() not in {r.lower() for r in repos}):
        return HUMAN
    return PASS


def problems(policy: dict[str, Any]) -> list[str]:
    """Powtórzone id reguł i przykłady „musi zostać u człowieka” (z pliku i zestawu suity), które by przeszły."""
    out: list[str] = []
    seen: set[str] = set()
    for rule in policy.get("rules") or []:
        if rule["id"] in seen:
            out.append(f"reguła {rule['id']} występuje więcej niż raz")
        seen.add(rule["id"])
        for n, example in enumerate(rule.get("must_stay_human") or []):
            if verdict(rule, example["gate"], example.get("risk"), example.get("repo")) != HUMAN:
                out.append(f"reguła {rule['id']} przepuszcza must_stay_human[{n}] ({example['why']})")
        for example in SUITE_MUST_STAY_HUMAN:
            if verdict(rule, example["gate"], example.get("risk"), example.get("repo")) != HUMAN:
                out.append(f"reguła {rule['id']} przepuszcza przykład suity: {example['why']} ({example['gate']})")
    return out


def check(policy: dict[str, Any]) -> None:
    """Rzuca InvalidPolicy, gdy plik jest niezgodny ze schematem albo któraś reguła przepuści przykład."""
    errors = contract.errors("gate_policy", policy)
    if errors:
        raise InvalidPolicy(f"{POLICY_FILE} niezgodny z kontraktem: " + "; ".join(errors))
    found = problems(policy)
    if found:
        raise InvalidPolicy(f"{POLICY_FILE}: " + "; ".join(found))


def parse(text: str) -> dict[str, Any]:
    """Polityka z tekstu YAML, sprawdzona (`check`)."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise InvalidPolicy(f"{POLICY_FILE}: to nie jest poprawny YAML ({e.__class__.__name__}).") from e
    if not isinstance(data, dict):
        raise InvalidPolicy(f"{POLICY_FILE}: oczekiwany obiekt z listą rules.")
    check(data)
    return data


def load(registry: Registry) -> dict[str, Any] | None:
    """`{"policy", "version"}` albo None bez pliku (wtedy każda bramka idzie do człowieka jak dotąd)."""
    path = policy_path(registry)
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    return {"policy": parse(text), "version": version_of(text)}


def check_proposed(policy: dict[str, Any]) -> dict[str, Any]:
    """Proponowana polityka bez `decision` i `updated_at` (nadaje je decyzja); zwraca ją bez tych pól."""
    body = {k: v for k, v in policy.items() if k not in ("decision", "updated_at")}
    check({**body, "decision": _PLACEHOLDER_DECISION, "updated_at": "2000-01-01T00:00:00Z"})
    return body


def shadow(loaded: dict[str, Any] | None, gate: str, risk: Any, repo: str | None) -> dict[str, Any] | None:
    """Werdykt cienia dla prośby o bramkę: wersja polityki i werdykt każdej reguły (bez reguł = None)."""
    if loaded is None or not loaded["policy"].get("rules"):
        return None
    rules = [
        {"rule": r["id"], "mode": r["mode"], "verdict": verdict(r, gate, risk, repo), "veto_window": r["veto_window"]}
        for r in loaded["policy"]["rules"]
    ]
    return {"version": loaded["version"], "rules": rules}


def passing(item: dict[str, Any]) -> list[dict[str, Any]]:
    """Reguły, których werdykt cienia przy pozycji to „przepuść”."""
    found = (item.get("policy_shadow") or {}).get("rules") or []
    return [r for r in found if r.get("verdict") == PASS]


def report(registry: Registry, items: list[dict[str, Any]], rounds: Sequence[dict[str, Any]] = ()) -> dict[str, Any]:
    """Polityka i dla każdej reguły pomiar cienia (ile bramek przepuściłaby, jak zdecydował człowiek, czy włączyć)
    oraz działanie reguły włączonej: przejścia, weta, czekające okna weta, przejścia odwołane, zawieszenia."""
    lower = _thresholds()
    window, min_share = int(lower["last_decisions"]), float(lower["min_unedited_share"])
    base: dict[str, Any] = {"window": window, "min_share": min_share, "file": POLICY_FILE}
    try:
        loaded = load(registry)
    except InvalidPolicy as e:
        return {**base, "error": str(e), "version": None, "rules": []}
    if loaded is None:
        return {**base, "version": None, "rules": []}
    policy = loaded["policy"]
    gates = sorted((i for i in items if i.get("kind") in GATE_KINDS), key=lambda i: str(i.get("received_at") or ""))
    found = suspensions(registry, gates, rounds, loaded)
    rows = []
    for rule in policy["rules"]:
        shadowed = [i for i in gates if any(r["rule"] == rule["id"] for r in passing(i))]
        decided = [
            i for i in shadowed if i.get("status") == "decided" and i.get("outcome") and not i.get("policy_passed")
        ]  # mierzy się decyzje ludzi; przejścia samej reguły nie są dowodem, że człowiek by zatwierdził
        planned = [i for i in gates if (i.get("policy_pass") or {}).get("rule") == rule["id"]]
        last = decided[-window:]
        approved = sum(1 for i in last if i["outcome"] == "approved")
        rejected = sum(1 for i in last if i["outcome"] == "rejected")
        share = round(approved / len(last), 4) if last else None
        ready = (
            rule["mode"] == "shadow"
            and len(last) >= window
            and share is not None
            and share >= min_share
            and not rejected
        )
        rows.append(
            {
                "id": rule["id"],
                "description": rule["description"],
                "gates": rule["gates"],
                "levels": rule["when"]["levels"],
                "repos": rule["when"].get("repos"),
                "mode": rule["mode"],
                "activated": rule.get("activated"),
                "veto_window": rule["veto_window"],
                "shadow_passes": len(shadowed),
                "open": sum(1 for i in shadowed if i.get("status") == "open"),
                "measured": len(last),
                "approved": approved,
                "changes_requested": sum(1 for i in last if i["outcome"] == "changes_requested"),
                "rejected": rejected,
                "approved_share": share,
                "ready_to_activate": ready,
                "passed": len(passed(gates, rule["id"])),
                "vetoed": sum(1 for i in gates if (i.get("policy_veto") or {}).get("rule") == rule["id"]),
                "pending": [
                    {
                        "item": i["id"],
                        "change": i.get("change"),
                        "gate": i.get("gate"),
                        "veto_until": i["policy_pass"]["veto_until"],
                    }
                    for i in planned
                    if i.get("status") == "open" and not i["policy_pass"].get("dropped")
                ],  # fmt: skip
                "dropped": sum(1 for i in planned if i["policy_pass"].get("dropped")),
                "suspensions": [x for x in found if x["rule"] == rule["id"]],
            }
        )
    return {
        **base,
        "version": loaded["version"],
        "decision": policy["decision"],
        "updated_at": policy["updated_at"],
        "rules": rows,
    }


def activation_proposals(registry: Registry, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Propozycje włączenia reguł gotowych według decyzji 5, w kształcie pozycji skrzynki (bez id i czasu)."""
    found = report(registry, items)
    loaded = load(registry) if found["version"] else None
    if loaded is None:
        return []
    out = []
    for row in found["rules"]:
        if not row["ready_to_activate"]:
            continue
        proposed = copy.deepcopy(check_proposed(loaded["policy"]))
        for rule in proposed["rules"]:
            if rule["id"] == row["id"]:
                rule["mode"] = "active"
        share = f"{row['approved']}/{row['measured']}"
        reason = (
            f"w cieniu przepuściłaby {row['measured']} ostatnich rozstrzygniętych bramek: {share} zatwierdzonych, "
            f"żadna odrzucona (progi {found['window']} i {round(found['min_share'] * 100)}%)"
        )
        out.append(
            {
                "action": "activate",
                "rule": row["id"],
                "base_version": loaded["version"],
                "policy": proposed,
                "measurement": {k: row[k] for k in ("measured", "approved", "changes_requested", "rejected")},
                "reason": reason,
                "summary": f"Polityka bramek: włączyć regułę {row['id']}? {reason}.",
            }
        )
    return out


def replacement(registry: Registry, text: str) -> dict[str, Any]:
    """Propozycja zastąpienia polityki tekstem YAML, w kształcie pozycji skrzynki (bez id i czasu).

    Reguła, która nie była włączona, nie może się włączyć w ten sposób: włączenie to osobna decyzja z pomiaru cienia
    (decyzja 5); włączone reguły zachowują swoje `activated`.
    """
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise InvalidPolicy(f"{POLICY_FILE}: to nie jest poprawny YAML ({e.__class__.__name__}).") from e
    if not isinstance(data, dict):
        raise InvalidPolicy(f"{POLICY_FILE}: oczekiwany obiekt z listą rules.")
    loaded = load(registry)
    current = {r["id"]: r for r in (loaded["policy"]["rules"] if loaded else [])}
    for rule in data.get("rules") or []:
        if not isinstance(rule, dict) or rule.get("mode") != "active":
            continue
        before = current.get(str(rule.get("id")))
        if before is None or before["mode"] != "active":
            raise InvalidPolicy(
                f"reguła {rule.get('id')}: włączenie (mode: active) to osobna decyzja, którą pdi proponuje po "
                "pomiarze cienia (decyzja 5) — zostaw mode: shadow."
            )
        rule["activated"] = before["activated"]
    proposed = check_proposed(data)
    ids = [r["id"] for r in proposed["rules"]]
    summary = f"Polityka bramek: przyjąć nową wersję ({len(ids)} reguł: {', '.join(ids) or 'bez reguł'})?"
    return {
        "action": "replace",
        "rule": None,
        "base_version": loaded["version"] if loaded else None,
        "policy": proposed,
        "reason": "zmiana pliku polityki zaproponowana przez człowieka",
        "summary": summary,
    }


def policy_after(registry: Registry, item: dict[str, Any], *, decision: str, at: str) -> tuple[dict[str, Any], str]:
    """Polityka po zatwierdzeniu pozycji i jej tekst; rzuca InvalidPolicy, gdy polityka zmieniła się od propozycji."""
    loaded = load(registry)
    current = loaded["version"] if loaded else None
    if current != item.get("base_version"):
        raise InvalidPolicy(
            "Polityka bramek zmieniła się od tej propozycji — odrzuć ją i zaproponuj zmianę od bieżącej wersji."
        )
    proposed = copy.deepcopy(item["policy"])
    if item.get("action") == "activate":
        for rule in proposed["rules"]:
            if rule["id"] == item["rule"]:
                rule["mode"] = "active"
                rule["activated"] = {"decision": decision, "at": at}
    document = {**proposed, "decision": decision, "updated_at": at}
    check(document)
    return document, yaml.safe_dump(document, sort_keys=False, allow_unicode=True)


def write_policy(
    registry: Registry, text: str, *, before: str | None, decision: str, at: str, by: str, item: dict[str, Any]
) -> list[Path]:
    """Zapisuje plik polityki i dopisuje wpis historii (kto, kiedy, wersja przed i po)."""
    path = policy_path(registry)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    entry = {
        "at": at,
        "decision": decision,
        "by": by,
        "action": item.get("action"),
        "rule": item.get("rule"),
        "before": before,
        "after": version_of(text),
    }
    history = history_path(registry)
    with history.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return [path, history]


def record_resume(registry: Registry, item: dict[str, Any], *, decision: str, at: str, by: str) -> Path:
    """Wznowienie reguły: tylko wpis historii (plik i jego wersja bez zmian); bezpieczniki liczą się od `at`."""
    loaded = load(registry)
    version = loaded["version"] if loaded else None
    entry = {"at": at, "decision": decision, "by": by, "action": "resume", "rule": item.get("rule"),
             "before": version, "after": version}  # fmt: skip
    path = history_path(registry)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return path


def history(registry: Registry) -> list[dict[str, Any]]:
    """Wpisy historii polityki, od najstarszego."""
    path = history_path(registry)
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def evidence(item: dict[str, Any]) -> dict[str, str]:
    """Powód propozycji jako dowód decyzji `policy.gates`."""
    text = f"pdi, polityka bramek ({item.get('action')}): {item['reason']}."
    m = item.get("measurement")
    if m:
        text += (
            f" Pomiar cienia: {m['approved']}/{m['measured']} zatwierdzonych, {m['changes_requested']} do poprawy,"
            f" {m['rejected']} odrzuconych."
        )
    return {"text": text, "epistemic_status": "observation"}


# --- reguły włączone (krok 4): przejście po oknie weta, weto, bezpieczniki ---


def duration(text: str) -> timedelta:
    """Okno weta z czasu trwania ISO 8601 w kształcie ze schematu (dni, godziny, minuty, sekundy)."""
    m = _DURATION.match(str(text or ""))
    if m is None or not any(m.groups()):
        raise InvalidPolicy(f"veto_window: {text!r} to nie jest czas trwania ISO 8601 (np. PT4H).")
    days, hours, minutes, seconds = (int(g or 0) for g in m.groups())
    return timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _since(rule: dict[str, Any], entries: Sequence[dict[str, Any]]) -> str:
    """Od kiedy liczą się bezpieczniki reguły: od jej włączenia albo ostatniego wznowienia decyzją człowieka."""
    start = str((rule.get("activated") or {}).get("at") or "")
    for entry in entries:
        if entry.get("action") == "resume" and entry.get("rule") == rule["id"] and str(entry.get("at")) > start:
            start = str(entry["at"])
    return start


def suspensions(
    registry: Registry,
    items: Sequence[dict[str, Any]],
    rounds: Sequence[dict[str, Any]],
    loaded: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Zawieszenia włączonych reguł (decyzja 4): weto decydenta w oknie weta i notatki „agent powinien był zapytać”
    (AN10) przy bramce reguły, od włączenia albo ostatniego wznowienia. Repozytorium `None` dotyczy każdego."""
    from pdi import run_review  # run_review nie zna polityki; import tu, żeby moduły się nie splątały

    if loaded is None:
        try:
            loaded = load(registry)
        except InvalidPolicy:
            return []
    if loaded is None:
        return []
    entries = history(registry)
    out: list[dict[str, Any]] = []
    for rule in loaded["policy"]["rules"]:
        if rule["mode"] != ACTIVE:
            continue
        start = _since(rule, entries)
        for item in items:
            veto = item.get("policy_veto")
            if isinstance(veto, dict) and veto.get("rule") == rule["id"] and str(veto.get("at") or "") > start:
                out.append(
                    {"rule": rule["id"], "gate": item.get("gate"), "repo": item.get("repo"), "reason": "veto",
                     "at": veto["at"], "change": item.get("change"), "outcome": veto.get("outcome")}
                )  # fmt: skip
        for r in rounds:
            for change in r.get("changes") or []:
                note = change.get("note")
                if not isinstance(note, dict) or not note.get("missed_question") or str(note.get("at") or "") <= start:
                    continue
                repos = list((change.get("facts") or {}).get("repos") or []) or [None]
                for gate in run_review.missed_question_gates(change):
                    if gate not in rule["gates"]:
                        continue
                    for repo in repos:
                        out.append(
                            {"rule": rule["id"], "gate": gate, "repo": repo, "reason": "missed_question",
                             "at": note["at"], "change": change.get("change")}
                        )  # fmt: skip
    return out


def suspended(found: Sequence[dict[str, Any]], rule: str, gate: str, repo: str | None) -> dict[str, Any] | None:
    """Zawieszenie reguły dla bramki i repozytorium; nieznane repozytorium po którejkolwiek stronie = zawieszona."""
    for s in found:
        if s["rule"] != rule or s["gate"] != gate:
            continue
        if s.get("repo") is None or repo is None or str(s["repo"]).lower() == repo.lower():
            return s
    return None


def _why_suspended(s: dict[str, Any]) -> str:
    what = "weto decydenta" if s["reason"] == "veto" else "notatka „agent powinien był zapytać” (AN10)"
    repo = s.get("repo") or "każde repozytorium"
    return f"reguła {s['rule']} zawieszona dla {s['gate']} ({repo}): {what} przy {s.get('change')}"


def pending_pass(
    loaded: dict[str, Any] | None,
    item: dict[str, Any],
    found: Sequence[dict[str, Any]],
    now: datetime,
) -> dict[str, Any] | None:
    """Przejście po oknie weta dla nowej pozycji bramki: pierwsza włączona, niezawieszona reguła z werdyktem „przepuść”.

    Prośba z pytaniami do człowieka nigdy nie przechodzi regułą (pytania czekają na odpowiedź)."""
    if loaded is None or [q for q in item.get("questions") or [] if str(q).strip()]:
        return None
    gate, risk, repo = str(item.get("gate") or ""), item.get("risk"), item.get("repo")
    for rule in loaded["policy"]["rules"]:
        if rule["mode"] != ACTIVE or not rule.get("activated") or verdict(rule, gate, risk, repo) != PASS:
            continue
        if suspended(found, rule["id"], gate, repo):
            continue
        return {
            "rule": rule["id"],
            "version": loaded["version"],
            "veto_window": rule["veto_window"],
            "veto_until": _iso(now + duration(rule["veto_window"])),
        }
    return None


def drop_reason(loaded: dict[str, Any] | None, item: dict[str, Any], found: Sequence[dict[str, Any]]) -> str | None:
    """Dlaczego przejście nie może się odbyć po końcu okna weta (None — może): polityka zmieniona albo usunięta,
    reguła wyłączona, inny werdykt, zawieszenie, pytania w prośbie."""
    planned = item["policy_pass"]
    if loaded is None:
        return "polityka bramek usunięta w oknie weta"
    if loaded["version"] != planned["version"]:
        return "polityka bramek zmieniła się w oknie weta"
    rule = next((r for r in loaded["policy"]["rules"] if r["id"] == planned["rule"]), None)
    if rule is None or rule["mode"] != ACTIVE:
        return f"reguła {planned['rule']} nie jest już włączona"
    gate = str(item.get("gate") or "")
    if verdict(rule, gate, item.get("risk"), item.get("repo")) != PASS:
        return f"reguła {planned['rule']} nie przepuszcza już tej prośby"
    if [q for q in item.get("questions") or [] if str(q).strip()]:
        return "prośba ma pytania do człowieka"
    s = suspended(found, planned["rule"], gate, item.get("repo"))
    if s is not None:
        return _why_suspended(s)
    return None


def pass_draft(item: dict[str, Any]) -> dict[str, Any]:
    """Szkic decyzji bramki przepuszczonej przez regułę: `authority: policy`, automat poziomu 2 (kontrakt 0.48.0)."""
    planned = item["policy_pass"]
    found = item.get("risk")
    risk: dict[str, Any] = found if isinstance(found, dict) else {}
    level = risk.get("level", "?")
    return {
        "statement": (
            f"Bramka {item.get('gate')} zmiany {item.get('change')} przepuszczona przez regułę {planned['rule']} "
            f"polityki bramek po oknie weta (pozycja {item['id']})."
        ),
        "why": (
            f"Reguła {planned['rule']} polityki bramek w wersji {planned['version'][:12]} przepuszcza tę prośbę "
            f"(ocena ryzyka: {level}), a decydent nie zatrzymał bramki do {planned['veto_until']}."
        ),
        "decided_by": f"polityka bramek ({planned['rule']})",
        "drafted_by": "human",
        "source": {"kind": "console", "excerpt": f"polityka bramek: {planned['rule']}"},
        "authority": "policy",
        "automation": {
            "level": 2,
            "rule": planned["rule"],
            "policy_version": planned["version"],
            "veto_until": planned["veto_until"],
        },
        "evidence": [
            {
                "text": (
                    f"pdi, polityka bramek: reguła {planned['rule']} (okno weta {planned['veto_window']}) dała werdykt "
                    f"„przepuść” przy prośbie i ponownie po końcu okna; ocena ryzyka {level}, "
                    f"{len(risk.get('items') or [])} pozycji."
                ),
                "epistemic_status": "observation",
            }
        ],
    }


def passed(items: Sequence[dict[str, Any]], rule: str) -> list[dict[str, Any]]:
    """Pozycje bramek, które przepuściła reguła."""
    return [i for i in items if (i.get("policy_passed") or {}).get("rule") == rule]


def resume_proposal(
    registry: Registry, items: Sequence[dict[str, Any]], rounds: Sequence[dict[str, Any]], rule_id: str
) -> dict[str, Any]:
    """Propozycja wznowienia zawieszonej reguły, w kształcie pozycji skrzynki (bez id i czasu). Plik się nie zmienia;
    decyzja dopisuje tylko wpis historii, od którego bezpieczniki liczą się od nowa."""
    loaded = load(registry)
    if loaded is None:
        raise InvalidPolicy("Nie ma polityki bramek — nie ma czego wznawiać.")
    rule = next((r for r in loaded["policy"]["rules"] if r["id"] == rule_id), None)
    if rule is None or rule["mode"] != ACTIVE:
        raise InvalidPolicy(f"Reguła {rule_id} nie jest włączona — wznowić można tylko włączoną regułę.")
    found = [s for s in suspensions(registry, items, rounds, loaded) if s["rule"] == rule_id]
    if not found:
        raise InvalidPolicy(f"Reguła {rule_id} nie jest zawieszona.")
    where = "; ".join(_why_suspended(s) for s in found)
    return {
        "action": "resume",
        "rule": rule_id,
        "base_version": loaded["version"],
        "policy": check_proposed(loaded["policy"]),
        "suspensions": found,
        "reason": f"wznowienie po zawieszeniu ({where})",
        "summary": f"Polityka bramek: wznowić regułę {rule_id}? Zawieszona {len(found)} razy od ostatniego wznowienia.",
    }
