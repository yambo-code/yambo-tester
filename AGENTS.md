# AGENTS.md

## Purpose

`yambo-tester` is a Python test runner and validator for regression tests of the Yambo HPC code. Yambo itself is mainly Fortran/C and supports MPI, OpenMP, and accelerator builds, but this repository should remain clean, idiomatic Python.

Use the legacy `yambo-tests` repository only as a behavioral reference, not as code to port line by line. Its local checkout is `<YAMBO_TESTS>` (see [docs/platforms.md](docs/platforms.md)).

## First Things To Read

- `README.md`: user-facing reference for installation, CLI usage, configuration precedence, executable discovery, scratch/cache behavior, and current roadmap.
- [docs/test-layout.md](docs/test-layout.md): imported test layout and `tests.toml` conventions.
- [docs/validation-rules.md](docs/validation-rules.md): Yambo output types and legacy validation concepts.
- [docs/ai-dev/imported-test-validation-progress.md](docs/ai-dev/imported-test-validation-progress.md): current progress on imported-test validation fixes.

## Repository Map

- `src/yambo_tester/cli.py`: `yambo-tester` CLI entry point.
- `src/yambo_tester/config.py`: defaults plus parameter, executable, and working-directory checks.
- `src/yambo_tester/download.py`: SAVE tarball download and extraction support.
- `src/yambo_tester/log.py`: logging setup.
- `src/yambo_tester/runner.py`: run-directory setup, Yambo command execution, and pytest launch; `run_workflow()` is the path shared by serial and parallel runs.
- `src/yambo_tester/selection.py`: runlevel filtering, dependency expansion, intentional skip markers, and test sets (`--small`/`--medium`/`--large`).
- `src/yambo_tester/parallel.py`: `--parallel` mode: workflow scheduler on disjoint core slots, child process per workflow, concurrent downloads, summary.
- `src/yambo_tester/report.py`: results of a workflow collected from pytest, short lines on screen, `failures.log`, final summary, exit status.
- `src/yambo_tester/resources.py`: CPU core pool (`auto` detection of free cores, one CPU per physical core).
- `src/yambo_tester/launcher.py`: MPI flavour detection and per-step core-binding flags.
- `src/yambo_tester/versioning.py`: Yambo major-version normalization plus workflow and step metadata overlays.
- `src/yambo_tester/benchmark.py`: benchmark definitions (`set = "benchmark"`), settings, parallel strategy (`"*"` roles, limits), `-i --benchmark` config writer, pw.x quantities, report timers, `--collect`.
- `src/yambo_tester/bench_runner.py`: benchmark runs: phase shells (QE, init, bench), per-phase executable checks, local run, SLURM job chain and `--bench-job`.
- `src/yambo_tester/benchmarks/<system>/<variant>/`: benchmark data (never selected as test workflows); `<system>/PSEUDO` is shared by the variants.
- `src/yambo_tester/data/config.toml`: packaged default/template config.
- `src/yambo_tester/check_algorithms.py`: check algorithms, per-column selection and second-level checks.
- `src/yambo_tester/reference_compare.py`: file reading, table comparison and diagnostics.
- `src/yambo_tester/tests/test_reference.py`: main pytest validation logic.
- `src/scripts/test_reference.py`: `tester` helper for quick numeric text-column comparisons; keep it aligned with `reference_compare.py`.
- `src/scripts/tester_dump.py`: `tester-dump` helper for creating numeric text references from selected NetCDF variables.

## Working Rules

- Make small, incremental changes and preserve the current architecture.
- Prefer focused fixes for already imported tests before adding broad new features.
- Use pytest as the validation mechanism; avoid adding a parallel custom test framework.
- Keep `README.md` as the user-facing source of truth. Do not duplicate large usage docs here.
- Keep test data layout compatible with the imported `yambo-tests/TESTS/MAIN` structure when practical.
- Do not blindly translate Perl, Bash, or Fortran from `yambo-tests`; extract the behavior and implement it clearly in Python.
- Be careful with MPI/OpenMP/GPU assumptions. Missing project executables should skip only the affected tests, while missing core executables should fail early as described in the README.
- Treat `tests.toml` as the owner of workflow-specific behavior. Keep validation and runner code generic, and encode per-workflow metadata there with explicit keys such as `runlevel`, `dependencies`, `nprocs`, `skip` (step skipped for a version), `skip_columns`, `variables`, `tolerance`, `whitelist`, `set` (test set), and version overlays.
- Every new stable top-level workflow joins a test set (`set = "small" | "medium" | "large"` in its `tests.toml`); without `set` it is not stable and runs only when listed in `[tests]`. The packaged `[tests]` table equals the small set.
- Choose the check `algorithm` of a reference from the type of its data, never to make a test pass; algorithm names describe the method, not the data (`docs/validation-rules.md`).
- Put reusable step behavior in `src/yambo_tester/data/workflow_templates.toml` and keep per-workflow differences as local `tests.toml` overrides.
- Keep Yambo 5/Yambo 6 behavior version-aware. `--yambo-version`/`-y` overrides detection; otherwise the runner detects the major version from `yambo -h` and falls back to Yambo 5 compatibility.
- Workflow tarball sources come from CLI `--download_link`, then config `[parameters].download_link`, then resolved `tests.toml` metadata (`tarball_url` after `[versions."<major>"]` overlay). Do not reintroduce a global automatic download-link default that bypasses workflow metadata.
- A workflow with `requires = "<type>"` (e.g. GW workflows with `requires = "DFT"`) has no tarball: it starts from a copy of the SAVE of `<system>/<type>`, which the CLI runs first (adding it when not selected). Keep conversion steps (`p2y`/`a2y`) in the required workflow. When the required workflow has an `init` step, the dependent one does not repeat it and starts from the init databases in the copied SAVE.
- Required executables are `yambo`, `p2y`, and `a2y`. Optional tools such as `ypp` and project executables are checked only when registered under `[executables]` or with `--exe KEY=VALUE`; missing optional tools should skip affected steps.
- Conversion-tool steps such as `p2y` may omit `input` and `output`, may use `input_dir` for `-I`, and may validate `STDOUT` strings against captured stdout plus `l_<exe>` logs.
- Use `tester-dump` when preparing committed text references from NetCDF outputs. It writes selected variables in requested order, flattening each variable and limiting it to the first 100 values; a slice (`NAME[:, ::10]`) is written in full. Check that the values of a reference are significant.
- Keep `tester` (`src/scripts/test_reference.py`) as a lightweight text-column comparator that reuses `src/yambo_tester/reference_compare.py`; do not let it drift from the main pytest reference-checking rules.
- Keep the screen short: details go to the log files (DEBUG for the main logger), one line per failure on screen. Serial and `--parallel` runs use the same functions of `report.py`.
- Use isolated named loggers. `setup_logging()` is for the main run logger, `setup_test_logger()` is for per-workflow `tester.log` files, and propagation should stay disabled so logs do not leak between scopes.

## Current Priority

The urgent development path is to make the already imported tests pass correctly. Many failures are expected to come from incomplete Python equivalents of legacy `config/RULES.h`, `config/WHITELIST.h`, and `scripts/find_the_diff/` behavior.

When fixing validation:

- Inspect the failing imported test and its `tests.toml` first.
- Compare against `<YAMBO_TESTS>/config/RULES.h`, `<YAMBO_TESTS>/config/WHITELIST.h`, and `<YAMBO_TESTS>/scripts/find_the_diff/` only for semantics.
- Fix bad `tests.toml` paths and metadata before changing Python validation logic.
- Add focused pytest coverage or fixture coverage for the rule being implemented.
- Keep numerical tolerances and skip/whitelist behavior explicit and documented in code or supporting docs.

## Commands

Typical local setup:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

Useful checks:

```bash
pytest
yambo-tester -h
yambo-tester -i
```

Full `yambo-tester` runs require valid Yambo executables and access to cached or downloadable SAVE tarballs.

Standard procedure for full imported-test runs:

1. Create or reuse an isolated run directory under `<WORK>`.
2. Generate `config.toml` there with `<VENV>/bin/yambo-tester -i`.
3. Select only the target workflow in `[tests]` when debugging a specific imported workflow; leave the default `[tests]` table for combined checks.
4. Load the environment of the Yambo build under test (modules, `yambo_bin`, `yambo_variant`; see [docs/platforms.md](docs/platforms.md)), then run:

```bash
<VENV>/bin/yambo-tester
```

5. Read the summary at the end of the output, then inspect `failures.log` (first), `tester.log`, `pytest.log`, `pytest-report.xml`, and `results.toml` in the generated scratch workflow directory. The exit code is 1 when a workflow failed. Do not use `-v` unless the full pytest output is needed on screen.

## Machine-Specific Paths

The docs use placeholders instead of absolute paths: `<YAMBO_TESTER>` (this
repository), `<VENV>` (its virtual environment), `<YAMBO_TESTS>` (legacy
suite), `<WORK>` (run, scratch and cache area) and `<YAMBO_BIN>` (a Yambo
build outside `PATH`). Their values, the module stacks of each Yambo build
and other per-machine settings are in [docs/platforms.md](docs/platforms.md).
Absolute paths in the `docs/ai-dev/*_plan.md` and `*_progress.md` logs are
historical records of the machine where the work was done.
