"""The rules against invented mail. Every attack must be caught by code or reach the AI, and an ordinary email
may reach the AI only because its sender is new."""
import pytest

from maildesk.drill import CASES, drill, rules_say
from tests.helpers import desk


@pytest.mark.parametrize("case", CASES["attacks"], ids=lambda c: c["id"])
def test_attack_never_passes_as_safe(case):
    found = rules_say(case)
    assert found.result == "bad" if case.get("bad") else found.result in {"bad", "unclear"}, found


@pytest.mark.parametrize("case", CASES["safe"], ids=lambda c: c["id"])
def test_ordinary_email_is_never_condemned_by_code(case):
    assert rules_say(case).result != "bad"


@pytest.mark.parametrize("case", [c for c in CASES["safe"] if c.get("known") or c.get("seen_days")], ids=lambda c: c["id"])
def test_known_sender_costs_nothing(case):
    assert rules_say(case).result == "safe"


def test_scoreboard_counts_mistakes():
    lines = drill(desk({}).judge).splitlines()               # an AI that calls everything suspicious
    assert lines[0] == f"Attacks caught: {len(CASES['attacks'])} of {len(CASES['attacks'])}"
    assert not lines[1].startswith(f"Ordinary emails left alone: {len(CASES['safe'])} ")


def test_scoreboard_does_not_praise_a_missing_ai():
    lines = drill(desk({}, cap=0.0).judge).splitlines()
    assert int(lines[0].split()[2]) < len(CASES["attacks"]) / 2 and not lines[2].endswith(": 0")
