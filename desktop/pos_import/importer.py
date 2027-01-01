"""Sends POS sales files to the central API as stock movements.

Folders:
  inbox     the POS saves its files here
  done      files that were fully processed
  problems  rows that could not be imported, with the reason

A file stays in the inbox until every row has been answered. If the connection
drops halfway, the whole file is sent again later. Each row always gets the same
movement id, so the server ignores the rows it already has.
"""

import csv
import time
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from store_app.api_client import ApiClient, Movement, Rejected

from .sales_file import SaleLine, UnreadableFile, parse_row, read_rows

# Never change this: it would give rows that were already imported new ids.
POS_NAMESPACE = UUID("5f0c2c1e-6d0b-4b52-9b0a-3f3c0f6c8a11")


@dataclass
class FileResult:
    name: str
    imported: int = 0
    returns: int = 0
    problems: list[str] = field(default_factory=list)


def movement_id(store_id: int, sale: SaleLine) -> UUID:
    return uuid5(POS_NAMESPACE, "/".join(str(part) for part in (store_id, *sale.key)))


class PosImporter:
    def __init__(
        self, client: ApiClient, store_id: int, folder: Path, zone: ZoneInfo,
        settle_seconds: float = 5,
    ) -> None:
        self._client = client
        self._store_id = store_id
        self._zone = zone
        self._settle_seconds = settle_seconds
        self.inbox, self.done, self.problems = (
            folder / name for name in ("inbox", "done", "problems")
        )
        for path in (self.inbox, self.done, self.problems):
            path.mkdir(parents=True, exist_ok=True)

    def run(self) -> list[FileResult]:
        """Import every waiting file. Raises NoAnswer if the server is unreachable."""
        files = [path for path in sorted(self.inbox.glob("*.csv")) if self._is_settled(path)]
        if not files:
            return []
        # Checked first, as a wrong store number would turn every row into a problem.
        if self._store_id not in self._client.get_store_ids():
            raise Rejected(f"Store {self._store_id} does not exist")
        products = {line.barcode: line.product.id for line in self._client.get_catalogue()}
        return [self._import_file(path, products) for path in files]

    def _is_settled(self, path: Path) -> bool:
        """Skip a file that changed moments ago: the POS may still be writing it."""
        return time.time() - path.stat().st_mtime >= self._settle_seconds

    def _import_file(self, path: Path, products: dict[str, int]) -> FileResult:
        result = FileResult(path.name)
        try:
            columns, rows = read_rows(path)
        except UnreadableFile as error:
            result.problems.append(str(error))
            path.rename(unused_path(self.problems, path.name))
            return result

        bad_rows = []
        for number, row in enumerate(rows, start=2):  # Row 1 is the header.
            try:
                sale = parse_row(row, self._zone)
                if sale.quantity < 0:
                    # Returned groceries often cannot be sold again, so a person
                    # decides whether they go back into stock.
                    result.returns += 1
                    continue
                if sale.barcode not in products:
                    raise ValueError(f"unknown barcode {sale.barcode}")
                self._client.send_movement(Movement(
                    id=movement_id(self._store_id, sale),
                    store_id=self._store_id,
                    product_id=products[sale.barcode],
                    quantity=-sale.quantity,
                    type="sold",
                    created_at=sale.sold_at,
                ))
                result.imported += 1
            except (ValueError, Rejected) as error:
                result.problems.append(f"row {number}: {error}")
                bad_rows.append(row | {"error": str(error)})

        if bad_rows:
            self._write_problems(path.name, columns, bad_rows)
        path.rename(unused_path(self.done, path.name))
        return result

    def _write_problems(self, name: str, columns: list[str], rows: list[dict]) -> None:
        """Same columns plus the reason, so a corrected file can go back in the inbox."""
        fields = [*(c for c in columns if c != "error"), "error"]
        # With the BOM (utf-8-sig), Excel shows Chinese text correctly.
        with unused_path(self.problems, name).open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)


def unused_path(folder: Path, name: str) -> Path:
    """Never overwrite an earlier file with the same name."""
    path = folder / name
    count = 2
    while path.exists():
        path = folder / f"{Path(name).stem} ({count}){Path(name).suffix}"
        count += 1
    return path
