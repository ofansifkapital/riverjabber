"""Keep the agent documents short, so a new session can read them all."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
MAX_WORDS = {"AGENTS.md": 600, "HANDOFF.md": 400, "docs/DESIGN.md": 1500}


@pytest.mark.parametrize("name, limit", MAX_WORDS.items())
def test_document_is_short(name, limit):
    words = len((ROOT / name).read_text().split())
    assert words <= limit, f"{name} has {words} words; cut it to {limit}"


def test_handoff_names_its_commit():
    text = (ROOT / "HANDOFF.md").read_text()
    assert re.search(r"^Written on commit: [0-9a-f]{7,40}$", text, re.M)
