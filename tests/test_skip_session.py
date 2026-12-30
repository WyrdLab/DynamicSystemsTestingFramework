"""The tool honours a mark (R4k, the Session's half; the page's is
tests/test_author_skip_playwright.py): a marked test that this session's
queue has not run reads SKIPPED — its result on disk, from a run before the
mark, is not read, plotted or offered to Accept — and once the person
queues it, it is simulated, scored and offered like any other, carrying its
mark. Over a copy of the bundled Python library, run once by `dstf run`
before the mark, through the real backend on the Session's queue
(tests/test_accept_and_rerun.py's `Tool`)."""

from __future__ import annotations

import json
import re
import time

import markupsafe
import pytest

from conftest import python_example_copy
from dstf.authoring.builtin.accept import Accept
from dstf.authoring.suite_rows import suite_row
from dstf.backends.pool import ItemState
from dstf.cli import main
from dstf.discovery.marks import SkipMark
from dstf.reporting.rows import COLUMNS
from dstf.reporting.status import NOT_RUN, PASS, RUNNING, SKIPPED, classify
from test_accept_and_rerun import Tool, tool  # noqa: F401  (the fixture, re-used)

MARKED = "PythonTestingLib.Examples.ConstantCsv"
RAMP = "PythonTestingLib.Examples.SimpleRamp"
POINTS = "PythonTestingLib.Examples.PointsCheck"
REASON = "its CSV reader is not ready here"
MARK = SkipMark("Python", REASON)
SKIPPED_SAID = f"skipped on Python: {REASON}"


def _marked_copy(tmp_path, capsys, marked=(MARKED,)):
    """The copy, run once whole, then ``marked`` marked skip on Python."""
    config, _ = python_example_copy(tmp_path)
    work = tmp_path / "work"
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    rc = main(
        ["run", "--config", str(config.config_file), "--work-dir", str(work)]
        + ["--no-browser"]
    )
    capsys.readouterr()
    assert rc == 0
    spec = config.config_file.parent / "test_spec.json"
    doc = json.loads(spec.read_text(encoding="utf-8"))
    for entry in doc["tests"]:
        if entry["model"] in marked:
            entry["backends"] = {"Python": {"skip": REASON}}
    spec.write_text(json.dumps(doc), encoding="utf-8")
    return config, work


def test_a_marked_test_reads_skipped_until_it_is_queued_then_runs_like_any_other(
    tmp_path,
    capsys,
    tool: Tool,  # noqa: F811
):
    config, work = _marked_copy(tmp_path, capsys)
    baseline = config.reference_dir / "ref_f612690ea655.json"
    kept = baseline.read_bytes()
    session = tool.open(config, work)
    project = session.project

    # Unqueued: SKIPPED, and nothing its run before the mark left is read.
    comp = session.comparisons[MARKED]
    assert (classify(comp), comp.mark) == (SKIPPED, MARK)
    assert MARKED not in project.results
    assert RAMP in project.results
    view = session.view(MARKED, "x")
    assert (view.act_time, view.act_values) == (None, None)
    row = suite_row(session, MARKED, edits={})
    assert (row.status, row.message) == (SKIPPED, SKIPPED_SAID)
    # Nothing was scored: no "0/0" and no 0, to read, filter or sort by.
    for column in COLUMNS:
        if column.key in ("criteria", "warnings"):
            assert (column.text(row), column.filter_text(row), column.sort(row)) == (
                "—",
                "",
                None,
            )
    # Accept offers nothing for it, says why, and stores nothing of it.
    alone = tool.view(MARKED)
    assert Accept().available(alone) == f"{SKIPPED_SAID} — queue it to run it"
    both = tool.view(MARKED, RAMP)
    session.apply(Accept().act(both))
    assert (
        f"not stored: {MARKED} is marked skip on Python ({REASON})"
        in (session.notices[-1])
    )
    assert baseline.read_bytes() == kept
    # A reload of the spec keeps it skipped.
    session.reload()
    assert classify(session.comparisons[MARKED]) == SKIPPED

    # Queued: simulated and scored, carrying its mark; Accept offers it.
    tool.queue(MARKED)
    tool.finished(MARKED)
    comp = session.comparisons[MARKED]
    assert (classify(comp), comp.mark, comp.skipped) == (PASS, MARK, False)
    assert project.results[MARKED].success
    assert Accept().available(alone) is True
    # Its result is this session's queue's: a reload scores it, not skips it.
    session.reload()
    assert classify(session.comparisons[MARKED]) == PASS


def test_a_mark_taken_out_of_the_file_is_read_again_by_a_reload(
    tmp_path,
    capsys,
    tool: Tool,  # noqa: F811
):
    """The result that was set aside while the mark held is the test's
    again once a reload reads the spec without the mark."""
    config, work = _marked_copy(tmp_path, capsys)
    session = tool.open(config, work)
    assert classify(session.comparisons[MARKED]) == SKIPPED
    spec = config.config_file.parent / "test_spec.json"
    doc = json.loads(spec.read_text(encoding="utf-8"))
    (entry,) = [e for e in doc["tests"] if e["model"] == MARKED]
    del entry["backends"]
    spec.write_text(json.dumps(doc), encoding="utf-8")
    session.reload()
    comp = session.comparisons[MARKED]
    assert (classify(comp), comp.mark) == (PASS, None)
    assert session.project.results[MARKED].success


def test_a_queued_marked_test_is_not_skipped_while_it_runs(
    tmp_path,
    capsys,
    tool: Tool,  # noqa: F811
):
    """From the moment its run starts, a marked test the person queued is
    that run's: it reads NOT RUN carrying its mark, as any running test,
    never SKIPPED with "queue it to run it"."""
    config, work = _marked_copy(tmp_path, capsys)
    session = tool.open(config, work)
    tool.queue(MARKED)
    tool.until("started")
    comp = session.comparisons[MARKED]
    assert (classify(comp), comp.mark, comp.skipped) == (NOT_RUN, MARK, False)
    row = suite_row(session, MARKED, edits={})
    assert row.status == RUNNING and "skipped" not in (row.message or "")
    tool.finished(MARKED)
    assert classify(session.comparisons[MARKED]) == PASS


def test_a_marked_test_whose_end_is_taken_in_before_its_start_is_not_skipped(
    tmp_path,
    capsys,
    tool: Tool,  # noqa: F811
):
    """The tool's page is busy while the run starts and ends, and the queue
    is stopped before either is said: the stop takes the end in first. The
    run is this session's all the same, and its result is scored."""
    config, work = _marked_copy(tmp_path, capsys)
    session = tool.open(config, work)
    tool.queue(MARKED)
    (item,) = session.queue
    deadline = time.monotonic() + 60.0
    while item.state is not ItemState.FINISHED:  # nothing posted is run
        assert time.monotonic() < deadline, item.state
        time.sleep(0.01)
    assert classify(session.comparisons[MARKED]) == SKIPPED  # no start said yet

    session.stop_queue()

    comp = session.comparisons[MARKED]
    assert (classify(comp), comp.mark, comp.skipped) == (PASS, MARK, False)


def test_a_project_opened_again_reads_a_marked_test_skipped_again(
    tmp_path,
    capsys,
    tool: Tool,  # noqa: F811
):
    """What this session's queue ran is its own until a project is opened:
    opened again, the marked test reads SKIPPED, its result set aside."""
    config, work = _marked_copy(tmp_path, capsys)
    session = tool.open(config, work)
    tool.queue(MARKED)
    tool.finished(MARKED)
    assert classify(session.comparisons[MARKED]) == PASS
    session.stop_queue()
    assert session.wait_background(30)
    tool.open(config, work)
    comp = session.comparisons[MARKED]
    assert (classify(comp), comp.skipped) == (SKIPPED, True)
    assert MARKED not in session.project.results


@pytest.mark.parametrize(
    ("marked", "queued", "block", "said"),
    [
        # Every test its marks let run: a full run, as `dstf run` calls it.
        ((MARKED, POINTS), [RAMP], None, ""),
        # One marked and one unmarked test left out.
        (
            (MARKED,),
            [RAMP],
            {"selected": 1, "skipped": 1, "of": 3},
            "Not a full run. 1 of 3 tests was run from dstf author's queue, and "
            "1 marked skip was not run. The other 1 was not run: its last "
            "result, if there is one, is scored.",
        ),
        # A marked test the queue ran is one of those run.
        (
            (MARKED,),
            [MARKED],
            {"selected": 1, "skipped": 0, "of": 3},
            "Not a full run. 1 of 3 tests was run from dstf author's queue. The "
            "other 2 were not run: their last results, where there are any, are "
            "scored.",
        ),
    ],
)
def test_the_queue_s_page_counts_the_tests_left_skipped_apart(
    tmp_path,
    capsys,
    tool: Tool,  # noqa: F811
    marked,
    queued,
    block,
    said,
):
    config, work = _marked_copy(tmp_path, capsys, marked)
    session = tool.open(config, work)
    tool.queue(*queued)
    tool.finished(*queued)
    assert session.wait_background(30)
    selection = json.loads((work / "status.json").read_text())["selection"]
    assert selection == (block and {**block, "queue": True, "merged": True})
    page = (work / "dashboard.html").read_text(encoding="utf-8")
    found = re.search(r'<div class="run-notice"[^>]*>(.*?)</div>', page, re.S)
    assert (markupsafe.Markup(found.group(1)).striptags() if found else "") == said
