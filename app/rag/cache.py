"""A small answer cache, so a repeated question skips both the search and the LLM.

It lives in this process's memory and is emptied when a sync changes the index. One API process
needs no more than this; several processes would share a Redis instead (see docs/DECISIONS.md).
"""

import time

from app import config as C


class TTLCache:
    """A dictionary whose entries stop counting after CACHE_TTL_SECONDS."""

    def __init__(self, max_items: int = 500):
        self.max_items = max_items
        self._items: dict = {}  # key -> (time stored, value), oldest first
        self.clears = 0  # how often the cache was emptied, so a slow answer can tell it is out of date

    def get(self, key):
        entry = self._items.get(key)
        if entry is None:
            return None
        stored_at, value = entry
        if time.monotonic() - stored_at > C.CACHE_TTL_SECONDS:
            del self._items[key]
            return None
        return value

    def set(self, key, value) -> None:
        if C.CACHE_TTL_SECONDS <= 0:  # 0 switches the cache off
            return
        self._items.pop(key, None)  # so a refreshed entry moves to the newest end
        if len(self._items) >= self.max_items:
            del self._items[next(iter(self._items))]  # full: the oldest entry makes room
        self._items[key] = (time.monotonic(), value)

    def clear(self) -> None:
        self._items.clear()
        self.clears += 1


answers = TTLCache()
