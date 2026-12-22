"""The same paper in different files."""

import json

import psycopg
import pytest

from api.research_papers import duplicates

PAGES = ("CAVA Group\nBuy, target 120", "Traffic holds up", "Risks: chicken inflation")


def stamp(pages, text):
    return [f"{page}\n{text}" for page in pages]


def compared(llm):
    return [json.loads(body["messages"][0]["content"]) for _, _, body in llm.calls]


@pytest.fixture
def saved(add_paper, llm):
    llm.answer = {"same_paper": "UNSURE"}
    assert add_paper(*PAGES, name="CAVA.pdf").status_code == 201
    assert llm.calls == []


def test_a_copy_with_a_stamp_on_every_page_is_the_same(saved, add_paper, llm, kimi):
    asked = len(kimi.calls)
    copy = add_paper(*stamp(PAGES, "For J. Smith only"), name="Other.pdf")
    assert (copy.status_code, llm.calls, len(kimi.calls)) == (409, [], asked)


def test_short_papers_keep_the_lines_on_every_page():
    assert duplicates.hash_text(["Same", "Same"]) != duplicates.hash_text(["Other", "Other"])
    assert duplicates.hash_text(["Same\nA", "Same\nB", "Same\nC"]) == duplicates.hash_text(["A", "B", "C"])
    assert duplicates.hash_text(["--"]) is None


@pytest.mark.parametrize(("answer", "status"), [("YES", 409), ("NO", 201), ("UNSURE", 201)])
def test_the_model_compares_papers_that_look_alike(saved, add_paper, llm, answer, status):
    llm.answer = {"same_paper": answer}
    new = ("CAVA Group\nBuy, target 135", *PAGES[1:])
    assert add_paper(*new, name="New.pdf").status_code == status
    [question] = compared(llm)
    assert (question["only_in_a"], question["only_in_b"]) == ("Buy, target 120", "Buy, target 135")
    assert llm.calls[0][2]["model"] == "claude-opus-5-5"


def test_papers_that_do_not_look_alike_are_not_compared(saved, add_paper, llm, kimi):
    kimi.vector = [0.0, 1.0] + [0.0] * 1022
    llm.answer = {"same_paper": "YES"}
    assert (add_paper("Copper").status_code, llm.calls) == (201, [])


def test_a_paper_is_new_when_it_cannot_be_compared(saved, ana, add_paper, llm, kimi):
    llm.status = 500
    assert add_paper("One").status_code == 201
    llm.status, llm.answer = 200, {"same_paper": "YES"}
    asked = len(llm.calls)
    kimi.vector = None
    assert add_paper("Two").status_code == 201
    kimi.vector = [1.0] + [0.0] * 1023
    ana.delete("/plugins/anthropic/key")
    assert add_paper("Three").status_code == 201
    assert len(llm.calls) == asked


def test_other_users_papers_are_not_looked_at(saved, add_paper, llm):
    assert (add_paper(*PAGES, user="ben").status_code, llm.calls) == (201, [])


def test_openai_compares_them_without_an_anthropic_key(saved, ana, add_paper, llm):
    ana.delete("/plugins/anthropic/key")
    ana.put("/plugins/openai/key", json={"api_key": "sk-made-up-test-key-0000a1b2"})
    llm.answer = {"same_paper": "YES"}
    assert add_paper("Different words").status_code == 409
    assert llm.calls[0][2]["model"] == "gpt-6.2-sol"
    with psycopg.connect() as conn:
        assert conn.execute("SELECT count(*) FROM research_papers").fetchone() == (1,)
