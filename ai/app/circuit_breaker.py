from enum import Enum
import time
from collections import deque


class CircuitState(Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:

    def __init__(
        self,
        failure_threshold: int = 5,
        failure_window: int = 30,
        cooldown: int = 20,
    ):
        self.failure_threshold = failure_threshold
        self.failure_window = failure_window
        self.cooldown = cooldown

        self.state = CircuitState.CLOSED
        self.failures: deque[float] = deque()
        self.opened_at: float | None = None

    def _prune_failures(self):
        now = time.monotonic()

        while self.failures:
            oldest_failure = self.failures[0]

            if now - oldest_failure >= self.failure_window:
                self.failures.popleft()
            else:
                break

    def record_failure(self):
        now = time.monotonic()

        if self.state == CircuitState.HALF_OPEN:
            self.state = CircuitState.OPEN
            self.opened_at = now
            self.failures.clear()
            return

        if self.state == CircuitState.OPEN:
            return

        self.failures.append(now)
        self._prune_failures()

        if len(self.failures) >= self.failure_threshold:
            self.state = CircuitState.OPEN
            self.opened_at = now

    def allow_request(self) -> bool:
        if self.state == CircuitState.CLOSED:
            return True

        if self.state == CircuitState.OPEN:
            now = time.monotonic()

            if now - self.opened_at >= self.cooldown:
                self.state = CircuitState.HALF_OPEN
                return True

            return False

        if self.state == CircuitState.HALF_OPEN:
            return False

        return False

    def record_success(self):
        self.failures.clear()
        self.state = CircuitState.CLOSED
        self.opened_at = None