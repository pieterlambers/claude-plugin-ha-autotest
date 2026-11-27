"""The `sim` fixture, speed fixes, failing on logged errors, and live status lines.

The runner's conftest.py does `from ha_autotest.fixtures import *`.
"""
import asyncio
import json
import logging
import re
from pathlib import Path

import pytest

from . import MARKER
from .sim import Sim

PROJECT = Path("project.json")


# ------------------------------------------------------------------ speed
# The Home Assistant test plugin logs everything at debug level and runs asyncio in debug mode.
@pytest.fixture(autouse=True)
def quiet_logging():
    logging.disable(logging.INFO)
    yield
    logging.disable(logging.NOTSET)


@pytest.fixture(autouse=True)
async def enable_event_loop_debug():
    """Replaces the plugin fixture of the same name."""
    asyncio.get_running_loop().set_debug(False)


@pytest.fixture
def expected_lingering_timers():
    return True  # automations keep time triggers until Home Assistant stops


@pytest.fixture
def expected_lingering_tasks():
    return True


# ------------------------------------------------------------------ logged errors
class _Collect(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.found = []

    def emit(self, record):
        message = record.getMessage()
        template = "template" in record.name or message.startswith("Template")
        if record.levelno >= logging.ERROR or template:
            self.found.append(f"{record.levelname} {record.name}: {message}")


@pytest.fixture
def project():
    return json.loads(PROJECT.read_text()) if PROJECT.exists() else {}


@pytest.fixture
async def sim(hass, freezer, tmp_path, enable_custom_integrations, project, record_property):
    logs = _Collect()
    logging.getLogger().addHandler(logs)
    simulation = Sim(hass, freezer, tmp_path, project)
    try:
        yield simulation
    finally:
        logging.getLogger().removeHandler(logs)
        record_property("ha_autotest", simulation.summary())
    unexpected = [line for line in logs.found
                  if not any(re.search(pattern, line) for pattern in simulation.allowed_logs)]
    if unexpected:
        pytest.fail(f"{len(unexpected)} logged error(s) or template warning(s): " + " | ".join(unexpected[:3]),
                    pytrace=False)


# ------------------------------------------------------------------ live status
_config = None


def pytest_configure(config):
    global _config
    _config = config


def _worker():
    return hasattr(_config, "workerinput")


def _emit(**row):
    reporter = _config.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None:
        reporter._tw.write("\n" + MARKER + json.dumps(row, default=str) + "\n")
        reporter._tw.flush()


def pytest_collection_finish(session):
    if not _worker() and session.items:
        _emit(type="collected", tests=[item.nodeid for item in session.items])


@pytest.hookimpl(optionalhook=True)
def pytest_xdist_node_collection_finished(node, ids):
    if not getattr(_config, "ha_autotest_collected", False):  # every worker reports the same list
        _config.ha_autotest_collected = True
        _emit(type="collected", tests=list(ids))


def pytest_runtest_logstart(nodeid, location):
    if not _worker():
        _emit(type="test", id=nodeid, state="running")


_durations = {}
_failures = {}


def _message(report):
    if hasattr(report, "wasxfail"):
        return report.wasxfail.removeprefix("reason: ")
    if isinstance(report.longrepr, tuple):  # a skip
        return report.longrepr[2]
    crash = getattr(report.longrepr, "reprcrash", None)
    text = crash.message if crash else str(report.longrepr or "")
    return " ".join(text.split())[:400]


def pytest_runtest_logreport(report):
    if _worker():
        return
    _durations[report.nodeid] = _durations.get(report.nodeid, 0) + report.duration
    seconds = round(_durations[report.nodeid], 2)
    if report.when == "call" or (report.when == "setup" and not report.passed):
        if hasattr(report, "wasxfail"):
            state = "xfail" if report.skipped else "xpass"
        else:
            state = "passed" if report.passed else "skipped" if report.skipped else "failed"
        if state == "failed":
            _failures[report.nodeid] = _message(report)
        _emit(type="test", id=report.nodeid, state=state, seconds=seconds,
              message="" if state == "passed" else _message(report))
    elif report.when == "teardown":
        if report.failed:
            message = " | ".join(filter(None, [_failures.get(report.nodeid), _message(report)]))
            _emit(type="test", id=report.nodeid, state="failed", seconds=seconds, message=message)
        for name, value in report.user_properties:
            if name == "ha_autotest":
                _emit(type="sim", id=report.nodeid, **value)
