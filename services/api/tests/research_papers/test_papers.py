import json
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import boto3
import psycopg
import pytest
from botocore.exceptions import ReadTimeoutError

from api import uploads
from api.research_papers import storage


def files():
    return [file["Key"] for file in boto3.client("s3").list_objects_v2(Bucket="papers").get("Contents", [])]


def count():
    with psycopg.connect() as conn:
        return conn.execute("SELECT count(*) FROM research_papers").fetchone()[0]


def test_the_upload_link_only_takes_one_pdf_of_a_limited_size(client, monkeypatch):
    asked = {}
    real = uploads.s3

    def s3():
        client = real()
        sign = client.generate_presigned_post
        client.generate_presigned_post = lambda *args, **options: asked.update(options) or sign(*args, **options)
        return client

    monkeypatch.setattr(uploads, "s3", s3)
    link = client.post("/research-papers/upload-link").json()
    assert link["fields"]["key"] == f"temporary/ana/{link['upload_id']}.pdf"
    assert link["url"].startswith("https://papers.s3.")
    assert asked["Conditions"] == [{"Content-Type": "application/pdf"}, ["content-length-range", 1, 25 * 1024 * 1024]]
    assert asked["ExpiresIn"] == 600


def test_adds_a_research_paper(ana, add_paper, kimi):
    added = add_paper("Copper outlook", "Deficit in 2027", name="Copper 2027.pdf")
    assert added.status_code == 201
    paper = added.json()
    assert (paper["file_name"], paper["matches"]) == ("Copper 2027.pdf", [])
    assert paper["checks"] == {"pending": 0, "done": 0, "failed": 0}
    assert ana.get("/research-papers").json() == [paper]

    asked = json.loads(kimi.calls[-1]["messages"][0]["content"][0]["text"])
    assert asked == {"file_name": "Copper 2027.pdf", "pages": 2, "text": "Copper outlook\n\nDeficit in 2027"}
    text, pdf = sorted(files())
    assert (text.startswith("papers/ana/"), pdf) == (True, text.removesuffix(".json") + ".pdf")
    assert storage.read_pages(pdf) == ["Copper outlook", "Deficit in 2027"]


def test_saves_the_name_kimi_finds_in_the_paper(ana, add_paper):
    answer = {"is_research": True, "reason": "", "research_paper_name": " Copper:\nA Deficit Ahead "}
    paper = add_paper("One", name="53c4a9b9-8c96.pdf", answer=answer).json()
    assert (paper["research_paper_name"], paper["file_name"]) == ("Copper: A Deficit Ahead", "53c4a9b9-8c96.pdf")
    assert ana.get("/research-papers").json() == [paper]
    assert add_paper("Two", answer=answer | {"research_paper_name": " "}).json()["research_paper_name"] is None


def test_an_uploaded_paper_links_to_its_download(ana, add_paper):
    paper = add_paper(name="Köpfer, 2027.pdf").json()
    source = ana.get(f"/research-papers/{paper['id']}/source").json()
    url = urlsplit(source["url"])
    assert (source["type"], url.path.removeprefix("/")) == ("UPLOAD", next(f for f in files() if f.endswith(".pdf")))
    query = parse_qs(url.query)
    assert query["response-content-disposition"] == ["attachment; filename*=UTF-8''K%C3%B6pfer%2C%202027.pdf"]
    view = urlsplit(source["pdf_url"])
    assert (view.path, "response-content-disposition" in parse_qs(view.query)) == (url.path, False)
    assert ana.get(f"/research-papers/{paper['id']}/source", headers={"x-user-id": "ben"}).status_code == 404


def test_a_refused_paper_leaves_nothing_behind_and_says_why(ana, add_paper):
    refused = add_paper(
        "Invoice 12", answer={"is_research": False, "reason": "This is an invoice.", "research_paper_name": ""}
    )
    assert (refused.status_code, refused.json()["detail"]) == (400, "This is an invoice.")
    assert (count(), files(), ana.get("/research-papers").json()) == (0, [], [])


def test_unreadable_files_are_refused_without_asking_kimi(add_paper, kimi):
    refused = add_paper(file=b"not a pdf")
    assert (refused.status_code, refused.json()["detail"]) == (400, "The file is damaged, or isn't a PDF.")
    assert (count(), files(), kimi.calls) == (0, [], [])


@pytest.mark.parametrize("answer", [ReadTimeoutError(endpoint_url="bedrock"), "not json"])
def test_nothing_is_saved_when_kimi_cannot_check(add_paper, answer):
    assert add_paper(answer=answer).status_code == 502
    assert (count(), files()) == (0, [])


def test_the_same_file_is_only_added_once_per_user(add_paper, kimi):
    assert add_paper("Same").status_code == 201
    asked = len(kimi.calls)
    assert add_paper("Same", name="Other name.pdf").status_code == 409
    assert len(kimi.calls) == asked
    assert add_paper("Same", user="ben").status_code == 201
    assert (count(), len(files())) == (2, 4)


def test_the_same_file_added_twice_at_once_is_still_only_saved_once(add_paper, monkeypatch):
    assert add_paper("Same").status_code == 201
    from api.research_papers import intake

    refuse, asked = intake._refuse_copy, []

    def look_new(*args, **hashes):
        """Hides the first paper from the early checks, as if both requests ran them at the same moment."""
        asked.append(hashes)
        if len(asked) > 2:
            refuse(*args, **hashes)

    monkeypatch.setattr(intake, "_refuse_copy", look_new)
    assert add_paper("Same").status_code == 409
    assert (count(), len(files())) == (1, 2)


def test_nobody_can_add_or_see_another_users_paper(ana, add_paper):
    paper = add_paper().json()
    ben = {"x-user-id": "ben"}
    assert ana.get("/research-papers", headers=ben).json() == []
    assert ana.get(f"/research-papers/{paper['id']}/checks", headers=ben).status_code == 404

    upload_id = ana.post("/research-papers/upload-link").json()["upload_id"]
    boto3.client("s3").put_object(Bucket="papers", Key=f"temporary/ana/{upload_id}.pdf", Body=b"x")
    body = {"upload_id": upload_id, "file_name": "a.pdf"}
    assert ana.post("/research-papers", json=body, headers=ben).status_code == 404


def test_needs_an_upload_and_a_name(client):
    assert client.post("/research-papers", json={"upload_id": str(uuid4()), "file_name": "a.pdf"}).status_code == 404
    for name in ("", "  ", "a\0b.pdf", "x" * 256):
        assert client.post("/research-papers", json={"upload_id": str(uuid4()), "file_name": name}).status_code == 422


def test_newest_first(ana, add_paper):
    add_paper("One", name="One.pdf")
    add_paper("Two", name="Two.pdf")
    assert [paper["file_name"] for paper in ana.get("/research-papers").json()] == ["Two.pdf", "One.pdf"]
