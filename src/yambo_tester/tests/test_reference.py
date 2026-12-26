# Copyright (c) 2025 Nicola Spallanzani
# Licensed under the MIT License. See LICENSE file for details.

import pytest
import tomllib
import warnings
from glob import glob
from pathlib import Path
from yambo_tester.check_algorithms import parse_check_spec
from yambo_tester.reference_compare import (
    TOO_LARGE,
    assert_close_significant,
    assert_finite_output,
    compare_reference_column_to_netcdf_variables,
    compare_text_output,
    is_database_reference,
    is_report_reference,
    is_text_output_reference,
    load_text_output_data,
    reference_basename,
    resolve_reference_path,
)
from yambo_tester.log import get_test_logger
from yambo_tester.selection import (
    DEPENDENCY_FAILED_RETURNCODE,
    MISSING_EXECUTABLE_RETURNCODE,
    RUNLEVEL_FILTER_RETURNCODE,
    SLOT_EXCEEDED_RETURNCODE,
    STEP_SKIP_RETURNCODE,
    UNSUPPORTED_VERSION_RETURNCODE,
)
from yambo_tester.versioning import DEFAULT_YAMBO_VERSION, workflow_steps_for_version

METADATA_KEYS = {"sha256"}


def normalize_reference(reference):
    """
    Return a uniform reference spec from either the legacy list syntax or
    metadata-rich TOML table syntax.
    """
    if isinstance(reference, dict):
        path = reference.get("path", "")
        variables = reference.get("variables", [])
        skip_columns = reference.get("skip_columns", [])
        if isinstance(variables, str):
            variables = [variables]
        return {
            "path": path,
            "variables": variables,
            "skip_columns": {int(col) - 1 for col in skip_columns},
            "whitelist": bool(reference.get("whitelist", False)),
            "tolerance": reference.get("tolerance", reference.get("tollerance")),
            "contains": reference.get("contains", reference.get("string")),
        }

    if isinstance(reference, list):
        path = reference[0] if reference else ""
        return {
            "path": path,
            "variables": reference[1:],
            "skip_columns": set(),
            "whitelist": False,
            "tolerance": None,
            "contains": None,
        }

    return {
        "path": reference,
        "variables": [],
        "skip_columns": set(),
        "whitelist": False,
        "tolerance": None,
        "contains": None,
    }


def compare_database(out_file, ref_file, variables, ref, spec):
    return compare_reference_column_to_netcdf_variables(ref_file, out_file, variables, 1, None, label=ref, spec=spec)


def report_accepted_values(run_dir, messages):
    """Values accepted by a cascade: the test passes, but they stay visible in tester.log and in pytest."""
    logger = get_test_logger(run_dir)
    for message in messages:
        if logger.handlers:
            logger.warning(message)
        warnings.warn(message)


def log_reference_failure(run_dir, message):
    logger = get_test_logger(run_dir)
    if logger.handlers:
        logger.error(message)


def resolve_output_file(rundir, odir, ref, path):
    if ref == "STDOUT":
        return rundir.joinpath(path)

    if is_report_reference(ref):
        if path:
            return rundir.joinpath(path)
        tmp = glob(str(rundir.joinpath(odir)) + '/r-*')
        if tmp:
            return Path(tmp[0])
        return rundir.joinpath(odir, reference_basename(ref))

    if path:
        out_path = Path(path)
        if len(out_path.parts) == 1:
            return rundir.joinpath(odir, out_path)
        return rundir.joinpath(out_path)

    return rundir.joinpath(odir, reference_basename(ref))


def string_check_spec(ref, ref_spec, result):
    if ref == "STDOUT":
        return {
            "path": result.get("stdout_file", ""),
            "contains": ref_spec["contains"] or ref_spec["path"],
        }

    if is_report_reference(ref) and ref_spec["contains"] is None and ref_spec["path"]:
        return {
            "path": "",
            "contains": ref_spec["path"],
        }

    return {
        "path": ref_spec["path"],
        "contains": ref_spec["contains"],
    }


def assert_file_contains(path, expected, label):
    if not expected:
        return
    text = path.read_text(errors="replace")
    assert expected in text, f"{label}: expected string not found: {expected}"


def assert_stdout_or_log_contains(stdout_text, run_dir, exe, expected, label):
    if not expected:
        return

    stdout_text = stdout_text or ""
    candidates = [stdout_text]
    log_file = Path(run_dir).joinpath(f"l_{exe}")
    if log_file.exists():
        candidates.append(log_file.read_text(errors="replace"))
    mpi_log = Path(run_dir).joinpath("LOG", f"l_{exe}_CPU_1")  # MPI runs: one log per rank in LOG/
    if mpi_log.exists():
        candidates.append(mpi_log.read_text(errors="replace"))

    if any(expected in text for text in candidates):
        return

    log_label = log_file.name if log_file.exists() else "log file"
    raise AssertionError(f"{label}: expected string not found in stdout or {log_label}: {expected}")


def pytest_generate_tests(metafunc):
    """
    Generates sequences usefull to be parsed by pytest test functions.
    """
    needs_rundir = {"run_item", "ref_item"} & set(metafunc.fixturenames)
    rundir_option = metafunc.config.getoption("rundir", default=None)
    if needs_rundir and rundir_option is None:
        for fixture_name in needs_rundir:
            metafunc.parametrize(
                fixture_name,
                [pytest.param(None, marks=pytest.mark.skip(reason="requires --rundir"))],
            )
        return

    rundir = Path(rundir_option)
    with open(rundir / "results.toml", 'rb') as f:
        results = tomllib.load(f)
    tollerance = results.pop('tollerance', None)
    yambo_version = results.pop('yambo_version', DEFAULT_YAMBO_VERSION)
    variant = results.pop('yambo_variant', "")  # development-branch dialect
    results.pop('yambo_build', None)  # traceability only, not a step
    missing_ok = results.pop('missing_references_skip', False)  # benchmarks: references still to be produced
    with open(rundir / "tests.toml", 'rb') as f:
        workflow_config = tomllib.load(f)
    tests = workflow_steps_for_version(workflow_config, yambo_version, variant)  # same overlays as the run

    # Sequence for test_runs_ok func
    if "run_item" in metafunc.fixturenames:
        items = list(results.items())
        metafunc.parametrize(
            "run_item",
            items,
            ids=[name for name, info in items]
        )

    # Sequence for test_reference_ok func
    if "ref_item" in metafunc.fixturenames:
        items = []
        for key, val in tests.items():
            if key in METADATA_KEYS:
                continue
            skip = results[key]['returncode'] in {
                MISSING_EXECUTABLE_RETURNCODE,
                RUNLEVEL_FILTER_RETURNCODE,
                UNSUPPORTED_VERSION_RETURNCODE,
                DEPENDENCY_FAILED_RETURNCODE,
                STEP_SKIP_RETURNCODE,
                SLOT_EXCEEDED_RETURNCODE,
            }
            for r, o in val.get('reference', {}).items():  # a step may have no references (e.g. skipped for this version)
                ref_spec = normalize_reference(o)
                string_spec = string_check_spec(r, ref_spec, results[key])
                items.append((r,{'out': o,
                                 'path': string_spec["path"],
                                 'variables': ref_spec["variables"],
                                 'check': o if isinstance(o, dict) else {},
                                 'whitelist': ref_spec["whitelist"],
                                 'exe': val["exe"],
                                 'step': key,  # for the failure report
                                 'cmd': results[key].get("cmd", ""),
                                 'dir': str(rundir),
                                 'run_dir': results[key]["run_dir"],
                                 'stdout': results[key].get("stdout", ""),
                                 'tol': tollerance,
                                 'odir': val.get('output', ''),
                                 'contains': string_spec["contains"],
                                 'skip': skip,
                                 'missing_ok': missing_ok,
                                 }))
        metafunc.parametrize(
            "ref_item",
            items,
            ids=[ref for ref, info in items]
        )


def test_runs_ok(run_item):
    """
    Checks if the returncode of the run is 0.
    """
    name, info = run_item
    if info["returncode"] == MISSING_EXECUTABLE_RETURNCODE:
        pytest.skip("Test skipped due to missing executable")
    elif info["returncode"] == RUNLEVEL_FILTER_RETURNCODE:
        pytest.skip("Test skipped by runlevel selection")
    elif info["returncode"] == UNSUPPORTED_VERSION_RETURNCODE:
        pytest.skip("Test skipped by unsupported Yambo version")
    elif info["returncode"] == DEPENDENCY_FAILED_RETURNCODE:
        pytest.skip("Test skipped because the required workflow failed")
    elif info["returncode"] == STEP_SKIP_RETURNCODE:
        pytest.skip(f"Step skipped by tests.toml: {info.get('skip_message', '')}")
    elif info["returncode"] == SLOT_EXCEEDED_RETURNCODE:
        pytest.skip(f"Step skipped in parallel mode: {info.get('skip_message', '')}")
    else:
        assert info["returncode"] == 0, f"Subtest {name} failed: {info['stderr']}"

    
def test_reference_ok(ref_item):
    """
    Checks if the values in the output files are 
    """
    ref, info = ref_item
    if info['skip']:
        pytest.skip("Test skipped before reference validation")
    else:
        rundir = Path(info['dir'])
        spec = parse_check_spec(info.get('check', {}), info['tol'])
        ref_file = resolve_reference_path(rundir, ref)
        out_file = resolve_output_file(rundir, info['odir'], ref, info['path'])
        info['output_file'] = str(out_file)  # read by report.ResultCollector
    
        # Check if reference and output files exist
        if ref != "STDOUT" and not is_report_reference(ref):
            if info.get('missing_ok') and not ref_file.exists():  # benchmark reference not produced yet
                pytest.skip(f"Reference not available yet: {ref}")
            assert ref_file.exists(), f"reference file not found: {ref}"
        assert out_file.exists(), f"output file not found: {out_file}"

        if ref == "STDOUT":
            assert_stdout_or_log_contains(
                info['stdout'],
                info['run_dir'],
                info['exe'],
                info['contains'],
                ref,
            )

        # Check text output files
        if is_text_output_reference(ref):
            try:
                accepted = compare_text_output(out_file, ref_file, ref, spec)
                report_accepted_values(info['run_dir'], accepted)
            except AssertionError as e:
                log_reference_failure(info['run_dir'], str(e))
                if info['whitelist']:
                    pytest.xfail(str(e))
                raise
    
        # Check output DBs
        if is_database_reference(ref):
            try:
                accepted = compare_database(out_file, ref_file, info['variables'], ref, spec)
                report_accepted_values(info['run_dir'], accepted)
            except AssertionError as e:
                log_reference_failure(info['run_dir'], str(e))
                if info['whitelist']:
                    pytest.xfail(str(e))
                raise
    
        # Check report files
        if is_report_reference(ref):
            report = False
            with open(str(out_file), 'rb') as f:
                for line in f:
                    if b"Game Over & Game summary" in line: report = True
            assert report, f"{ref}: report file incomplete!"
            assert_file_contains(out_file, info['contains'], ref)
