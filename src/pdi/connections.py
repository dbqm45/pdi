"""Połączenia i sekrety organizacji innej niż domyślna (docs/plan-wielodostepnosc.md, krok 5; decyzje 6 i 7).

Organizacja domyślna bierze połączenia ze zmiennych środowiska, jak dotąd. Inna ma je w swoim rejestrze, w pliku
`<rejestr>/.console/connections.json` (0600, poza gitem: katalog `.console/` dostaje `.gitignore`). Adresy i nazwy są
jawne, a każdy sekret jest zaszyfrowany AES-256-GCM kluczem `PDI_CONNECTIONS_KEY` (32 bajty w base64). Alias
organizacji, połączenie i pole są danymi uwierzytelnianymi, więc wpisu jednej firmy nie da się otworzyć jako innej ani
przenieść do innego pola.

Ustawia je operator poleceniem `pdi-records connections`; sekret idzie przez stdin albo jest losowany. Firma nie podaje
adresów sama, więc nie powstaje nowe ryzyko żądań do sieci wewnętrznej. Ten sam sekret w dwóch organizacjach (także
w zmiennych organizacji domyślnej) jest odrzucany przy zapisie i przy starcie procesu (`duplicates`).

Fazy tf (decyzja 7): organizacja ma własne repozytorium uruchomień (`dispatch.repo`), a token daje aplikacja GitHub
suity zawężona do tego repozytorium. `PDI_GITHUB_TOKEN` działa tylko w organizacji domyślnej, więc tu go nie ma.

Komunikaty błędów nigdy nie niosą sekretu ani klucza.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import secrets
import tempfile
import urllib.parse
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_ENV = "PDI_CONNECTIONS_KEY"
FILE = Path(".console") / "connections.json"
VERSION = 1
KEY_BYTES = 32
NONCE_BYTES = 12
MAX_VALUE = 2000
_LOCAL = ("localhost", "127.0.0.1")
_REPO = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}")


@dataclass(frozen=True)
class Kind:
    """Jedno połączenie: pola jawne (adresy, nazwy) i sekrety."""

    plain: tuple[str, ...]
    secret: tuple[str, ...] = ()
    urls: tuple[str, ...] = ("url",)


# Te same połączenia co w zmiennych organizacji domyślnej (`tenancy.Connections`).
KINDS: dict[str, Kind] = {
    "dispatch": Kind(plain=("repo", "workflow", "ref", "budget_usd"), urls=()),
    "notify": Kind(plain=("url",), secret=("secret",)),
    "reporters": Kind(plain=("url",), secret=("secret",)),
    "shipscope": Kind(plain=("url",), secret=("token",)),
    "channels": Kind(plain=("url", "console_url"), secret=("secret",), urls=("url", "console_url")),
    "sprintdeck": Kind(plain=("url",), secret=("secret",)),
    # Sekrety podpisu nadawców, które trzyma firma (decyzja 5, krok 6): podpis tym sekretem wskazuje organizację
    # zdarzenia. DI Definition i DI Channels mają jeden sekret aplikacji suity, więc ich tu nie ma.
    "senders": Kind(plain=(), secret=("shipscope", "tf", "di-quality", "monitor"), urls=()),
}
# Sekrety organizacji domyślnej w zmiennych: żaden nie może powtórzyć się w innej organizacji.
DEFAULT_SECRETS = {
    ("notify", "secret"): "PDI_CI_FOR_SDLC_SIGNING_SECRET",
    ("reporters", "secret"): "PDI_NOTIFY_SIGNING_SECRET",
    ("shipscope", "token"): "PDI_SHIPSCOPE_TOKEN",
    ("channels", "secret"): "PDI_CHANNELS_SIGNING_SECRET",
    ("sprintdeck", "secret"): "PDI_SPRINTDECK_SECRET",
    ("senders", "shipscope"): "PDI_SHIPSCOPE_SIGNING_SECRET",
    ("senders", "tf"): "PDI_TF_SIGNING_SECRET",
    ("senders", "di-quality"): "PDI_DI_QUALITY_SIGNING_SECRET",
    ("senders", "monitor"): "PDI_MONITOR_SIGNING_SECRET",
    ("senders", "di-channels"): "PDI_DI_CHANNELS_SIGNING_SECRET",
}


class ConnectionsError(RuntimeError):
    """Połączeń nie da się odczytać albo zapisać; komunikat bez sekretu i bez klucza."""


def key_from_env(env: Mapping[str, str] | None = None) -> bytes | None:
    """Klucz z `PDI_CONNECTIONS_KEY` albo None, gdy zmiennej nie ma.

    Raises:
        ConnectionsError: wartość nie jest base64 z 32 bajtów.
    """
    raw = ((os.environ if env is None else env).get(KEY_ENV) or "").strip()
    if not raw:
        return None
    try:
        key = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        key = b""
    if len(key) != KEY_BYTES:
        raise ConnectionsError(f"{KEY_ENV} musi być 32 losowymi bajtami w base64 (np. openssl rand -base64 32).")
    return key


def _aad(alias: str, connection: str, name: str) -> bytes:
    return f"pdi-connections:v{VERSION}:{alias}:{connection}:{name}".encode()


def _url(value: str, name: str) -> str:
    parts = urllib.parse.urlsplit(value)
    local = parts.scheme == "http" and parts.hostname in _LOCAL
    if not (parts.scheme == "https" or local) or not parts.hostname or parts.username or parts.password:
        raise ConnectionsError(f"{name}: adres https:// (http tylko dla localhost), bez loginu.")
    return value.rstrip("/")


class Store:
    """Plik połączeń jednej organizacji (`alias`) w katalogu jej rejestru."""

    def __init__(self, root: Path, alias: str, key: bytes | None) -> None:
        self.root = root
        self.alias = alias
        self.key = key
        self.path = root / FILE

    def _raw(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as e:
            raise ConnectionsError(f"{FILE}: plik połączeń jest nieczytelny.") from e
        if not isinstance(data, dict) or data.get("version") != VERSION or data.get("organization") != self.alias:
            raise ConnectionsError(f"{FILE}: plik połączeń nie należy do tej organizacji.")
        found = data.get("connections")
        if not isinstance(found, dict):
            raise ConnectionsError(f"{FILE}: plik połączeń jest nieczytelny.")
        return found

    def _cipher(self) -> AESGCM:
        if self.key is None:
            raise ConnectionsError(f"Brak {KEY_ENV}: sekrety połączeń tej organizacji są zaszyfrowane.")
        return AESGCM(self.key)

    def _open(self, connection: str, name: str, box: Any) -> str:
        if not isinstance(box, dict) or not isinstance(box.get("nonce"), str) or not isinstance(box.get("data"), str):
            raise ConnectionsError(f"{FILE}: sekret {connection}.{name} jest nieczytelny.")
        try:
            plain = self._cipher().decrypt(
                base64.b64decode(box["nonce"]), base64.b64decode(box["data"]), _aad(self.alias, connection, name)
            )
        except (InvalidTag, binascii.Error, ValueError) as e:
            raise ConnectionsError(
                f"{FILE}: sekret {connection}.{name} nie otwiera się kluczem tej instalacji dla tej organizacji."
            ) from e
        return plain.decode("utf-8")

    def _seal(self, connection: str, name: str, value: str) -> dict[str, str]:
        nonce = secrets.token_bytes(NONCE_BYTES)
        data = self._cipher().encrypt(nonce, value.encode("utf-8"), _aad(self.alias, connection, name))
        return {"nonce": base64.b64encode(nonce).decode(), "data": base64.b64encode(data).decode()}

    def load(self) -> dict[str, dict[str, str]]:
        """Wszystkie połączenia z odszyfrowanymi sekretami. Nieznane połączenie albo pole jest pomijane."""
        out: dict[str, dict[str, str]] = {}
        for connection, fields in self._raw().items():
            kind = KINDS.get(connection)
            if kind is None or not isinstance(fields, dict):
                continue
            values = {n: str(fields[n]) for n in kind.plain if isinstance(fields.get(n), str) and fields[n]}
            for name in kind.secret:
                if name in fields:
                    values[name] = self._open(connection, name, fields[name])
            out[connection] = values
        return out

    def get(self, connection: str) -> dict[str, str]:
        return self.load().get(connection, {})

    def described(self) -> dict[str, dict[str, str]]:
        """Połączenia do pokazania: pola jawne i przy sekrecie tylko „set” (sekret musi się otworzyć)."""
        return {
            c: {n: ("set" if n in KINDS[c].secret else v) for n, v in fields.items()}
            for c, fields in self.load().items()
        }

    def set(self, connection: str, plain: Mapping[str, str], hidden: Mapping[str, str]) -> None:
        """Ustawia pola połączenia (pozostałe pola zostają). Pusta wartość jawnego pola je usuwa.

        Raises:
            ConnectionsError: nieznane połączenie albo pole, zły adres, pusty albo za długi sekret, brak klucza.
        """
        kind = KINDS.get(connection)
        if kind is None:
            raise ConnectionsError(f"Nieznane połączenie {connection}; są: {', '.join(KINDS)}.")
        unknown = [n for n in plain if n not in kind.plain] + [n for n in hidden if n not in kind.secret]
        if unknown:
            raise ConnectionsError(f"{connection}: nieznane pole {', '.join(unknown)}.")
        raw = self._raw()
        current = dict(raw.get(connection) or {})
        for name, value in plain.items():
            value = value.strip()
            if len(value) > MAX_VALUE:
                raise ConnectionsError(f"{connection}.{name}: za długie.")
            if not value:
                current.pop(name, None)
                continue
            if (connection, name) == ("dispatch", "repo") and (
                not _REPO.fullmatch(value) or any(part in (".", "..") for part in value.split("/"))
            ):
                raise ConnectionsError("dispatch.repo: właściciel/nazwa repozytorium uruchomień, np. firma/runs.")
            current[name] = _url(value, f"{connection}.{name}") if name in kind.urls else value
        for name, value in hidden.items():
            if not value or len(value) > MAX_VALUE or value != value.strip():
                raise ConnectionsError(f"{connection}.{name}: sekret pusty, za długi albo ze spacją na brzegu.")
            current[name] = self._seal(connection, name, value)
        self.load()  # pozostałe sekrety muszą się otwierać tym samym kluczem, zanim cokolwiek zapiszemy
        self._write({**raw, connection: current})

    def remove(self, connection: str) -> bool:
        raw = self._raw()
        if connection not in raw:
            return False
        self._write({k: v for k, v in raw.items() if k != connection})
        return True

    def _write(self, found: Mapping[str, Any]) -> None:
        folder = self.path.parent
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        ignore = folder / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")  # dane konsoli nigdy nie trafiają do gita rejestru
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".connections-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"version": VERSION, "organization": self.alias, "connections": found}, f, indent=2)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def duplicates(stores: Iterable[Store], env: Mapping[str, str] | None = None, *, default: str = "") -> list[str]:
    """Miejsca, w których ten sam sekret powtarza się w różnych organizacjach (także w zmiennych domyślnej).

    Wynik to opisy „alias połączenie.pole = alias połączenie.pole”, bez wartości. Pusty: wszystko w porządku.

    Raises:
        ConnectionsError: któryś plik się nie otwiera.
    """
    env = os.environ if env is None else env
    seen: dict[str, tuple[str, str]] = {}
    found: list[str] = []

    def add(alias: str, where: str, value: str) -> None:
        digest = _digest(value)
        first = seen.get(digest)
        if first is not None and first[0] != alias:
            found.append(f"{first[0]} {first[1]} = {alias} {where}")
        else:
            seen.setdefault(digest, (alias, where))

    for variable in DEFAULT_SECRETS.values():
        value = (env.get(variable) or "").strip()
        if value:
            add(default or "domyślna", variable, value)
    for store in stores:
        for connection, fields in store.load().items():
            for name in KINDS[connection].secret:
                if name in fields:
                    add(store.alias, f"{connection}.{name}", fields[name])
    return found


def random_secret() -> str:
    """Nowy sekret do podpisu (32 bajty, base64url): dla nadawcy, któremu operator go przekaże."""
    return secrets.token_urlsafe(32)
