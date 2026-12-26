from threading import RLock
from datetime import datetime, timezone


class AutomationController:
    """Thread-safe paper-execution arm/disarm switch; it never submits live transactions."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._running = False
        self._started_at: datetime | None = None
        self._stopped_at: datetime | None = None
        self._processed = 0

    def start(self) -> dict:
        with self._lock:
            self._running = True
            self._started_at = datetime.now(timezone.utc)
            return self.status()

    def stop(self) -> dict:
        with self._lock:
            self._running = False
            self._stopped_at = datetime.now(timezone.utc)
            return self.status()

    def status(self) -> dict:
        with self._lock:
            return {
                "running": self._running,
                "mode": "paper",
                "live_trading_enabled": False,
                "started_at": self._started_at,
                "stopped_at": self._stopped_at,
                "processed_opportunities": self._processed,
            }

    def require_running(self) -> None:
        with self._lock:
            if not self._running:
                raise RuntimeError("arbitrage executor is stopped")

    def record_processed(self) -> None:
        with self._lock:
            self._processed += 1
