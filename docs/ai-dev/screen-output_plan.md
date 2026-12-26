# Screen output and failure reporting

Source prompt: `docs/ai-dev/screen-output_prompt.md`. Progress: `docs/ai-dev/screen-output_progress.md`.

## Context

The screen output of `yambo-tester` is long without failures (730 lines for `--large`) and
unusable with failures: `y53tar_dp_large-20261222` has 103 failures and 56,000 lines, nearly all
pytest tracebacks. A serial run has no final summary, and the exit code is always 0.
Goal: the screen says what happened and where to look; the details stay in files.

## Decisions (agreed with the user)

- Failure details: **one `failures.log` per workflow**, in its run directory, with one section per
  step. Written only if there are failures.
- **Exit code 1** if at least one workflow is `FAILED` or `ERROR`.
- **`-v` keeps showing everything**, including the full `pytest -vv` output with tracebacks.

## Target output (without `-v`)

```text
<parameters header, as today>
INFO     | Added 21 required workflows
INFO     | [3/47] AlAs/GW started                      (parallel: "started on cores 0-1")
INFO     | [AlAs/GW] Launching 05_ff                   (serial only)
ERROR    | [AlAs/GW] FAILED 06_x: exit code 139 (failed checks of this step: 3)
ERROR    | [AlAs/GW] FAILED 05_ff, o-05_ff.qp: column 4 (absolute): 12 of 28 values beyond 0.001
INFO     | [AlAs/GW] SKIPPED 07_y, 08_z: missing executable
INFO     | [3/47] AlAs/GW finished in 1.2 min: FAILED, 19 passed, 4 failed, 1 xfailed
...
ERROR    | Failure details:                            (only if there are failures)
  AlAs/GW  4 failed  <scratch>/<run>/AlAs/GW/failures.log
  H2/RT    2 failed  <scratch>/<run>/H2/RT/failures.log
INFO     | Summary
Workflow   Cores  Time     Tests  Passed  Failed  Skipped  Status
---------  -----  -------  -----  ------  ------  -------  ------
Al111/DFT  0-1    0.3 min  9      9       0       0        OK
AlAs/GW    2-3    1.2 min  24     19      4       1        FAILED
...
Total             51.0 min 1372   1299    6       67       2 of 47 workflows FAILED
```

- End of the run, in this order: paths of the failure files, then the summary table.
- The summary is the table that `--parallel` prints today, for serial runs too: one row per workflow, with
  its name. New: the **Tests** column (total tests of the workflow, next to Failed) and the final **Total**
  row. Serial runs have no Cores column.
- Tests = Passed + Failed + Skipped; xfails count as skipped, as today, and are given apart only in the
  finish line of the workflow. The time in the Total row is the wall time of the run.
- The table is always printed, also without failures and after Ctrl-C (`NOT RUN` rows). The Total row
  also counts the workflows in `ERROR` or `NOT RUN`, if any.

- Failed checks appear when the workflow is validated, which is after its last step (as today). In
  serial runs a non-zero exit code is reported at once, when the step ends, and not repeated later.
- Skips: one line per distinct reason per workflow. Skips from `--runlevel` appear only with `-v`.
  Xfails are counted on screen; their details stay in `tester.log` (and on screen with `-v`).

## Where the information goes

| File | Content |
| --- | --- |
| screen | as above |
| `yambo_tester.log` | everything from the main logger, DEBUG included |
| `<run_dir>/failures.log` (new) | per failed step: command, exit code, stderr; per failed check: reference, output file, full diagnostics |
| `<run_dir>/pytest.log` (new) | raw pytest output with tracebacks and warnings |
| `tester.log`, `results.toml`, `pytest-report.xml`, `<system>_<type>.console.log` | names and role unchanged |

## Implementation

Branch `screen-output`. First copy this plan to `docs/ai-dev/screen-output_plan.md` and open
`screen-output_progress.md`; update the latter after every step.

1. **Log levels** (`log.py`, `runner.py`, `download.py`, `cli.py`)
   - `setup_logging()`: new `console_level`; the logger and file handler are at DEBUG, the console at
     INFO (DEBUG with `-v`). Test loggers keep INFO.
   - Move to DEBUG: `Working in`, `Copied …`, `Using local tests.toml`, `Expanded …`,
     `download_link` per workflow, `already available`, `Extracted tarball`, `Copied SAVE`,
     each `Added: required by …` (replaced by one line with the count).
     `Downloading file` stays INFO, because it can be slow.

2. **Structured failures** (`reference_compare.py`, `tests/test_reference.py`)
   - `compare_tables()` raises `ComparisonFailure(AssertionError)`: same text as today plus a one-line
     `summary` built from label, algorithm, mismatch count and tolerance of each failed check.
     `tester` uses the same function and is unaffected.
   - `test_reference.py`: add the step name to `ref_item`, with the output path, where the
     collector reads them: the pytest IDs contain only the reference name.

3. **New module `report.py`**
   - `ResultCollector`: pytest plugin that records outcome, step, reference and message of each test.
     It takes the message from `call.excinfo`, not from the JUnit XML, where messages are cut
     (at most 546 characters in the recent runs).
   - `short_message()`: `summary` if present, else the first line of the error with the run
     directory removed (missing file, different shapes, NaN, missing string).
   - Grouping: if a step exited with an error, its failed checks are counted on the line of the step.
   - `write_failures()`, `log_result()`, and `outcome()`, `format_counts()`, `summary_table()` moved here
     from `parallel.py`; the table gets optional Cores, the Tests column and the Total row.
     New `final_report()`: failure file paths, then the table.
     `junit_counts()` is removed: the collector replaces it and also counts the xfails.

4. **Common path for serial and parallel** (`runner.py`, `cli.py`, `parallel.py`)
   - `run_pytest(..., collector=None)`: redirect stdout/stderr to `pytest.log`; with `-v` also print
     that file. If pytest stops without results (collection or internal error), report it as a failure
     that points to `pytest.log`.
   - New `runner.run_workflow()` = `setup_rundir` + `run_test` + `run_pytest` + `write_failures`, returning
     a picklable result dictionary. Used by the serial loop and by `run_workflow_child()`.
   - An exception in a workflow gives status `ERROR`, with the traceback in `failures.log`, and the run
     continues. **This changes serial runs**, which today stop (e.g. failed download); parallel runs
     already continue. Ctrl-C still stops the run, after printing the summary.
   - Parallel: the parent prints the start line, then failures, skips and finish line from the result.
     The console block of the child goes to `yambo_tester.log` at DEBUG, and on screen only with `-v`.
   - `main()`: `SystemExit(1)` if any status is `FAILED` or `ERROR`.

5. **Benchmark mode** (`bench_runner.validate()`): it shares `run_pytest()`, so it must print the short
   failure lines and the path of `failures.log`. Its exit codes and the other output do not change.

6. **Documentation**: `README.md` (new "Screen Output and Failure Files" section, exit code, `-v`, the
   Output item of Parallel Execution), `AGENTS.md` (repository map, files to inspect),
   `docs/validation-rules.md` (accepted values are now in `pytest.log`), `docs/test-layout.md`.

## Tests

- New `tests/test_report.py`: summary with and without Cores, Tests column, Total row, `ERROR` and
  `NOT RUN`, failure paths printed before the summary and only if there are failures; short messages for each
  failure type found in real runs (values, shapes, missing file, exit code); grouping by step; `failures.log`
  content, and no file without failures.
- End to end with a fake `yambo` script: serial and parallel give the same failure lines, counts and files;
  a crashed workflow does not stop the serial run; exit codes 0 and 1; `-v` shows the pytest output.
- `test_logging.py`: DEBUG lines in the file and not on the console. Adapt its CLI lifecycle test and
  `test_parallel.py` to the moved functions and new messages.

## Verification

1. `pytest` in the repository.
2. Real runs with Yambo 5.3.0 in `scratch-yt/config/screen_output-<case>-<YYYYMMDD>`: `--small` serial,
   then `--small --parallel --max-cores 8`. Check line count, summary, and that both report the same results.
3. A run **with failures**: repeat the configuration of `y53tar_dp_large-20261222` (103 failures) and compare
   counts and failed checks with its `pytest-report.xml` files. Target: about 300–400 lines instead of 56,000.
   This is also the analysis requested in "Next step after implementation" of the prompt.
4. One run with `-v`, to check that the pytest output is still complete.

## Outside this repository

The recipe in `/scratch/nspallan/claude/CLAUDE.md` runs `yambo-tester -v`, which keeps the long output. After
the implementation, propose to the user to remove `-v` there and to mention `failures.log`. No commit or
push unless the user asks.
