from __future__ import annotations

import threading


class KeyedLock:
    """Process-local lock keyed by server+mapping. Waits happen in worker threads."""

    def __init__(self) -> None:
        self._mutex = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}

    def get(self, key: str) -> threading.Lock:
        with self._mutex:
            lock = self._locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._locks[key] = lock
            return lock


remote_locks = KeyedLock()
