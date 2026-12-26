"""Screen output, failures.log and final report (yambo_tester.report), alone and end to end."""

import hashlib  # checksum of the fake tarball
import logging  # logger of the final report
import re  # times and paths removed from the output
import subprocess  # the real command line
import sys  # interpreter
import tarfile  # fake SAVE

import numpy as np
import pytest

from yambo_tester.check_algorithms import parse_check_spec
from yambo_tester.reference_compare import ComparisonFailure, compare_tables
from yambo_tester.report import (
    any_failure, exit_text, failure_lines, final_report, format_counts, outcome, short_message, skip_reason,
    summary_table, write_failures,
)

OK = {"pytest": 0, "passed": 9, "failed": 0, "skipped": 2, "xfailed": 1}
BAD = {"pytest": 1, "passed": 43, "failed": 5, "skipped": 0, "xfailed": 0, "failures_file": "/run/Si/GW/failures.log"}
CRASH = {"run_dir": "/run/He/DFT", "error": "Traceback\nRuntimeError: Download failed.\n", "failures_file": "/run/He/DFT/failures.log"}
SKIPPED = {"pytest": 0, "passed": 0, "failed": 0, "skipped": 7, "xfailed": 0}


def check(step, ref, summary="column 4 (absolute): 1 of 2 values beyond 0.1"):
    return {"kind": "reference", "step": step, "ref": ref, "summary": summary, "details": "full\ndetails", "output": f"{step}/out"}


def crash(step):
    return {"kind": "run", "step": step, "ref": "", "summary": "exit code 3", "details": "", "cmd": f"yambo -F {step}",
            "returncode": 3, "stderr": "segfault"}


def test_outcome_and_counts_text():
    assert (outcome(OK), format_counts(OK)) == ("OK", "9 passed, 1 skipped, 1 xfailed")
    assert (outcome(BAD), format_counts(BAD)) == ("FAILED", "43 passed, 5 failed")
    assert (outcome(CRASH), format_counts(CRASH)) == ("ERROR", "RuntimeError: Download failed.")
    assert outcome(SKIPPED) == "SKIPPED"
    assert outcome(RuntimeError("boom")) == "ERROR"
    assert format_counts({"pytest": 4}) == "pytest exit code 4"
    assert any_failure({1: OK, 2: BAD}) and any_failure({1: CRASH}) and not any_failure({1: OK, 2: SKIPPED})


def test_summary_table_has_tests_per_workflow_and_totals():
    workflows = [("Si", "DFT"), ("Si", "GW"), ("He", "DFT"), ("He", "GW")]
    results = {("Si", "DFT"): OK, ("Si", "GW"): BAD, ("He", "DFT"): RuntimeError("died")}
    elapsed = {("Si", "DFT"): 30.0, ("Si", "GW"): 60.0, ("He", "DFT"): 6.0}
    table = [line.split() for line in summary_table(workflows, results, elapsed, total_time=120).splitlines()]
    assert table[0] == ["Workflow", "Time", "Tests", "Passed", "Failed", "Skipped", "Status"]
    assert table[2] == ["Si/DFT", "0.5", "min", "11", "9", "0", "2", "OK"]
    assert table[3] == ["Si/GW", "1.0", "min", "48", "43", "5", "0", "FAILED"]
    assert table[4] == ["He/DFT", "0.1", "min", "-", "-", "-", "-", "ERROR"]
    assert table[5] == ["He/GW", "-", "-", "-", "-", "-", "NOT", "RUN"]
    assert table[-1] == "Total 2.0 min 59 52 5 2 1 OK, 1 FAILED, 1 ERROR, 1 NOT RUN".split()
    cores = {workflow: "0-1" for workflow in results}
    table = [line.split() for line in summary_table(workflows, results, elapsed, cores).splitlines()]
    assert table[0][1] == "Cores" and table[2][1] == "0-1"


def test_final_report_gives_the_failure_files_before_the_summary(caplog):
    caplog.set_level(logging.INFO)
    workflows = [("Si", "DFT"), ("Si", "GW"), ("He", "DFT")]
    results = dict(zip(workflows, (OK, BAD, CRASH)))
    elapsed = dict.fromkeys(workflows, 1.0)
    final_report(logging.getLogger("report-test"), workflows, results, elapsed)
    details, summary = [record.getMessage() for record in caplog.records]
    assert [line.split() for line in details.splitlines()[1:]] == [
        ["Si/GW", "5", "failed", "/run/Si/GW/failures.log"], ["He/DFT", "error", "/run/He/DFT/failures.log"]]
    assert summary.startswith("Summary\nWorkflow")
    caplog.clear()
    final_report(logging.getLogger("report-test"), workflows[:1], results, elapsed)
    assert len(caplog.records) == 1 and "Failure details" not in caplog.text


def test_failure_lines_group_the_checks_of_a_crashed_step():
    result = {"failures": [crash("02_x"), check("01_a", "REFERENCE/Y5/o-01_a.qp"), check("02_x", "REFERENCE/Y5/o-02_x.qp")]}
    first = "FAILED 01_a, o-01_a.qp: column 4 (absolute): 1 of 2 values beyond 0.1"
    assert failure_lines(result) == ["FAILED 02_x: exit code 3 (failed checks of this step: 1)", first]
    assert failure_lines(result, runs=False) == [first]


def test_failures_file(tmp_path):
    result = {"run_dir": str(tmp_path), "failures": [crash("02_x"), check("02_x", "REFERENCE/Y5/o-02_x.qp")]}
    path = write_failures("Si/GW", result, tmp_path)
    text = (tmp_path / "failures.log").read_text()
    assert path == str(tmp_path / "failures.log")
    for expected in ("Failures of Si/GW", "=== 02_x ===", "command: yambo -F 02_x", "exit code 3", "segfault",
                     "--- REFERENCE/Y5/o-02_x.qp", "output: 02_x/out", "full\ndetails"):
        assert expected in text
    assert write_failures("Si/DFT", dict(OK, failures=[]), tmp_path / "ok") is None
    assert not (tmp_path / "ok").exists()
    assert "RuntimeError: Download failed." in open(write_failures("He/DFT", CRASH, tmp_path / "new")).read()


def test_comparison_failure_has_a_one_line_summary():
    reference = {column: np.arange(1.0, 4.0) for column in range(1, 6)}
    output = {column: values + (column > 1) for column, values in reference.items()}
    with pytest.raises(ComparisonFailure) as error:
        compare_tables(output, reference, parse_check_spec({"algorithm": "absolute", "tolerance": 0.5}), "o-x")
    assert "Index 0:" in str(error.value)
    assert short_message(error.value, "o-x", "/run") == (
        "column 2 (absolute): 3 of 3 values beyond 0.5; column 3 (absolute): 3 of 3 values beyond 0.5; "
        "column 4 (absolute): 3 of 3 values beyond 0.5; and 1 more")


def test_short_messages():
    ref = "REFERENCE/Y5/o-a.qp"
    assert short_message(ValueError("text files have different shapes: 1\nmore"), ref, "/run") == "text files have different shapes: 1"
    assert short_message(AssertionError("output file not found: /run/a/o-a.qp"), ref, "/run") == "output file not found: a/o-a.qp"
    assert short_message(AssertionError(f"{ref}: report file incomplete!"), ref, "/run") == "report file incomplete!"
    assert short_message(KeyError(), ref, "/run") == "KeyError"
    assert len(short_message(ValueError("x" * 1000), ref, "/run")) == 240
    assert (exit_text(139), exit_text(-11)) == ("exit code 139", "killed by SIGSEGV")
    assert skip_reason("Test skipped due to missing executable") == "due to missing executable"


# ---- end to end: the command line with a fake yambo ----

FAKE_YAMBO = r"""#!/bin/bash
if [ "$1" == "-h" ]; then printf " Version : 5.3.0 Revision 23931 Hash 89a5070b8\n Configuration : SP+HDF5\n" >&2; exit 0; fi
while [ $# -gt 0 ]; do case $1 in -J) out=${2%%,*}; shift;; esac; shift; done
mkdir -p "$out"
if [ "$out" == "02_crash" ]; then echo "segfault" >&2; exit 3; fi
printf "1 2.0\n2 3.0\n" > "$out/o-$out.qp"
"""


def step(name, value=None, exe="yambo", extra=""):
    return f'[{name}]\nexe = "{exe}"\ninput = "{name}"\noutput = "{name}"\n{extra}[{name}.reference]\n"REFERENCE/o-{name}.qp" = []\n'


@pytest.fixture
def run_cli(tmp_path):
    """Function that runs yambo-tester on fake workflows and returns the process and its scratch run directory."""
    bin_dir, tests_dir, cache = (tmp_path / name for name in ("bin", "tests", "cache"))
    for path in (bin_dir, tests_dir, cache):
        path.mkdir()
    for exe in ("yambo", "p2y", "a2y"):
        (bin_dir / exe).write_text(FAKE_YAMBO)
        (bin_dir / exe).chmod(0o755)
    (tmp_path / "SAVE").mkdir()

    def add(system, steps, references, tarball=True):
        directory = tests_dir / system / "DFT"
        (directory / "REFERENCE").mkdir(parents=True)
        tar_file = cache / f"{system}_DFT.tar.gz"
        with tarfile.open(tar_file, "w:gz") as tar:
            tar.add(tmp_path / "SAVE", arcname="DFT/SAVE")
        sha256 = hashlib.sha256(tar_file.read_bytes()).hexdigest()
        if not tarball:
            tar_file.write_text("not a tarball")
        (directory / "tests.toml").write_text(
            f'sha256 = "{sha256}"\ntarball_url = "http://localhost/none"\n' + "".join(steps))
        for name, second in references.items():
            (directory / "REFERENCE" / f"o-{name}.qp").write_text(f"1 2.0\n2 {second}\n")

    add("Good", [step("01_a")], {"01_a": 3.0})
    add("Bad", [step("01_a"), step("02_crash"), step("03_b", exe="ypp")], {"01_a": 9.0, "02_crash": 3.0, "03_b": 3.0})
    add("Broken", [step("01_a")], {"01_a": 3.0}, tarball=False)
    add("Changed", [step("01_a")], {"01_a": 3.0})
    toml_file = tests_dir / "Changed/DFT/tests.toml"
    toml_file.write_text(re.sub('sha256 = "[^"]*"', 'sha256 = "other"', toml_file.read_text()))

    def run(systems, *options):
        tests = "\n".join(f'{system} = ["DFT"]' for system in systems)
        (tmp_path / "config.toml").write_text(
            f'[parameters]\ntests_dir = "{tests_dir}"\nscratch_dir = "{tmp_path / "scratch"}"\ncache_dir = "{cache}"\n'
            f'yambo_bin = "{bin_dir}"\nmpi_launcher = ""\nnprocs = 1\nthrs = 1\ntollerance = 0.1\n'
            f'[executables]\nyambo = "yambo"\np2y = "p2y"\na2y = "a2y"\n[tests]\n{tests}\n')
        label = f"r{len(list((tmp_path / 'scratch').glob('*')))}"
        process = subprocess.run([sys.executable, "-m", "yambo_tester.cli", "-l", label, *options], cwd=tmp_path,
                                 capture_output=True, text=True, timeout=120)
        run_dirs = list((tmp_path / "scratch").glob(f"*{label}"))
        assert len(run_dirs) == 1, process.stdout + process.stderr
        return process, run_dirs[0]

    return run


def test_run_without_failures(run_cli, tmp_path):
    process, run_dir = run_cli(["Good"])
    assert process.returncode == 0, process.stdout + process.stderr
    assert "Launching 01_a" in process.stdout
    assert process.stdout.splitlines()[-1].endswith("1 OK")
    for text in ("Failure details", "Working in", "Extracted tarball", "[100%]"):
        assert text not in process.stdout
    assert "Extracted tarball" in (tmp_path / "yambo_tester.log").read_text()
    assert "2 passed" in (run_dir / "Good/DFT/pytest.log").read_text()
    assert not (run_dir / "Good/DFT/failures.log").exists()


@pytest.mark.parametrize("options", [(), ("--parallel", "--max-cores", "1", "--no-bind")])
def test_run_with_failures(run_cli, tmp_path, options):
    process, run_dir = run_cli(["Broken", "Bad", "Good"], *options)
    screen = process.stdout
    assert process.returncode == 1, screen + process.stderr
    assert "[Bad/DFT] FAILED 02_crash: exit code 3" in screen
    assert "[Bad/DFT] FAILED 01_a, o-01_a.qp: column 2 (relative): 1 of 2 values beyond 0.1" in screen
    assert "[Bad/DFT] SKIPPED 03_b (due to missing executable)" in screen
    assert "o-02_crash.qp" not in screen  # a consequence of the exit code
    assert "Traceback" not in screen and "Index 1" not in screen
    details = screen.index("Failure details:")
    assert details < screen.index("Summary\n")
    for system in ("Broken", "Bad"):
        assert str(run_dir / system / "DFT/failures.log") in screen[details:]
    rows = {line.split()[0]: re.sub(r"\S+ min", "", line).split() for line in screen[details:].splitlines() if line.strip()}
    skip_cores = 1 if options else 0
    assert rows["Bad/DFT"][1 + skip_cores:] == ["6", "1", "3", "2", "FAILED"]
    assert rows["Good/DFT"][1 + skip_cores:] == ["2", "2", "0", "0", "OK"]
    assert rows["Broken/DFT"][-1] == "ERROR"
    assert rows["Total"][1:] == ["8", "3", "3", "2", "1", "OK,", "1", "FAILED,", "1", "ERROR"]
    failures = (run_dir / "Bad/DFT/failures.log").read_text()
    for text in ("=== 01_a ===", "Index 1", "=== 02_crash ===", "segfault", "output file not found"):
        assert text in failures
    assert "SHA-256 mismatch" in (run_dir / "Broken/DFT/failures.log").read_text()


@pytest.mark.parametrize("options", [(), ("--parallel", "--max-cores", "1", "--no-bind")])
def test_verbose_shows_the_pytest_output(run_cli, options):
    process, _ = run_cli(["Bad"], "-v", *options)
    assert process.returncode == 1
    for text in ("Extracted tarball", "= FAILURES =", "PASSED", "Index 1", "Summary"):
        assert text in process.stdout, text


def test_checksum_is_verified_unless_disabled(run_cli):
    process, run_dir = run_cli(["Changed"])
    assert process.returncode == 1
    assert "SHA-256 mismatch" in (run_dir / "Changed/DFT/failures.log").read_text()
    process, _ = run_cli(["Changed"], "--nochecksum")
    assert process.returncode == 0, process.stdout + process.stderr
