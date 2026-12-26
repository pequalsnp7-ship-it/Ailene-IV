from threading import Event, Thread
from time import monotonic, sleep

import pytest

from ailene.automation import AutomationController


def test_executor_starts_and_stops_fail_closed():
    controller = AutomationController()
    assert controller.status()["running"] is False

    with pytest.raises(RuntimeError):
        controller.begin_execution()

    started = controller.start()
    assert started["running"] is True
    assert started["mode"] == "paper"
    assert started["live_trading_enabled"] is False
    controller.begin_execution()
    assert controller.status()["in_flight"] == 1
    controller.end_execution()

    stopped = controller.stop()
    assert stopped["running"] is False
    assert stopped["in_flight"] == 0
    with pytest.raises(RuntimeError):
        controller.begin_execution()


def test_stop_waits_for_in_flight_work_and_closes_new_admission():
    controller = AutomationController()
    controller.start()
    controller.begin_execution()
    stop_returned = Event()

    def stop():
        controller.stop()
        stop_returned.set()

    worker = Thread(target=stop)
    worker.start()
    deadline = monotonic() + 2
    while not controller.status()["stopping"] and monotonic() < deadline:
        sleep(0.005)

    assert controller.status()["stopping"] is True
    assert not stop_returned.is_set()
    with pytest.raises(RuntimeError):
        controller.begin_execution()

    controller.end_execution()
    worker.join(timeout=2)
    assert stop_returned.is_set()
    assert controller.status()["in_flight"] == 0
    assert controller.status()["running"] is False


def test_start_rejected_while_stop_is_draining():
    controller = AutomationController()
    controller.start()
    controller.begin_execution()
    worker = Thread(target=controller.stop)
    worker.start()
    deadline = monotonic() + 2
    while not controller.status()["stopping"] and monotonic() < deadline:
        sleep(0.005)
    with pytest.raises(RuntimeError):
        controller.start()
    controller.end_execution()
    worker.join(timeout=2)


def test_processed_counter():
    controller = AutomationController()
    controller.record_processed()
    assert controller.status()["processed_opportunities"] == 1
