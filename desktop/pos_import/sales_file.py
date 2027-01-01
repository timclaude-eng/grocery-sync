"""Reads one POS sales file. Knows the file format, but nothing about the server.

Expected columns: register, receipt_no, line_no, sold_at, barcode, quantity.
Any others, such as the description, are ignored.
"""

import csv
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

COLUMNS = ("register", "receipt_no", "line_no", "sold_at", "barcode", "quantity")


class UnreadableFile(Exception):
    """The file as a whole cannot be used."""


@dataclass(frozen=True)
class SaleLine:
    register: str
    receipt_no: str
    line_no: str
    sold_at: datetime
    barcode: str
    quantity: Decimal  # negative for a return

    @property
    def key(self) -> tuple[date, str, str, str]:
        """Identifies this line for good. The date is there as receipt numbers can restart."""
        return self.sold_at.date(), self.register, self.receipt_no, self.line_no


def read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Return the column names and rows, all as text."""
    try:
        # Only descriptions should contain non-English text, and they are not used.
        # So an unexpected encoding is no reason to refuse the file.
        with path.open(encoding="utf-8-sig", errors="replace", newline="") as file:
            reader = csv.DictReader(file, restkey="extra", restval="")
            columns = list(reader.fieldnames or [])
            missing = [name for name in COLUMNS if name not in columns]
            if missing:
                raise UnreadableFile(f"missing columns: {', '.join(missing)}")
            return columns, list(reader)
    except csv.Error as error:
        raise UnreadableFile(str(error)) from error


def parse_row(row: dict[str, str], zone: ZoneInfo) -> SaleLine:
    """Return the sale, or raise ValueError saying what is wrong with the row."""
    values = {name: row[name].strip() for name in COLUMNS}
    empty = [name for name in COLUMNS if not values[name]]
    if empty:
        raise ValueError(f"empty: {', '.join(empty)}")
    try:
        sold_at = datetime.fromisoformat(values["sold_at"])
    except ValueError:
        raise ValueError("sold_at is not a date and time") from None
    if sold_at.tzinfo is None:  # The POS writes the store's local time.
        sold_at = sold_at.replace(tzinfo=zone)
    if not re.fullmatch(r"-?[0-9]{1,6}(\.[0-9]{1,3})?", values["quantity"]):
        raise ValueError("quantity is not a valid number")
    quantity = Decimal(values["quantity"])
    if quantity == 0:
        raise ValueError("quantity is zero")
    return SaleLine(
        values["register"], values["receipt_no"], values["line_no"],
        sold_at, values["barcode"], quantity,
    )
