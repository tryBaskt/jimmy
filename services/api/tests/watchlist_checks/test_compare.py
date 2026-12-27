import json

import pytest

from api.plugins.llm_access import ResearchModel
from api.watchlist_checks import compare
from jimmy_common import plugins

PAGES = [
    "Title page",
    "Permit-\nting \ufb01rst now takes “longer” than construction.",
    "",
    "Demand grows. Demand grows.",
]
IDEA = {"idea": "Copper shortage", "counts": None, "does_not_count": None}


@pytest.fixture
def ask(client, monkeypatch):
    """Sets what the model answers, and returns what `compare` makes of it."""

    def ask(**changes):
        answer = {"explanation": " Because. ", "match_pct": 80, "direction": "MIXED", "evidence": [], **changes}
        monkeypatch.setattr(plugins, "ask", lambda *_, **__: json.dumps(answer))
        model = ResearchModel(user_id="ana", plugin_id="anthropic", api_key="key", model="claude-sonnet-5-6")
        return compare.compare(model, b"%PDF", "papers/ana/1.pdf", PAGES, IDEA)

    return ask


def test_quotes_must_be_in_the_paper_and_get_their_real_page(ask):
    quotes = [
        {"quote": 'Permitting first now takes "longer" than construction.', "page": 9},
        {"quote": "Prices will triple.", "page": 2},
        {"quote": "Demand grows.", "page": 4},
        {"quote": "Title page", "page": 1},
    ]
    assert [(quote.quote[:10], quote.page) for quote in ask(evidence=quotes).evidence] == [
        ("Permitting", 2),
        ("Demand gro", 4),
    ]
    assert ask(evidence=[{"quote": "...", "page": 1}]).evidence == []


def test_unrelated_papers_have_no_direction_or_quotes(ask):
    result = ask(match_pct=0, direction="SUPPORTS", evidence=[{"quote": "Title page", "page": 1}])
    assert (result.match_pct, result.direction, result.evidence) == (0, None, [])


def test_a_topic_has_no_direction_and_percentages_stay_in_range(ask):
    result = ask(match_pct=140, direction="NONE")
    assert (result.match_pct, result.direction, result.explanation) == (100, None, "Because.")


def test_an_answer_in_the_wrong_format_is_not_used(ask):
    with pytest.raises(plugins.ProviderUnavailable):
        ask(match_pct="high")
