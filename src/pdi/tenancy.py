"""Organizacje suity w jednej instalacji pdi: czyj jest rejestr i czyje są połączenia.

Plan: docs/plan-wielodostepnosc.md. Każda organizacja ma własny rejestr:

- domyślna (`PDI_SUITE_ORGANIZATION`) pod `PDI_REGISTRY_PATH`, z połączeniami i plikami ze zmiennych środowiska;
- inna pod `<PDI_REGISTRIES_PATH>/<alias>/`, z połączeniami z zaszyfrowanego pliku w swoim rejestrze
  (`pdi.connections`, krok 5): **nigdy** nie dziedziczy ich ze środowiska, bo to dane i sekrety organizacji domyślnej.

Bez `PDI_REGISTRIES_PATH` jest tylko organizacja domyślna. To jedyny moduł, który sięga po ustawienia należące do
organizacji (`tests/test_tenancy.py` tego pilnuje); reszta kodu dostaje rejestr i pyta `connections(rejestr)`.

Konsola (krok 3), MCP i `/api/v1` (krok 4) pracują w każdej organizacji z rejestrem; odbiornik na razie tylko
w domyślnej (krok 6). Polecenia przyjmują `--organization` (`command`, `for_command`). Start procesu sprawdza pliki
połączeń (`Tenants.check`).
Link do konsoli w wiadomości niesie `?org=<alias>` (`console_query`), gdy instalacja ma rejestry innych organizacji:
sam numer jest wtedy niejednoznaczny.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from pdi import change_files, github_app
from pdi import connections as stored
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

    def check(self, env: Mapping[str, str] | None = None) -> None:
        """Start procesu: plik połączeń każdej organizacji otwiera się kluczem tej instalacji, a żaden sekret nie
        powtarza się w dwóch organizacjach (decyzja 6). Bez rejestrów innych organizacji nic nie sprawdza.

        Raises:
            TenancyError: plik się nie otwiera albo sekret się powtarza (komunikat bez wartości).
        """
        if self.root is None:
            return
        try:
            key = stored.key_from_env(env)
            stores = [stored.Store(r.root, r.organization or "", key) for r in self.existing() if not r.is_default]
            same = stored.duplicates(
                stores, os.environ if env is None else env, default=self.default.organization or ""
            )
        except stored.ConnectionsError as e:
            raise TenancyError(str(e)) from e
        if same:
            raise TenancyError("Ten sam sekret w dwóch organizacjach: " + "; ".join(same) + ". Ustaw osobne.")

    def store(self, alias: str, env: Mapping[str, str] | None = None) -> stored.Store:
        """Plik połączeń organizacji innej niż domyślna (do `pdi-records connections`).

        Raises:
            UnknownOrganization: organizacja nie ma rejestru.
            TenancyError: to organizacja domyślna (ona bierze połączenia ze zmiennych) albo zły klucz.
        """
        registry = self.of(alias)
        if registry.is_default:
            raise TenancyError("Organizacja domyślna bierze połączenia ze zmiennych środowiska, nie z pliku.")
        try:
            return stored.Store(registry.root, alias, stored.key_from_env(env))
        except stored.ConnectionsError as e:
            raise TenancyError(str(e)) from e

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


ORGANIZATION_HELP = "alias organizacji (wielodostępność); bez niego organizacja domyślna"


def for_command(alias: str | None) -> Registry:
    """Rejestr dla polecenia z `--organization`; bez niego rejestr organizacji domyślnej, jak dotąd.

    Raises:
        UnknownOrganization: organizacja nie ma tu rejestru (polecenie go nie zakłada).
    """
    if not alias:
        return default()
    return Tenants.from_env().of(alias)


def command_registry(alias: str | None) -> Registry:
    """`for_command` dla `main()` polecenia: nieznana organizacja kończy je kodem 2 z komunikatem bez aliasu."""
    try:
        return for_command(alias)
    except UnknownOrganization as e:
        raise SystemExit(f"✗ {e}") from e
    except TenancyError as e:
        raise SystemExit(f"✗ {e}") from e


def command(prog: str, description: str | None = None, argv: list[str] | None = None) -> Registry:
    """Polecenie z crona z jedną opcją `--organization` (wielodostępność, krok 5): rejestr tej organizacji."""
    import argparse

    parser = argparse.ArgumentParser(prog=prog, description=description)
    parser.add_argument("--organization", help=ORGANIZATION_HELP)
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    return command_registry(args.organization)


def default() -> Registry:
    """Rejestr organizacji domyślnej (`PDI_REGISTRY_PATH`)."""
    return Registry.from_env()


class Connections:
    """Połączenia organizacji, do której należy rejestr.

    Organizacja domyślna: ze zmiennych środowiska. Inna: z zaszyfrowanego pliku w swoim rejestrze
    (`pdi.connections`, krok 5 planu) i **nigdy** ze zmiennych. Każde połączenie czytane jest dopiero przy użyciu:
    zmiana działa bez przebudowy skrzynki, a zły wpis jednego połączenia nie psuje pozostałych (takie połączenie jest
    puste, a log mówi dlaczego, bez sekretu i bez aliasu)."""

    def __init__(self, registry: Registry) -> None:
        self._default = registry.is_default
        self._organization = registry.organization
        self._root = registry.root

    def _stored(self, connection: str) -> dict[str, str]:
        if self._default or not self._organization:
            return {}
        try:
            return stored.Store(self._root, self._organization, stored.key_from_env()).get(connection)
        except stored.ConnectionsError as e:
            sys.stderr.write(f"pdi: połączenie {connection} pominięte: {e}\n")
            return {}

    def _app(self) -> tuple[github_app.GitHubApp | None, str | None]:
        """Aplikacja GitHub suity (jedna na instalację); token zawęża się do repozytorium organizacji (decyzja 7)."""
        try:
            return github_app.from_env(os.environ), None
        except ValueError as e:
            return None, str(e)

    @property
    def dispatch(self) -> DispatchConfig:
        if self._default:
            return DispatchConfig.from_env()
        found = self._stored("dispatch")
        if not found.get("repo"):
            return DispatchConfig(repo=None)
        app, error = self._app()
        return DispatchConfig(
            repo=found["repo"],
            workflow=found.get("workflow") or "sdlc-phase.yml",
            ref=found.get("ref") or "main",
            budget_usd=found.get("budget_usd"),
            app=app,
            app_error=error,
        )  # bez `token`: PDI_GITHUB_TOKEN należy do organizacji domyślnej

    @property
    def files(self) -> change_files.ChangeFiles | None:
        """Pliki zmiany z GitHuba dla organizacji innej niż domyślna; domyślną składa konsola z klonu albo zmiennych."""
        if self._default:
            return None
        config = self.dispatch
        if not config.repo or config.app is None:
            return None
        return change_files.GitHubFiles(
            config.repo, github_app.Credential(config.repo, github_app.READ_PERMISSIONS, app=config.app)
        )

    @property
    def notify(self) -> NotifyConfig:
        if self._default:
            return NotifyConfig.from_env()
        found = self._stored("notify")
        return NotifyConfig(url=found.get("url"), secret=found.get("secret"))

    @property
    def reporters(self) -> ReporterNotifyConfig:
        if self._default:
            return ReporterNotifyConfig.from_env()
        found = self._stored("reporters")
        return ReporterNotifyConfig(url=found.get("url"), secret=found.get("secret"))

    @property
    def shipscope(self) -> ShipScopeConfig:
        if self._default:
            return ShipScopeConfig.from_env()
        found = self._stored("shipscope")
        return ShipScopeConfig(url=found.get("url"), token=found.get("token"))

    @property
    def channels(self) -> ChannelsConfig:
        if self._default:
            return replace(ChannelsConfig.from_env(), console_query=console_query(self._organization))
        found = self._stored("channels")
        return ChannelsConfig(
            url=found.get("url"),
            secret=found.get("secret"),
            console_url=found.get("console_url"),
            organization=self._organization,
            console_query=console_query(self._organization),
        )

    @property
    def sprintdeck(self) -> SprintdeckConfig:
        if self._default:
            return SprintdeckConfig.from_env()
        found = self._stored("sprintdeck")
        return SprintdeckConfig(url=found.get("url"), secret=found.get("secret"), organization=self._organization)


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
