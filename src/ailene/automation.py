from datetime import datetime, timezone
from threading import Condition


class AutomationController:
    """Paper-only gate. Stop closes admission and waits for in-flight simulations to drain."""

    def __init__(self) -> None:
        self._condition = Condition()
        self._running = False
        self._stopping = False
        self._in_flight = 0
        self._started_at: datetime | None = None
        self._stopped_at: datetime | None = None
        self._processed = 0

    def start(self) -> dict:
        with self._condition:
            if self._stopping or self._in_flight:
                raise RuntimeError("cannot start while Stop is draining in-flight work")
            self._running = True
            self._started_at = datetime.now(timezone.utc)
            return self.status()

    def stop(self) -> dict:
        with self._condition:
            self._running = False
            self._stopping = True
            while self._in_flight:
                self._condition.wait()
            self._stopping = False
            self._stopped_at = datetime.now(timezone.utc)
            self._condition.notify_all()
            return self.status()

    def status(self) -> dict:
        with self._condition:
            return {
                "running": self._running,
                "stopping": self._stopping,
                "in_flight": self._in_flight,
                "mode": "paper",
                "live_trading_enabled": False,
                "started_at": self._started_at,
                "stopped_at": self._stopped_at,
                "processed_opportunities": self._processed,
            }

    def begin_execution(self) -> None:
        with self._condition:
            if not self._running or self._stopping:
                raise RuntimeError("arbitrage executor is stopped")
            self._in_flight += 1

    def end_execution(self) -> None:
        with self._condition:
            if self._in_flight <= 0:
                raise RuntimeError("execution accounting underflow")
            self._in_flight -= 1
            if self._in_flight == 0:
                self._condition.notify_all()

    def require_running(self) -> None:
        with self._condition:
            if not self._running or self._stopping:
                raise RuntimeError("arbitrage executor is stopped")

    def record_processed(self) -> None:
        with self._condition:
            self._processed += 1
