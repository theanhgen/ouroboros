"""pytest plugin: write every test's outcome to $EXAM_REPORT as JSON.

Parsing pytest's text output loses ids with spaces in them; this does not.
"""

import json
import os

_outcomes = {}
_collect_errors = []


def pytest_runtest_logreport(report):
    if report.when == "call" or report.outcome != "passed":
        # A failure in setup or teardown overrides a passing call.
        if _outcomes.get(report.nodeid) != "failed":
            _outcomes[report.nodeid] = "xfailed" if hasattr(report, "wasxfail") else report.outcome


def pytest_collectreport(report):
    if report.failed:
        _collect_errors.append(report.nodeid)


def pytest_sessionfinish(session):
    path = os.environ.get("EXAM_REPORT")
    if path:
        with open(path, "w") as f:
            json.dump({"outcomes": _outcomes, "collect_errors": _collect_errors}, f)
