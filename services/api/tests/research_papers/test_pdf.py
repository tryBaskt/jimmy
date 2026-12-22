import pytest

from api.research_papers import pdf


def test_reads_each_page(make_pdf):
    assert [page.split() for page in pdf.read_pages(make_pdf("First page", "", "Third\nTwo lines"))] == [
        ["First", "page"],
        [],
        ["Third", "Two", "lines"],
    ]


def test_stops_after_the_longest_text_a_model_should_get(make_pdf, monkeypatch):
    monkeypatch.setattr(pdf, "MAX_CHARACTERS", 15)
    assert pdf.read_pages(make_pdf("0123456789", "0123456789", "Never read")) == ["0123456789", "01234"]


def test_refuses_files_without_readable_text(make_pdf):
    with pytest.raises(pdf.Unreadable, match="scan"):
        pdf.read_pages(make_pdf("", ""))
    for bad in (b"not a pdf", b"%PDF-1.4 cut off"):
        with pytest.raises(pdf.Unreadable, match="damaged"):
            pdf.read_pages(bad)
