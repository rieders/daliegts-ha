"""v0.38.18: Ereignisprotokoll für WLED und Steckdose – die letzten 50 Einträge im Speicher (beginnt nach einem Neustart neu)
und zusätzlich im Programm-Log."""
from __future__ import annotations

import logging
import time
from collections import deque

log = logging.getLogger("lagerwerk.wled")
MAX = 50


class EventLog:
    def __init__(self, size: int = MAX):
        self._items: deque[dict] = deque(maxlen=size)

    def add(self, text: str, reason: str = "", ctrl: str = "", error: bool = False) -> None:
        self._items.append({"at": time.time(), "text": text, "reason": reason, "ctrl": ctrl, "error": error})
        log.info("WLED-Ereignis: %s%s%s", f"{ctrl}: " if ctrl else "", text, f" ({reason})" if reason else "")

    def list(self) -> list[dict]:
        """Neueste zuerst."""
        return list(reversed(self._items))

    def clear(self) -> None:
        self._items.clear()


events = EventLog()
