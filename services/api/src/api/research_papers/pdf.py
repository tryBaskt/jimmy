"""Gets the text out of a PDF."""

from threading import Lock

import pypdfium2

# About 130 full pages, or 100,000 tokens. Keeps a very long paper within what every model can read, and its cost down.
MAX_CHARACTERS = 400_000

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
