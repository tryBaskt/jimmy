import re
from hashlib import md5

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


def test_the_copy_sent_to_models_has_the_first_pages_and_no_encryption(make_pdf, monkeypatch):
    monkeypatch.setattr(pdf, "MAX_PAGES_TO_SEND", 2)
    locked = encrypt(make_pdf("One", "Two", "Three"))
    assert pdf.read_pages(locked) == ["One", "Two", "Three"]
    copy = pdf.copy_to_send(locked)
    assert b"/Encrypt" not in copy
    assert pdf.read_pages(copy) == ["One", "Two"]


def encrypt(file):
    """Encrypts a PDF from `make_pdf` the way that stops editing: it still opens without a password."""
    no_password = bytes.fromhex("28bf4e5e4e758a4164004e56fffa01082e2e00b6d0683e802f0ca9fe6453697a")
    owner, permissions, id = bytes(range(32)), -44, b"0123456789abcdef"
    key = md5(no_password + owner + permissions.to_bytes(4, "little", signed=True) + id).digest()[:5]

    def encrypt_stream(match):
        number = int(match[1]).to_bytes(3, "little") + bytes(2)
        return match[1] + match[2] + rc4(md5(key + number).digest()[:10], match[3]) + match[4]

    file = re.sub(rb"(?s)(\d+)( 0 obj\n<< /Length \d+ >>\nstream\n)(.*?)(\nendstream)", encrypt_stream, file)
    entry = b"/Encrypt << /Filter /Standard /V 1 /R 2 /P %d /O <%s> /U <%s> >> /ID [<%s> <%s>]" % (
        permissions,
        owner.hex().encode(),
        rc4(key, no_password).hex().encode(),
        id.hex().encode(),
        id.hex().encode(),
    )
    return file.replace(b"/Root 1 0 R", b"/Root 1 0 R " + entry)


def rc4(key, data):
    state, j, output = list(range(256)), 0, bytearray()
    for i in range(256):
        j = (j + state[i] + key[i % len(key)]) % 256
        state[i], state[j] = state[j], state[i]
    i = j = 0
    for byte in data:
        i = (i + 1) % 256
        j = (j + state[i]) % 256
        state[i], state[j] = state[j], state[i]
        output.append(byte ^ state[(state[i] + state[j]) % 256])
    return bytes(output)
