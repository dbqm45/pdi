"""P3b (DP6): tokeny osobiste dla klientów MCP bez OAuth — odczyt i szkic, pokazane raz, krótka ważność, odwołanie."""

import stat
from pathlib import Path
from typing import Any

import pytest
from mcp import ClientSession

from pdi import mcp_auth
from pdi import personal_tokens as pt
from pdi.registry import Registry
from tests.test_mcp_http import (  # noqa: F401 — anyio_backend i served: fikstury
    anyio_backend,
    config,
    served,
    session_call,
    token,
    verifier,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
def store(tmp_path: Path) -> pt.PersonalTokens:
    return pt.PersonalTokens.for_root(tmp_path / "rejestr", env={})


def issue(store: pt.PersonalTokens, **over: object) -> tuple[str, pt.Entry]:
    args: dict = {"sub": "person-ola", "name": "Ola Test", "label": "cursor", "scope": "draft", "days": 30, **over}
    return store.issue(**args)


def test_pt01_the_token_is_shown_once_and_only_its_hash_is_stored(store: pt.PersonalTokens) -> None:
    secret, entry = issue(store)

    assert secret.startswith(pt.PREFIX) and len(secret) > 40
    text = store.path.read_text(encoding="utf-8")
    assert secret not in text and secret[len(pt.PREFIX) :] not in text
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
    assert store.path == store.path.parent.parent / ".console" / "personal-tokens.json"
    assert store.check(secret) == entry and entry.scope == "draft"
    assert store.check(secret + "x") is None and store.check("pdi_pat_nic") is None and store.check("") is None


def test_pt02_validity_label_and_count_are_bounded(store: pt.PersonalTokens) -> None:
    clock = [1_000_000.0]
    timed = pt.PersonalTokens(store.path, now=lambda: clock[0])
    secret, _ = issue(timed, days=7)
    clock[0] += 7 * 86400 + 1
    assert timed.check(secret) is None

    for bad in ({"days": 365}, {"label": ""}, {"label": "x" * 81}, {"scope": "write"}, {"sub": ""}):
        with pytest.raises(pt.TokenRefused):
            issue(timed, **bad)
    for _ in range(pt.MAX_ACTIVE):
        issue(timed)
    with pytest.raises(pt.TokenRefused, match="revoke"):
        issue(timed)
    issue(timed, sub="person-ala")  # limit jest na osobę


def test_pt03_only_the_owner_revokes_and_a_revoked_token_stops_at_once(store: pt.PersonalTokens) -> None:
    secret, entry = issue(store)

    assert store.revoke("person-ala", entry.id) is False and store.check(secret) is not None
    assert store.revoke("person-ola", entry.id) is True and store.check(secret) is None
    assert store.revoke("person-ola", entry.id) is False
    assert [e.id for e in store.mine("person-ola")] == [entry.id] and store.mine("person-ola")[0].revoked


async def test_pt04_the_mcp_verifier_takes_a_personal_token_with_its_scope(store: pt.PersonalTokens) -> None:
    secret, entry = issue(store)
    read_secret, _ = issue(store, scope="read", label="viewer tool")
    v = verifier(personal=lambda: store)

    got = await v.verify_token(secret)
    assert got is not None and got.client_id == pt.CLIENT_ID and got.subject == "person-ola"
    assert got.claims is not None
    who = mcp_auth.caller(got.claims, config())
    assert who.access == "draft" and who.name == "Ola Test" and who.kind == "person"
    read = v.check(read_secret)
    assert read is not None and read.claims is not None and mcp_auth.caller(read.claims, config()).access == "read"

    store.revoke("person-ola", entry.id)
    assert await v.verify_token(secret) is None
    assert await verifier().verify_token(read_secret) is None  # bez magazynu tokenów — nic


async def test_pt05_a_suite_token_cannot_pretend_to_be_a_personal_one() -> None:
    forged = token({pt.CLAIM: "pat-00000000", "pdi_scope": "draft"})
    assert await verifier().verify_token(forged) is None


def test_pt06_draft_scope_reaches_reading_and_drafting_only() -> None:
    who = mcp_auth.Caller(sub="s", name="n", kind="person", access="draft")

    assert mcp_auth.allowed(who, "find_decisions", read_only=True)
    assert mcp_auth.allowed(who, "present_decision_draft", read_only=False)
    assert not mcp_auth.allowed(who, "record_decision", read_only=False)
    assert not mcp_auth.allowed(who, "retry_dispatch", read_only=False)
    reader = mcp_auth.Caller(sub="s", name="n", kind="person", access="read")
    assert not mcp_auth.allowed(reader, "present_decision_draft", read_only=False)
    writer = mcp_auth.Caller(sub="s", name="n", kind="person", access="write")
    assert mcp_auth.allowed(writer, "record_decision", read_only=False)


async def test_pt07_over_mcp_a_draft_token_drafts_but_never_records(
    served: str,  # noqa: F811 — fikstura z test_mcp_http
    registry: Registry,
) -> None:
    secret, _ = pt.PersonalTokens.for_root(registry.root, env={}).issue(
        sub="person-ola", name="Ola Test", label="cursor", scope="draft", days=30
    )

    async def run(session: ClientSession) -> tuple[set[str], Any, Any]:
        names = {t.name for t in (await session.list_tools()).tools}
        shown = await session.call_tool("present_decision_draft", {
            "statement": "Próg zostaje na 199 zł.", "why": "Koszt paczki rośnie.", "kind": "product",
            "drafted_by": "ai", "draft_edited": False,
            "source": {"kind": "agent", "tool": "cursor", "excerpt": "ustalamy, że próg zostaje"},
        })  # fmt: skip
        d = shown.structured_content or {}
        recorded = await session.call_tool(
            "record_decision", {"draft_id": d.get("draft_id"), "sha256": d.get("sha256")}
        )
        return names, shown, recorded

    names, shown, recorded = await session_call(served, secret, run)
    assert "present_decision_draft" in names and "flag_contradiction" in names and "find_decisions" in names
    assert "propose_topics" in names and "record_decision" not in names
    assert shown.is_error is False and shown.structured_content["draft_id"]
    assert recorded.is_error is True and "console" in recorded.content[0].text
    assert registry.decisions() == []
