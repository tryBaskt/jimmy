"""Items becoming searchable, and being found."""

import io
import json
import re
import zipfile
import zlib
from datetime import date
from uuid import UUID

import boto3
import psycopg
import pytest

from api.portfolios import profiles
from api.portfolios.traits import TRAITS
from api.research_papers import searchable
from api.research_papers.searchable import find_date
from api.search import items, worker
from api.search.passages import MAX_CHARACTERS, split
from api.search.search import search

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


@pytest.fixture(autouse=True)
def titan(kimi, monkeypatch):
    """Texts with the same words get close vectors. `asked` is every text it was given."""
    asked = []

    def invoke_model(modelId, body):
        text = json.loads(body)["inputText"]
        asked.append(text)
        vector = [0.001] * 1024
        for word in re.findall(r"\w+", text.lower()):
            vector[zlib.crc32(word.encode()) % 1024] += 1
        return {"body": io.BytesIO(json.dumps({"embedding": vector}).encode())}

    monkeypatch.setattr(kimi, "invoke_model", invoke_model, raising=False)
    return asked


@pytest.fixture
def run_search(run_queue, monkeypatch):
    monkeypatch.setattr(worker, "NOTE_SECONDS", 0)
    return lambda only=None: run_queue(worker.handler, "SEARCH_ITEMS", only)


@pytest.fixture
def save_note(ana):
    """Saves a note the way the web app does. Each paragraph is its text, or a (style, text)."""

    def save(note, *paragraphs):
        body = ""
        for paragraph in paragraphs:
            style, text = paragraph if isinstance(paragraph, tuple) else ("Normal", paragraph)
            body += f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>'
        file = io.BytesIO()
        with zipfile.ZipFile(file, "w") as word:
            word.writestr("word/document.xml", f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>')
        boto3.client("s3").put_object(Bucket="notes", Key=f"notes/ana/{note}.docx", Body=file.getvalue())
        assert ana.post(f"/notes/{note}/saved").status_code == 204

    return save


@pytest.fixture
def note(ana):
    return ana.post("/notes", json={"name": "Rates"}).json()["id"]


def rows(sql):
    with psycopg.connect() as conn:
        return conn.execute(sql).fetchall()


def test_finds_a_paper_by_its_page(add_paper, run_search):
    paper = add_paper("Copper outlook\nMarch 3, 2026", "Smelters are closing in Chile.").json()
    assert run_search() == 1
    found = search("ana", "Which smelters are closing?")
    assert [(f.place, f.written_by) for f in found] == [("page 2", "SOMEONE_ELSE"), ("page 1", "SOMEONE_ELSE")]
    assert (found[0].type, str(found[0].source_id), found[0].name) == ("RESEARCH_PAPER", paper["id"], "Copper outlook")
    assert found[0].item_date == date(2026, 3, 3)
    assert rows("SELECT DISTINCT about_user FROM passages") == [(False,)]


def test_calls_a_paper_by_its_own_name_if_it_has_one(add_paper, run_search):
    answer = {"is_research": True, "reason": "", "research_paper_name": "A Deficit Ahead"}
    named = add_paper("Smelters are closing.", name="53c4a9b9.pdf", answer=answer).json()["id"]
    unnamed = add_paper("Rates are falling.", name="Rates.pdf", answer=answer | {"research_paper_name": ""}).json()[
        "id"
    ]
    run_search()
    assert {str(found.source_id): found.name for found in search("ana", "smelters and rates")} == {
        named: "A Deficit Ahead",
        unnamed: "Rates.pdf",
    }
    assert searchable.open_paper("ana", UUID(named)).name == "A Deficit Ahead"
    # It can be looked up by either name
    for part in ("deficit", "53C4"):
        assert [paper["name"] for paper in searchable.list_papers("ana", part)] == ["A Deficit Ahead"]


def test_only_finds_the_users_own(add_idea, run_search):
    add_idea()
    run_search()
    assert len(search("ana", "copper")) == 1
    assert search("ben", "copper") == []


def test_can_search_only_some_types(add_idea, note, save_note, run_search):
    add_idea()
    save_note(note, "Copper is short.")
    run_search()

    def types(*only):
        return {found.type for found in search("ana", "copper", list(only))}

    assert types() == types("NOTE", "WATCHLIST") == {"NOTE", "WATCHLIST"}
    assert types("NOTE") == {"NOTE"}
    assert types("CHAT") == set()


def test_a_type_is_found_behind_many_better_matches(note, save_note, add_idea, run_search, monkeypatch):
    monkeypatch.setattr("api.search.search.CANDIDATES", 1)
    add_idea()
    save_note(note, "Copper")
    run_search()
    assert [found.type for found in search("ana", "copper", ["WATCHLIST"])] == ["WATCHLIST"]


def test_a_removed_idea_is_not_found(ana, add_idea, run_search):
    idea = add_idea(counts="Mine closures")
    run_search()
    [found] = search("ana", "mines")
    assert found.text == "Copper shortage\nCopper shortage is coming\nWhat counts: Mine closures"
    ana.delete(f"/watchlist/{idea['id']}")
    assert search("ana", "mines") == []


def test_finds_notes_under_their_headings(note, save_note, run_search):
    save_note(note, "My view on rates.", ("Heading1", "Gold"), "Gold hedges inflation.", "It pays nothing.")
    run_search()
    found = {f.place: f.text for f in search("ana", "gold")}
    assert found == {
        "the start": "My view on rates.",
        "under Gold": "Gold\n\nGold hedges inflation.\n\nIt pays nothing.",
    }


def test_passages_jimmy_wrote_in_a_note_are_not_the_users_words(note, save_note, run_search):
    with psycopg.connect() as conn:
        conn.execute(
            """
            INSERT INTO note_comments (note_id, paragraph, kind, comment, passage, status, llm_model, prompt_versions)
            VALUES (%s, 'List the risks', 'REQUEST', '', E'Rates rise.\nGrowth slows.', 'ACCEPTED', 'm', '{}')
            """,
            (note,),
        )
    save_note(note, "List the risks", "Rates rise.", "Growth slows.")
    run_search()
    assert set(rows("SELECT text, written_by, about_user FROM passages")) == {
        ("List the risks", "USER", True),
        ("Rates rise.\n\nGrowth slows.", "JIMMY", False),
    }


def test_saves_until_the_run_share_it_and_unchanged_passages_keep_their_vectors(note, save_note, run_search, titan):
    save_note(note, "One.", ("Heading1", "Two"))
    save_note(note, "One.", ("Heading1", "Two"), "More.")
    assert run_search() == 1
    before = dict(rows("SELECT place, id FROM passages"))
    titan.clear()
    save_note(note, "One.", ("Heading1", "Two"), "Changed.")
    run_search()
    assert titan == ["Two\n\nChanged."]
    after = dict(rows("SELECT place, id FROM passages"))
    assert after["the start"] == before["the start"]
    assert len(after) == 2


def test_notes_wait_for_more_saves(note, save_note, run_queue):
    save_note(note, "One.")
    assert run_queue(worker.handler, "SEARCH_ITEMS") == 0


def test_an_item_that_changes_during_its_run_gets_another(note, save_note, run_search, monkeypatch):
    save_note(note, "One.")
    replace = items.replace_passages

    def change_first(*args):
        monkeypatch.setattr(items, "replace_passages", replace)
        save_note(note, "Two.")
        replace(*args)

    monkeypatch.setattr(items, "replace_passages", change_first)
    assert run_search() == 2
    assert rows("SELECT text FROM passages") == [("Two.",)]
    assert rows("SELECT status FROM items") == [("DONE",)]


def test_gives_up_after_three_tries_until_the_next_change(note, save_note, run_search):
    save_note(note, "One.")
    boto3.client("s3").put_object(Bucket="notes", Key=f"notes/ana/{note}.docx", Body=b"broken")
    assert run_search() == 3
    assert rows("SELECT status FROM items") == [("FAILED",)]
    save_note(note, "One.")
    run_search()
    assert rows("SELECT status, name FROM items") == [("DONE", "Rates")]


def test_finds_findings_and_decisions(ana, run_search):
    portfolio = ana.post("/portfolios", json={"name": "Long-term"}).json()["id"]
    trait = {"status": "NEEDS_MORE", "finding": "", "confidence": "LOW", "evidence": [], "change": None}
    style = trait | {"status": "SHOWN", "finding": "Buys cheap companies."}
    decision = {
        "title": "Moved into gold",
        "changes": [{"symbol": "GLD", "name": "Gold fund", "before_pct": 0, "after_pct": 5}],
        "summary": "A hedge.",
        "reasons": [{"kind": "NEWS", "reason": "Inflation rose.", "confidence": "MEDIUM"}],
        "sources": [],
    }
    profiles.save(
        portfolio_id=portfolio,
        user_id="ana",
        upload_id=portfolio,
        report_month="2026-02",
        months_covered=1,
        llm_model="m",
        profile={
            "summary": "You like value.",
            "traits": {name: style if name == "style" else trait for name in TRAITS},
            "holdings": [],
            "months": [{"month": "2026-02", "numbers": {}, "decisions": [decision]}],
        },
    )
    with psycopg.connect() as conn:
        items.save(conn, "ana", "PORTFOLIO", portfolio)
    worker.send_waiting()
    run_search()
    found = {f.place: f.text for f in search("ana", "gold")}
    assert found == {
        "profile, summary": "You like value.",
        "profile, style": "Style: Buys cheap companies.",
        "decisions in 2026-02": "Moved into gold\nGold fund went from 0.0% to 5.0%.\nA hedge.\n"
        "Likely reason, medium confidence: Inflation rose.",
    }
    assert {f.item_date for f in search("ana", "gold")} == {date(2026, 2, 28)}


def test_keeps_the_best_ten_and_drops_near_copies(note, save_note, run_search):
    sections = [part for n in range(30) for part in (("Heading1", f"Topic{n}"), f"unrelated{n} filler{n} words{n}")]
    copies = [
        part
        for n in range(3)
        for part in (("Heading1", f"Copper{n}"), "The copper market moves into a large deficit in the year 2027")
    ]
    save_note(note, *sections, *copies)
    run_search()
    found = search("ana", "copper deficit")
    assert len(found) == 10
    assert len([f for f in found if "deficit" in f.text]) == 1


def test_a_long_paper_is_saved_in_full(add_paper, run_search):
    add_paper(*(f"Page about subject{n}" for n in range(120)))
    run_search()
    assert rows("SELECT count(*) FROM passages") == [(120,)]


def test_split_ends_where_a_paragraph_or_sentence_does():
    paragraphs = ["A short sentence. " * 30, "Another one here. " * 30, "The last of them. " * 30]
    pieces = split("\n\n".join(paragraphs))
    assert [piece[:9] for piece in pieces] == ["A short s", "The last "]
    long = split("One more sentence of text. " * 200)
    assert all(piece.endswith(".") and len(piece) <= MAX_CHARACTERS for piece in long)
    assert "".join(split("x" * 3_000)) == "x" * 3_000
    assert split(" \n ") == []


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("Metals\n14 September 2026\nBy J. Smith", date(2026, 9, 14)),
        ("Sept. 3rd, 2026 | Metals", date(2026, 9, 3)),
        ("2026-09-14", date(2026, 9, 14)),
        ("Outlook, October 2026", date(2026, 10, 1)),
        ("Outlook for June 2027, published 1 May 2026", date(2026, 5, 1)),
        ("Mayor Smith 12, 2026", None),
        ("February 31, 2026", None),
        ("No date", None),
    ],
)
def test_find_date(text, found):
    assert find_date(text, date(2026, 12, 26)) == found
