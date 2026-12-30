"""Start the store app: python -m store_app --store 1"""

import argparse
import os
import sys
from pathlib import Path

from PySide6.QtCore import QLockFile, Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from .api_client import ApiClient
from .local_store import LocalStore
from .receiving import ReceivingWindow

DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "grocery-sync-store"


def main() -> int:
    parser = argparse.ArgumentParser(description="Receive stock at one store.")
    parser.add_argument("--store", type=int, default=1, help="store id (default: 1)")
    parser.add_argument("--api", default="http://127.0.0.1:8000", help="address of the central API")
    args = parser.parse_args()

    app = QApplication(sys.argv[:1])
    # The message colors are chosen for a light background.
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # Two copies syncing the same file could briefly show the wrong stock.
    lock = QLockFile(str(DATA_DIR / f"store-{args.store}.lock"))
    lock.setStaleLockTime(0)  # Never expires while the app that holds it is running.
    if not lock.tryLock(100):
        QMessageBox.warning(None, "Already open", f"Store {args.store} is already open here.")
        return 1

    store = LocalStore(DATA_DIR / f"store-{args.store}.db")
    client = ApiClient(args.api)
    window = ReceivingWindow(client, store, args.store)
    window.show()
    window.barcode.setFocus()
    code = app.exec()

    window.wait_for_workers()
    client.close()
    store.close()
    lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
