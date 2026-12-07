"""
One module per (documents.classification, documents.type), named "<classification>_<type>.py".
Each module exposes `graph`: a compiled LangGraph that takes {"conn", "document_id"} and processes that document.
"""

import importlib
import importlib.util
from types import ModuleType


def get_processor(classification: str, document_type: str) -> ModuleType | None:
    """The processor module for this classification and type, or None if there isn't one."""
    name = f"{__name__}.{classification}_{document_type}"
    if importlib.util.find_spec(name) is None:
        return None
    return importlib.import_module(name)
