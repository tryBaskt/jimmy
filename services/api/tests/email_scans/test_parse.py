from email.message import EmailMessage

from api.email_scans.parse import parse


def test_reads_the_text_links_and_pdfs():
    message = EmailMessage()
    message["Subject"], message["From"] = "Morning comments", "TD Cowen <research@example.com>"
    message.set_content("Plain version https://a.test/plain")
    message.add_alternative(
        """<html><head><title>x</title><style>p {}</style></head><body>
        <p>CAVA: <a href="https://a.test/1?x=1&amp;y=2">Traffic holds up</a> (<a href="https://a.test/1?x=1&amp;y=2">PDF</a>)</p>
        <p><a href="mailto:x@a.test">Mail</a> <a href="https://a.test/2"><img alt="Full report"></a></p>
        <p><a href="https://a.test/u/9">Unsubscribe</a> <a href="https://a.test/unsubscribe">here</a></p>
        </body></html>""",
        subtype="html",
    )
    message.add_attachment(b"%PDF-1", maintype="application", subtype="pdf", filename="Copper.pdf")
    message.add_attachment(b"%PDF-2", maintype="application", subtype="octet-stream", filename="Copper.pdf")
    message.add_attachment(b"xls", maintype="application", subtype="vnd.ms-excel", filename="Model.xls")

    email = parse(message.as_bytes())
    assert (email.subject, email.sender) == ("Morning comments", "TD Cowen <research@example.com>")
    assert email.links == ["https://a.test/1?x=1&y=2", "https://a.test/2"]
    assert email.text.splitlines() == [
        "CAVA: Traffic holds up [1] (PDF [1] )",
        "Mail Full report [2]",
        "Unsubscribe here",
    ]
    assert email.pdfs == {"Copper.pdf": b"%PDF-1", "Copper (2).pdf": b"%PDF-2"}


def test_goes_into_attached_emails_and_reads_plain_text():
    inner = EmailMessage()
    inner.set_content("Read it: https://a.test/report.pdf.")
    inner.add_attachment(b"%PDF-", maintype="application", subtype="pdf", filename="In.pdf")
    outer = EmailMessage()
    outer.set_content("See below")
    outer.add_attachment(inner)
    email = parse(outer.as_bytes())
    assert (email.links, list(email.pdfs)) == (["https://a.test/report.pdf"], ["In.pdf"])


def test_survives_a_broken_email():
    raw = b"Content-Type: text/html; charset=nonsense\r\n\r\n<a href='https://a.test/1'>caf\xe9"
    assert parse(raw).links == ["https://a.test/1"]
    assert parse(b"").links == []
