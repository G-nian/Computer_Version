"""T5: deterministic replay through the real UtteranceBuffer."""
import pytest

from tests.support.live_driver import check, load_cases, replay

CASES = load_cases()


@pytest.mark.t5
@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_t5_long_monologue_replay(case):
    result = replay(case)
    assert check(case, result) == [], [commit.text for commit in result.commits]


@pytest.mark.t5
def test_t5_all_fixtures_commit_at_most_twice():
    """Guard against a fixture accidentally encoding a 3-minute monologue as many turns."""
    for case in CASES:
        result = replay(case)
        assert len(result.commits) <= 2
