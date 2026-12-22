"""Gets the text out of a PDF, and makes the copy that models read."""

import io
from threading import Lock

import pypdfium2

# About 130 full pages, or 100,000 tokens. Keeps a very long paper within what every model can read, and its cost down.
MAX_CHARACTERS = 400_000
# The most that Claude models with a smaller context window accept
MAX_PAGES_TO_SEND = 100

# The PDF library can only do one thing at a time
_lock = Lock()


class Unreadable(Exception):
    """We can't get text out of this file. The message is the reason, written for the user."""


def read_pages(file: bytes) -> list[str]:
    """The text of each page, up to MAX_CHARACTERS in all."""
    pages, length = [], 0
    with _lock:
        try:
            with pypdfium2.PdfDocument(file) as document:
                for number in range(len(document)):
                    page = document[number]
                    text_page = page.get_textpage()
                    # Postgres can't store the null character
                    text = text_page.get_text_bounded().replace("\0", "").strip()
                    text_page.close()
                    page.close()
                    pages.append(text[: MAX_CHARACTERS - length])
                    length += len(text)
                    if length >= MAX_CHARACTERS:
                        break
        except pypdfium2.PdfiumError as error:
            if "password" in str(error).lower():
                raise Unreadable("It's locked with a password.") from error
            raise Unreadable("The file is damaged, or isn't a PDF.") from error
    if not any(pages):
        raise Unreadable("It has no text we can read, which usually means it's a scan.")
    return pages


def copy_to_send(file: bytes) -> bytes:
    """The first MAX_PAGES_TO_SEND pages, without encryption: providers refuse encrypted files, and research is often
    encrypted to stop editing, even when it opens without a password."""
    with _lock, pypdfium2.PdfDocument(file) as document, pypdfium2.PdfDocument.new() as copy:
        copy.import_pages(document, list(range(min(len(document), MAX_PAGES_TO_SEND))))
        output = io.BytesIO()
        copy.save(output)
        return output.getvalue()
