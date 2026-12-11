from __future__ import annotations

import asyncio
import json
import threading
from collections import defaultdict, deque
from typing import Any


class EventBroker:
    """In-process pub/sub for SSE. Single Uvicorn worker only."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self._history: dict[str, deque[tuple[int, str, dict[str, Any]]]] = defaultdict(
            lambda: deque(maxlen=500)
        )
        self._sequence: dict[str, int] = defaultdict(int)
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def publish(self, topic: str, event: str, data: dict[str, Any]) -> None:
        with self._lock:
            self._sequence[topic] += 1
            event_id = self._sequence[topic]
            self._history[topic].append((event_id, event, data))
            queues = list(self._subscribers.get(topic, set()))
        for queue in queues:
            try:
                queue.put_nowait((event_id, event, data))
            except asyncio.QueueFull:
                pass

    def publish_threadsafe(self, topic: str, event: str, data: dict[str, Any]) -> None:
        if self._loop and self._loop.is_running():
            self._loop.call_soon_threadsafe(self.publish, topic, event, data)
        else:
            self.publish(topic, event, data)

    @staticmethod
    def _format(event_id: int, event: str, data: dict[str, Any]) -> str:
        payload = json.dumps(data, ensure_ascii=False, default=str)
        return f"id: {event_id}\nevent: {event}\ndata: {payload}\n\n"

    async def stream(self, topic: str, last_event_id: int | None = None):
        queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        with self._lock:
            self._subscribers[topic].add(queue)
            history = list(self._history.get(topic, []))
        try:
            if last_event_id is None:
                replay = history[-100:]
            else:
                replay = [item for item in history if item[0] > last_event_id]
            for event_id, event, data in replay:
                yield self._format(event_id, event, data)

            while True:
                try:
                    event_id, event, data = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                else:
                    yield self._format(event_id, event, data)
        finally:
            with self._lock:
                self._subscribers[topic].discard(queue)
