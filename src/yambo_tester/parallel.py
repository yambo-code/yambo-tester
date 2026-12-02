# Copyright (c) 2025 Nicola Spallanzani
# Licensed under the MIT License. See LICENSE file for details.
"""Run workflows in parallel on disjoint core slots (docs/ai-dev/parallel-workflows_plan.md).

The parent process owns the dependency graph, the core pool and the console. Each workflow
runs in its own child process (the executor) on the CPUs reserved for it, and gives them back
when it ends.
"""

import functools  # picklable task with its parameters
import os  # file descriptors of the child console
import sys  # stdout/stderr of the child
import time  # elapsed time per workflow
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, ThreadPoolExecutor, wait  # children, downloads
from pathlib import Path  # console files
from xml.etree import ElementTree  # pytest JUnit report

from .launcher import NO_BINDING_FLAVOURS, detect_mpi_flavour  # warning when binding is not possible
from .log import setup_stream_logger  # child main logger -> console file
from .resources import CorePool, build_core_list, format_cpu_list, read_cpu_topology  # core pool
from .runner import download_workflow_tarball, run_pytest, run_test, setup_rundir, step_cores  # the serial path, reused

MAX_DOWNLOADS = 4  # tarballs fetched at the same time


def workflow_dependencies(workflows, requires_of):
    """Map each workflow (name, type) to the workflow it waits for, or None.

    `workflows` is the run order from selection.expand_workflow_requirements(), which already
    contains every required workflow; `requires_of(name, type)` returns the required type.
    """
    selected = set(workflows)
    dependencies = {}
    for name, workflow_type in workflows:
        required = requires_of(name, workflow_type)
        dependencies[(name, workflow_type)] = (name, required) if required and (name, required) in selected else None
    return dependencies


def run_workflows_in_parallel(workflows, dependencies, pool, slot, executor, run_workflow, on_event=None, results=None):
    """Run `workflows` with at most len(pool) // slot of them at once; return {workflow: result}.

    - A workflow starts when the workflow it requires has finished, whatever its outcome: the
      child marks its steps as skipped when the required workflow failed (`-9996`).
    - Ready workflows start in run order; one that does not get a slot waits for the next free one.
    - `run_workflow(workflow, cpus)` is submitted to `executor`; its return value (or the
      exception it raised) is the result of that workflow.
    - `on_event(kind, workflow, cpus, result=None, elapsed=None)` is called with kind "started"
      and "finished", in the parent process.
    - `results`, if given, is filled as workflows finish (still useful after Ctrl-C).
    """
    if slot > len(pool):
        raise ValueError(f"A workflow needs {slot} cores but the pool has {len(pool)}.")
    notify = on_event or (lambda *args, **kwargs: None)
    pending = list(workflows)  # not started, in run order
    running = {}  # future -> (workflow, cpus, start time)
    results = {} if results is None else results  # finished workflows
    try:
        while pending or running:
            for workflow in list(pending):  # start what is ready, in order
                required = dependencies.get(workflow)
                if required is not None and required not in results:  # still waiting for it
                    continue
                cpus = pool.acquire(slot)
                if cpus is None:  # no free slot: wait for a running workflow
                    break
                pending.remove(workflow)
                running[executor.submit(run_workflow, workflow, cpus)] = (workflow, cpus, time.monotonic())
                notify("started", workflow, cpus)
            if not running:  # pending workflows that can never start
                waiting = ", ".join(f"{n}/{t}" for n, t in pending)
                raise RuntimeError(f"Workflows waiting for a workflow that is not scheduled: {waiting}.")
            finished, _ = wait(running, return_when=FIRST_COMPLETED)
            for future in sorted(finished, key=lambda f: running[f][2]):  # in start order
                workflow, cpus, start = running.pop(future)
                pool.release(cpus)
                try:
                    result = future.result()
                except Exception as exc:  # a crashed child must not stop the other workflows
                    result = exc
                results[workflow] = result
                notify("finished", workflow, cpus, result=result, elapsed=time.monotonic() - start)
    except KeyboardInterrupt:  # stop starting workflows; running children get the same SIGINT
        for future in running:
            future.cancel()
        executor.shutdown(wait=False, cancel_futures=True)
        raise
    return results


def console_path(parameters, workflow):
    """Console file of a workflow in the scratch run directory."""
    name, workflow_type = workflow
    return Path(parameters['scratch_test']) / f"{name}_{workflow_type}.console.log"


def run_workflow_child(workflow, cpus, parameters, console_file):
    """Run one workflow in a child process on `cpus`, writing its console output to `console_file`.

    Same path as the serial loop (setup_rundir, run_test, run_pytest); stdout, stderr and the
    main logger go to `console_file`. Returns the pytest exit code and the run directory.
    """
    name, workflow_type = workflow
    Path(console_file).parent.mkdir(parents=True, exist_ok=True)
    with open(console_file, "w", buffering=1) as console:
        os.dup2(console.fileno(), 1)  # file descriptors too: anything printed by libraries
        os.dup2(console.fileno(), 2)
        sys.stdout = sys.stderr = console
        logger = setup_stream_logger(console)
        logger.info(f"[{name}/{workflow_type}] Starting test on cores {format_cpu_list(cpus)}")
        test = {'name': name, 'type': workflow_type}
        test['test_dir'], test['run_dir'] = setup_rundir(test, parameters, logger)
        local_logger = run_test(test, parameters, logger, verbose=parameters['verbose'], cpus=list(cpus))
        code = run_pytest(test, local_logger, verbose=parameters['verbose'])
        logger.info(f"[{name}/{workflow_type}] Finished test")
    counts = junit_counts(Path(test['run_dir']) / "pytest-report.xml")
    return {"pytest": int(code), "run_dir": str(test['run_dir']), **counts}


def junit_counts(report):
    """passed/failed/skipped counts from a pytest JUnit XML report (xfail counts as skipped)."""
    try:
        suite = ElementTree.parse(report).getroot()
    except (OSError, ElementTree.ParseError):
        return {}
    suites = [suite] if suite.tag == "testsuite" else suite.findall("testsuite")
    total = {key: sum(int(s.get(key, 0)) for s in suites) for key in ("tests", "failures", "errors", "skipped")}
    failed = total["failures"] + total["errors"]
    return {"passed": total["tests"] - failed - total["skipped"], "failed": failed, "skipped": total["skipped"]}


def outcome(result):
    """One-word status of a finished workflow."""
    if isinstance(result, Exception):
        return "ERROR"
    if result.get("failed") or result.get("pytest"):
        return "FAILED"
    return "OK"


def format_counts(result):
    """"9 passed, 1 skipped" style text, or the error of a crashed workflow."""
    if isinstance(result, Exception):
        return f"error: {result!r}"
    parts = [f"{result[key]} {key}" for key in ("passed", "failed", "skipped") if result.get(key)]
    return ", ".join(parts) or f"pytest exit code {result.get('pytest')}"


def summary_table(workflows, results, cores, elapsed):
    """Final table: one row per workflow, in run order."""
    rows = [("Workflow", "Cores", "Time", "Passed", "Failed", "Skipped", "Status")]
    for workflow in workflows:
        result = results.get(workflow)
        if result is None:  # never started (interrupted)
            rows.append((f"{workflow[0]}/{workflow[1]}", "-", "-", "-", "-", "-", "NOT RUN"))
            continue
        counts = {} if isinstance(result, Exception) else result
        rows.append((f"{workflow[0]}/{workflow[1]}", format_cpu_list(cores[workflow]),
                     f"{elapsed[workflow] / 60:.1f} min",
                     *(str(counts.get(key, "-")) for key in ("passed", "failed", "skipped")), outcome(result)))
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    lines = ["  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip() for row in rows]
    lines.insert(1, "  ".join("-" * width for width in widths))
    return "\n".join(lines)


def build_pool(settings, parameters, logger):
    """Core pool and slot size for --parallel from the [parallel] settings."""
    cpus = build_core_list(settings.get('cores', "auto"), float(settings.get('busy_threshold', 50.0)))
    max_cores = int(settings.get('max_cores') or 0)
    if max_cores > 0:
        cpus = cpus[:max_cores]  # lowest free cores first
    pool = CorePool(cpus, read_cpu_topology(cpus))
    slot = step_cores({}, parameters)  # global nprocs x thrs
    if slot > len(pool):
        raise ValueError(f"--parallel: a workflow needs {slot} cores (nprocs x thrs) but only "
                         f"{len(pool)} are available ({format_cpu_list(cpus) or 'none'}).")
    logger.info(f"Parallel mode: cores {format_cpu_list(cpus)}, {slot} per workflow, "
                f"up to {len(pool) // slot} workflows at once")
    if not parameters.get('bind', True):
        logger.warning("Parallel mode without binding (bind = false): concurrent workflows may share cores")
    elif parameters.get('mpi') and parameters.get('mpi_launcher'):
        flavour = detect_mpi_flavour(str(parameters['mpi_launcher']))
        if flavour in NO_BINDING_FLAVOURS:
            logger.warning(f"Parallel mode: no binding flags for mpi_launcher {parameters['mpi_launcher']} "
                           f"({flavour}); concurrent workflows may share cores")
    return pool, slot


def download_tarballs(workflows, workflow_parameters, logger, max_downloads=MAX_DOWNLOADS):
    """Fetch the missing tarballs of `workflows` concurrently, before any workflow starts.

    Workflows without a tarball (`requires`, unsupported Yambo version) and tarballs already in
    the cache are skipped by download_workflow_tarball(). A failed download removes the partial
    file (wget -O creates it) and raises after all downloads ended, naming every failure.
    """
    def fetch(workflow):
        test = {'name': workflow[0], 'type': workflow[1]}
        tar_file, process = download_workflow_tarball(test, workflow_parameters[workflow], logger)
        return workflow, tar_file, process.returncode if process is not None else 0

    with ThreadPoolExecutor(max_workers=max_downloads) as executor:
        fetched = list(executor.map(fetch, workflows))
    failed = []
    for workflow, tar_file, code in fetched:
        if code != 0:
            if tar_file is not None and Path(tar_file).exists():
                Path(tar_file).unlink()  # do not leave a broken tarball in the cache
            failed.append(f"{workflow[0]}/{workflow[1]} ({Path(tar_file).name}, wget exit code {code})")
    if failed:
        raise RuntimeError("Download failed: " + "; ".join(failed))


def run_workflow_in_slot(workflow, cpus, workflow_parameters):
    """Executor task: run `workflow` with its own parameters (picklable, top level)."""
    parameters = workflow_parameters[workflow]
    return run_workflow_child(workflow, cpus, parameters, console_path(parameters, workflow))


def run_parallel(workflows, requires_of, workflow_parameters, settings, parameters, logger):
    """--parallel: run `workflows` concurrently; `workflow_parameters[workflow]` are the parameters
    of each one (runlevels already adjusted). Logs each workflow's console when it ends."""
    bind = bool(settings.get('bind', True))
    parameters = dict(parameters, bind=bind)
    pool, slot = build_pool(settings, parameters, logger)
    download_tarballs(workflows, workflow_parameters, logger)  # all at once, before the workflows
    dependencies = workflow_dependencies(workflows, requires_of)
    per_workflow = {workflow: dict(workflow_parameters[workflow], bind=bind) for workflow in workflows}
    total = len(workflows)
    index = {workflow: i for i, workflow in enumerate(workflows, start=1)}  # [i/N] = position in run order
    cores, elapsed_time = {}, {}  # for the summary table

    def on_event(kind, workflow, cpus, result=None, elapsed=None):
        label = f"[{index[workflow]}/{total}] {workflow[0]}/{workflow[1]}"
        if kind == "started":
            cores[workflow] = cpus
            logger.info(f"{label} started on cores {format_cpu_list(cpus)}")
            return
        elapsed_time[workflow] = elapsed
        console = console_path(parameters, workflow)
        if console.exists():  # the whole workflow output as one block
            logger.info(f"===== {label} =====\n{console.read_text().rstrip()}\n===== end of {label} =====")
        logger.info(f"{label} finished in {elapsed / 60:.1f} min: {outcome(result)}, {format_counts(result)}")

    run_one = functools.partial(run_workflow_in_slot, workflow_parameters=per_workflow)
    results = {}
    try:
        with ProcessPoolExecutor(max_workers=max(1, len(pool) // slot), max_tasks_per_child=1) as executor:
            run_workflows_in_parallel(workflows, dependencies, pool, slot, executor, run_one,
                                      on_event=on_event, results=results)
    finally:  # also after Ctrl-C: what ran and what did not
        logger.info("Summary\n" + summary_table(workflows, results, cores, elapsed_time))
    return results
