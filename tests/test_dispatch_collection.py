"""Rule table collection keeps each agent rule paired with its enforcement."""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HUB_MARKERS = ("button-level end-to-end", "verify_paired_hub")


def _agents_text() -> str:
    return (REPO / "AGENTS.md").read_text(encoding="utf-8")


def _rule_cells(marker: str) -> tuple[str, str]:
    for line in _agents_text().splitlines():
        if line.startswith("|"):
            _, rule, enforcement, _, _ = line.split("|")
            if marker in rule:
                return rule, enforcement
    raise AssertionError(f"AGENTS.md rule table must name {marker}")


def test_close_dispatch_row_is_present() -> None:
    assert "Close every dispatch" in _agents_text()


def test_hub_button_pass_row_is_present() -> None:
    _, enforcement = _rule_cells(HUB_MARKERS[0])
    assert HUB_MARKERS[1] in enforcement


def test_hub_row_names_its_enforcement() -> None:
    _, enforcement = _rule_cells(HUB_MARKERS[0])
    assert "test_verify_paired_hub" in enforcement
    assert "test_dispatch_collection" in enforcement


HANDOFF_MARKERS = ("handoff_study_hub", "artifacts/handoff")


def test_handoff_row_is_present() -> None:
    rule, _ = _rule_cells(HANDOFF_MARKERS[0])
    assert HANDOFF_MARKERS[1] in rule


def test_handoff_row_names_its_enforcement() -> None:
    _, enforcement = _rule_cells(HANDOFF_MARKERS[0])
    assert "test_verify_paired_hub" in enforcement
    assert "test_dispatch_collection" in enforcement
