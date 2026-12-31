"""Polityka bramek organizacji (DV2 część 2, kontrakt 0.48.0; plan: docs/plan-dv2-polityka-bramek.md).

Plik `gate-policy.yaml` w katalogu rejestru (`contract/gate-policy.schema.json`) mówi, które bramki reguła może
przepuścić po oknie weta. Zmienia go tylko decyzja człowieka typu chronionego `policy.gates` w skrzynce
(`Inbox.propose_gate_policy`, `Inbox.propose_gate_policy_activations`, `Inbox.decide`); każda wersja ma skrót SHA-256
pliku z końcami linii LF, a historia zmian leży w `gate-policy-history.jsonl`.

Krok 3 planu: każda reguła działa w cieniu. Przy każdym `gate.requested` pdi liczy werdykt reguł (`verdict`, czysta
funkcja nad bramką, oceną `tf risk` i repozytorium) i zapisuje go obok pozycji, bez wpływu na bramkę — także dla reguł
już włączonych (`mode: active`), bo przejście z `authority: policy` po oknie weta to krok 4. `report` liczy, ile
werdyktów „przepuść” człowiek zatwierdził, a `activation_proposals` proponuje włączenie reguły, gdy ostatnie
`autonomy.lower_when.last_decisions` takich bramek mają co najmniej `min_unedited_share` zatwierdzonych i żadnej
odrzuconej (decyzja 5).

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


def report(registry: Registry, items: list[dict[str, Any]]) -> dict[str, Any]:
    """Polityka i dla każdej reguły pomiar cienia: ile bramek przepuściłaby, jak zdecydował człowiek, czy włączyć."""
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
    rows = []
    for rule in policy["rules"]:
        passed = [i for i in gates if any(r["rule"] == rule["id"] for r in passing(i))]
        decided = [i for i in passed if i.get("status") == "decided" and i.get("outcome")]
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
                "shadow_passes": len(passed),
                "open": sum(1 for i in passed if i.get("status") == "open"),
                "measured": len(last),
                "approved": approved,
                "changes_requested": sum(1 for i in last if i["outcome"] == "changes_requested"),
                "rejected": rejected,
                "approved_share": share,
                "ready_to_activate": ready,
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
