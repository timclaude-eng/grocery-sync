"""The store computer's own database (SQLite). It works without a connection.

It holds a copy of the product list, the last stock received from the server,
and the outbox: movements recorded here that the server may not have yet.

An outbox entry is in one of three states:
  pending   not confirmed by the server
  sent      confirmed, but not yet included in our copy of the stock
  rejected  refused by the server; a person needs to look at it
"""

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from threading import Lock
from uuid import UUID

from .api_client import CatalogueLine, Movement, Product, StockLine

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY, name_en TEXT NOT NULL, name_zh TEXT NOT NULL, unit_type TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS barcodes (
    barcode TEXT PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES products (id)
);
-- Quantities are text because SQLite has no exact decimal type.
CREATE TABLE IF NOT EXISTS server_stock (
    product_id INTEGER PRIMARY KEY REFERENCES products (id), quantity TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox (
    position INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    store_id INTEGER NOT NULL,
    product_id INTEGER NOT NULL REFERENCES products (id),
    quantity TEXT NOT NULL,
    type TEXT NOT NULL,
    created_at TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'sent', 'rejected')),
    error TEXT
);
"""


@dataclass(frozen=True)
class RejectedEntry:
    product_name: str
    quantity: Decimal
    created_at: datetime
    error: str


class LocalStore:
    """Used by the window and the sync thread, so every method takes the lock."""

    def __init__(self, path: Path | str) -> None:
        self._lock = Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        # Wait for the disk on every save, so a power cut cannot lose a delivery.
        self._db.execute("PRAGMA synchronous = FULL")
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # --- Products ---

    def find_product(self, barcode: str) -> Product | None:
        with self._lock:
            row = self._db.execute(
                "SELECT p.id, p.name_en, p.name_zh, p.unit_type FROM products p"
                " JOIN barcodes b ON b.product_id = p.id WHERE b.barcode = ?", (barcode,),
            ).fetchone()
        return Product(*row) if row else None

    def save_catalogue(self, lines: Iterable[CatalogueLine]) -> None:
        """Replace the barcode list. Products stay, as the outbox may refer to them."""
        with self._lock, self._db:
            self._db.execute("DELETE FROM barcodes")
            for line in lines:
                self._save_barcode(line)

    def save_barcode(self, line: CatalogueLine) -> None:
        with self._lock, self._db:
            self._save_barcode(line)

    def _save_barcode(self, line: CatalogueLine) -> None:
        self._save_product(line.product)
        self._db.execute(
            "INSERT INTO barcodes VALUES (?, ?)"
            " ON CONFLICT (barcode) DO UPDATE SET product_id = excluded.product_id",
            (line.barcode, line.product.id),
        )

    def _save_product(self, product: Product) -> None:
        self._db.execute(
            "INSERT INTO products VALUES (?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET"
            " name_en = excluded.name_en, name_zh = excluded.name_zh,"
            " unit_type = excluded.unit_type",
            (product.id, product.name_en, product.name_zh, product.unit_type),
        )

    # --- Outbox ---

    def add_movement(self, movement: Movement) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO outbox (id, store_id, product_id, quantity, type, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (str(movement.id), movement.store_id, movement.product_id,
                 str(movement.quantity), movement.type, movement.created_at.isoformat()),
            )

    def next_pending(self) -> Movement | None:
        with self._lock:
            row = self._db.execute(
                "SELECT id, store_id, product_id, quantity, type, created_at FROM outbox"
                " WHERE state = 'pending' ORDER BY position LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        id_, store_id, product_id, quantity, type_, created_at = row
        return Movement(UUID(id_), store_id, product_id, Decimal(quantity), type_,
                        datetime.fromisoformat(created_at))

    def mark_sent(self, movement_id: UUID) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE outbox SET state = 'sent' WHERE id = ?", (str(movement_id),))

    def mark_rejected(self, movement_id: UUID, error: str) -> None:
        with self._lock, self._db:
            self._db.execute(
                "UPDATE outbox SET state = 'rejected', error = ? WHERE id = ?",
                (error, str(movement_id)),
            )

    def retry_rejected(self) -> None:
        with self._lock, self._db:
            self._db.execute(
                "UPDATE outbox SET state = 'pending', error = NULL WHERE state = 'rejected'"
            )

    def pending_count(self) -> int:
        with self._lock:
            return self._db.execute(
                "SELECT count(*) FROM outbox WHERE state = 'pending'"
            ).fetchone()[0]

    def rejected(self) -> list[RejectedEntry]:
        with self._lock:
            rows = self._db.execute(
                "SELECT p.name_en, o.quantity, o.created_at, o.error FROM outbox o"
                " JOIN products p ON p.id = o.product_id"
                " WHERE o.state = 'rejected' ORDER BY o.position"
            ).fetchall()
        return [RejectedEntry(name, Decimal(quantity), datetime.fromisoformat(created_at), error)
                for name, quantity, created_at, error in rows]

    # --- Stock ---

    def save_server_stock(self, lines: Iterable[StockLine]) -> None:
        """Replace our copy of the server's stock.

        Entries marked 'sent' are now included in it, so they are removed in the
        same transaction. Otherwise they would be counted twice or not at all.
        """
        with self._lock, self._db:
            self._db.execute("DELETE FROM server_stock")
            for line in lines:
                self._save_product(
                    Product(line.product_id, line.name_en, line.name_zh, line.unit_type)
                )
                self._db.execute(
                    "INSERT INTO server_stock VALUES (?, ?)", (line.product_id, str(line.quantity))
                )
            self._db.execute("DELETE FROM outbox WHERE state = 'sent'")

    def stock(self) -> list[StockLine]:
        """The server's last known stock plus what was recorded here since."""
        with self._lock:
            rows = self._db.execute(
                "SELECT p.id, p.name_en, p.name_zh, p.unit_type, q.quantity FROM products p"
                " JOIN (SELECT product_id, quantity FROM server_stock UNION ALL"
                "       SELECT product_id, quantity FROM outbox WHERE state <> 'rejected') q"
                " ON q.product_id = p.id ORDER BY p.name_en, p.id"
            ).fetchall()
        totals: dict[Product, Decimal] = {}
        for *product, quantity in rows:
            key = Product(*product)
            totals[key] = totals.get(key, Decimal(0)) + Decimal(quantity)
        return [StockLine(p.id, p.name_en, p.name_zh, p.unit_type, total)
                for p, total in totals.items()]
