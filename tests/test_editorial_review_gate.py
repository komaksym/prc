"""Regression tests requiring vision_review.py and human-lens editorial review before video handoff."""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
AGENTS_MD = REPO / "AGENTS.md"
EXPLAIN_SKILL = REPO / ".agents" / "skills" / "verify" / "features" / "explain.md"
VERIFY_SKILL = REPO / ".agents" / "skills" / "verify" / "SKILL.md"


def _section(text: str, heading: str) -> str:
    marker = f"## {heading}\n"
    assert marker in text, f"missing heading: {marker.strip()}"
    after = text.split(marker, 1)[1]
    return after.split("\n## ", 1)[0]


def test_all_docs_require_vision_review_and_editorial_gate() -> None:
    """2026-12-10 incident: blueprint and kinetic looks bypassed vision_review.py and editorial review."""
    docs = (
        ("AGENTS.md", AGENTS_MD.read_text(encoding="utf-8")),
        (".agents/skills/verify/features/explain.md", EXPLAIN_SKILL.read_text(encoding="utf-8")),
        (".agents/skills/verify/SKILL.md", VERIFY_SKILL.read_text(encoding="utf-8")),
    )
    required_markers = (
        "vision_review.py shoot",
        "vision_review.py finish",
        "human-lens editorial reviewer",
        "box-and-arrow slop",
    )
    for path_label, text in docs:
        lower = text.lower()
        for marker in required_markers:
            assert marker in lower, f"{path_label} must require {marker}"


def test_agents_rule_row_cites_tests_and_honest_limit() -> None:
    text = AGENTS_MD.read_text(encoding="utf-8")
    rule_table = _section(text, "Rule table")
    matching_rows = [
        line
        for line in rule_table.splitlines()
        if line.startswith("|") and "human-lens editorial reviewer" in line.lower()
    ]
    assert len(matching_rows) == 1, "AGENTS.md Rule table must have one editorial review gate row"
    row = matching_rows[0]
    for marker in (
        "/Users/koval/.codex/hooks/vision_review.py shoot",
        "vision_review.py finish",
        "tests/test_dispatch_collection.py",
        "tests/test_editorial_review_gate.py",
        "rule presence",
    ):
        assert marker in row, f"AGENTS.md editorial gate row must mention {marker}"


def test_explain_checklist_covers_editorial_criteria() -> None:
    text = EXPLAIN_SKILL.read_text(encoding="utf-8")
    lower = text.lower()
    for marker in (
        "/Users/koval/.codex/hooks/vision_review.py shoot",
        'verdict: "pass"',
        "visual metaphor variety",
        "60 seconds",
        "narration-to-visual sync",
        "zero distracting polish defects",
    ):
        assert marker.lower() in lower, (
            f".agents/skills/verify/features/explain.md must require {marker}"
        )


def test_verify_skill_documents_gate_in_evidence_and_helpers() -> None:
    text = VERIFY_SKILL.read_text(encoding="utf-8")
    for heading in ("Evidence", "Helpers"):
        section = _section(text, heading).lower()
        assert "vision_review.py" in section, (
            f".agents/skills/verify/SKILL.md ## {heading} must document vision_review.py"
        )
        assert "human-lens editorial reviewer" in section, (
            f".agents/skills/verify/SKILL.md ## {heading} must document human-lens editorial reviewer"
        )
