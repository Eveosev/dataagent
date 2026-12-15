"""Per-session admission of streaming model callbacks, independent of transport."""

from threading import Lock


class DuplexGate:
    """Each generation owns one response. A stopped generation cannot be reopened."""

    def __init__(self):
        self._lock = Lock()
        self._generation = -1
        self._response: str | None = None
        self._last: dict[str, int] = {}

    def begin(self, generation: int, response_id: str) -> bool:
        with self._lock:
            if type(generation) is not int or generation <= self._generation:
                return False
            if not isinstance(response_id, str) or not response_id:
                return False
            self._generation = generation
            self._response = response_id
            self._last.clear()
            return True

    def stop(self, generation: int) -> bool:
        with self._lock:
            if type(generation) is not int or generation != self._generation or not self._response:
                return False
            self._response = None
            return True

    def accept(self, generation: int, response_id: str, kind: str, chunk_seq: int) -> bool:
        """Deduplicate each stream independently. Even an accepted ack never calls stop."""
        with self._lock:
            if type(generation) is not int or generation != self._generation:
                return False
            if not self._response or self._response != response_id:
                return False
            if not isinstance(kind, str) or not kind:
                return False
            if type(chunk_seq) is not int or chunk_seq <= self._last.get(kind, -1):
                return False
            self._last[kind] = chunk_seq
            return True
