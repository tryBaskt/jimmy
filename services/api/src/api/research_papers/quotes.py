"""The quotes that models give as evidence, checked against the paper."""

import re
import unicodedata

from pydantic import BaseModel

MAX_QUOTES = 3


class Quote(BaseModel):
    quote: str
    page: int


def keep_real(quotes: list[Quote], pages: list[str]) -> list[Quote]:
    """Models sometimes make up a quote or give the wrong page. Keep only what's in the paper, with its real page."""
    pages_letters = [letters(page) for page in pages]
    real = []
    for quote in quotes[:MAX_QUOTES]:
        wanted = letters(quote.quote)
        found = [number for number, page in enumerate(pages_letters, 1) if wanted and wanted in page]
        if found:
            page = quote.page if quote.page in found else found[0]
            real.append(Quote(quote=" ".join(quote.quote.split()), page=page))
    return real


def letters(text: str) -> str:
    """Only letters and numbers, because a PDF's text has its own line breaks, hyphens, quotation marks, and joined
    letters such as \ufb01, which NFKC splits."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text)).lower()
