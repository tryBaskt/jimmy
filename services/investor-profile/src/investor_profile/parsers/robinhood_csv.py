"""Robinhood account activity export (CSV)."""

import csv
import io
from datetime import date, datetime

from ..classify import classify
from ..models import ParsedDocument, Transaction
from .base import redact, register

HEADER = ["Activity Date", "Process Date", "Settle Date", "Instrument", "Description", "Trans Code"]


def _money(text: str) -> float | None:
    text = (text or "").strip().replace("$", "").replace(",", "")
    if not text:
        return None
    negative = text.startswith("(") and text.endswith(")")
    value = float(text.strip("()"))
    return -value if negative else value


def _number(text: str) -> float | None:
    text = (text or "").strip().rstrip("S").replace(",", "")  # Robinhood marks some share counts with "S"
    try:
        return float(text) if text else None
    except ValueError:
        return None


def _day(text: str) -> date | None:
    try:
        return datetime.strptime(text.strip(), "%m/%d/%Y").date()
    except ValueError:
        return None


@register
class RobinhoodCsvParser:
    name = "robinhood_csv"

    def can_parse(self, filename: str, data: bytes) -> bool:
        if not filename.lower().endswith(".csv"):
            return False
        lines = data[:500].decode("utf-8-sig", errors="ignore").splitlines()
        return bool(lines) and all(column in lines[0] for column in HEADER)

    def parse(self, filename: str, data: bytes, document_id: str) -> ParsedDocument:
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
        transactions: list[Transaction] = []
        for row in reader:
            day = _day(row.get("Activity Date") or "")
            code = (row.get("Trans Code") or "").strip()
            if not day or not code:  # blank and footer rows
                continue
            amount = _money(row.get("Amount") or "") or 0.0
            transactions.append(
                Transaction(
                    document_id=document_id,
                    day=day,
                    settle_day=_day(row.get("Settle Date") or ""),
                    symbol=(row.get("Instrument") or "").strip().upper() or None,
                    description=redact(" ".join((row.get("Description") or "").split()))[:300],
                    code=code,
                    kind=classify(code, amount),
                    quantity=_number(row.get("Quantity") or ""),
                    price=_money(row.get("Price") or ""),
                    amount=amount,
                )
            )
        return ParsedDocument(parser=self.name, transactions=transactions)
