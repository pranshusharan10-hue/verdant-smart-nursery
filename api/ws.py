"""Thread-safe bounded WebSocket broadcast hub."""
import asyncio
from dataclasses import dataclass
import threading

from fastapi import WebSocket


@dataclass
class _Client:
    websocket: WebSocket
    queue: asyncio.Queue[dict[str, object] | None]
    zone: str | None
    closing: bool = False


class WsHub:
    def __init__(self, client_queue_size: int = 256) -> None:
        self._client_queue_size = client_queue_size
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._clients: list[_Client] = []

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        with self._lock:
            self._loop = loop

    def register(self, websocket: WebSocket, zone: str | None = None) -> _Client:
        client = _Client(
            websocket=websocket,
            queue=asyncio.Queue(maxsize=self._client_queue_size),
            zone=zone,
        )
        with self._lock:
            self._clients.append(client)
        return client

    def unregister(self, client: _Client) -> None:
        with self._lock:
            if client in self._clients:
                self._clients.remove(client)

    def client_count(self) -> int:
        with self._lock:
            return len(self._clients)

    def publish(self, message: dict[str, object], zone: str | None = None) -> None:
        with self._lock:
            loop = self._loop
            targets = [c for c in self._clients if c.zone is None or zone is None or c.zone == zone]
        if loop is None or loop.is_closed() or not targets:
            return
        for client in targets:
            loop.call_soon_threadsafe(self._enqueue, client, message)

    @staticmethod
    def _enqueue(client: _Client, message: dict[str, object]) -> None:
        if client.closing:
            return
        try:
            client.queue.put_nowait(message)
        except asyncio.QueueFull:
            client.closing = True
            # Slow consumer sentinel: sender closes socket with 1013.
            while not client.queue.empty():
                try:
                    client.queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
            try:
                client.queue.put_nowait(None)
            except asyncio.QueueFull:
                pass
