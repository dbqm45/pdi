"""AN11 krok 2: dopasowanie zapytania do decyzji (pdi.search_text) i jego użycie w Registry.find."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from pdi import search_text
from pdi.registry import Registry


def _decision(statement: str, why: str = "Bo tak.", **extra: object) -> dict:
    return {
        "statement": statement,
        "why": why,
        "decided_at": "2026-12-01",
        "decided_by": "zespół",
        "kind": "technical",
        "source": {"kind": "manual"},
        "drafted_by": "human",
        **extra,
    }


def _registry(tmp_path: Path) -> Registry:
    return Registry(tmp_path / "r", clock=lambda: datetime(2026, 12, 30, tzinfo=UTC))


def test_fold_bez_polskich_znakow() -> None:
    assert search_text.fold("Wdrożenie ŁÓDŹ") == "wdrozenie lodz"


def test_rdzen_i_slowo_z_lacznikiem() -> None:
    assert search_text.stem("wdrożenie") == "wdroż"
    assert search_text.stem("próg") == "próg"
    assert search_text.stem("di-deploy") == "di-deploy"


def test_slowa_bez_tresci_odpadaja_a_odpowiedniki_dochodza() -> None:
    [(_, threshold)] = search_text.terms("the threshold")
    assert {"thres", "limi", "prog"} <= threshold
    assert search_text.only_stop_words("the and of")
    assert not search_text.only_stop_words("the threshold")
    assert not search_text.only_stop_words("")


def test_odpowiednik_po_liczbie_mnogiej_i_po_poczatku_slowa() -> None:
    [(_, flags)] = search_text.terms("flags")
    assert "flag" in flags
    [(_, kurier)] = search_text.terms("kurierskiej")
    assert "przewo" in kurier


def test_krotki_rdzen_tylko_jako_cale_slowo() -> None:
    assert search_text.contains("jezyk ui", "ui")
    assert not search_text.contains("build suita", "ui")
    assert search_text.contains("wdrazamy przez di-deploy", "di-deploy")


def test_waga_pola_i_liczba_trafionych_slow() -> None:
    texts = search_text.fields(_decision("Próg dostawy 149 zł.", why="Koszt paczki spadł.", tags=["dostawa"]))
    assert search_text.score(search_text.terms("próg"), texts) == (1, 1, 3)
    assert search_text.score(search_text.terms("paczki"), texts) == (1, 1, 2)
    assert search_text.score(search_text.terms("progu paczki kubernetes"), texts) == (2, 1, 5)
    assert search_text.score(search_text.terms("threshold"), texts) == (1, 0, 3)


def test_find_po_angielsku_i_w_innej_formie(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    blik = registry.record(_decision("BLIK jest domyślną płatnością na telefonie."))
    registry.record(_decision("Kolejka zdarzeń na dysku."))
    assert [d["id"] for d in registry.find("default payment mobile")] == [blik["id"]]
    assert [d["id"] for d in registry.find("kolejkę")][0] != blik["id"]


def test_find_nastepczyni_przed_zastapiona(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    old = registry.record(_decision("Próg darmowej dostawy 199 zł."))
    new = registry.supersede(old["id"], _decision("Próg darmowej dostawy 149 zł."))
    assert [d["id"] for d in registry.find("199 zł")] == [new["id"], old["id"]]
    assert [d["id"] for d in registry.find("199", status="superseded")] == [old["id"]]


def test_find_same_slowa_bez_tresci_nic_nie_zwraca(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    registry.record(_decision("Cokolwiek ważnego."))
    assert registry.find("the and of") == []
    assert len(registry.find("")) == 1  # puste = najnowsze, jak dotąd


def test_find_bez_zapytania_kolejnosc_po_dacie_takze_z_zastapiona(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    old = registry.record(_decision("A.", decided_at="2026-01-01"))
    new = registry.supersede(old["id"], _decision("B.", decided_at="2026-02-01"))
    third = registry.record(_decision("C.", decided_at="2026-03-01"))
    assert [d["id"] for d in registry.find()] == [third["id"], new["id"], old["id"]]
