"""Dopasowanie zapytania do decyzji w `Registry.find` (AN11, krok 2; pomiar: `pdi.search_eval`).

Słowo zapytania trafia w pole decyzji, gdy w polu jest jego rdzeń albo rdzeń jednego z jego odpowiedników
(`SYNONYMS`), bez względu na wielkość liter i polskie znaki. Rdzeń najwyżej trzyznakowy (`B3`, `UI`, `db`) trafia
tylko jako całe słowo (`ui` nie trafia w „build”). Słowa bez treści (`STOP`) nie liczą się wcale. Każde pole ma wagę
(`WEIGHTS`): trafienie w ustalenie, tagi albo numer decyzji waży więcej niż w dowodach czy skutkach.

Słownik odpowiedników jest ogólny dla dostarczania oprogramowania (polski ↔ angielski i synonimy po polsku), a nie
dopisany pod pytania zestawu wzorcowego; jego wpływ sprawdzają też pytania kontrolne, napisane po nim
(`eval/an11-wyszukiwanie/pytania.yaml`, `set: control`).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from functools import lru_cache
from typing import Any

_WORD = re.compile(r"\w[\w-]*\w")  # słowo z łącznikiem (di-deploy, on-call) zostaje całe

_STOP_WORDS = """
    a an and are as at be by do does for from how in is it of on or the to we what when where which who why with
    our was were will can should must about into this that these those there their
    aby ale bez by co czy dla do gdy i jak jaka jaki jakie jest kto na nad nie o od po pod przy się są ta te to tu
    w we z za ze że już tak też oraz albo lub który która które których tym tej tego jego ich
"""
STOP = frozenset(_STOP_WORDS.split())

# Grupy odpowiedników: słowo z grupy w zapytaniu trafia też w każde inne z tej grupy (porównanie po rdzeniu).
SYNONYMS: tuple[tuple[str, ...], ...] = (
    ("decyzja", "decision", "ustalenie"),
    ("wdrożenie", "deployment", "deploy", "wdrażamy", "wdrażać"),
    ("wydanie", "release"),
    ("produkcja", "production", "prod"),
    ("środowisko", "environment"),
    ("wycofanie", "rollback", "revert", "cofnięcie"),
    ("awaria", "incydent", "incident", "outage", "przestój"),
    ("naprawa", "przywrócenie", "recovery", "restore"),
    ("dyżurny", "on-call", "oncall", "dyżur"),
    ("czas", "time", "termin", "duration"),
    ("koszt", "cost", "budżet", "budget", "płaci", "price"),
    ("limit", "próg", "threshold", "cap"),
    ("dostawa", "shipping", "delivery", "wysyłka"),
    ("darmowy", "free", "bezpłatny"),
    ("przewoźnik", "kurier", "carrier", "courier", "kurierski"),
    ("zwrot", "return", "refund"),
    ("płatność", "payment", "pay"),
    ("domyślny", "default"),
    ("telefon", "mobile", "komórka", "smartfon"),
    ("historia", "history", "historię"),
    ("przechowuje", "retencja", "retention", "przechowywanie"),
    ("flaga", "flag", "feature-flag", "przełącznik", "toggle"),
    ("klucz", "key"),
    ("podpis", "signing", "signature", "podpisu"),
    ("zmiana", "rotacja", "rotation", "rotate"),
    ("logowanie", "login", "sign-in", "signin", "uwierzytelnianie", "authentication"),
    ("hasło", "password"),
    ("tożsamość", "identity", "sso"),
    ("agent", "agenci", "bot"),
    ("właściciel", "owner", "odpowiada", "ownership"),
    ("zastępca", "deputy", "backup-owner"),
    ("wyłącznik", "kill", "switch", "wstrzymuje", "stop", "pause", "wyłączenie", "disable"),
    ("model", "llm", "modele"),
    ("brama", "gateway", "proxy"),
    ("autonomia", "autonomy", "automat", "automation", "automatyczny"),
    ("bramka", "gate", "zatwierdzenie", "approval", "zatwierdza", "approve"),
    ("człowiek", "human", "person", "osoba"),
    ("cel", "goal", "objective", "cele"),
    ("ocena", "review", "assessment", "przegląd"),
    ("skutek", "impact", "effect", "skutku"),
    ("metryka", "metric", "miara", "measure", "wskaźnik"),
    ("kolejka", "queue", "broker", "kafka"),
    ("zdarzenie", "event", "message", "wiadomość", "wiadomości"),
    ("odbiornik", "receiver", "listener"),
    ("baza", "database", "db", "postgresql", "postgres"),
    ("wybór", "choice", "choose", "select", "wybieramy"),
    ("organizacja", "organization", "tenant", "multi-tenant", "wielodostępność", "tenancy"),
    ("izolacja", "isolation", "separacja", "rozdziela"),
    ("wiersz", "row"),
    ("bezpieczeństwo", "security"),
    ("rls", "row-level"),
    ("język", "language", "jezyk"),
    ("interfejs", "ui", "interface", "ekran", "screen"),
    ("angielski", "english"),
    ("polski", "polish"),
    ("data", "date", "daty"),
    ("format", "formatting"),
    ("motyw", "theme", "mode", "tryb"),
    ("ciemny", "dark"),
    ("jasny", "light"),
    ("wygląd", "design", "look", "styl", "style"),
    ("token", "tokeny", "tokens"),
    ("serwer", "server", "host"),
    ("obraz", "image", "kontener", "container", "docker"),
    ("rejestr", "registry"),
    ("przypięcie", "pin", "przypięte", "przypinany", "pinned"),
    ("wersja", "version", "semver"),
    ("kopia", "backup", "kopię", "kopie"),
    ("odtworzenie", "restore", "odtwarzamy", "odtworzył"),
    ("test", "testy", "testing", "próba", "próbnie"),
    ("commit", "commity", "commits"),
    ("scalanie", "merge", "scalamy", "squash"),
    ("katalog", "catalog", "catalogue", "lista"),
    ("usługa", "service", "usługi", "serwis"),
    ("przebieg", "run", "przebiegu", "przebiegów", "uruchomienie"),
    ("dane", "data", "danych"),
    ("osobowe", "personal", "pii", "rodo", "gdpr", "prywatność", "privacy"),
    ("pytanie", "question", "pytania", "pytań"),
    ("kryterium", "criterion", "criteria", "akceptacji", "acceptance"),
    ("kontrakt", "contract", "schemat", "schema"),
    ("zespół", "team"),
    ("plan", "planning"),
    ("faza", "phase", "fazy"),
    ("przerywamy", "abort", "przerwanie", "cancel"),
    ("zgoda", "consent", "permission", "pozwolenie"),
)

# Wagi pól (najwyższa trafiona liczy się dla słowa).
WEIGHTS = {"statement": 3, "codes": 3, "why": 2, "rest": 1}


def fold(text: str) -> str:
    """Małe litery bez polskich znaków (ł → l, ą → a)."""
    text = text.lower().replace("ł", "l")
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def stem(word: str) -> str:
    """Prosty rdzeń: słowo do czterech znaków i słowo z łącznikiem całe, pięcioznakowe bez ostatniego (progu → prog),
    dłuższe bez ostatnich czterech, ale co najmniej pięć znaków (wdrożenie, wdrożonym → wdroż)."""
    if len(word) <= 4 or "-" in word:
        return word
    return word[:4] if len(word) == 5 else word[: max(5, len(word) - 4)]


def _groups() -> dict[str, frozenset[str]]:
    out: dict[str, set[str]] = {}
    for group in SYNONYMS:
        stems = {stem(fold(w)) for w in group}
        for s in stems:
            out.setdefault(s, set()).update(stems)
    return {k: frozenset(v) for k, v in out.items()}


_ALTERNATIVES = _groups()


def _synonyms(word: str, s: str) -> frozenset[str]:
    """Odpowiedniki słowa: po rdzeniu, po słowie bez angielskiego „s” (flags → flag) albo po rdzeniu grupy
    (co najmniej pięć znaków), od którego słowo się zaczyna (kurierskiej → kurie)."""
    found = set(_ALTERNATIVES.get(s, ()))
    if word.endswith("s"):
        found |= _ALTERNATIVES.get(stem(word[:-1]), frozenset())
    for key, group in _ALTERNATIVES.items():
        if len(key) >= 5 and word.startswith(key):
            found |= group
    return frozenset(found)


Term = tuple[str, frozenset[str]]  # słowo z zapytania i rdzenie, które je zastępują


def terms(query: str) -> list[Term]:
    """Słowa zapytania bez słów bez treści (bez powtórzeń), każde z rdzeniami, które je zastępują."""
    out: list[Term] = []
    for word in _WORD.findall(fold(query)):
        if word in STOP or any(word == w for w, _ in out):
            continue
        s = stem(word)
        out.append((word, frozenset({word, s} | _synonyms(word, s))))
    return out


def only_stop_words(query: str) -> bool:
    """Czy zapytanie ma słowa, ale same bez treści („the and of”) — wtedy nic nie trafia."""
    words = _WORD.findall(fold(query))
    return bool(words) and all(w in STOP for w in words)


def fields(d: Mapping[str, Any]) -> dict[str, str]:
    """Teksty decyzji do dopasowania, po złożeniu znaków, w grupach o tej samej wadze."""
    rest: list[str] = [d.get("kind", "")]
    rest += [o["option"] for o in d.get("options", ())]
    rest += [a["statement"] for a in d.get("assumptions", ())]
    rest += d.get("dependencies", [])
    rest += [e["text"] for e in d.get("evidence", ())]
    rest += [c["text"] for c in d.get("consequences", ())]
    rest += [f"{a['question']} {a['answer']}" for a in d.get("answers", ())]
    if d.get("confirmation"):
        rest.append(d["confirmation"]["how"])
    if d.get("source", {}).get("excerpt"):
        rest.append(d["source"]["excerpt"])
    codes = [d.get("id", ""), *d.get("tags", [])]
    if d.get("origin"):
        codes.append(d["origin"]["local_id"])
    return {
        "statement": fold(d.get("statement", "")),
        "codes": fold(" ".join(codes)),
        "why": fold(d.get("why", "")),
        "rest": fold(" ".join(rest)),
    }


@lru_cache(maxsize=1024)
def _whole(word: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(word)}(?!\w)")


def contains(text: str, alternative: str) -> bool:
    """Czy rdzeń jest w tekście: fragment słowa, a przy najwyżej trzech znakach — całe słowo."""
    return _whole(alternative).search(text) is not None if len(alternative) <= 3 else alternative in text


def score(query_terms: Iterable[Term], texts: Mapping[str, str]) -> tuple[int, int, int]:
    """(trafione słowa, trafione dosłownie, suma wag): słowo liczy się raz, z wagą najlepszego trafionego pola;
    „dosłownie” = w tekście jest całe słowo z zapytania, a nie tylko jego rdzeń albo odpowiednik."""
    hit = literal = weight = 0
    for word, alternatives in query_terms:
        best = max((WEIGHTS[f] for f, text in texts.items() if any(contains(text, a) for a in alternatives)), default=0)
        if best:
            hit += 1
            weight += best
            literal += any(contains(text, word) for text in texts.values())
    return hit, literal, weight
