"""Uprawnienia agentów organizacji w DI Decision (AN16, krok 4; kontrakt 0.45.0; `pdi.agent_permissions`).

DI Decision czyta macierz z usługi tożsamości kontem usługowym, oznacza w dzienniku agentów działania powyżej poziomu
agenta i liczy je w `pdi-stats`. Bez macierzy (404) i bez logowania przez suitę wszystko jest jak przed AN16.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from pdi import agent_audit, agent_permissions, ai_views, contract, stats, suite_login
from pdi.registry import Registry
from tests.test_ai_views import audit_record
from tests.test_ask_team import sign_in
from tests.test_console_suite import CONFIG, Console, FakeIssuer

ISSUER = "https://identity.example.test/realms/suite"
SUITE = suite_login.SuiteConfig(
    issuer=ISSUER,
    client_id="di-decision",
    client_secret="console-secret",  # noqa: S106
    organization="ck-global",
)
URL = "https://identity.example.test/api/suite/agent-permissions?organization=ck-global"
EXAMPLE = json.loads((contract.CONTRACT_DIR / "examples" / "agent-permissions.json").read_text(encoding="utf-8"))


def matrix(**changes: Any) -> dict[str, Any]:
    out = copy.deepcopy(EXAMPLE)
    out.update(changes)
    return out


def action(kind: str, system: str | None, tool: str = "Bash") -> dict[str, Any]:
    out: dict[str, Any] = {"kind": kind, "tool": tool}
    if system is not None:
        out["target"] = {"system": system}
    return out


def entry(n: int, agent: str, kind: str, system: str | None, **changes: Any) -> dict[str, Any]:
    record = audit_record(n, action=action(kind, system), **changes)
    record["agent"] = {**record["agent"], "name": agent}
    return record


class FakeIdentity:
    """Discovery, token endpoint i macierz usługi tożsamości; `answer`/`status` ustawia test."""

    def __init__(self, answer: Any = None, *, status: int = 200, issuer: str = ISSUER) -> None:
        self.issuer = issuer
        self.answer: Any = matrix() if answer is None else answer
        self.status = status
        self.token_forms: list[dict[str, str]] = []
        self.reads: list[tuple[str, str]] = []

    def get_json(self, url: str) -> Any:
        assert url == f"{self.issuer}/.well-known/openid-configuration"
        return {
            "issuer": self.issuer,
            "authorization_endpoint": f"{self.issuer}/protocol/openid-connect/auth",
            "token_endpoint": f"{self.issuer}/protocol/openid-connect/token",
            "jwks_uri": f"{self.issuer}/protocol/openid-connect/certs",
        }

    def post_form(self, url: str, data: dict[str, str]) -> Any:
        assert url == f"{self.issuer}/protocol/openid-connect/token"
        self.token_forms.append(data)
        return {"access_token": f"service-token-{len(self.token_forms)}", "expires_in": 300}

    def get_bearer_status(self, url: str, token: str) -> tuple[int, Any]:
        self.reads.append((url, token))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.status, self.answer


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


def client(fake: FakeIdentity, clock: Clock | None = None) -> tuple[agent_permissions.SuiteAgentPermissions, list[str]]:
    lines: list[str] = []
    found = agent_permissions.SuiteAgentPermissions(SUITE, http=fake, now=clock or Clock(), log=lines.append)
    return found, lines


@pytest.fixture
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Registry:
    monkeypatch.delenv("PDI_SUITE_ORGANIZATION", raising=False)
    r = Registry(tmp_path / "registry")
    r.root.mkdir(parents=True, exist_ok=True)
    return r


def seed(registry: Registry) -> None:
    """Cztery wpisy: `jan` otwiera PR (propose w github, w granicy), `jan` wykonuje w repo (powyżej `propose`),
    `kuba` bez wiersza wykonuje na prod (`*` daje `none`) i wpis bez systemu (nieoceniany)."""
    batch = [
        entry(1, "jan", "propose", "github", at="2026-12-15T09:00:00Z"),
        entry(2, "Jan", "execute", "repo", at="2026-12-15T10:00:00Z"),
        entry(3, "kuba", "execute", "prod", at="2026-12-15T11:00:00Z"),
        entry(4, "kuba", "execute", None, at="2026-12-15T12:00:00Z"),
    ]
    assert agent_audit.record_batch(registry, batch, organization=None)["accepted"] == 4


# --- reguły -------------------------------------------------------------------------------------------------------


def test_ap1_the_level_comes_from_the_agents_row_then_the_star_row_then_read() -> None:
    m = matrix()
    assert agent_permissions.decide(m, "JAN", "github") == ("propose", "jan")  # bez wielkości liter
    assert agent_permissions.decide(m, "jan", "prod") == ("none", "*")  # brak w wierszu agenta → wiersz `*`
    assert agent_permissions.decide(m, "kuba", "repo") == ("propose", "*")
    assert agent_permissions.decide(m, "kuba", "slack") == ("read", None)
    assert agent_permissions.decide(matrix(agents=[]), "jan", "repo") == ("read", None)


def test_ap2_an_action_above_the_agents_level_is_named_with_its_row() -> None:
    m = matrix()
    above = agent_permissions.overstep(entry(1, "jan", "execute", "Repo"), m)
    assert above == {"kind": "execute", "system": "repo", "level": "propose", "row": "jan"}
    assert agent_permissions.row_text(above) == "the row `jan`"
    assert agent_permissions.overstep(entry(2, "jan", "propose", "repo"), m) is None
    assert agent_permissions.overstep(entry(3, "marek-devops", "execute", "github"), m) is None
    star = agent_permissions.overstep(entry(4, "kuba", "read", "prod"), m)
    assert star is not None and agent_permissions.row_text(star) == "the `*` row"
    default = agent_permissions.overstep(entry(5, "kuba", "propose", "slack"), m)
    assert default is not None and agent_permissions.row_text(default) == "no row names it, so the default `read`"
    # Bez systemu wpisu nie da się ocenić; nie jest ani w granicy, ani powyżej.
    assert agent_permissions.overstep(entry(6, "kuba", "execute", None), m) is None
    assert not agent_permissions.judged(entry(6, "kuba", "execute", None))


def test_ap3_the_summary_counts_judged_records_and_those_above_by_agent_and_system(registry: Registry) -> None:
    seed(registry)
    s = agent_permissions.summary(agent_audit.records(registry), agent_permissions.Reading("set", matrix()))
    assert s == {
        "matrix": "set",
        "reason": "",
        "updated_at": "2026-12-30T14:20:00Z",
        "judged": 3,
        "above": 2,
        "agents": {"Jan": 1, "kuba": 1},
        "systems": {"prod": 1, "repo": 1},
    }
    none = agent_permissions.summary(agent_audit.records(registry), agent_permissions.NONE)
    assert none["matrix"] == "none" and none["judged"] == none["above"] == 0


# --- odczyt z usługi tożsamości -------------------------------------------------------------------------------------


def test_ap4_the_console_reads_the_matrix_with_its_service_token_and_checks_it() -> None:
    fake = FakeIdentity()
    perms, lines = client(fake)
    reading = perms.for_organization("ck-global")
    assert reading.state == "set" and reading.matrix == EXAMPLE
    assert fake.reads == [(URL, "service-token-1")]
    assert fake.token_forms == [
        {"grant_type": "client_credentials", "client_id": "di-decision", "client_secret": "console-secret"}
    ]
    assert lines == []
    assert agent_permissions.matrix_url(ISSUER) == "https://identity.example.test/api/suite/agent-permissions"


def test_ap5_no_matrix_is_as_before_an16_and_no_organization_asks_nothing() -> None:
    fake = FakeIdentity(status=404)
    perms, _ = client(fake)
    assert perms.for_organization("ck-global") == agent_permissions.NONE
    assert perms.for_organization(None) == agent_permissions.NONE
    assert len(fake.reads) == 1


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (matrix(organization="globex"), "bad_answer"),
        (matrix(agents=[{"agent": "jan", "systems": {"repo": "admin"}}]), "bad_answer"),
        (matrix(agents=[{"agent": "jan", "systems": {}}, {"agent": "JAN", "systems": {}}]), "bad_answer"),
        ("not a matrix", "bad_answer"),
        (suite_login.SuiteSignInError("/api/suite/agent-permissions: HTTP 403"), "identity_unreachable"),
    ],
)
def test_ap6_a_bad_answer_or_a_refusal_marks_nothing_and_logs_no_token(answer: Any, reason: str) -> None:
    fake = FakeIdentity(answer)
    perms, lines = client(fake)
    reading = perms.for_organization("ck-global")
    assert reading == agent_permissions.Reading("unavailable", reason=reason)
    assert len(lines) == 1 and "service-token" not in lines[0] and "console-secret" not in lines[0]


def test_ap7_a_reading_is_kept_five_minutes_and_a_failure_one_minute() -> None:
    fake, clock = FakeIdentity(), Clock()
    perms, _ = client(fake, clock)
    perms.for_organization("ck-global")
    clock.t += agent_permissions.CACHE_SECONDS - 1
    perms.for_organization("ck-global")
    assert len(fake.reads) == 1
    clock.t += 2
    fake.answer = suite_login.SuiteSignInError("HTTP 503")
    assert perms.for_organization("ck-global").state == "unavailable"
    clock.t += agent_permissions.FAILURE_SECONDS - 1
    perms.for_organization("ck-global")
    assert len(fake.reads) == 2
    clock.t += 2
    fake.answer = matrix()
    assert perms.for_organization("ck-global").state == "set"
    assert len(fake.reads) == 3


def test_ap8_settings_come_from_the_suite_sign_in() -> None:
    assert agent_permissions.from_env({}) is None
    env = {"PDI_SUITE_ISSUER": ISSUER, "PDI_SUITE_CLIENT_SECRET": "s", "PDI_SUITE_ORGANIZATION": "ck-global"}
    found = agent_permissions.from_env(env)
    assert found is not None and found.url == "https://identity.example.test/api/suite/agent-permissions"


# --- dziennik agentów w konsoli ---------------------------------------------------------------------------------------


def _rows(page: str) -> list[str]:
    return re.findall(r"<tr><td>.*?</tr>", page, flags=re.S)


def test_ap9_the_log_marks_each_action_above_the_level_and_counts_them(registry: Registry) -> None:
    seed(registry)
    page = ai_views.log_html(registry, "", ai_views.log_filters({}), agent_permissions.Reading("set", matrix()))
    rows = _rows(page)
    marked = [r for r in rows if "Above level" in r]
    assert len(rows) == 4 and len(marked) == 2
    assert "· 2 above the agent&#x27;s level" in page or "· 2 above the agent's level" in page
    assert any('allowed <span class="dis-mono">propose</span> by the row `jan`' in r for r in marked)
    assert any('allowed <span class="dis-mono">none</span> by the `*` row' in r for r in marked)
    assert "changed 2026-12-30 14:20:00 UTC by" in page and "as they are now" in page
    only = ai_views.log_html(
        registry, "", ai_views.log_filters({"above": "1"}), agent_permissions.Reading("set", matrix())
    )
    assert len(_rows(only)) == 2 and all("Above level" in r for r in _rows(only))
    assert '<option value="1" selected>' in only


def test_ap10_without_a_matrix_or_a_suite_nothing_is_marked(registry: Registry) -> None:
    seed(registry)
    before = ai_views.log_html(registry, "", ai_views.log_filters({"above": "1"}))
    assert "Above level" not in before and 'name="above"' not in before and len(_rows(before)) == 4
    assert "agent permissions" not in before and "above the agent" not in before
    none = ai_views.log_html(registry, "", ai_views.log_filters({}), agent_permissions.NONE)
    assert "Above level" not in none and "has no agent permissions" in none and 'name="above"' not in none
    down = ai_views.log_html(registry, "", ai_views.log_filters({}), agent_permissions.Reading("unavailable"))
    assert "Above level" not in down and "could not be read now" in down


def test_ap11_values_from_the_matrix_are_escaped(registry: Registry) -> None:
    seed(registry)
    m = matrix(updated_by={"name": "<b>Marek</b>"})
    page = ai_views.log_html(registry, "", ai_views.log_filters({}), agent_permissions.Reading("set", m))
    assert "<b>Marek</b>" not in page and "&lt;b&gt;Marek&lt;/b&gt;" in page


@pytest.fixture
def suite_app(registry: Registry, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Console, FakeIdentity]]:
    seed(registry)
    fake = FakeIdentity(matrix(organization=CONFIG.organization), issuer=CONFIG.issuer)
    perms = agent_permissions.SuiteAgentPermissions(CONFIG, http=fake, log=lambda line: None)
    app = Console(registry, FakeIssuer(), monkeypatch, permissions=perms)
    yield app, fake
    app.close()


def test_ap12_the_console_marks_the_log_of_the_sessions_organization(
    suite_app: tuple[Console, FakeIdentity],
) -> None:
    app, fake = suite_app
    session = sign_in(app, "s-3", "Trzecia Osoba", ["viewer"])
    status, _, body, _ = app.request("GET", "/ai/log", cookie=session)
    assert status == 200 and body.count("Above level") == 2
    assert [url for url, _ in fake.reads] == [
        "http://localhost:8180/api/suite/agent-permissions?organization=" + CONFIG.organization
    ]


# --- pdi-stats ------------------------------------------------------------------------------------------------------


def test_ap13_pdi_stats_prints_the_count_or_why_it_is_not_counted(registry: Registry) -> None:
    seed(registry)
    summary = stats.summarize(registry, permissions=agent_permissions.Reading("set", matrix()))
    assert stats._permissions_lines(summary["agent_permissions"]) == [
        "Uprawnienia agentów (AN16, macierz z 2026-12-30T14:20:00Z): powyżej poziomu agenta 2 z 3 ocenionych wpisów "
        "dziennika",
        "  według agenta {'Jan': 1, 'kuba': 1}, według systemu {'prod': 1, 'repo': 1}",
    ]
    assert stats.summarize(registry)["agent_permissions"] is None
    assert stats._permissions_lines(None)[0].endswith("nie liczone (bez logowania przez suitę, PDI_SUITE_*)")
    none = stats.summarize(registry, permissions=agent_permissions.NONE)["agent_permissions"]
    assert "nie ma macierzy" in stats._permissions_lines(none)[0]
    down = stats.summarize(registry, permissions=agent_permissions.Reading("unavailable", reason="bad_answer"))
    assert "(bad_answer)" in stats._permissions_lines(down["agent_permissions"])[0]


def test_ap14_pdi_stats_without_suite_settings_reads_nothing(
    registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("PDI_SUITE_ISSUER", "PDI_SUITE_CLIENT_SECRET"):
        monkeypatch.delenv(name, raising=False)
    assert stats._permissions(registry) is None
    monkeypatch.setenv("PDI_SUITE_ISSUER", ISSUER)  # połowiczne ustawienia: bez sekretu
    assert stats._permissions(registry) is None
