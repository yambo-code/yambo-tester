# Copyright (c) 2025 Nicola Spallanzani
# Licensed under the MIT License. See LICENSE file for details.

import argparse
import logging
import time
from pathlib import Path
import importlib.resources
import tomllib
from .log import setup_logging
from .config import load_config, check_parameters
from .runner import download_workflow_tarball, run_workflow, workflow_requires
from .report import any_failure, final_report, format_counts, log_result, outcome  # screen output
from .selection import TEST_SETS, expand_workflow_requirements, workflow_sets, workflow_set_tests
from .parallel import download_tarballs, run_parallel  # --parallel
from .benchmark import benchmark_config_text, collect, list_benchmarks  # benchmark mode
from . import bench_runner  # benchmark runs (local, SLURM)


def parse_executable_override(value):
    """
    Parse a generic executable override of the form KEY=VALUE.
    """
    if "=" not in value:
        raise argparse.ArgumentTypeError("Executable overrides must use KEY=VALUE syntax.")

    key, executable = value.split("=", 1)
    key = key.strip()
    executable = executable.strip()
    if not key or not executable:
        raise argparse.ArgumentTypeError("Executable overrides must use KEY=VALUE syntax.")
    return key, executable


def load_workflow_keywords():
    keywords_file = importlib.resources.files("yambo_tester.data") / "workflow_keywords.toml"
    with keywords_file.open("rb") as f:
        keywords = tomllib.load(f)

    return {
        "executables": list(keywords.get("executables", [])),
        "runlevels": list(keywords.get("runlevels", [])),
    }


def print_keywords(keywords):
    for keyword in keywords:
        print(keyword)


def print_sets(tests_dir):
    """Print the workflows of each test set (not cumulative)."""
    sets = workflow_sets(tests_dir)
    for test_set in TEST_SETS:
        print(f"{test_set}:")
        for (system, workflow_type), level in sets.items():
            if level == test_set:
                print(f"  {system}/{workflow_type}")


def set_cl_args(config):
    """
    Collects command line arguments and overrides parameters.
    """
    config.setdefault('executables', {})
    # Parsing command line
    parser = argparse.ArgumentParser(prog='yambo-tester',
                                     description='A Python-based testing framework for validating Yambo simulations using the official Yambo test suite.',
                                     epilog="Copyright (c) 2025 Nicola Spallanzani")
    parser.add_argument('-i', '--init',
                        help='Create a config.toml file to be used as template', dest='init', action='store_true')
    parser.add_argument('-v', '--verbose',
                        help='Show every detail on screen, including the full pytest output', dest='verbose', action='store_true')
    parser.add_argument('-l', '--label',
                        help='Label of the submisison', type=str, dest='label')
    parser.add_argument('-d', '--download_link',
                        help='Download link', type=str, dest='download_link')
    parser.add_argument('-y', '--yambo-version',
                        help='Yambo major version used for test database selection', type=str, dest='yambo_version')
    parser.add_argument('--variant',  # development-branch input dialect
                        help='Input dialect of a Yambo development branch (data/variants.toml), e.g. develop',
                        type=str, dest='yambo_variant')
    parser.add_argument('--download_only',
                        help="Download only the tests' tarballs", dest='donly', action='store_true')
    parser.add_argument('--nochecksum',
                        help='Disable checksum on tarballs', dest='nochecksum', action='store_true')
    parser.add_argument('-t', '--tollerance',
                        help='Tollerance (between 0 - 100%%)', type=float, dest='tollerance')
    parser.add_argument('-s', '--scratch',
                        help='Scratch directory', type=str, dest='scratch_dir')
    parser.add_argument('-c', '--cache',
                        help='Cache directory', type=str, dest='cache_dir')
    parser.add_argument('--tests',
                        help='Tests directory', type=str, dest='tests_dir')
    parser.add_argument('--bin',
                        help='Yambo bin directory', type=str, dest='yambo_bin')
    parser.add_argument('--logger',
                        help='Logger file', type=str, dest='logger', default="yambo_tester.log")
    parser.add_argument('--mpi',
                        help='MPI launcher', type=str, dest='mpi_launcher')
    parser.add_argument('--np',
                        help='Number of MPI tasks', type=int, dest='nprocs')
    parser.add_argument('--thrs',
                        help='Number of OpenMP threads per task', type=int, dest='thrs')
    parser.add_argument('--runlevel',
                        help='Run only workflow steps matching this runlevel and their dependencies. May be repeated.',
                        type=str, action='append', dest='runlevels')
    list_group = parser.add_mutually_exclusive_group()
    list_group.add_argument('--list-executables',
                            help='List the executable keywords known to the tester and exit.',
                            dest='list_executables',
                            action='store_true')
    list_group.add_argument('--list-runlevels',
                            help='List the runlevel keywords known to the tester and exit.',
                            dest='list_runlevels',
                            action='store_true')
    list_group.add_argument('--list-sets',
                            help='List the workflows of each test set and exit.',
                            dest='list_sets',
                            action='store_true')
    set_group = parser.add_mutually_exclusive_group()  # test sets: take priority over [tests]
    for test_set, text in zip(TEST_SETS, ('the minimal set (GitHub-hosted CI)',
                                          'the small and medium sets (self-hosted CI)',
                                          'every stable workflow (all sets)')):
        set_group.add_argument(f'--{test_set}', help=f'Run {text} instead of [tests]; with -i, write it in [tests].',
                               dest='test_set', action='store_const', const=test_set)
    bench_group = parser.add_argument_group('benchmark mode', 'One benchmark per launch, from a config.toml with [benchmark].')
    bench_group.add_argument('--benchmark', help='Benchmark <system>/<variant>; with -i, write its config.toml.',
                             type=str, dest='benchmark_name', metavar='NAME')
    bench_group.add_argument('--list-benchmarks', help='List the available benchmarks and exit.',
                             dest='list_benchmarks', action='store_true')
    bench_group.add_argument('--dry-run', help='With launcher = "slurm": write and print the jobs, no sbatch.',
                             dest='dry_run', action='store_true')
    bench_group.add_argument('--collect', help='Read the benchmark.toml files under DIR, print the scaling table, '
                             'write DIR/summary.csv and exit.', type=str, dest='collect', metavar='DIR')
    bench_group.add_argument('--bench-job', help=argparse.SUPPRESS, type=str, dest='bench_job')  # inside SLURM jobs
    parallel_group = parser.add_argument_group('parallel mode', 'Run workflows at the same time on disjoint cores ([parallel] in config.toml).')
    parallel_group.add_argument('--parallel', help='Run independent workflows in parallel.', dest='parallel', action='store_true')
    parallel_group.add_argument('--max-cores', help='Core budget for all running workflows (0: every core in --cores).',
                                type=int, dest='max_cores')
    parallel_group.add_argument('--cores', help='"auto" or a CPU list such as "0-7" for the workflows.', type=str, dest='cores')
    parallel_group.add_argument('--no-bind', help='Do not bind steps to their cores.', dest='bind', action='store_false', default=None)
    parser.add_argument('--exe',
                        help='Executable override in KEY=VALUE form. May be repeated.',
                        type=parse_executable_override,
                        action='append',
                        dest='executables')
    args = parser.parse_args()

    config.setdefault('parallel', {})
    for arg in ('max_cores', 'cores', 'bind'):  # [parallel] overrides
        val = getattr(args, arg)
        if val is not None:
            config['parallel'][arg] = val
        delattr(args, arg)
    for arg, val in args.__dict__.items():
        if arg == 'executables':
            continue
        if val:
            config['parameters'][arg] = val
            if arg == 'download_link':
                config['parameters']['download_link_origin'] = 'cli'
    if args.executables:
        config.setdefault('executables', {})
        for key, executable in args.executables:
            config['executables'][key] = executable
    if not 'init' in config['parameters']: config['parameters']['init'] = False
    if not 'verbose' in config['parameters']: config['parameters']['verbose'] = False
    if not 'donly' in config['parameters']: config['parameters']['donly'] = False
    if not 'nochecksum' in config['parameters']: config['parameters']['nochecksum'] = False
    if not 'label' in config['parameters']: config['parameters']['label'] = ""

    return config


def run_serial(workflows, workflow_parameters, logger):
    """Run the workflows one after the other; return {workflow: result}."""
    results, elapsed = {}, {}
    start = time.monotonic()
    try:
        for i, workflow in enumerate(workflows, start=1):
            name = f"{workflow[0]}/{workflow[1]}"
            label = f"[{i}/{len(workflows)}] {name}"
            workflow_start = time.monotonic()
            logger.info(f"{label} started")
            result = run_workflow(workflow, workflow_parameters[workflow], logger)
            elapsed[workflow] = time.monotonic() - workflow_start
            results[workflow] = result
            log_result(logger, name, result, runs=False)  # run_test has reported the exit codes
            logger.info(f"{label} finished in {elapsed[workflow] / 60:.1f} min: {outcome(result)}, {format_counts(result)}")
    finally:  # also after Ctrl-C: what ran and what did not
        final_report(logger, workflows, results, elapsed, total_time=time.monotonic() - start)
    return results


def main():
    """
    Main function for the command line executable.
    """
    # Setup
    config = load_config()
    config = set_cl_args(config)
    if config['parameters'].get('list_sets'):
        print_sets(config['parameters']['tests_dir'])
        return
    if config['parameters'].get('list_executables') or config['parameters'].get('list_runlevels'):
        keywords = load_workflow_keywords()
        if config['parameters'].get('list_executables'):
            print_keywords(keywords["executables"])
        if config['parameters'].get('list_runlevels'):
            print_keywords(keywords["runlevels"])
        return
    if config['parameters'].get('list_benchmarks'):
        print("\n".join(list_benchmarks()))
        return
    if config['parameters'].get('collect'):  # benchmark timings: table + summary.csv
        collect(config['parameters']['collect'])
        return
    if config['parameters'].get('benchmark_name'):  # --benchmark NAME selects (or overrides) [benchmark] name
        config.setdefault('benchmark', {})['name'] = config['parameters']['benchmark_name']
    if config['parameters']['init'] and config['parameters'].get('benchmark_name'):  # -i --benchmark NAME
        if Path('config.toml').exists():
            raise SystemExit("config.toml already exists: remove it or use another directory.")
        Path('config.toml').write_text(benchmark_config_text(config['parameters']['benchmark_name']))
        print(f"Written config.toml for benchmark {config['parameters']['benchmark_name']}.")
        return
    logger = setup_logging(Path(config['parameters']['logger']),
                           console_level=logging.DEBUG if config['parameters'].get('verbose') else logging.INFO)
    if 'benchmark' in config:  # benchmark mode
        logger.info(f"Using {config['config']} (benchmark mode)")
        try:
            code = bench_runner.main(config, logger, verbose=config['parameters'].get('verbose', False),
                                     dry_run=config['parameters'].get('dry_run', False),
                                     job=config['parameters'].get('bench_job'))
        except (bench_runner.BenchmarkError, ValueError) as e:
            logger.error(str(e))
            raise SystemExit(1)
        if code:
            raise SystemExit(code)
        return
    if not config['parameters']['init']: logger.info(f"Using {config['config']}")
    parameters = check_parameters(config['parameters'], config['executables'], logger)

    if parameters['init']:
        return

    if parameters.get('test_set'):  # --small/--medium/--large replace [tests]
        config['tests'] = workflow_set_tests(parameters['tests_dir'], parameters['test_set'], parameters['yambo_version'])
        count = sum(len(types) for types in config['tests'].values())
        logger.info(f"Test set: {parameters['test_set']} ({count} workflows for Yambo {parameters['yambo_version']})")

    # Workflows in run order: a workflow's `requires` (e.g. GW -> DFT) runs first, added if not selected
    requires = {}
    def requires_of(test_name, test_type):
        if (test_name, test_type) not in requires:
            requires[(test_name, test_type)] = workflow_requires({'name': test_name, 'type': test_type}, parameters)
        return requires[(test_name, test_type)]
    workflows = expand_workflow_requirements(config['tests'], requires_of)
    selected = {(name, wtype) for name, wtypes in config['tests'].items() for wtype in wtypes}
    required = {(name, req) for (name, _), req in requires.items() if req}
    added = [workflow for workflow in workflows if workflow not in selected]
    for test_name, test_type in added:
        logger.debug(f"[{test_name}/{test_type}] Added: required by another selected workflow")
    if added:
        logger.info(f"Added {len(added)} workflow{'s' if len(added) > 1 else ''} required by the selected ones")

    if parameters['donly'] and parameters.get('parallel'):  # concurrent downloads
        download_tarballs(workflows, {workflow: parameters for workflow in workflows}, logger)
    elif parameters['donly']:
        for test_name, test_type in workflows:
            test = {'name': test_name, 'type': test_type}
            tar_file, process = download_workflow_tarball(test, parameters, logger)
            if process is not None:
                retcode = process.wait()
                if retcode != 0:
                    raise RuntimeError(f"Download of tarball {tar_file} failed.")
    else:
        # Parameters of each workflow: a required workflow runs in full (its SAVE is needed)
        workflow_parameters = {}
        for test_name, test_type in workflows:
            workflow_parameters[(test_name, test_type)] = parameters
            if (test_name, test_type) in required and parameters.get('runlevels'):
                workflow_parameters[(test_name, test_type)] = dict(parameters, runlevels=[])
                logger.info(f"[{test_name}/{test_type}] Runlevel selection ignored: required by another workflow")
        if parameters.get('parallel'):  # concurrent workflows on disjoint cores
            results = run_parallel(workflows, requires_of, workflow_parameters, config['parallel'], parameters, logger)
        else:
            results = run_serial(workflows, workflow_parameters, logger)
        if any_failure(results):
            raise SystemExit(1)


if __name__ == '__main__':
    main()
