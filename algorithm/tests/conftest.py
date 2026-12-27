"""Only declared archive prerequisites may skip a historical acceptance test."""
import json
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ARCHIVES = json.loads((HERE / "history_inputs.json").read_text(encoding="utf8"))
REGRESSION = {
    "test_two_level_real_regression.py",
    "test_h3_chain_engineering_repair.py",
    "test_h3_exact_performance.py",
    "test_h3_parallel.py",
    "test_edge_attached_spots.py",
    "test_size_review.py",
    "test_case03j5_seam_match.py",
    "test_case03j_fragment_association.py",
}


def pytest_addoption(parser):
    parser.addoption("--require-history", action="store_true",
                     help="Run archive tests without skipping missing prerequisites")


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):
    for item in items:
        if item.path.parent != HERE:
            continue
        module = item.path.name
        name = getattr(item, "originalname", None) or item.name
        path = ARCHIVES.get(module, {}).get(name)
        if path:
            item.add_marker(pytest.mark.history(path))
        elif module in REGRESSION:
            item.add_marker(pytest.mark.regression)
        else:
            item.add_marker(pytest.mark.core)


def pytest_runtest_setup(item):
    marker = item.get_closest_marker("history")
    if marker is None or item.config.getoption("--require-history"):
        return
    path = marker.args[0]
    try:
        (HERE.parent / path).stat()
    except FileNotFoundError:
        pytest.skip("Missing historical input: " + path)


def pytest_terminal_summary(terminalreporter):
    reports = terminalreporter.stats.get("skipped", [])
    paths = sorted({str(r.longrepr[2]).split("Missing historical input: ", 1)[1]
                    for r in reports if isinstance(r.longrepr, tuple)
                    and "Missing historical input: " in str(r.longrepr[2])})
    if paths:
        terminalreporter.write_sep("=", f"Missing historical inputs ({len(paths)})")
        for path in paths:
            terminalreporter.write_line(path)
