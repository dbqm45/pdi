"""Czas na decyzję (AN8, docs/plan-an8-zmeczenie-zatwierdzaniem.md, krok 1).

Konsola zapamiętuje pierwsze pokazanie formularza decyzji pozycji osobie, która może decydować (strona bramki albo
karta w skrzynce), i niesie tę chwilę w ukrytym polu formularza podpisanym HMAC, żeby pomiar przetrwał restart
konsoli tylko wtedy, gdy klucz się nie zmienił. Przy zapisie decyzji powstaje `read: {seconds, words}`: sekundy od
pierwszego pokazania do decyzji i liczba słów artefaktu bramki. Samo pokazanie strony niczego nie zapisuje
w rejestrze. Nic tu nie wie o osobie: klucz pamięci to pozycja skrzynki.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import threading
from collections import OrderedDict
from datetime import UTC, datetime
from typing import Any

MAX_SECONDS = 3600  # dłużej niż godzina to już nie „szybko”; zapis obcięty, żeby nie nieść czasu nieobecności
MAX_WORDS = 1_000_000
FUTURE_SLACK_SECONDS = 60  # podpisana chwila z przyszłości (rozjechany zegar) jest odrzucana powyżej tej odchyłki
_FIELD = re.compile(r"^([0-9]{1,12})\.([0-9a-f]{64})$")
_WORD = re.compile(r"\S+")


class InvalidReading(ValueError):
    """Pomiar w złym kształcie (`seconds` 0–3600, opcjonalnie `words` ≥ 0, nic poza tym)."""


def words(data: bytes | str) -> int:
    """Liczba słów tekstu artefaktu (ciągi bez białych znaków; składnia Markdown liczy się jak słowa)."""
    text = data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data
    return min(len(_WORD.findall(text)), MAX_WORDS)


def key_from(secret: str) -> bytes:
    """Klucz podpisu pola formularza z sekretu konsoli (osobny cel, nie sam sekret)."""
    return hmac.new(secret.encode("utf-8"), b"pdi-console shown-at v1", hashlib.sha256).digest()


def _mac(key: bytes, item_id: str, epoch: int) -> str:
    return hmac.new(key, f"{item_id}\n{epoch}".encode(), hashlib.sha256).hexdigest()


def sign(key: bytes, item_id: str, shown_at: datetime) -> str:
    """Wartość ukrytego pola `shown`: chwila pierwszego pokazania (sekundy epoki) i podpis z id pozycji."""
    epoch = int(shown_at.timestamp())
    return f"{epoch}.{_mac(key, item_id, epoch)}"


def verify(key: bytes, item_id: str, value: str, *, now: datetime) -> datetime | None:
    """Chwila z pola `shown`, gdy podpis pasuje do pozycji i chwila nie jest z przyszłości; inaczej None."""
    found = _FIELD.match(value or "")
    if found is None:
        return None
    epoch = int(found.group(1))
    if not hmac.compare_digest(found.group(2), _mac(key, item_id, epoch)):
        return None
    if epoch > now.timestamp() + FUTURE_SLACK_SECONDS:
        return None
    return datetime.fromtimestamp(epoch, tz=UTC)


def measure(shown_at: datetime, decided_at: datetime, artifact_words: int | None = None) -> dict[str, int]:
    """`read` decyzji: sekundy od pokazania (0–3600, zaokrąglone) i słowa artefaktu, gdy są znane."""
    seconds = round((decided_at - shown_at).total_seconds())
    result = {"seconds": max(0, min(seconds, MAX_SECONDS))}
    if artifact_words is not None:
        result["words"] = max(0, min(int(artifact_words), MAX_WORDS))
    return result


def checked(read: Any) -> dict[str, int] | None:
    """Pomiar przyjęty do zapisu albo None; zły kształt to `InvalidReading` (nie zapisuje się po cichu)."""
    if read is None:
        return None
    if not isinstance(read, dict) or set(read) - {"seconds", "words"} or "seconds" not in read:
        raise InvalidReading("read: obiekt z polem seconds i opcjonalnie words.")
    for name, top in (("seconds", MAX_SECONDS), ("words", MAX_WORDS)):
        value = read.get(name, 0)
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= top:
            raise InvalidReading(f"read.{name}: liczba całkowita 0–{top}.")
    return {k: int(read[k]) for k in ("seconds", "words") if k in read}


class FirstShown:
    """Pierwsze pokazanie formularza decyzji pozycji, w pamięci procesu konsoli (bez osoby, bez zapisu na dysk)."""

    def __init__(self, limit: int = 10_000) -> None:
        self._limit = limit
        self._seen: OrderedDict[str, datetime] = OrderedDict()
        self._lock = threading.Lock()

    def shown(self, item_id: str, now: datetime) -> datetime:
        """Zapamiętuje pierwsze pokazanie (późniejsze nie przesuwają chwili) i ją zwraca."""
        with self._lock:
            first = self._seen.get(item_id)
            if first is None:
                first = now
                self._seen[item_id] = now
                while len(self._seen) > self._limit:
                    self._seen.popitem(last=False)
            return first

    def take(self, item_id: str) -> datetime | None:
        """Chwila pierwszego pokazania i zapomnienie jej (pozycja dostaje decyzję)."""
        with self._lock:
            return self._seen.pop(item_id, None)

    def peek(self, item_id: str) -> datetime | None:
        with self._lock:
            return self._seen.get(item_id)
