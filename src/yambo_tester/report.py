# Copyright (c) 2026 Nicola Spallanzani
# Licensed under the MIT License. See LICENSE file for details.
"""Results of the workflows: collection from pytest, short lines on screen, failures.log, final report.

The result of a workflow is a dictionary with only plain values, so a child process can return it:

- ``pytest``: exit code; ``passed``, ``failed``, ``skipped`` (xfails included), ``xfailed``: counts;
- ``run_dir``; ``failures_file``: path of failures.log, or None;
- ``failures``: list of dictionaries (see ResultCollector); ``skips``: {reason: [steps]};
- ``error``: text of the exception that stopped the workflow, if any.
"""

import re  # skip reasons
import signal  # names of the signals that killed a step
from pathlib import Path  # files

import pytest  # hooks of the collector

from .reference_compare import reference_basename

FAILURES_FILE = "failures.log"
PYTEST_LOG = "pytest.log"
RUNLEVEL_SKIP = "runlevel selection"  # skips asked by the user: shown only with -v
MAX_LINE = 240  # longest one-line description of a failure


# ----------------------------------------------------------------------------- collection

class ResultCollector:
    """Pytest plugin that records the outcome of the tests of a workflow.

    Failures are dictionaries: ``kind`` ("run", "reference" or "pytest"), ``step``, ``ref``, ``summary``
    (one line), ``details`` (full text), ``output`` (file), ``cmd``, ``returncode`` and ``stderr``.
    The messages come from the exceptions: those in the JUnit XML report are cut.
    """

    def __init__(self, run_dir):
        self.run_dir = Path(run_dir)
        self.counts = {"passed": 0, "failed": 0, "skipped": 0, "xfailed": 0}
        self.failures = []
        self.skips = {}

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_makereport(self, item, call):
        report = (yield).get_result()
        if report.when != "call" and report.outcome == "passed":  # set-up and tear-down
            return
        params = item.callspec.params if hasattr(item, "callspec") else {}
        if report.outcome == "passed":
            self.counts["passed"] += 1
        elif report.outcome == "skipped":
            self.counts["skipped"] += 1
            if hasattr(report, "wasxfail"):
                self.counts["xfailed"] += 1
            elif params.get("run_item"):  # the skips of the references follow from those of the steps
                self.skips.setdefault(skip_reason(str(call.excinfo.value)), []).append(params["run_item"][0])
        else:
            self.counts["failed"] += 1
            self.failures.append(self._failure(params, call.excinfo.value, item))

    def pytest_collectreport(self, report):
        if report.failed:
            self.counts["failed"] += 1
            self.failures.append({"kind": "pytest", "step": "", "ref": "", "details": str(report.longrepr),
                                  "summary": f"validation could not start, see {PYTEST_LOG}"})

    def _failure(self, params, exception, item):
        if params.get("run_item"):
            step, info = params["run_item"]
            return {"kind": "run", "step": step, "ref": "", "summary": exit_text(info["returncode"]), "details": "",
                    "cmd": info.get("cmd", ""), "returncode": info["returncode"], "stderr": info.get("stderr") or ""}
        ref, info = params.get("ref_item") or (item.name, {})
        return {"kind": "reference", "step": info.get("step", ""), "ref": ref, "cmd": info.get("cmd", ""),
                "summary": short_message(exception, ref, self.run_dir), "details": str(exception),
                "output": info.get("output_file", "")}

    def result(self, code):
        """Result of the workflow for the pytest exit code ``code``."""
        if int(code) not in (0, 1) and not self.failures:  # internal or usage error, no tests
            self.failures.append({"kind": "pytest", "step": "", "ref": "", "details": "",
                                  "summary": f"validation did not run (pytest exit code {int(code)}), see {PYTEST_LOG}"})
        return {"pytest": int(code), "run_dir": str(self.run_dir), **self.counts,
                "failures": self.failures, "skips": self.skips}


def skip_reason(message):
    """"Test skipped due to missing executable" -> "due to missing executable"."""
    return re.sub(r"^(Test|Step) skipped ", "", message.strip())


def exit_text(returncode):
    """Exit code of a step; negative codes are signals."""
    if returncode < 0:
        try:
            return f"killed by {signal.Signals(-returncode).name}"
        except ValueError:
            pass
    return f"exit code {returncode}"


def short_message(exception, ref, run_dir):
    """One line about a failed check, without the reference name and the run directory."""
    text = getattr(exception, "summary", None) or str(exception).strip() or type(exception).__name__
    line = text.splitlines()[0].replace(f"{run_dir}/", "").removeprefix(f"{ref}: ")
    return line if len(line) <= MAX_LINE else line[:MAX_LINE - 3] + "..."


# ----------------------------------------------------------------------------- failures.log

def grouped_failures(failures):
    """{step: (failure of the run or None, [failed checks])}, steps in the order of the failures."""
    groups = {}
    for failure in failures:
        run, checks = groups.setdefault(failure["step"], (None, []))
        if failure["kind"] == "run":
            groups[failure["step"]] = (failure, checks)
        else:
            checks.append(failure)
    return groups


def failures_text(label, result):
    """Content of failures.log: one section per step."""
    lines = [f"Failures of {label}", f"Run directory: {result.get('run_dir', '')}"]
    if result.get("error"):
        lines += ["", "=== Workflow stopped by an error ===", "", result["error"].rstrip()]
    for step, (run, checks) in grouped_failures(result.get("failures", [])).items():
        lines += ["", f"=== {step or 'validation'} ===", ""]
        command = (run or checks[0]).get("cmd")
        if command:
            lines.append(f"command: {command}")
        if run:
            lines.append(run["summary"])
            lines += ["stderr:", run["stderr"].rstrip()] if run["stderr"].strip() else ["stderr: empty"]
        for check in checks:
            lines += ["", f"--- {check['ref'] or check['summary']}"]
            if check.get("output"):
                lines.append(f"output: {check['output']}")
            lines.append(check["details"].rstrip())
    return "\n".join(lines) + "\n"


def write_failures(label, result, directory):
    """Write failures.log in ``directory`` when the workflow failed; return its path or None."""
    if not result.get("failures") and not result.get("error"):
        return None
    path = Path(directory) / FAILURES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(failures_text(label, result), errors="replace")
    return str(path)


# ----------------------------------------------------------------------------- screen

def outcome(result):
    """One-word status of a finished workflow."""
    if isinstance(result, Exception) or result.get("error"):
        return "ERROR"
    if result.get("failed") or result.get("pytest"):
        return "FAILED"
    if result.get("skipped", 0) > result.get("xfailed", 0) and not result.get("passed"):
        return "SKIPPED"  # nothing was checked: not a success
    return "OK"


def format_counts(result):
    """"9 passed, 1 skipped" style text, or the error of a crashed workflow."""
    if isinstance(result, Exception):
        return f"error: {result!r}"
    if result.get("error"):
        return result["error"].strip().splitlines()[-1]  # last line of the traceback: the exception
    counts = dict(result, skipped=result.get("skipped", 0) - result.get("xfailed", 0))
    parts = [f"{counts[key]} {key}" for key in ("passed", "failed", "skipped", "xfailed") if counts.get(key)]
    return ", ".join(parts) or f"pytest exit code {result.get('pytest')}"


def failure_lines(result, runs=True):
    """One line per failure. The failed checks of a step that did not end well are only counted.

    ``runs=False`` leaves out the steps with an exit code: a serial run has already reported them.
    """
    lines = []
    for step, (run, checks) in grouped_failures(result.get("failures", [])).items():
        if run:
            if runs:
                also = f" (failed checks of this step: {len(checks)})" if checks else ""
                lines.append(f"FAILED {step}: {run['summary']}{also}")
            continue
        for check in checks:
            where = ", ".join(part for part in (step, reference_basename(check["ref"]) if check["ref"] else "") if part)
            lines.append(f"FAILED {where}: {check['summary']}" if where else f"FAILED {check['summary']}")
    return lines


def log_result(logger, label, result, runs=True):
    """Failures and skipped steps of a finished workflow."""
    if isinstance(result, Exception):  # the child process died: only the finish line
        return
    for line in failure_lines(result, runs):
        logger.error(f"[{label}] {line}")
    for reason, steps in result.get("skips", {}).items():
        log = logger.debug if RUNLEVEL_SKIP in reason else logger.info
        log(f"[{label}] SKIPPED {', '.join(steps)} ({reason})")


def _table(rows):
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    lines = ["  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip() for row in rows]
    lines.insert(1, "  ".join("-" * width for width in widths))
    return lines


def summary_table(workflows, results, elapsed, cores=None, total_time=None):
    """Final table: one row per workflow, in run order, and the totals.

    ``cores`` ({workflow: text}, parallel runs) adds the Cores column.
    """
    keys = ("passed", "failed", "skipped")
    rows = [["Workflow", "Cores", "Time", "Tests", "Passed", "Failed", "Skipped", "Status"]]
    totals, statuses = dict.fromkeys(keys, 0), {}
    for workflow in workflows:
        result = results.get(workflow)
        status = "NOT RUN" if result is None else outcome(result)  # never finished (interrupted)
        statuses[status] = statuses.get(status, 0) + 1
        row = [f"{workflow[0]}/{workflow[1]}"]
        if result is None:
            row += ["-"] * 6
        else:
            counts = result if isinstance(result, dict) and "passed" in result else None
            row += [(cores or {}).get(workflow, "-"), f"{elapsed[workflow] / 60:.1f} min"]
            if counts is None:
                row += ["-"] * 4
            else:
                row += [str(sum(counts[key] for key in keys)), *(str(counts[key]) for key in keys)]
                for key in keys:
                    totals[key] += counts[key]
        rows.append(row + [status])
    time_text = f"{(sum(elapsed.values()) if total_time is None else total_time) / 60:.1f} min"
    order = [status for status in ("OK", "FAILED", "ERROR", "SKIPPED", "NOT RUN") if status in statuses]
    rows.append(["Total", "", time_text, str(sum(totals.values())), *(str(totals[key]) for key in keys),
                 ", ".join(f"{statuses[status]} {status}" for status in order)])
    if cores is None:
        rows = [row[:1] + row[2:] for row in rows]
    lines = _table(rows)
    lines.insert(-1, lines[1])  # rule above the totals
    return "\n".join(lines)


def final_report(logger, workflows, results, elapsed, cores=None, total_time=None):
    """End of a run: paths of the failure files, if any, then the summary table."""
    rows = []
    for workflow in workflows:
        result = results.get(workflow)
        if result is not None and outcome(result) in ("FAILED", "ERROR"):
            path = None if isinstance(result, Exception) else result.get("failures_file")
            count = f"{result['failed']} failed" if outcome(result) == "FAILED" else "error"
            rows.append((f"{workflow[0]}/{workflow[1]}", count, path or format_counts(result)))
    if rows:
        widths = [max(len(row[i]) for row in rows) for i in range(2)]
        logger.error("Failure details:\n" + "\n".join(
            f"  {name.ljust(widths[0])}  {count.ljust(widths[1])}  {path}" for name, count, path in rows))
    logger.info("Summary\n" + summary_table(workflows, results, elapsed, cores, total_time))


def any_failure(results):
    """True if a workflow failed: exit code of yambo-tester."""
    return any(outcome(result) in ("FAILED", "ERROR") for result in results.values())
