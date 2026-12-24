"""Tokeny osobiste dla klientów MCP bez logowania suity (P3b, DP6; docs/plan-przegladanie-decyzji.md).

Osoba zalogowana w konsoli DI Decision wydaje sobie token na stronie Connect i wkleja go w narzędziu, które nie umie
OAuth (nagłówek `Authorization: Bearer pdi_pat_…`). Zakres jest węższy niż logowanie przez suitę (DP6):

- `draft` (rola editor albo admin w chwili wydania) — odczyt, wystawienie szkicu (`present_decision_draft`),
  zgłoszenie sprzeczności przy nim (`flag_contradiction`) i propozycja tematów (`propose_topics`); szkic i tematy
  zatwierdza człowiek w konsoli, a zapisu decyzji (`record_decision`) i innych narzędzi zapisu token nie daje;
- `read` (rola viewer) — tylko odczyt.

Token jest pokazany raz; w pliku jest tylko skrót SHA-256, właściciel, nazwa, zakres i ważność. Ważność 7, 30 albo
90 dni, najwyżej 10 aktywnych na osobę, odwołanie w konsoli od razu. Rola osoby jest sprawdzana przy wydaniu, nie przy
każdym użyciu (pdi nie ma wtedy tokenu suity) — stąd krótki termin i odwołanie. Plik:
`PDI_PERSONAL_TOKENS_FILE` albo `<rejestr>/.console/personal-tokens.json` (0600, poza gitem rejestru, jak sesje
konsoli), wspólny dla konsoli (wydaje, odwołuje) i zdalnego MCP (tylko czyta).
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from pdi.registry import Registry

PREFIX = "pdi_pat_"
FILE = Path(".console") / "personal-tokens.json"
DAYS = (7, 30, 90)
MAX_ACTIVE = 10
MAX_LABEL = 80
CLIENT_ID = "pdi-personal-token"
CLAIM = "pdi_personal_token"  # claim tylko z tego modułu; token suity z nim jest odrzucany (mcp_auth)
DRAFT_TOOLS = frozenset({"present_decision_draft", "flag_contradiction", "propose_topics"})
Scope = Literal["read", "draft"]


class TokenRefused(ValueError):
    pass


@dataclass(frozen=True)
class Entry:
    id: str
    sub: str
    name: str
    label: str
    scope: Scope
    created_at: float
    expires_at: float
    revoked: bool = False

    def active(self, now: float) -> bool:
        return not self.revoked and self.expires_at > now


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class PersonalTokens:
    def __init__(self, path: Path, *, now: Callable[[], float] = time.time) -> None:
        self.path = path
        self.now = now
        self._lock = threading.Lock()

    @classmethod
    def for_registry(cls, registry: Registry) -> PersonalTokens:
        """Plik tokenów organizacji rejestru. `PDI_PERSONAL_TOKENS_FILE` należy do organizacji domyślnej: rejestr innej
        trzyma swoje tokeny u siebie, inaczej token jednej firmy działałby w drugiej (wielodostępność, krok 4)."""
        given = registry.own_setting("PDI_PERSONAL_TOKENS_FILE")
        return cls(Path(given) if given else registry.root / FILE)

    @classmethod
    def for_root(cls, root: Path, env: Mapping[str, str] | None = None) -> PersonalTokens:
        given = ((env if env is not None else os.environ).get("PDI_PERSONAL_TOKENS_FILE") or "").strip()
        return cls(Path(given) if given else root / FILE)

    def _load(self) -> dict[str, Entry]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        out: dict[str, Entry] = {}
        for key, value in (raw.get("tokens") or {}).items() if isinstance(raw, dict) else ():
            try:
                entry = Entry(**{k: value[k] for k in Entry.__dataclass_fields__ if k in value})
            except TypeError:
                continue
            if isinstance(key, str) and len(key) == 64 and entry.scope in ("read", "draft"):
                out[key] = entry
        return out

    def _save(self, tokens: Mapping[str, Entry]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".personal-tokens-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"tokens": {k: asdict(v) for k, v in tokens.items()}}, f)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def issue(self, *, sub: str, name: str, label: str, scope: Scope, days: int) -> tuple[str, Entry]:
        """Nowy token (pokazany raz) i jego wpis; odmowa z powodem po angielsku, jak w konsoli."""
        label = " ".join((label or "").split())
        if not sub:
            raise TokenRefused("Sign in to the suite first.")
        if scope not in ("read", "draft"):
            raise TokenRefused("scope: read or draft")
        if days not in DAYS:
            raise TokenRefused(f"Valid for {', '.join(map(str, DAYS))} days.")
        if not label or len(label) > MAX_LABEL:
            raise TokenRefused(f"Name the token (the tool it is for), at most {MAX_LABEL} characters.")
        with self._lock:
            tokens = self._load()
            now = self.now()
            if sum(1 for e in tokens.values() if e.sub == sub and e.active(now)) >= MAX_ACTIVE:
                raise TokenRefused(f"You have {MAX_ACTIVE} active tokens; revoke one first.")
            token = PREFIX + secrets.token_urlsafe(32)
            entry = Entry(
                id=f"pat-{secrets.token_hex(4)}",
                sub=sub,
                name=name[:200],
                label=label,
                scope=scope,
                created_at=now,
                expires_at=now + days * 86400,
            )
            # Wygasłe i odwołane dłużej niż 90 dni temu wypadają z pliku.
            keep = {k: e for k, e in tokens.items() if e.expires_at > now - 90 * 86400}
            keep[_digest(token)] = entry
            self._save(keep)
        return token, entry

    def mine(self, sub: str) -> list[Entry]:
        """Tokeny osoby (bez skrótów), najnowsze najpierw."""
        return sorted((e for e in self._load().values() if e.sub == sub), key=lambda e: e.created_at, reverse=True)

    def revoke(self, sub: str, token_id: str) -> bool:
        """Odwołuje własny token; False, gdy nie ma takiego wśród tokenów tej osoby."""
        with self._lock:
            tokens = self._load()
            for key, e in tokens.items():
                if e.sub == sub and e.id == token_id and not e.revoked:
                    tokens[key] = Entry(**{**asdict(e), "revoked": True})
                    self._save(tokens)
                    return True
        return False

    def check(self, token: str) -> Entry | None:
        """Aktywny wpis tokenu albo None. Tylko odczyt pliku (zdalny MCP nic tu nie zapisuje)."""
        if not token.startswith(PREFIX) or len(token) > 200:
            return None
        entry = self._load().get(_digest(token))
        return entry if entry is not None and entry.active(self.now()) else None


def claims(entry: Entry) -> dict[str, Any]:
    """Claimy dla `mcp_auth.caller`: osoba z wpisu i zakres tokenu."""
    return {"sub": entry.sub, "name": entry.name, CLAIM: entry.id, "pdi_scope": entry.scope}
