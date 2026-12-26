# Copyright (c) 2025 Nicola Spallanzani
# Licensed under the MIT License. See LICENSE file for details.

import os
import toml
import shutil
import pytest
import tomllib
import tarfile
import traceback
import contextlib
import subprocess
from pathlib import Path
import importlib.resources
from .log import setup_test_logger
from .report import PYTEST_LOG, ResultCollector, exit_text, write_failures  # result of a workflow
from .config import get_executable
from .download import download_test, sha256sum
from .variants import load_variant, rewrite_input  # development-branch input dialects
from .launcher import binding_args, detect_mpi_flavour  # parallel mode: core binding
from .template_expansion import expand_workflow_templates, workflow_uses_templates
from .versioning import (
    DEFAULT_YAMBO_VERSION,
    resolve_workflow_metadata,  # workflow metadata (requires) with version overlay
    resolve_workflow_tarball_url,
    workflow_steps_for_version,
    workflow_supports_version,
)
from .selection import (
    DEPENDENCY_FAILED_REASON,
    DEPENDENCY_FAILED_RETURNCODE,
    MISSING_EXECUTABLE_REASON,
    MISSING_EXECUTABLE_RETURNCODE,
    RUNLEVEL_FILTER_REASON,
    RUNLEVEL_FILTER_RETURNCODE,
    SLOT_EXCEEDED_REASON,
    SLOT_EXCEEDED_RETURNCODE,
    STEP_SKIP_REASON,
    STEP_SKIP_RETURNCODE,
    UNSUPPORTED_VERSION_REASON,
    UNSUPPORTED_VERSION_RETURNCODE,
    selected_step_names,
    step_skip_message,
)


def step_sort_key(item):
    name, run = item
    return run.get('input', name)


def order_steps(config):
    """
    Return the workflow steps in execution order.

    Steps are sorted with step_sort_key (input name when available), then moved
    after their declared dependencies: an a2y step whose input is "DB/x.nc" sorts
    after "01_init" but must run before it.
    """
    pending = sorted(config.items(), key=step_sort_key)
    names = {name for name, _ in pending}
    ordered, done = [], set()
    while pending:
        for i, (name, run) in enumerate(pending):
            deps = [d for d in run.get('dependencies', []) if d in names]
            if all(d in done for d in deps):
                ordered.append(pending.pop(i))
                done.add(name)
                break
        else:
            # dependency cycle: keep the remaining sorted order
            ordered.extend(pending)
            break
    return ordered


def thread_env(parameters):
    """Environment of the yambo runs, with the threads per MPI task always set."""
    env = os.environ.copy()  # inherit the user environment
    # threaded libraries (e.g. OpenBLAS with OpenMP) start one thread per core in every MPI task when
    # OMP_NUM_THREADS is unset: with an MPI-only yambo that oversubscribes the cores (Si FF: 2 s -> 16 min)
    env["OMP_NUM_THREADS"] = str(parameters['thrs'] if parameters.get('omp') else 1)  # yambo OpenMP: thrs; else 1
    return env  # for subprocess


def stdout_filename(step_name):
    return f"{step_name}.stdout"


def step_cores(run, parameters):
    """Cores a step uses: its MPI tasks (step nprocs, else the global one) x OpenMP threads."""
    nprocs = run.get('nprocs', parameters['nprocs']) if parameters.get('mpi') and parameters.get('mpi_launcher') else 1
    thrs = parameters['thrs'] if parameters.get('omp') else 1
    return int(nprocs) * int(thrs)


def build_run_command(run, parameters, cpus=None):
    """Command line of a step; `cpus` (parallel mode) binds it to the CPUs of its workflow slot."""
    cmd = []
    use_mpi = bool(parameters['mpi'] and parameters['mpi_launcher'])
    if cpus and parameters.get('bind', True):  # parallel mode: pin the step to its slot
        flavour = detect_mpi_flavour(str(parameters['mpi_launcher'])) if use_mpi else None
        thrs = parameters['thrs'] if parameters.get('omp') else 1  # cores per rank
        prefix, mpi_args = binding_args(flavour, cpus, thrs)
    else:
        prefix, mpi_args = [], []
    cmd.extend(prefix)  # taskset -c <cpus>, if any
    if use_mpi:
        nprocs = run.get('nprocs', parameters['nprocs'])
        np_flag = '-n' if Path(str(parameters['mpi_launcher'])).name == 'srun' else '-np'  # srun takes -n, not -np
        cmd.extend([str(parameters['mpi_launcher']), np_flag, str(nprocs)])  # launcher and task count
        cmd.extend(mpi_args)  # binding flags of the detected MPI
    executable = get_executable(parameters, run['exe'])
    if executable is None:
        raise FileNotFoundError(f"{run['exe']}: executable not available.")
    cmd.append(str(executable))
    cmd.extend(step_arguments(run))
    return cmd


def step_arguments(run):
    """Arguments of a step after its executable: options, input (-F or `input_flag`), -I, -J/-C."""
    args = str(run.get('options', '')).split()  # e.g. pw.x "-nk 2" (benchmark QE steps)
    if run.get('input'):
        args.extend([str(run.get('input_flag', '-F')), str(run['input'])])  # pw.x takes -input
    if run.get('input_dir'):
        args.extend(['-I', str(run['input_dir'])])
    flags = ""
    if run.get('flags'):
        flags = f",{run['flags']}"
    if run.get('output'):
        args.extend(['-J', str(run['output']) + flags, '-C', str(run['output'])])
    return args


def command_reference_output(std_out, run, run_dir):
    return std_out


def source_workflow_config(test, parameters):
    config_path = parameters['tests_dir'].joinpath(test['name'], test['type'], "tests.toml")
    if not config_path.exists():
        raise FileNotFoundError(f"{config_path} not available")
    with open(config_path, "rb") as f:
        return tomllib.load(f)


def workflow_requires(test, parameters):
    """
    Return the workflow type required by a workflow (its ``requires`` metadata), or None.

    The value is resolved from the source tests.toml after the version overlay.
    """
    workflow_config = source_workflow_config(test, parameters)
    yambo_version = parameters.get('yambo_version') or DEFAULT_YAMBO_VERSION
    return resolve_workflow_metadata(workflow_config, yambo_version).get('requires') or None


def parameters_with_workflow_download_link(test, parameters, logger):
    workflow_config = source_workflow_config(test, parameters)
    yambo_version = parameters.get('yambo_version') or DEFAULT_YAMBO_VERSION
    if not workflow_supports_version(workflow_config, yambo_version):
        logger.debug(f"[{test['name']}/{test['type']}] skipped download for unsupported Yambo version {yambo_version}")
        return None
    requires = resolve_workflow_metadata(workflow_config, yambo_version).get('requires')
    if requires:  # starts from the SAVE of the required workflow: no tarball
        logger.debug(f"[{test['name']}/{test['type']}] no tarball: requires {test['name']}/{requires}")
        return None

    download_link = resolve_workflow_tarball_url(workflow_config, yambo_version, parameters)
    if not download_link:
        raise ValueError(
            f"No tarball_url metadata or explicit download_link for {test['name']}/{test['type']}."
        )

    resolved = dict(parameters)
    resolved['download_link'] = download_link
    logger.debug(f"[{test['name']}/{test['type']}] download_link: {download_link}")
    return resolved


def download_workflow_tarball(test, parameters, logger):
    resolved_parameters = parameters_with_workflow_download_link(test, parameters, logger)
    if resolved_parameters is None:
        return None, None
    return download_test(test['name'], test['type'], resolved_parameters, logger)


def required_workflow_problem(required_dir):
    """
    Return why the required workflow in ``required_dir`` cannot provide its SAVE, or None.

    The required workflow must have run (results.toml), every step must have
    returned 0 (skips included: a skipped conversion leaves no SAVE), and the
    SAVE directory must exist.
    """
    results_file = required_dir.joinpath("results.toml")
    if not results_file.exists():
        return f"{results_file} not available"
    with open(results_file, "rb") as f:
        results = tomllib.load(f)
    for name, info in results.items():
        if isinstance(info, dict) and info.get("returncode", 0) != 0:
            return f"step {name} returned {info['returncode']}"
    if not required_dir.joinpath("SAVE").is_dir():
        return f"{required_dir.joinpath('SAVE')} not available"
    return None


def copy_required_save(test, test_dir, run_dir, requires, logger):
    """
    Copy the SAVE of the required workflow into the run directory.

    The SAVE is copied, not linked: later steps (e.g. init) write into it.
    When the required workflow failed, mark the test with
    ``required_workflow_failed`` so that run_test skips every step.
    """
    this_test = f"[{test['name']}/{test['type']}]"
    required = f"{test['name']}/{requires}"
    required_dir = test_dir.joinpath(requires)
    problem = required_workflow_problem(required_dir)
    if problem:
        logger.warning(f"{this_test} required workflow {required} not usable: {problem}")
        test['required_workflow_failed'] = required
        return
    shutil.copytree(required_dir.joinpath("SAVE"), run_dir.joinpath("SAVE"), symlinks=True)
    logger.debug(f"{this_test} Copied SAVE from {required}")


def setup_rundir(test, parameters, logger):
    """
    Prepare the test environment.

    Within the scratch directory, create a subdirectory named after the test and a random suffix.
    Copy the input and reference files associated with the test type. Check whether the test
    tarball needs to be downloaded and extract it into the test directory.

    :param test: dict containing metadata for the test.
    :param parameters: dict containg parameters metadata.
    :param logger: main logger instance.
    :return: tuple containing the Path to the created test directory and run directory.
    """
    this_test = f"[{test['name']}/{test['type']}]"

    try:
        if not parameters['scratch_test'].exists():
            parameters['scratch_test'].mkdir(exist_ok=True)
        test_dir = parameters['scratch_test'].joinpath(test['name'])
        test_dir.mkdir(exist_ok=True)
        logger.debug(f"Working in {test_dir}")
    except:
        logger.error(f"Not able to create runtest folder into {parameters['scratch_test']}")
        raise

    try:
        src_dir = parameters['tests_dir'].joinpath(test['name'], test['type'])
        run_dir = shutil.copytree(src_dir, test_dir.joinpath(test['type']))
        logger.debug(f"Copied input and reference files from {src_dir} to {run_dir}")
    except:
        logger.error(f"Copying input and reference files from {src_dir} to {run_dir}")
        raise

    local_config = run_dir.joinpath("tests.toml")
    if local_config.exists():
        logger.debug(f"{this_test} Using local tests.toml")
        with open(local_config, "rb") as f:
            config = tomllib.load(f)
        if workflow_uses_templates(config):
            config = expand_workflow_templates(config, workflow_file=local_config)
            with open(local_config, "w") as f:
                toml.dump(config, f)
            logger.debug(f"{this_test} Expanded workflow step templates in scratch tests.toml")
    else:
        logger.error(f"{local_config} not available")
        raise FileNotFoundError(f"{local_config} not available") 

    yambo_version = parameters.get('yambo_version') or DEFAULT_YAMBO_VERSION
    requires = resolve_workflow_metadata(config, yambo_version).get('requires')
    if workflow_supports_version(config, yambo_version) and requires:  # no tarball: start from the required SAVE
        copy_required_save(test, test_dir, run_dir, requires, logger)
    elif workflow_supports_version(config, yambo_version):
        tar_file, process = download_workflow_tarball(test, parameters, logger)
        try:
            if process is not None:
                retcode = process.wait()
                if retcode != 0:
                    raise RuntimeError(f"Download of tarball {tar_file} failed.")
            if not parameters['nochecksum']:
                if not config['sha256'] == sha256sum(tar_file):
                    logger.error(f"SHA-256 mismatch for file '{tar_file.name}'.")
                    raise ValueError(f"SHA-256 mismatch for file '{tar_file.name}'.")
            with tarfile.open(tar_file) as tar:
                tar.extractall(path=test_dir)
            logger.debug(f"Extracted tarball")
        except RuntimeError as e:
            logger.error(e)
            raise e
        except Exception as e:
            logger.error(f"Unable to extract the tarball into {test_dir}")
            raise e
    else:
        logger.debug(f"{this_test} skipped tarball extraction for unsupported Yambo version {yambo_version}")

    return test_dir, run_dir


def run_test(test, parameters, logger, verbose=False, cpus=None):
    """Run the steps of a workflow; `cpus` (parallel mode) is the core slot of the workflow."""
    this_test = f"[{test['name']}/{test['type']}]"
    local_logger = setup_test_logger(test['run_dir'])

    local_config = test['run_dir'].joinpath("tests.toml")
    with open(local_config, "rb") as f:
        workflow_config = tomllib.load(f)

    SAVE_converted = test['run_dir'].joinpath('SAVE_converted')
    SAVE = test['run_dir'].joinpath('SAVE')
    if SAVE_converted.exists():
        oldSAVE = SAVE.rename(test['run_dir'].joinpath('oldSAVE'))
        SAVE = SAVE_converted.rename(SAVE)

    yambo_version = parameters.get('yambo_version') or DEFAULT_YAMBO_VERSION
    variant = parameters.get('yambo_variant') or ""  # development-branch dialect, if any
    config = workflow_steps_for_version(workflow_config, yambo_version, variant)  # "<major>-<variant>" overlay on top
    results = {
        "tollerance": parameters['tollerance'],
        "yambo_version": yambo_version,
        "yambo_variant": variant,  # read back by test_reference
        "yambo_build": f"{parameters.get('revision', '')} {parameters.get('hash', '')}".strip(),  # traceability: Revision Hash of yambo -h
    }

    if not workflow_supports_version(workflow_config, yambo_version):
        for name, run in config.items():
            results[name] = {
                "returncode": UNSUPPORTED_VERSION_RETURNCODE,
                "cmd": '',
                "stdout": None,
                "stderr": None,
                "run_dir": str(test['run_dir']),
                "skip_reason": UNSUPPORTED_VERSION_REASON,
                "runlevel": run.get("runlevel", ""),
            }
        with open(test['run_dir'].joinpath("results.toml"), "w") as f:
            toml.dump(results, f)
        local_logger.info(f"{this_test} skipped for unsupported Yambo version {yambo_version}")
        return local_logger

    if test.get('required_workflow_failed'):  # set by setup_rundir: no SAVE to start from
        for name, run in config.items():
            results[name] = {
                "returncode": DEPENDENCY_FAILED_RETURNCODE,
                "cmd": '',
                "stdout": None,
                "stderr": None,
                "run_dir": str(test['run_dir']),
                "skip_reason": DEPENDENCY_FAILED_REASON,
                "runlevel": run.get("runlevel", ""),
            }
        with open(test['run_dir'].joinpath("results.toml"), "w") as f:
            toml.dump(results, f)
        local_logger.info(f"{this_test} skipped: required workflow {test['required_workflow_failed']} failed")
        return local_logger

    subtests = order_steps(config) # input sorting when available, after the dependencies
    rules = load_variant(variant, yambo_version)  # variant input rules ({} without variant)
    for _, run in subtests:  # every step
        if rules and str(run.get('exe', '')).startswith('yambo') and run.get('input') and (test['run_dir'] / run['input']).is_file():  # yambo inputs only
            rewrite_input(test['run_dir'] / run['input'], rules)  # runlevels of the variant, in the scratch copy
    selected_names = selected_step_names(config, parameters.get('runlevels', []))

    # For OpenMP pralallelization
    env = thread_env(parameters)  # OMP_NUM_THREADS always set (threaded BLAS/FFT libraries too)

    # Loop that launches the subtests
    skipped = {}  # steps skipped by tests.toml (skip = "<reason>"), and their dependents
    for name, run in subtests:
        skip_message = step_skip_message(name, run, skipped)
        if skip_message:
            skipped[name] = skip_message
            results[name] = {
                "returncode": STEP_SKIP_RETURNCODE,
                "cmd": '',
                "stdout": None,
                "stderr": None,
                "run_dir": str(test['run_dir']),
                "skip_reason": STEP_SKIP_REASON,
                "skip_message": skip_message,
                "runlevel": run.get("runlevel", ""),
            }
            local_logger.info(f"{name} skipped: {skip_message}")
        elif name not in selected_names:
            results[name] = {
                "returncode": RUNLEVEL_FILTER_RETURNCODE,
                "cmd": '',
                "stdout": None,
                "stderr": None,
                "run_dir": str(test['run_dir']),
                "skip_reason": RUNLEVEL_FILTER_REASON,
                "runlevel": run.get("runlevel", ""),
            }
            local_logger.info(f"{name} skipped by runlevel selection")
        elif cpus and step_cores(run, parameters) > len(cpus):  # parallel mode: does not fit the slot
            message = f"needs {step_cores(run, parameters)} cores, workflow slot has {len(cpus)}"
            skipped[name] = message  # its dependents are skipped too
            results[name] = {
                "returncode": SLOT_EXCEEDED_RETURNCODE,
                "cmd": '',
                "stdout": None,
                "stderr": None,
                "run_dir": str(test['run_dir']),
                "skip_reason": SLOT_EXCEEDED_REASON,
                "skip_message": message,
                "runlevel": run.get("runlevel", ""),
            }
            local_logger.warning(f"{name} skipped: {message}")
            logger.warning(f"{this_test} {name} skipped: {message}")
        elif get_executable(parameters, run['exe']):
            
            # Execution of any actions
            if run.get('actions', False):
                for action in run["actions"]:
                    cmd = action.strip().split()
                    if cmd[0] == "mkdir":
                        args = [a for a in cmd[1:] if a != "-p"]  # legacy "mkdir -p DIR"
                        assert len(args) == 1, f"Action 'mkdir' requires one directory, {len(args)} provided."
                        test['run_dir'].joinpath(args[0]).mkdir(parents=True, exist_ok=True)
                    elif cmd[0] == "cp" and len(cmd) == 4 and cmd[1] in ("-r", "-R"):  # legacy "cp -r SRC DST"
                        src, dst = test['run_dir'] / cmd[2], test['run_dir'] / cmd[3]
                        if dst.is_dir():  # as cp: copy into an existing directory
                            dst = dst / src.name
                        if src.is_dir():
                            shutil.copytree(src, dst, symlinks=True)
                        else:
                            shutil.copy(src, dst)
                    elif cmd[0] == "cp":
                        assert len(cmd) == 3, f"Action 'cp' require 3 elements, {len(cmd)} provided."
                        if not test['run_dir'].glob(cmd[1]): local_logger.warning(f"No files found for action: {action}")
                        for f in test['run_dir'].glob(cmd[1]):
                            shutil.copy(Path(f), test['run_dir'].joinpath(cmd[2]))
                            #ret_action = Path(f).copy_into(test['run_dir'].joinpath(cmd[2]))
                    else:
                        ret_action = subprocess.run(cmd, shell=False, cwd=str(test['run_dir']))
                        if ret_action.returncode != 0:
                            local_logger.warning(f"{this_test} action failed: {cmd}")

            # Generation of the command line for the test
            cmd = build_run_command(run, parameters, cpus)

            # Launching the test
            logger.info(f"{this_test} Launching {name}")
            local_logger.info(f"{' '.join(cmd)}")
            process = subprocess.Popen(
                cmd,
                cwd = str(test['run_dir']),
                stdout = subprocess.PIPE,
                stderr = subprocess.PIPE,
                text = True,
                shell = False,
                env = env
            )
            std_out, std_err = process.communicate()
            stdout_file = test['run_dir'].joinpath(stdout_filename(name))
            stdout_file.write_text(command_reference_output(std_out, run, test['run_dir']))
            if verbose: local_logger.info(std_out.strip())
            if std_err: local_logger.error(std_err)
            if process.returncode != 0:  # reported at once: the next steps may be long
                logger.error(f"{this_test} FAILED {name}: {exit_text(process.returncode)}")
    
            # Run info
            results[name] = {
                "returncode": process.returncode,
                "cmd": ' '.join(cmd),
                "stdout": std_out,
                "stdout_file": stdout_file.name,
                "stderr": std_err,
                "run_dir": str(test['run_dir']),
                "runlevel": run.get("runlevel", ""),
            }
            
        else:
            # Run skipped
            results[name] = {
                "returncode": MISSING_EXECUTABLE_RETURNCODE,
                "cmd": '',
                "stdout": None,
                "stderr": None,
                "run_dir": str(test['run_dir']),
                "skip_reason": MISSING_EXECUTABLE_REASON,
                "runlevel": run.get("runlevel", ""),
            }

    with open(test['run_dir'].joinpath("results.toml"), "w") as f:
        toml.dump(results, f)
        
    return local_logger


def run_pytest(test, local_logger, verbose=False, collector=None):
    """Validate a workflow with pytest and return the exit code.

    The pytest output goes to pytest.log in the run directory, and also to the screen with
    ``verbose``. ``collector`` (report.ResultCollector) receives the results.
    """
    args = []

    if verbose:
        args.append("-vv")
    else:
        args.append("-q")
    local_logger.info(f"[{test['name']}/{test['type']}] Start checking results with pytest")

    #validation_tests_dir = Path(__file__).parent / "tests"
    validation_tests_dir = importlib.resources.files("yambo_tester") / "tests"

    if not validation_tests_dir.exists():
        local_logger.error(f"Validation tests directory not found: {validation_tests_dir}")
        raise FileNotFoundError(validation_tests_dir)

    # Pytest report in JUnit XML
    report_path = Path(test['run_dir']) / "pytest-report.xml"
    args.append(f"--junitxml={report_path}")

    args.append(f"--rundir={test['run_dir']}")
    # Run pytest in the tests folder of the package
    pytest_log = Path(test['run_dir']) / PYTEST_LOG
    with open(pytest_log, "w") as out, contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = pytest.main(args + [str(validation_tests_dir)], plugins=[collector] if collector else [])
    if verbose:
        print(pytest_log.read_text(errors="replace"), flush=True)
    return code


def run_workflow(workflow, parameters, logger, cpus=None):
    """Run and validate a workflow; return its result (see report.py). Used by serial and parallel runs.

    An error (e.g. a failed download) ends only this workflow: it is part of the result.
    """
    name, workflow_type = workflow
    label = f"{name}/{workflow_type}"
    verbose = parameters.get('verbose', False)
    test = {'name': name, 'type': workflow_type}
    try:
        test['test_dir'], test['run_dir'] = setup_rundir(test, parameters, logger)
        local_logger = run_test(test, parameters, logger, verbose=verbose, cpus=cpus)
        collector = ResultCollector(test['run_dir'])
        result = collector.result(run_pytest(test, local_logger, verbose=verbose, collector=collector))
    except Exception:
        run_dir = test.get('run_dir') or Path(parameters['scratch_test']) / name / workflow_type
        result = {"run_dir": str(run_dir), "error": traceback.format_exc()}
    try:
        result["failures_file"] = write_failures(label, result, result["run_dir"])
    except OSError as e:  # e.g. disk full: the other workflows must not stop
        logger.error(f"[{label}] failures file not written: {e}")
        result["failures_file"] = None
    return result


if __name__ == '__main__':
    pass
