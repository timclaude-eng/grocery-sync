"""The receiving screen: scan a product, enter a quantity, record it.

A delivery is saved on this computer first, so receiving works offline. Network
calls run on background threads so the window never freezes. Results come back
through a Qt signal, because only the main thread may touch widgets.
"""

import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from PySide6.QtCore import Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QAbstractItemView, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .api_client import ApiClient, CatalogueLine, Movement, NoAnswer, Product, Rejected
from .local_store import LocalStore
from .quantity import format_quantity, parse_quantity
from .sync import Syncer, SyncResult

COLORS = {"info": "#444444", "ok": "#1b6e34", "warning": "#8a5300", "error": "#b3261e"}


def deliveries(count: int) -> str:
    return "1 delivery" if count == 1 else f"{count} deliveries"


class ReceivingWindow(QWidget):
    _finished = Signal(object, object)  # callback, result

    def __init__(
        self, client: ApiClient, store: LocalStore, store_id: int, sync_every_ms: int = 10_000
    ) -> None:
        super().__init__()
        self._client = client
        self._store = store
        self._store_id = store_id
        self._syncer = Syncer(client, store, store_id)
        self._product: Product | None = None
        self._syncing = False
        self._sync_again = False
        self._last_sync: SyncResult | None = None
        self._closing = Event()
        # Two threads, so a lookup does not wait behind a slow sync.
        self._workers = ThreadPoolExecutor(max_workers=2)
        self._finished.connect(self._deliver)

        self._build()
        self._show_stock()
        self._show_status()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._start_sync)
        self._timer.start(sync_every_ms)
        self._start_sync()

    # --- Layout ---

    def _build(self) -> None:
        self.setWindowTitle(f"Receive stock - Store {self._store_id}")
        self.resize(720, 560)
        self.setStyleSheet("QWidget { font-size: 15px; } QLineEdit, QPushButton { padding: 8px; }")

        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.review_button = QPushButton("Review")
        self.barcode = QLineEdit(placeholderText="Scan or type a barcode, then press Enter")
        self.product_label = QLabel("No product selected")
        self.product_label.setTextFormat(Qt.TextFormat.PlainText)
        self.product_label.setStyleSheet("font-size: 20px; font-weight: 600;")
        self.quantity = QLineEdit()
        self.unit_label = QLabel()
        self.receive_button = QPushButton("Receive")
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)

        status_row = QHBoxLayout()
        status_row.addWidget(self.status, 1)
        status_row.addWidget(self.review_button)
        quantity_row = QHBoxLayout()
        quantity_row.addWidget(self.quantity)
        quantity_row.addWidget(self.unit_label)
        form = QFormLayout()
        form.addRow("Barcode", self.barcode)
        form.addRow("Product", self.product_label)
        form.addRow("Quantity", quantity_row)
        buttons = QHBoxLayout()
        buttons.addWidget(self.receive_button)
        buttons.addStretch()

        self.stock_table = QTableWidget(0, 4)
        self.stock_table.setHorizontalHeaderLabels(["Product", "中文名称", "Quantity", "Unit"])
        self.stock_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.stock_table.verticalHeader().hide()
        self.stock_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)

        layout = QVBoxLayout(self)
        layout.addLayout(status_row)
        layout.addLayout(form)
        layout.addLayout(buttons)
        layout.addWidget(self.message)
        layout.addWidget(QLabel("Current stock"))
        layout.addWidget(self.stock_table)

        self.barcode.returnPressed.connect(self._look_up)
        self.barcode.textEdited.connect(self._clear_product)
        self.quantity.returnPressed.connect(self._receive)
        self.receive_button.clicked.connect(self._receive)
        self.review_button.clicked.connect(self._review_rejected)
        self._update_controls()

    # --- Looking up a product ---

    def _look_up(self) -> None:
        code = self.barcode.text().strip()
        if not code:
            return
        self._clear_product()
        product = self._store.find_product(code)
        if product is not None:
            self._select(product)
            return
        # It may have been added since the last download, so ask the server.
        self._show("Looking up...", "info")
        self.barcode.setEnabled(False)
        self._submit(
            lambda: CatalogueLine(code, self._client.find_product(code)), self._looked_up
        )

    def _looked_up(self, result: CatalogueLine | Exception) -> None:
        self.barcode.setEnabled(True)
        if isinstance(result, Exception):
            text = str(result)
            if isinstance(result, NoAnswer):
                text = "This barcode is not saved on this computer, and the server did not answer"
            self._show(text, "error")
            self.barcode.setFocus()
            self.barcode.selectAll()
            return
        self._store.save_barcode(result)
        self._select(result.product)

    def _select(self, product: Product) -> None:
        self._product = product
        self.product_label.setText(f"{product.name_en}\n{product.name_zh}")
        self.unit_label.setText(product.unit_type)
        self._show("", "info")
        self._update_controls()
        self.quantity.setFocus()

    def _clear_product(self) -> None:
        """Editing the barcode drops the old product, so it cannot be received by mistake."""
        self._product = None
        self.product_label.setText("No product selected")
        self.unit_label.clear()
        self.quantity.clear()
        self._update_controls()

    # --- Receiving ---

    def _receive(self) -> None:
        if self._product is None:
            return
        try:
            quantity = parse_quantity(self.quantity.text(), self._product.unit_type)
            self._store.add_movement(
                Movement.received(self._store_id, self._product.id, quantity)
            )
        except (ValueError, sqlite3.Error) as error:
            prefix = "Not saved on this computer: " if isinstance(error, sqlite3.Error) else ""
            self._show(f"{prefix}{error}", "error")
            self.quantity.setFocus()
            self.quantity.selectAll()
            return
        unit = "x" if self._product.unit_type == "each" else f"{self._product.unit_type} of"
        self._show(f"Received {format_quantity(quantity)} {unit} {self._product.name_en}", "ok")
        self.barcode.clear()
        self._clear_product()
        self.barcode.setFocus()
        self._show_stock()
        self._show_status()
        self._start_sync()

    # --- Sync ---

    def _start_sync(self) -> None:
        if self._syncing:
            self._sync_again = True
            return
        self._syncing = True
        self._submit(lambda: self._syncer.run(self._closing.is_set), self._synced)

    def _synced(self, result: SyncResult | Exception) -> None:
        self._syncing = False
        if isinstance(result, Exception):
            result = SyncResult(online=False, error=str(result))
        self._last_sync = result
        self._show_stock()
        self._show_status()
        # Something was recorded while this sync was running.
        if self._sync_again:
            self._sync_again = False
            if result.online:
                self._start_sync()

    def _show_status(self) -> None:
        waiting = self._store.pending_count()
        rejected = len(self._store.rejected())
        self.review_button.setVisible(rejected > 0)

        if self._last_sync is None:
            text, kind = "Connecting...", "info"
        elif not self._last_sync.online:
            text, kind = f"Offline: {self._last_sync.error}. You can keep receiving.", "warning"
        elif self._last_sync.error:
            text, kind = f"Server problem: {self._last_sync.error}.", "error"
        else:
            text, kind = "Online.", "ok"
        if waiting:
            text += f" {deliveries(waiting)} saved here, waiting to send."
        elif kind == "ok" and not rejected:
            text += " Everything is sent."
        if rejected:
            text += f" {deliveries(rejected)} refused by the server."
            kind = "error"
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {COLORS[kind]}; font-weight: 600;")

    def _review_rejected(self) -> None:
        lines = [
            f"{entry.created_at.astimezone():%b %d %H:%M}  {format_quantity(entry.quantity)} x "
            f"{entry.product_name}: {entry.error}"
            for entry in self._store.rejected()
        ]
        box = QMessageBox(self)
        box.setWindowTitle("Refused deliveries")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(
            "The server refused these, so they are not counted in stock. "
            "They stay saved on this computer.\n\n" + "\n".join(lines)
        )
        send = box.addButton("Send again", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is send:
            self._store.retry_rejected()
            self._show_stock()
            self._show_status()
            self._start_sync()

    def _show_stock(self) -> None:
        stock = self._store.stock()
        self.stock_table.setRowCount(len(stock))
        for row, line in enumerate(stock):
            values = [line.name_en, line.name_zh, format_quantity(line.quantity), line.unit_type]
            for column, value in enumerate(values):
                self.stock_table.setItem(row, column, QTableWidgetItem(value))

    # --- Background work ---

    def _submit(self, work: Callable, callback: Callable) -> None:
        def job() -> None:
            try:
                result = work()
            except (Rejected, NoAnswer) as error:
                result = error
            except Exception as error:  # A bug must not leave the screen stuck.
                result = RuntimeError(f"Unexpected problem ({type(error).__name__})")
            if not self._closing.is_set():
                self._finished.emit(callback, result)

        self._workers.submit(job)

    @Slot(object, object)
    def _deliver(self, callback: Callable, result: object) -> None:
        if not self._closing.is_set():
            callback(result)

    # --- Shared ---

    def _update_controls(self) -> None:
        ready = self._product is not None
        self.quantity.setEnabled(ready)
        self.receive_button.setEnabled(ready)

    def _show(self, text: str, kind: str) -> None:
        self.message.setText(text)
        self.message.setStyleSheet(f"color: {COLORS[kind]};")

    def closeEvent(self, event) -> None:
        # Unsent deliveries are safe on disk and go out the next time the app runs.
        self._closing.set()
        self._timer.stop()
        event.accept()

    def wait_for_workers(self) -> None:
        """Call after closing, before closing the database the workers use."""
        self._workers.shutdown(wait=True, cancel_futures=True)
