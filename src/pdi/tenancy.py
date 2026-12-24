"""Organizacje suity w jednej instalacji pdi: czyj jest rejestr i czyje są połączenia.

Plan: docs/plan-wielodostepnosc.md. Każda organizacja ma własny rejestr:

- domyślna (`PDI_SUITE_ORGANIZATION`) pod `PDI_REGISTRY_PATH`, z połączeniami i plikami ze zmiennych środowiska;
- inna pod `<PDI_REGISTRIES_PATH>/<alias>/`, bez połączeń: **nigdy** nie dziedziczy ich ze środowiska, bo to dane i
  sekrety organizacji domyślnej.

Bez `PDI_REGISTRIES_PATH` jest tylko organizacja domyślna. To jedyny moduł, który sięga po ustawienia należące do
organizacji (`tests/test_tenancy.py` tego pilnuje); reszta kodu dostaje rejestr i pyta `connections(rejestr)`.

Konsola wpuszcza każdą organizację z rejestrem (krok 3); odbiornik i MCP na razie tylko domyślną (kroki 4–6 planu).
Link do konsoli w wiadomości niesie `?org=<alias>` (`console_query`), gdy instalacja ma rejestry innych organizacji:
sam numer jest wtedy niejednoznaczny.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from pdi.dispatch import DispatchConfig
from pdi.impact import ShipScopeConfig
from pdi.notify import NotifyConfig, ReporterNotifyConfig
from pdi.registry import Registry
from pdi.sprintdeck import SprintdeckConfig
from pdi.waiting import ChannelsConfig

ALIAS = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")


class TenancyError(RuntimeError):
    """Ustawienia organizacji są sprzeczne; proces nie powinien wystartować."""


class UnknownOrganization(LookupError):
    """Organizacja nie ma tu rejestru. Komunikat nie podaje aliasu, żeby nie trafił do odpowiedzi ani do logu."""

    def __init__(self) -> None:
        super().__init__("Ta organizacja nie ma rejestru w tej instalacji pdi.")


@dataclass(frozen=True)
class Tenants:
    """Rejestry tej instalacji: domyślny i katalog na pozostałe (`None`: jest tylko domyślny)."""

    default: Registry
    root: Path | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Tenants:
        """Ustawienia ze środowiska.

        Raises:
            TenancyError: `PDI_REGISTRIES_PATH` bez aliasu organizacji domyślnej, rejestry jeden w drugim albo drugi
                rejestr organizacji domyślnej.
            RuntimeError: brak `PDI_REGISTRY_PATH`.
        """
        registry = Registry.from_env()
        raw = ((os.environ if env is None else env).get("PDI_REGISTRIES_PATH") or "").strip()
        if not raw:
            return cls(registry)
        root = Path(raw).expanduser()
        alias = registry.organization
        if alias is None or not ALIAS.fullmatch(alias):
            raise TenancyError(
                "PDI_REGISTRIES_PATH wymaga PDI_SUITE_ORGANIZATION: aliasu organizacji domyślnej "
                "(małe litery, cyfry, myślniki)."
            )
        own, others = registry.root.resolve(), root.resolve()
        if own.is_relative_to(others) or others.is_relative_to(own):
            raise TenancyError("PDI_REGISTRY_PATH i PDI_REGISTRIES_PATH muszą być osobnymi katalogami.")
        if os.path.lexists(root / alias):
            raise TenancyError(
                f"W PDI_REGISTRIES_PATH jest „{alias}”, a rejestr organizacji domyślnej to PDI_REGISTRY_PATH. "
                "Zostaw jeden z nich."
            )
        return cls(registry, root)

    def of(self, alias: str) -> Registry:
        """Rejestr organizacji; niczego nie zakłada.

        Raises:
            UnknownOrganization: zły alias albo organizacja bez rejestru.
        """
        if self.default.organization is not None and alias == self.default.organization:
            return self.default
        if self.root is None or not ALIAS.fullmatch(alias):
            raise UnknownOrganization
        path = self.root / alias
        if path.is_symlink() or not path.is_dir():
            raise UnknownOrganization
        return Registry(path, organization=alias, is_default=False)

    def create(self, alias: str) -> Registry:
        """Rejestr organizacji, założony, gdy go nie ma (pierwsze logowanie osoby z rolą, decyzja 2).

        Raises:
            UnknownOrganization: zły alias, brak `PDI_REGISTRIES_PATH` albo w miejscu rejestru jest dowiązanie lub plik.
        """
        if self.default.organization is not None and alias == self.default.organization:
            return self.default
        if self.root is None or not ALIAS.fullmatch(alias):
            raise UnknownOrganization
        path = self.root / alias
        if not os.path.lexists(path):
            try:
                path.mkdir(mode=0o700)
            except FileExistsError:
                pass  # drugi proces założył go w tej chwili
            except OSError as e:
                raise UnknownOrganization from e
        return self.of(alias)

    def existing(self) -> list[Registry]:
        """Wszystkie rejestry: najpierw domyślny, potem pozostałe według aliasu. Obce wpisy w katalogu pomija."""
        if self.root is None or not self.root.is_dir():
            return [self.default]
        found = [self.default]
        for name in sorted(p.name for p in self.root.iterdir()):
            try:
                found.append(self.of(name))
            except UnknownOrganization:
                continue
        return found


def default() -> Registry:
    """Rejestr organizacji domyślnej (`PDI_REGISTRY_PATH`)."""
    return Registry.from_env()


class Connections:
    """Połączenia organizacji, do której należy rejestr.

    Każde czytane dopiero przy użyciu: zmiana zmiennej działa bez przebudowy skrzynki, a zły adres jednego połączenia
    nie psuje pozostałych. Organizacja inna niż domyślna nie ma na razie żadnych (krok 5 planu doda jej własne)."""

    def __init__(self, registry: Registry) -> None:
        self._default = registry.is_default
        self._organization = registry.organization

    @property
    def dispatch(self) -> DispatchConfig:
        return DispatchConfig.from_env() if self._default else DispatchConfig(repo=None)

    @property
    def notify(self) -> NotifyConfig:
        return NotifyConfig.from_env() if self._default else NotifyConfig(url=None)

    @property
    def reporters(self) -> ReporterNotifyConfig:
        return ReporterNotifyConfig.from_env() if self._default else ReporterNotifyConfig(url=None)

    @property
    def shipscope(self) -> ShipScopeConfig:
        return ShipScopeConfig.from_env() if self._default else ShipScopeConfig(url=None)

    @property
    def channels(self) -> ChannelsConfig:
        if self._default:
            return replace(ChannelsConfig.from_env(), console_query=console_query(self._organization))
        return ChannelsConfig(url=None, organization=self._organization)

    @property
    def sprintdeck(self) -> SprintdeckConfig:
        if self._default:
            return SprintdeckConfig.from_env()
        return SprintdeckConfig(url=None, organization=self._organization)


def console_query(organization: str | None, env: Mapping[str, str] | None = None) -> str:
    """`?org=<alias>` do linku konsoli, gdy instalacja ma rejestry innych organizacji (`PDI_REGISTRIES_PATH`);
    inaczej pusty: z jedną organizacją link wygląda jak dotąd."""
    shared = ((os.environ if env is None else env).get("PDI_REGISTRIES_PATH") or "").strip()
    return f"?org={organization}" if shared and organization and ALIAS.fullmatch(organization) else ""


def link_query(registry: Registry) -> str:
    """`console_query` dla organizacji rejestru."""
    return console_query(registry.organization)


def connections(registry: Registry) -> Connections:
    """Połączenia organizacji, do której należy `registry`."""
    return Connections(registry)
