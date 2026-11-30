"""Document parsers: one per broker/format. Each turns a file into the standard Transaction format."""

from .base import Parser, parse_document, registered_parsers

__all__ = ["Parser", "parse_document", "registered_parsers"]
