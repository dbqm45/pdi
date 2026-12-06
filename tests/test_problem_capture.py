"""Zgłoszenia problemów z wątków Slacka i spotkań (plan-problemy-z-rozmow): cytaty w tekście, braki, duplikaty."""

from typing import Any

import pytest

from pdi import problem_capture as pc
from pdi.problems import InvalidProblem, ProblemStore
from pdi.registry import Registry

THREAD = """\
[10:02] Marek: Operator z Control Tower znowu pisał: nie da się zmienić taryfy na wielu ładowarkach naraz.
[10:03] Marek: Przy 200 ładowarkach to jest cały dzień klikania, w zeszłym miesiącu dwa razy.
[10:05] Kasia: Dziś robią to w arkuszu i wklejają po jednej. Zrobilibyśmy operację zbiorczą?
[10:09] Marek: Wtorkowy deploy przesuwamy na środę.
"""
SOURCE = {"kind": "slack", "url": "https://acme.slack.com/archives/C1/p1730", "title": "#control-tower"}


def candidate(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "kind": "problem",
        "category": "enhancement",
        "title": "Brak zmiany taryfy na wielu ładowarkach naraz",
        "who": "operator Control Tower",
        "cannot": "zmienić taryfy na wielu ładowarkach naraz",
        "impact": "przy 200 ładowarkach to cały dzień klikania",
        "frequency": "w zeszłym miesiącu dwa razy",
        "quotes": {
            "who": ["Operator z Control Tower znowu pisał"],
            "cannot": ["nie da się zmienić taryfy na wielu ładowarkach naraz"],
            "impact": ["Przy 200 ładowarkach to jest cały dzień klikania"],
            "frequency": ["w zeszłym miesiącu dwa razy"],
        },
    }
    base.update(overrides)
    return base


@pytest.fixture
def problems(registry: Registry) -> ProblemStore:
    return ProblemStore(registry)


# --- werdykty i szkic ---


def test_grounded_candidate_is_ready_and_builds_a_record_ready_draft() -> None:
    result = pc.check(SOURCE, THREAD, candidate(), reporter="anna@example.com")

    assert result["ready"] is True
    assert {f: v["status"] for f, v in result["fields"].items()} == {
        "who": "grounded",
        "cannot": "grounded",
        "impact": "grounded",
        "frequency": "grounded",
    }
    draft = result["draft"]
    assert (draft["channel"], draft["source_url"], draft["reporter"]) == ("slack", SOURCE["url"], "anna@example.com")
    assert draft["who"] == "operator Control Tower"
    assert {e["epistemic_status"] for e in draft["evidence"]} == {"observation"}
    assert {e["source_url"] for e in draft["evidence"]} == {SOURCE["url"]}
    assert len(draft["evidence"]) == 4
    for owned in ("id", "status", "reported_at"):  # nadaje je pdi
        assert owned not in draft


def test_missing_required_field_is_reported_and_not_invented() -> None:
    result = pc.check(SOURCE, THREAD, candidate(impact="", quotes={**candidate()["quotes"], "impact": []}), "a@b.pl")

    assert result["ready"] is False
    assert result["fields"]["impact"]["status"] == "missing"
    assert "impact" in " ".join(result["problems"])
    assert "draft" not in result


def test_value_without_a_quote_is_ungrounded() -> None:
    quotes = {k: v for k, v in candidate()["quotes"].items() if k != "impact"}
    result = pc.check(SOURCE, THREAD, candidate(quotes=quotes), "a@b.pl")

    assert result["ready"] is False
    assert result["fields"]["impact"]["status"] == "ungrounded"
    assert "cytat" in result["fields"]["impact"]["reason"]


def test_quote_not_in_the_text_is_refused_with_the_reason() -> None:
    quotes = {**candidate()["quotes"], "cannot": ["to zdanie nigdy nie padło w rozmowie"]}
    result = pc.check(SOURCE, THREAD, candidate(quotes=quotes), "a@b.pl")

    assert result["ready"] is False
    assert result["fields"]["cannot"]["status"] == "refused"
    assert "nie ma w tekście" in result["fields"]["cannot"]["reason"]


def test_quote_matches_despite_whitespace_and_quote_marks() -> None:
    quotes = {**candidate()["quotes"], "impact": ["Przy  200 ładowarkach\n to jest „cały dzień” klikania"]}
    text = THREAD.replace("cały dzień", "„cały dzień”")

    assert pc.check(SOURCE, text, candidate(quotes=quotes), "a@b.pl")["ready"] is True


def test_too_short_too_many_and_unknown_field_quotes_are_refused() -> None:
    short = pc.check(SOURCE, THREAD, candidate(quotes={**candidate()["quotes"], "who": ["Operator"]}), "a@b.pl")
    many = pc.check(
        SOURCE, THREAD, candidate(quotes={**candidate()["quotes"], "who": ["Operator z Control Tower"] * 6}), "a@b.pl"
    )
    unknown = pc.check(
        SOURCE, THREAD, candidate(quotes={**candidate()["quotes"], "mood": ["Wtorkowy deploy przesuwamy"]}), "a@b.pl"
    )

    assert short["fields"]["who"]["status"] == "refused"
    assert many["fields"]["who"]["status"] == "refused"
    assert unknown["ready"] is False and "mood" in " ".join(unknown["problems"])


def test_optional_fields_are_grounded_too_and_proposed_solution_stays_separate() -> None:
    result = pc.check(
        SOURCE,
        THREAD,
        candidate(
            workaround="robią to w arkuszu i wklejają po jednej",
            proposed_solution="operacja zbiorcza",
            quotes={
                **candidate()["quotes"],
                "workaround": ["robią to w arkuszu i wklejają po jednej"],
                "proposed_solution": ["Zrobilibyśmy operację zbiorczą?"],
            },
        ),
        "a@b.pl",
    )

    assert result["ready"] is True
    assert result["draft"]["workaround"].startswith("robią to w arkuszu")
    assert result["draft"]["proposed_solution"] == "operacja zbiorcza"
    assert "operacja zbiorcza" not in result["draft"]["cannot"]


def test_thread_author_goes_to_evidence_and_meeting_maps_to_manual_channel() -> None:
    result = pc.check({**SOURCE, "kind": "meeting"}, THREAD, candidate(thread_author="Marek"), "a@b.pl")

    assert result["draft"]["channel"] == "manual"
    assert any("Marek" in e["text"] for e in result["draft"]["evidence"])


@pytest.mark.parametrize(
    ("source", "text", "reporter", "message"),
    [
        ({**SOURCE, "kind": "email"}, THREAD, "a@b.pl", "source.kind"),
        ({**SOURCE, "url": " "}, THREAD, "a@b.pl", "source.url"),
        (SOURCE, "  ", "a@b.pl", "tekstu"),
        (SOURCE, "x" * 200_001, "a@b.pl", "200 000"),
        (SOURCE, THREAD, "  ", "reporter"),
    ],
)
def test_bad_source_text_or_reporter_raises(source: dict[str, Any], text: str, reporter: str, message: str) -> None:
    with pytest.raises(InvalidProblem, match=message):
        pc.check(source, text, candidate(), reporter)


def test_bad_kind_and_empty_title_are_not_ready() -> None:
    assert pc.check(SOURCE, THREAD, candidate(kind="bug"), "a@b.pl")["ready"] is False
    assert pc.check(SOURCE, THREAD, candidate(title=" "), "a@b.pl")["ready"] is False


# --- zapis ---


def test_unconfirmed_returns_a_draft_and_writes_nothing(problems: ProblemStore) -> None:
    result = pc.capture(problems, SOURCE, THREAD, candidate(), "a@b.pl", confirmed=False)

    assert result["status"] == "draft"
    assert result["draft"]["title"].startswith("Brak zmiany taryfy")
    assert problems.all() == []


def test_confirmed_records_a_new_problem_with_slack_channel_and_evidence(problems: ProblemStore) -> None:
    result = pc.capture(problems, SOURCE, THREAD, candidate(), "a@b.pl", confirmed=True)

    assert result["status"] == "recorded"
    saved = problems.get(result["problem"]["id"])
    assert (saved["status"], saved["channel"], saved["reporter"]) == ("new", "slack", "a@b.pl")
    assert saved["source_url"] == SOURCE["url"]
    assert [e["text"] for e in saved["evidence"]][0] == "Operator z Control Tower znowu pisał"


def test_not_ready_is_refused_even_when_confirmed_and_nothing_is_written(problems: ProblemStore) -> None:
    result = pc.capture(problems, SOURCE, THREAD, candidate(impact=""), "a@b.pl", confirmed=True)

    assert result["status"] == "refused"
    assert result["fields"]["impact"]["status"] == "missing"
    assert problems.all() == []


def test_second_confirmed_call_is_a_duplicate_but_another_problem_from_the_thread_is_not(
    problems: ProblemStore,
) -> None:
    first = pc.capture(problems, SOURCE, THREAD, candidate(), "a@b.pl", confirmed=True)
    again = pc.capture(problems, SOURCE, THREAD, candidate(), "a@b.pl", confirmed=True)
    other = pc.capture(
        problems,
        SOURCE,
        THREAD,
        candidate(
            title="Brak dziennego podsumowania",
            cannot="zobaczyć arkusza zbiorczego",
            quotes={**candidate()["quotes"], "cannot": ["Dziś robią to w arkuszu i wklejają po jednej"]},
        ),
        "a@b.pl",
        confirmed=True,
    )

    assert again == {"status": "duplicate", "problem": first["problem"]["id"]}
    assert other["status"] == "recorded"
    assert len(problems.all()) == 2


def test_conversation_text_is_not_stored(problems: ProblemStore, registry: Registry) -> None:
    pc.capture(problems, SOURCE, THREAD, candidate(), "a@b.pl", confirmed=True)

    stored = "\n".join(
        p.read_text(encoding="utf-8") for p in registry.root.rglob("*") if p.is_file() and ".git" not in p.parts
    )
    assert "Operator z Control Tower znowu pisał" in stored  # cytat
    assert "Wtorkowy deploy" not in stored  # reszta wątku
