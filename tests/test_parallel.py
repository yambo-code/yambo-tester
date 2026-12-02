import threading  # events in the fake workflows
import time  # short sleeps
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor  # executors

import pytest  # test framework

from yambo_tester.parallel import run_workflows_in_parallel, workflow_dependencies  # code under test
from yambo_tester.resources import CorePool  # real pool
from yambo_tester.selection import expand_workflow_requirements  # real run order

REQUIRES = {("Si", "GW"): "DFT", ("Al", "GW-OPTICS"): "DFT", ("H2", "OPTICS"): "DFT"}


def requires_of(name, workflow_type):
    return REQUIRES.get((name, workflow_type))


def plan(tests):
    workflows = expand_workflow_requirements(tests, requires_of)
    return workflows, workflow_dependencies(workflows, requires_of)


class Recorder:
    """Fake workflow runner: records start/end order and the peak number of running workflows."""

    def __init__(self, durations=None, fail=()):
        self.lock = threading.Lock()
        self.durations = durations or {}
        self.fail = set(fail)
        self.log = []
        self.running = 0
        self.peak = 0
        self.cpus = {}

    def __call__(self, workflow, cpus):
        with self.lock:
            self.running += 1
            self.peak = max(self.peak, self.running)
            self.log.append(("start", workflow))
            self.cpus[workflow] = cpus
        time.sleep(self.durations.get(workflow, 0.02))
        with self.lock:
            self.running -= 1
            self.log.append(("end", workflow))
        if workflow in self.fail:
            raise RuntimeError(f"{workflow} failed")
        return f"ok {workflow[0]}/{workflow[1]}"

    def index(self, kind, workflow):
        return self.log.index((kind, workflow))


def test_dependencies_only_point_to_scheduled_workflows():
    workflows, dependencies = plan({"Si": ["GW"], "He": ["DFT"]})
    assert workflows == [("Si", "DFT"), ("Si", "GW"), ("He", "DFT")]
    assert dependencies == {("Si", "DFT"): None, ("Si", "GW"): ("Si", "DFT"), ("He", "DFT"): None}


def test_required_workflow_finishes_before_its_dependents_start():
    workflows, dependencies = plan({"Si": ["GW"], "Al": ["GW-OPTICS"], "He": ["DFT"]})
    runner = Recorder(durations={("Si", "DFT"): 0.1})
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = run_workflows_in_parallel(workflows, dependencies, CorePool(range(8)), 2, executor, runner)
    assert set(results) == set(workflows)
    for name, wtype in [("Si", "GW"), ("Al", "GW-OPTICS")]:
        assert runner.index("end", (name, "DFT")) < runner.index("start", (name, wtype))
    assert runner.index("start", ("He", "DFT")) < runner.index("end", ("Si", "DFT"))  # independent: concurrent


def test_concurrency_is_limited_by_the_pool_and_slots_are_disjoint():
    tests = {name: ["DFT"] for name in ["A", "B", "C", "D", "E", "F"]}
    workflows, dependencies = plan(tests)
    runner = Recorder(durations={w: 0.05 for w in workflows})
    events = []
    with ThreadPoolExecutor(max_workers=8) as executor:  # more workers than slots: the pool limits
        run_workflows_in_parallel(workflows, dependencies, CorePool(range(8)), 3, executor, runner,
                                  on_event=lambda kind, workflow, cpus, **kw: events.append((kind, workflow, tuple(cpus))))
    assert runner.peak == 2  # 8 cores // 3 per workflow
    running = {}
    for kind, workflow, cpus in events:  # no two running workflows share a CPU
        if kind == "started":
            assert not any(set(cpus) & set(other) for other in running.values())
            running[workflow] = cpus
        else:
            running.pop(workflow)
    assert [w for kind, w, _ in events if kind == "started"] == workflows  # run order kept


def test_failure_releases_the_slot_and_dependents_still_start():
    workflows, dependencies = plan({"Si": ["GW"], "He": ["DFT"]})
    runner = Recorder(fail={("Si", "DFT")})
    pool = CorePool(range(2))
    with ThreadPoolExecutor(max_workers=1) as executor:
        results = run_workflows_in_parallel(workflows, dependencies, pool, 2, executor, runner)
    assert isinstance(results[("Si", "DFT")], RuntimeError)
    assert results[("Si", "GW")] == "ok Si/GW"  # the child marks its steps as skipped
    assert pool.free == {0, 1}


def test_slot_larger_than_pool_and_unscheduled_dependency():
    with pytest.raises(ValueError, match="needs 4 cores"):
        run_workflows_in_parallel([("A", "DFT")], {("A", "DFT"): None}, CorePool(range(2)), 4, None, None)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with pytest.raises(RuntimeError, match="not scheduled"):
            run_workflows_in_parallel([("A", "GW")], {("A", "GW"): ("A", "DFT")}, CorePool(range(2)), 1,
                                      executor, Recorder())


def child_workflow(workflow, cpus):  # top level: picklable for a process pool
    return (workflow, list(cpus))


def test_runs_in_child_processes():
    workflows, dependencies = plan({"Si": ["GW"], "He": ["DFT"]})
    with ProcessPoolExecutor(max_workers=2) as executor:
        results = run_workflows_in_parallel(workflows, dependencies, CorePool(range(4)), 2, executor, child_workflow)
    assert {workflow for workflow, _ in results.values()} == set(workflows)


# ---- step 5: slot-exceeded steps, CLI options, pool settings ----

import logging  # loggers for run_test / build_pool
import sys  # argv for set_cl_args
import tomllib  # results.toml

from yambo_tester.cli import set_cl_args
from yambo_tester.parallel import build_pool
from yambo_tester.runner import run_test, step_cores


def test_step_cores():
    parameters = {"mpi": True, "mpi_launcher": "mpirun", "nprocs": 2, "omp": True, "thrs": 2}
    assert step_cores({}, parameters) == 4
    assert step_cores({"nprocs": 1}, parameters) == 2
    assert step_cores({"nprocs": 4}, dict(parameters, omp=False)) == 4
    assert step_cores({"nprocs": 4}, dict(parameters, mpi=False)) == 2  # no MPI: one task


def test_steps_larger_than_the_slot_are_skipped_with_dependents(tmp_path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "tests.toml").write_text(
        '[01_small]\nexe = "missing_tool"\ndependencies = []\n'
        '[02_big]\nexe = "missing_tool"\nnprocs = 4\ndependencies = []\n'
        '[03_after_big]\nexe = "missing_tool"\ndependencies = ["02_big"]\n'
    )
    parameters = {"mpi": True, "mpi_launcher": "mpirun", "nprocs": 2, "omp": False, "thrs": 1,
                  "tollerance": 0.1, "runlevels": [], "yambo_version": "5", "executables": {}}
    test = {"name": "Demo", "type": "GW", "run_dir": run_dir}

    run_test(test, parameters, logging.getLogger("test-slot"), cpus=[0, 1])
    results = tomllib.loads((run_dir / "results.toml").read_text())
    assert results["01_small"]["returncode"] == -9999  # fits: runs (missing executable here)
    assert results["02_big"]["returncode"] == -9994
    assert results["02_big"]["skip_reason"] == "parallel-slot-exceeded"
    assert results["02_big"]["skip_message"] == "needs 4 cores, workflow slot has 2"
    assert results["03_after_big"]["returncode"] == -9995
    assert results["03_after_big"]["skip_message"] == "depends on skipped step 02_big"

    run_test(test, parameters, logging.getLogger("test-slot"))  # serial mode: no slot check
    results = tomllib.loads((run_dir / "results.toml").read_text())
    assert results["02_big"]["returncode"] == -9999


def test_cli_parallel_options(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["yambo-tester", "--parallel", "--max-cores", "8", "--cores", "0-11", "--no-bind"])
    config = set_cl_args({"parameters": {}, "parallel": {"max_cores": 0, "cores": "auto", "bind": True}})
    assert config["parameters"]["parallel"] is True
    assert config["parallel"] == {"max_cores": 8, "cores": "0-11", "bind": False}
    for key in ("max_cores", "cores", "bind"):
        assert key not in config["parameters"]

    monkeypatch.setattr(sys, "argv", ["yambo-tester"])
    config = set_cl_args({"parameters": {}, "parallel": {"max_cores": 4, "cores": "auto", "bind": True}})
    assert not config["parameters"].get("parallel")
    assert config["parallel"] == {"max_cores": 4, "cores": "auto", "bind": True}  # file values kept


def test_build_pool_limits_cores_and_checks_the_slot(monkeypatch):
    monkeypatch.setattr("yambo_tester.parallel.build_core_list", lambda spec, threshold: list(range(16)))
    monkeypatch.setattr("yambo_tester.parallel.detect_mpi_flavour", lambda launcher: "openmpi5")
    parameters = {"mpi": True, "mpi_launcher": "/opt/mpi/bin/mpirun", "nprocs": 2, "omp": False, "thrs": 1, "bind": True}
    pool, slot = build_pool({"max_cores": 8}, parameters, logging.getLogger("test-pool"))
    assert (len(pool), slot) == (8, 2)
    with pytest.raises(ValueError, match="needs 4 cores"):
        build_pool({"max_cores": 3}, dict(parameters, nprocs=4), logging.getLogger("test-pool"))


# ---- step 6: counts, outcome, summary ----

from yambo_tester.parallel import format_counts, junit_counts, outcome, summary_table


def test_junit_counts(tmp_path):
    report = tmp_path / "pytest-report.xml"
    report.write_text('<?xml version="1.0"?><testsuites><testsuite name="pytest" errors="1" failures="2" '
                      'skipped="3" tests="20"></testsuite></testsuites>')
    assert junit_counts(report) == {"passed": 14, "failed": 3, "skipped": 3}
    assert junit_counts(tmp_path / "missing.xml") == {}


def test_outcome_and_counts_text():
    ok = {"pytest": 0, "passed": 9, "failed": 0, "skipped": 1}
    bad = {"pytest": 1, "passed": 43, "failed": 5, "skipped": 0}
    assert (outcome(ok), format_counts(ok)) == ("OK", "9 passed, 1 skipped")
    assert (outcome(bad), format_counts(bad)) == ("FAILED", "43 passed, 5 failed")
    assert outcome(RuntimeError("boom")) == "ERROR"
    assert format_counts({"pytest": 4}) == "pytest exit code 4"  # no report


def test_summary_table_lists_every_workflow_in_run_order():
    workflows = [("Si", "DFT"), ("Si", "GW"), ("He", "DFT")]
    results = {("Si", "DFT"): {"pytest": 0, "passed": 9, "failed": 0, "skipped": 0},
               ("He", "DFT"): RuntimeError("crash")}
    table = summary_table(workflows, results, {("Si", "DFT"): [0, 1], ("He", "DFT"): [2, 3]},
                          {("Si", "DFT"): 30.0, ("He", "DFT"): 6.0}).splitlines()
    assert table[0].split() == ["Workflow", "Cores", "Time", "Passed", "Failed", "Skipped", "Status"]
    assert table[2].split() == ["Si/DFT", "0-1", "0.5", "min", "9", "0", "0", "OK"]
    assert table[3].split() == ["Si/GW", "-", "-", "-", "-", "-", "NOT", "RUN"]
    assert table[4].split() == ["He/DFT", "2-3", "0.1", "min", "-", "-", "-", "ERROR"]


# ---- step 7: concurrent downloads ----

from types import SimpleNamespace

from yambo_tester.parallel import download_tarballs


def test_downloads_run_concurrently_and_failures_are_cleaned(monkeypatch, tmp_path):
    active, peak = [0], [0]
    lock = threading.Lock()

    def fake_download(test, parameters, logger):
        name = f"{test['name']}_{test['type']}.tar.gz"
        if test['type'] == "GW":  # requires DFT: no tarball
            return None, None
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        (tmp_path / name).write_text("partial" if test['name'] == "Bad" else "data")
        with lock:
            active[0] -= 1
        return tmp_path / name, SimpleNamespace(returncode=8 if test['name'] == "Bad" else 0)

    monkeypatch.setattr("yambo_tester.parallel.download_workflow_tarball", fake_download)
    good = [("A", "DFT"), ("B", "DFT"), ("C", "DFT"), ("A", "GW")]
    download_tarballs(good, {w: {} for w in good}, logging.getLogger("dl"))
    assert peak[0] == 3  # the three tarballs at the same time

    workflows = good + [("Bad", "DFT")]
    with pytest.raises(RuntimeError, match=r"Bad/DFT \(Bad_DFT.tar.gz, wget exit code 8\)"):
        download_tarballs(workflows, {w: {} for w in workflows}, logging.getLogger("dl"))
    assert not (tmp_path / "Bad_DFT.tar.gz").exists()  # partial file removed
    assert (tmp_path / "A_DFT.tar.gz").exists()


def test_validation_reports_slot_exceeded_steps_as_skipped(tmp_path):
    import subprocess
    from pathlib import Path
    from yambo_tester import runner

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "tests.toml").write_text(
        '[02_big]\nexe = "yambo"\noutput = "02_big"\nnprocs = 4\ndependencies = []\n'
        '[02_big.reference]\n"REFERENCE/Y5/o-02_big.qp" = ["o-02_big.qp"]\n'
        '"REFERENCE/Y5/r-02_big_gw0" = ["Game Over & Game summary"]\n'
    )
    parameters = {"mpi": True, "mpi_launcher": "mpirun", "nprocs": 2, "omp": False, "thrs": 1,
                  "tollerance": 0.1, "runlevels": [], "yambo_version": "5", "executables": {"yambo": "/bin/true"}}
    run_test({"name": "Demo", "type": "GW", "run_dir": run_dir}, parameters, logging.getLogger("test-slot"), cpus=[0, 1])

    validation = Path(runner.__file__).parent / "tests"
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", f"--rundir={run_dir}", str(validation)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "3 skipped" in result.stdout
    assert "Step skipped in parallel mode: needs 4 cores, workflow slot has 2" in result.stdout
