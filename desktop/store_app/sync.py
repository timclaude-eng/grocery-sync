"""Sends the outbox to the server and refreshes the local copies.

Contains no user interface code. Only one sync may run at a time.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass

from .api_client import ApiClient, NoAnswer, Rejected
from .local_store import LocalStore

CATALOGUE_REFRESH_SECONDS = 600


@dataclass(frozen=True)
class SyncResult:
    online: bool
    error: str = ""


class Syncer:
    def __init__(self, client: ApiClient, store: LocalStore, store_id: int) -> None:
        self._client = client
        self._store = store
        self._store_id = store_id
        self._catalogue_due = 0.0

    def run(self, should_stop: Callable[[], bool] = lambda: False) -> SyncResult:
        try:
            # Oldest first. Without an answer we stop here and keep the entry:
            # its id lets the server ignore it if it was in fact saved.
            while (movement := self._store.next_pending()) is not None:
                if should_stop():
                    return SyncResult(online=True)
                try:
                    self._client.send_movement(movement)
                except Rejected as error:
                    # Set it aside so that one bad entry does not block the rest.
                    self._store.mark_rejected(movement.id, str(error))
                else:
                    self._store.mark_sent(movement.id)

            if time.monotonic() >= self._catalogue_due:
                self._store.save_catalogue(self._client.get_catalogue())
                self._catalogue_due = time.monotonic() + CATALOGUE_REFRESH_SECONDS

            # Asked for only after every send was answered. If an unanswered entry
            # had been saved, this stock would include it and we would add it again.
            self._store.save_server_stock(self._client.get_stock(self._store_id))
        except NoAnswer as error:
            return SyncResult(online=False, error=str(error))
        except Rejected as error:
            return SyncResult(online=True, error=str(error))
        return SyncResult(online=True)
