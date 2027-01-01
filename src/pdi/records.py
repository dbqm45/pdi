"""`pdi-records`: polecenia na plikach Decision Record w rejestrze (`PDI_REGISTRY_PATH`).

- `migrate` — znacznik Decision Record (DR1, kontrakt 0.14.0) w plikach, które go nie mają
  (plan: docs/plan-zapis-decision-record.md);
- `export-madr --out <katalog> [--project P] [--format 4|2]` — decyzje techniczne jako MADR 4.0.0 albo 2.1.2
  (DR3, plan: docs/plan-eksport-madr.md);
- `changes [--since ZNACZNIK] [--project P] [--app A] [--scope S] [--limit N]` — decyzje zmienione od znacznika, jako
  JSON na wyjściu (D7, dla pamięci podręcznej aplikacji suity; plan: docs/plan-d7-odczyt-przyrostowy.md);
- `catalog check` — sprawdza katalog usług organizacji (AN4, `service-catalog.yaml` w rejestrze albo
  `PDI_SERVICE_CATALOG`): kod 0 — poprawny, 1 — problemy na stderr, 2 — brak pliku;
  `catalog show [--change CHG]` — katalog albo właściciele zmiany jako JSON;
- `inventory check` — sprawdza inwentarz systemów AI (AN15, `ai-inventory.yaml` w rejestrze albo `PDI_AI_INVENTORY`):
  kod 0 — poprawny, 1 — problemy na stderr, 2 — brak pliku; `inventory show` — inwentarz jako JSON;
- `audit import <plik|->` — wczytuje eksport dziennika agentów (AN15, JSON Lines z wpisami `agent-audit-event`) do
  `agent-audit/` w rejestrze; wynik jako JSON, kod 1, gdy jakiś wpis odrzucono; `audit show [--agent A] [--change CHG]
  [--month RRRR-MM] [--limit N]` — najnowsze wpisy jako JSON (`pdi.agent_audit`);
- `operating-model check` — sprawdza operating model (N1, `operating-model.yaml` w rejestrze albo
  `PDI_OPERATING_MODEL`): kod 0 — poprawny, 1 — problemy na stderr, 2 — brak pliku; `operating-model show` — kto
  decyduje przy każdym typie, zastępca, termin, właściciel usługi i zapisane nieobecności jako JSON;
- `gate-policy check [PLIK]` — sprawdza politykę bramek (DV2 część 2, `gate-policy.yaml` w rejestrze albo podany plik):
  schemat, przykłady `must_stay_human` i stały zestaw suity; kod 0 — poprawna, 1 — problemy na stderr, 2 — brak pliku;
  `gate-policy show` — polityka i pomiar cienia każdej reguły jako JSON; `gate-policy propose PLIK` — otwiera
  w skrzynce propozycję nowej wersji (decyduje człowiek, typ `policy.gates`); `gate-policy propose-activations` —
  propozycje włączenia reguł, które w cieniu spełniają progi decyzji 5 (`pdi.gate_policy`); `gate-policy settle` —
  rozlicza okna weta (bramki, którym minęło okno, przechodzą regułą z `authority: policy`; odbiornik robi to sam co
  minutę); `gate-policy propose-resume REGUŁA` — propozycja wznowienia reguły zawieszonej przez bezpiecznik;
- `incident open --title T --severity sevN --by NAZWA [--service S …] [--environment E] [--change CHG] [--url U]
  [--source-id ID] [--opened-at CHWILA] [--detected-at CHWILA] [--deployment USŁUGA@WERSJA]` — zapisuje incydent
  zgłoszony przez osobę (AN2, `incidents/INC-n.json`); `incident resolve INC-n [--resolved-at CHWILA]` — rozwiązuje
  go; `incident list [--status open|resolved]` — incydenty z MTTR jako JSON (`pdi.incidents`);
- `inbox [--since ZNACZNIK] [--change CHG …] [--limit N]` — skrzynka dla sesji lokalnej tf (L3 + L10): pozycje
  czekające na człowieka i zamknięte decyzją od znacznika, jako JSON (`pdi.session_inbox`);
- `hints` — decyzje związane z prośbą, tekst prośby ze stdin (P2, docs/plan-przegladanie-decyzji.md; JSON).
- `review` — obowiązujące decyzje do przeglądu z powodami i progami (P5, DP4; JSON).
- `export` — stan decyzji projektu: obowiązujące według obszaru z historią (P7; Markdown albo JSON).
- `connections show|set|unset|check` — połączenia organizacji innej niż domyślna (docs/plan-wielodostepnosc.md,
  krok 5): `show --organization A` (sekrety tylko jako „set”), `set CONNECTION --organization A [--field pole=wartość
  …] [--secret POLE < plik] [--random POLE]`, `unset CONNECTION --organization A`, `check` (każdy plik otwiera się
  kluczem `PDI_CONNECTIONS_KEY`, żaden sekret się nie powtarza; kod 1 przy problemie).
- Każde polecenie przyjmuje `--organization A`: rejestr tej organizacji; bez niego organizacja domyślna.
- `guardian pending|log|measures|resume` — strażnik założeń (docs/plan-straznik-zalozen.md): sygnały czekające na
  ocenę modelu z decyzjami-kandydatami, wszystkie oceny z logu strażnika, miary (trafność, szum, obciążenie) albo
  wznowienie po zatrzymaniu z DM9 (`--reason`), jako JSON (`pdi.guardian`; DM8: hook i komenda).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC
from pathlib import Path

import yaml

from pdi import (
    agent_audit,
    agents_pause,
    ai_inventory,
    gate_policy,
    guardian,
    hints,
    incidents,
    madr,
    operating_model,
    review,
    service_catalog,
    session_inbox,
    tenancy,
)
from pdi import connections as stored
from pdi import export as decisions_state
from pdi.inbox import Inbox
from pdi.registry import SUITE_APPS, InvalidDecision, Registry


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="pdi-records", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate", help="dopisz znacznik Decision Record w starych plikach (jeden commit)")
    export = sub.add_parser("export-madr", help="zapisz decyzje techniczne jako pliki MADR")
    export.add_argument("--out", type=Path, required=True, help="katalog ADR, np. docs/decisions w repo projektu")
    export.add_argument("--project", help="tylko decyzje tego projektu")
    export.add_argument("--format", choices=madr.FORMATS, default="4", help="4 = MADR 4.0.0 (domyślnie), 2 = 2.1.2")
    changes = sub.add_parser("changes", help="decyzje zmienione od znacznika (JSON, dla pamięci podręcznej)")
    changes.add_argument("--since", help="znacznik next z poprzedniego wywołania albo chwila RRRR-MM-DDTGG:MM:SSZ")
    changes.add_argument("--project")
    changes.add_argument("--app", choices=SUITE_APPS)
    changes.add_argument("--scope", help="origin.scope, np. repo owner/name")
    changes.add_argument("--limit", type=int, default=200)
    agents = sub.add_parser("agents", help="wyłącznik agentów organizacji (AN6): status, pause, resume")
    agents.add_argument("action", choices=["status", "pause", "resume"])
    agents.add_argument("--by", help="kto (pause, resume)")
    agents.add_argument("--reason", help="dlaczego (pause)")
    catalog = sub.add_parser("catalog", help="katalog usług i właścicieli (AN4): check, show")
    catalog.add_argument("action", choices=["check", "show"])
    catalog.add_argument("--change", help="show: właściciele tej zmiany (CHG) zamiast całego katalogu")
    inventory = sub.add_parser("inventory", help="inwentarz systemów AI (AN15): check, show")
    inventory.add_argument("action", choices=["check", "show"])
    audit = sub.add_parser("audit", help="dziennik działań agentów (AN15): import, show")
    audit.add_argument("action", choices=["import", "show"])
    audit.add_argument("file", nargs="?", help="import: plik JSON Lines albo - (stdin)")
    audit.add_argument("--agent", help="show: nazwa albo sub agenta")
    audit.add_argument("--change", help="show: zmiana (CHG)")
    audit.add_argument("--month", help="show: miesiąc RRRR-MM")
    audit.add_argument("--limit", type=int, default=agent_audit.SHOW_LIMIT)
    om = sub.add_parser("operating-model", help="kto decyduje przy typie decyzji (N1): check, show")
    om.add_argument("action", choices=["check", "show"])
    gp = sub.add_parser(
        "gate-policy",
        help="polityka bramek (DV2): check, show, propose, propose-activations, settle, propose-resume",
    )
    gp.add_argument("action", choices=["check", "show", "propose", "propose-activations", "settle", "propose-resume"])
    gp.add_argument("file", nargs="?", help="check, propose: plik YAML polityki; propose-resume: id reguły")
    incident = sub.add_parser("incident", help="incydenty (AN2): open, resolve, list")
    incident.add_argument("action", choices=["open", "resolve", "list"])
    incident.add_argument("id", nargs="?", help="resolve: numer INC-n")
    incident.add_argument("--title", help="open: co nie działa (bez treści alertu i danych osobowych)")
    incident.add_argument("--severity", choices=incidents.SEVERITIES, help="open: ważność")
    incident.add_argument("--by", help="open: kto zgłasza (nazwa do wyświetlenia, bez e-maila)")
    incident.add_argument("--service", action="append", default=[], help="open: usługa z katalogu (można powtórzyć)")
    incident.add_argument("--environment", help="open: środowisko, np. prod")
    incident.add_argument("--change", help="open: zmiana (CHG-n)")
    incident.add_argument("--url", help="open: odnośnik https do alertu albo strony statusu")
    incident.add_argument("--source-id", help="open: identyfikator u źródła (ten sam = ten sam incydent)")
    incident.add_argument("--opened-at", help="open: RRRR-MM-DDTGG:MM:SSZ (domyślnie teraz)")
    incident.add_argument("--detected-at", help="open: kiedy wykryto, RRRR-MM-DDTGG:MM:SSZ")
    incident.add_argument("--deployment", help="open: wdrożenie przed incydentem, USŁUGA@WERSJA")
    incident.add_argument("--resolved-at", help="resolve: RRRR-MM-DDTGG:MM:SSZ (domyślnie teraz)")
    incident.add_argument("--status", choices=["open", "resolved"], help="list: tylko w tym stanie")
    box = sub.add_parser("inbox", help="co czeka na człowieka i co zamknięto decyzją od znacznika (JSON, dla tf)")
    box.add_argument("--since", help="znacznik next z poprzedniego wywołania (RRRR-MM-DDTGG:MM:SSZ)")
    box.add_argument("--change", action="append", default=[], help="tylko pozycje tej zmiany (można powtórzyć)")
    box.add_argument("--limit", type=int, default=200)
    watch = sub.add_parser(
        "guardian", help="strażnik założeń: sygnały do oceny, log ocen, miary albo wznowienie po zatrzymaniu (JSON)"
    )
    watch.add_argument("action", choices=["pending", "log", "measures", "resume"])
    watch.add_argument("--reason", default="", help="resume: co zmieniono w metodzie po zatrzymaniu (DM9)")
    hint = sub.add_parser("hints", help="decyzje związane z prośbą: tekst prośby ze stdin (P2; JSON)")
    hint.add_argument("--project", help="nazwa bieżącego repo albo projektu")
    hint.add_argument("--path", action="append", default=[], help="plik, który zmiana ruszy (można powtórzyć)")
    hint.add_argument("--source", default="cli", help="kto pyta, do miar (np. hook)")
    hint.add_argument("--measures", action="store_true", help="zamiast prośby: miary pokazane/kliknięte/nietrafne")
    hint.add_argument("--since", help="--measures: od chwili (RRRR-MM-DD)")
    hint.add_argument("--embed", action="store_true", help="zamiast prośby: policz wektory pozycji (PDI_SEMANTIC=1)")
    check = sub.add_parser("review", help="decyzje do przeglądu: po terminie, ciche założenia, zmieniony obszar (P5)")
    check.add_argument("--project", help="tylko decyzje tego projektu")
    state = sub.add_parser("export", help="stan decyzji projektu: obowiązujące według obszaru z historią (P7)")
    state.add_argument("--project", help="projekt (z decyzjami ogólnymi); bez — wszystkie")
    state.add_argument("--format", choices=decisions_state.FORMATS, default="md")
    links = sub.add_parser(
        "connections", help="połączenia organizacji innej niż domyślna (krok 5): show, set, unset, check"
    )
    links.add_argument("action", choices=["show", "set", "unset", "check"])
    links.add_argument("connection", nargs="?", choices=sorted(stored.KINDS), help="set, unset: które połączenie")
    links.add_argument("--field", action="append", default=[], help="set: pole=wartość (adres, nazwa); puste usuwa")
    links.add_argument("--secret", help="set: pole sekretu, którego wartość idzie przez stdin (jedna linia)")
    links.add_argument("--random", help="set: pole sekretu do wylosowania; wartość pokazana raz na wyjściu")
    for each in sub.choices.values():
        each.add_argument("--organization", help=tenancy.ORGANIZATION_HELP)
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    if args.command == "connections":
        _connections(parser, args)
        return
    try:
        registry = tenancy.for_command(args.organization)
    except tenancy.UnknownOrganization as e:
        parser.exit(2, f"✗ {e}\n")
    if args.command == "export":
        if args.format == "json":
            print(json.dumps(decisions_state.state(registry, project=args.project), ensure_ascii=False))
        else:
            sys.stdout.write(decisions_state.markdown(registry, project=args.project))
        return
    if args.command == "review":
        try:
            to_review = review.due(registry, project=args.project)
            months = review.thresholds(registry)
        except review.InvalidReviewConfig as e:
            sys.exit(str(e))
        print(json.dumps({"due": to_review, "count": len(to_review), "thresholds": months}, ensure_ascii=False))
        return
    if args.command == "hints" and args.embed:
        try:
            print(json.dumps(hints.embed_all(registry), ensure_ascii=False))
        except hints.NoModel as e:
            sys.exit(str(e))
        return
    if args.command == "hints" and args.measures:
        print(json.dumps(hints.metrics(registry, since=args.since), ensure_ascii=False))
        return
    if args.command == "hints":
        found = hints.decision_hints(
            registry, sys.stdin.read(), project=args.project, paths=args.path, source=args.source
        )
        print(json.dumps(found, ensure_ascii=False))
        return
    if args.command == "guardian":
        if args.action == "resume":
            try:
                answer = Inbox(registry).guardian_resume(args.reason)
            except ValueError as e:
                sys.exit(str(e))
        elif args.action == "measures":
            answer = guardian.report(registry, now=registry.now())
        elif args.action == "pending":
            answer = guardian.pending_report(registry)
        else:
            answer = {"lines": guardian.read_log(registry)}
        print(json.dumps(answer, ensure_ascii=False))
        return
    if args.command == "inbox":
        try:
            answer = session_inbox.read(registry, args.since, changes=args.change, limit=args.limit)
        except ValueError as e:
            parser.exit(2, f"{e}\n")
        print(json.dumps(answer, ensure_ascii=False))
        return
    if args.command == "incident":
        _incident(parser, registry, args)
        return
    if args.command == "operating-model":
        _operating_model(parser, registry, args.action)
        return
    if args.command == "gate-policy":
        _gate_policy(parser, registry, args.action, args.file)
        return
    if args.command == "catalog":
        _catalog(parser, registry, args.action, args.change)
        return
    if args.command == "inventory":
        _inventory(parser, registry, args.action)
        return
    if args.command == "audit":
        _audit(parser, registry, args)
        return
    if args.command == "agents":
        try:
            if args.action == "pause":
                answer = agents_pause.pause(registry, by=args.by or "", reason=args.reason or "")
            elif args.action == "resume":
                answer = agents_pause.resume(registry, by=args.by or "")
            else:
                answer = agents_pause.status(registry)
        except ValueError as e:
            parser.exit(2, f"{e}\n")
        print(json.dumps(answer, ensure_ascii=False))
        return
    if args.command == "changes":
        try:
            result = registry.changes_since(
                args.since, project=args.project, app=args.app, scope=args.scope, limit=args.limit
            )
        except InvalidDecision as e:
            parser.exit(2, f"{e}\n")
        print(json.dumps(result, ensure_ascii=False))
        return
    if args.command == "export-madr":
        _export(registry, args.out, args.project, args.format)
        return
    result = registry.add_record_markers()
    print(f"Znacznik Decision Record dopisany w {len(result['marked'])} plikach.")
    for path in result["marked"]:
        print(f"  {path}")
    if result.get("warning"):
        print(result["warning"], file=sys.stderr)


def _connections(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """`connections`: plik połączeń organizacji (`pdi.connections`). Sekretów nigdy nie wypisuje, poza losowanym raz."""
    try:
        tenants = tenancy.Tenants.from_env()
    except RuntimeError as e:
        parser.exit(2, f"✗ {e}\n")
    if args.action == "check":
        try:
            tenants.check()
        except tenancy.TenancyError as e:
            parser.exit(1, f"✗ {e}\n")
        print(json.dumps({"ok": True, "organizations": len(tenants.existing())}))
        return
    if not args.organization:
        parser.exit(2, "✗ podaj --organization: organizacja domyślna bierze połączenia ze zmiennych środowiska\n")
    try:
        store = tenants.store(args.organization)
        if args.action == "show":
            print(json.dumps(store.described(), ensure_ascii=False, indent=2))
            return
        if not args.connection:
            parser.exit(2, "✗ podaj połączenie, np. channels\n")
        if args.action == "unset":
            print(json.dumps({"removed": store.remove(args.connection)}))
            return
        plain = {}
        for item in args.field:
            name, sep, value = item.partition("=")
            if not sep:
                parser.exit(2, f"✗ --field {name}: pole=wartość\n")
            plain[name] = value
        if args.secret and args.random:
            parser.exit(2, "✗ --secret albo --random, nie oba\n")
        hidden: dict[str, str] = {}
        drawn = None
        if args.secret:
            hidden[args.secret] = sys.stdin.readline().rstrip("\r\n")
        if args.random:
            drawn = stored.random_secret()
            hidden[args.random] = drawn
        before = store.path.read_bytes() if store.path.exists() else None
        store.set(args.connection, plain, hidden)
        try:
            tenants.check()  # ten sam sekret w dwóch organizacjach: zapis jest cofany
        except tenancy.TenancyError:
            if before is None:
                store.path.unlink(missing_ok=True)
            else:
                store.path.write_bytes(before)
            raise
    except (tenancy.TenancyError, stored.ConnectionsError) as e:
        parser.exit(1, f"✗ {e}\n")
    except tenancy.UnknownOrganization as e:
        parser.exit(2, f"✗ {e}\n")
    answer: dict[str, object] = {"set": args.connection, "fields": sorted([*plain, *hidden])}
    if drawn is not None:
        answer["secret"] = drawn  # jedyny raz: przekaż go nadawcy albo odbiorcy po drugiej stronie
    print(json.dumps(answer, ensure_ascii=False))


def _catalog(parser: argparse.ArgumentParser, registry: Registry, action: str, change: str | None) -> None:
    path = service_catalog.catalog_path(registry)
    if action == "show" and change:
        print(json.dumps(service_catalog.owners_of_change(registry, change), ensure_ascii=False))
        return
    try:
        catalog = service_catalog.load(registry)
    except service_catalog.InvalidCatalog as e:
        parser.exit(1, f"✗ {e}\n")
    if catalog is None:
        parser.exit(2, f"✗ brak katalogu usług: {path}\n")
    if action == "show":
        print(json.dumps(catalog, ensure_ascii=False))
        return
    owners = sum(1 for s in catalog["services"] if s["owner"].get("id"))
    print(
        f"✓ {path.name}: {len(catalog['services'])} usług organizacji {catalog['organization']}, "
        f"właściciel z identyfikatorem suity przy {owners}"
    )


def _inventory(parser: argparse.ArgumentParser, registry: Registry, action: str) -> None:
    path = ai_inventory.inventory_path(registry)
    try:
        inventory = ai_inventory.load(registry)
    except ai_inventory.InvalidInventory as e:
        parser.exit(1, f"✗ {e}\n")
    if inventory is None:
        parser.exit(2, f"✗ brak inwentarza AI: {path}\n")
    if action == "show":
        print(json.dumps(inventory, ensure_ascii=False))
        return
    counts = ai_inventory.summary(inventory)
    in_use = counts["by_status"].get("pilot", 0) + counts["by_status"].get("production", 0)
    unclassified = counts["by_class"].get("unclassified", 0)
    print(
        f"✓ {path.name}: {counts['systems']} systemów AI organizacji {inventory['organization']}, "
        f"w użyciu (pilotaż albo produkcja) {in_use}, bez klasy ryzyka {unclassified}"
    )


def _audit(parser: argparse.ArgumentParser, registry: Registry, args: argparse.Namespace) -> None:
    if args.action == "show":
        found = agent_audit.show(registry, agent=args.agent, change=args.change, month=args.month, limit=args.limit)
        print(json.dumps({"records": found}, ensure_ascii=False))
        return
    if not args.file:
        parser.exit(2, "audit import: podaj plik JSON Lines albo - (stdin)\n")
    text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
    lines = agent_audit.read_lines(text)
    counts = {"accepted": 0, "duplicates": 0, "unknown_ai_system": 0}
    refused: list[dict[str, object]] = []
    organization = registry.organization
    for start in range(0, len(lines), agent_audit.MAX_BATCH):
        part = agent_audit.record_batch(
            registry, lines[start : start + agent_audit.MAX_BATCH], organization=organization
        )
        for key in counts:
            counts[key] += part[key]
        refused += [{**r, "index": r["index"] + start} for r in part["refused"]]
    print(json.dumps({**counts, "refused": refused}, ensure_ascii=False))
    if refused:
        parser.exit(1)


def _incident(parser: argparse.ArgumentParser, registry: Registry, args: argparse.Namespace) -> None:
    store = incidents.IncidentStore(registry)
    now = registry.now().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if args.action == "list":
        found = [i for i in store.all() if args.status in (None, i["status"])]
        print(json.dumps({"incidents": found, "mttr_minutes": incidents.mttr_minutes(found)}, ensure_ascii=False))
        return
    try:
        if args.action == "resolve":
            if not args.id:
                parser.exit(2, "incident resolve: podaj numer INC-n\n")
            status, record, path = store.resolve(args.id, resolved_at=args.resolved_at or now)
        else:
            missing = [f"--{n}" for n in ("title", "severity", "by") if not getattr(args, n)]
            if missing:
                parser.exit(2, f"incident open: podaj {', '.join(missing)}\n")
            draft: dict[str, object] = {
                "title": args.title,
                "severity": args.severity,
                "opened_at": args.opened_at or now,
                "detected_by": {"kind": "person", "name": args.by},
                "services": list(dict.fromkeys(args.service)) or None,
                "environment": args.environment,
                "change": args.change,
                "url": args.url,
                "source_id": args.source_id,
                "detected_at": args.detected_at,
                "deployment": _deployment(parser, args.deployment),
            }
            # przez skrzynkę: sev1–sev2 dostaje pozycję „Rollback czy naprawa do przodu?” z powiadomieniem
            links = tenancy.connections(registry)
            inbox = Inbox(registry, channels=links.channels, shipscope=links.shipscope)
            opened = inbox.open_incident({k: v for k, v in draft.items() if v is not None})
            record = store.get(opened["incident"])
            item = opened["item"]["id"] if opened["item"] else None
            print(json.dumps({"status": opened["status"], "incident": record, "item": item}, ensure_ascii=False))
            if opened.get("warning"):
                print(opened["warning"], file=sys.stderr)
            return
    except (incidents.InvalidIncident, incidents.IncidentNotFound) as e:
        parser.exit(1, f"✗ {e}\n")
    warning = None if status == "duplicate" else registry.commit([path], incidents.commit_message(status, record))
    print(json.dumps({"status": status, "incident": record}, ensure_ascii=False))
    if warning:
        print(warning, file=sys.stderr)


def _deployment(parser: argparse.ArgumentParser, value: str | None) -> dict[str, str] | None:
    if not value:
        return None
    service, _, version = value.partition("@")
    if not service or not version:
        parser.exit(2, "incident open: --deployment w postaci USŁUGA@WERSJA\n")
    return {"service": service, "version": version}


def _operating_model(parser: argparse.ArgumentParser, registry: Registry, action: str) -> None:
    path = operating_model.model_path(registry)
    try:
        model = operating_model.load(registry)
    except operating_model.InvalidModel as e:
        parser.exit(1, f"✗ {e}\n")
    if model is None:
        parser.exit(2, f"✗ brak operating modelu: {path} (decyduje każdy z rolą editor albo admin, terminy z OM1)\n")
    if action == "show":
        absences = operating_model.Absences(registry.root, now=registry.now).current()
        print(json.dumps({"types": operating_model.summary(model), "absences": absences}, ensure_ascii=False))
        return
    types = len(model.get("types") or {})
    deputy = model["deputy"]["name"] if model.get("deputy") else "brak"
    print(f"✓ {path.name}: decydent {model['decider']['name']}, zastępca {deputy}, wyjątków dla typów: {types}")


def _gate_policy(parser: argparse.ArgumentParser, registry: Registry, action: str, arg: str | None) -> None:
    if action in ("propose", "propose-resume") and arg is None:
        parser.exit(2, f"✗ {action} wymaga {'pliku polityki' if action == 'propose' else 'id reguły'}\n")
    if action == "settle":
        print(json.dumps({"settled": Inbox(registry).settle_policy_passes()}, ensure_ascii=False))
        return
    if action == "propose-resume":
        try:
            item = Inbox(registry).propose_gate_policy_resume(str(arg))
        except InvalidDecision as e:
            parser.exit(1, f"✗ {e}\n")
        print(json.dumps({"item": item["id"]}, ensure_ascii=False))
        return
    file = Path(arg) if arg else None
    if action == "show":
        print(json.dumps(Inbox(registry).gate_policy_report(), ensure_ascii=False))
        return
    if action == "propose-activations":
        try:
            created = Inbox(registry).propose_gate_policy_activations()
        except InvalidDecision as e:
            parser.exit(1, f"✗ {e}\n")
        print(json.dumps({"items": [i["id"] for i in created]}, ensure_ascii=False))
        return
    path = file or gate_policy.policy_path(registry)
    if not path.is_file():
        parser.exit(2, f"✗ brak polityki bramek: {path} (każda bramka idzie do człowieka)\n")
    text = path.read_text(encoding="utf-8")
    if action == "propose":
        try:
            item = Inbox(registry).propose_gate_policy(text)
        except InvalidDecision as e:
            parser.exit(1, f"✗ {e}\n")
        print(json.dumps({"item": item["id"], "summary": item["summary"]}, ensure_ascii=False))
        return
    try:
        if file is None:
            policy = gate_policy.parse(text)
        else:  # plik do zaproponowania może nie mieć jeszcze decision i updated_at (nadaje je decyzja)
            data = yaml.safe_load(text)
            if not isinstance(data, dict):
                raise gate_policy.InvalidPolicy(f"{path.name}: oczekiwany obiekt z listą rules.")
            policy = gate_policy.check_proposed(data)
    except (gate_policy.InvalidPolicy, yaml.YAMLError) as e:
        parser.exit(1, f"✗ {e}\n")
    rules = policy.get("rules") or []
    active = sum(1 for r in rules if r["mode"] == "active")
    print(f"✓ {path.name}: reguł {len(rules)}, włączonych {active}, wersja {gate_policy.version_of(text)[:12]}")


def _export(registry: Registry, out: Path, project: str | None, fmt: str) -> None:
    r = madr.export(registry, out, project=project, fmt=fmt)
    print(
        f"MADR {'4.0.0' if fmt == '4' else '2.1.2'} w {out}: zapisane: {len(r['written'])}, bez zmian: "
        f"{len(r['unchanged'])}, usunięte: {len(r['removed'])}, pominięte: {len(r['skipped'])}, "
        f"konflikty: {len(r['conflicts'])}"
    )
    for path in r["conflicts"]:
        print(f"  ✗ {path}: ADR napisany ręcznie pod tym numerem — zostawiony, decyzja nie wyeksportowana")
    for s in r["skipped"]:
        print(f"  – {s['id']}: {s['reason']}")


if __name__ == "__main__":
    main()
