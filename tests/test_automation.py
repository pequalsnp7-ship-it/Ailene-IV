from ailene.automation import AutomationController


def test_executor_starts_and_stops_fail_closed():
    controller = AutomationController()
    assert controller.status()["running"] is False

    try:
        controller.require_running()
        assert False, "stopped executor must reject work"
    except RuntimeError:
        pass

    started = controller.start()
    assert started["running"] is True
    assert started["mode"] == "paper"
    assert started["live_trading_enabled"] is False
    controller.require_running()

    stopped = controller.stop()
    assert stopped["running"] is False
    try:
        controller.require_running()
        assert False, "stopped executor must reject work"
    except RuntimeError:
        pass


def test_processed_counter():
    controller = AutomationController()
    controller.record_processed()
    assert controller.status()["processed_opportunities"] == 1
