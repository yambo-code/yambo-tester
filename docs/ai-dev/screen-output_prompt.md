# Screen output and failure reporting — prompt for a plan

Status: **to plan later** (written 2026-12-10; on hold until the newly imported
tests have been checked). Use this file as the prompt for a planning session;
the plan goes in `docs/ai-dev/screen-output_plan.md`, progress in
`screen-output_progress.md`.

## Goal

Make the on-screen output of `yambo-tester` short and readable, in a run
without failures and above all in a run with failures. The details stay in
files; the screen tells what happened and where to look.

## Analysis of the current output (serial run without failures)

Reference: `yambo-tester --large`, Yambo 5.3.0 CPU, 1 MPI × 1 thread,
1305 passed / 0 failed / 67 skipped, 51 min, 730 screen lines
(`<WORK>/config/large7_y53cpu_np1/run.out` on Corvina).

What works:

- every workflow is delimited by `[System/Type] Starting test` …
  `Finished test`;
- every step shows `Launching <step>`, useful to see where a run is stuck;
- the pytest line (`19 passed in 0.67s`) gives the result per workflow;
- the header lists executables and parameters (useful afterwards to know
  which build was tested).

Problems:

1. **No final summary**: no total passed/failed/skipped and no list of the
   failing workflows. To know the outcome you must read 47 pytest lines.
2. **Repetitive noise per workflow**: before the steps, 7–8 lines every time:
   `Working in`, `Copied input and reference files from … to …` (two long
   paths), `Using local tests.toml`, `Expanded workflow step templates`,
   `download_link`, `File … already available`, `Extracted tarball`. They
   belong in the log (DEBUG on screen), not on screen.
3. **The pytest lines do not name the workflow**: the dots and `N passed`
   come before `Finished test`, so you have to look above to see which
   workflow they refer to.
4. **Skips and xfails are not explained**: `x` (xfailed) and e.g.
   `67 skipped` (H2/RT) appear without a reason.
5. **No time per workflow**: useful to choose the test sets and to spot
   slowdowns.

## Requirements from the user

1. **Less verbose screen output** (move the repetitive lines above to the
   log / DEBUG level; keep `Launching <step>` or an equivalent progress
   indicator).
2. **Final summary at the end of every run.** `--parallel` already prints
   one (`summary_table()` in `src/yambo_tester/parallel.py`: Workflow, Cores,
   Time, Passed, Failed, Skipped, Status). Reuse the same format for serial
   runs if appropriate (Cores may be dropped or show the binding), plus
   totals.
3. **Failures on screen: one short line right after the failure**, saying
   what failed (workflow, step, which check/file/variable), not the full
   pytest traceback.
4. **Failure details in a dedicated file** that collects the failures,
   per workflow or per step (to decide in the plan; consider also how it
   relates to `pytest-report.xml`, `tester.log` and `results.toml`).
5. **At the end of the run, repeat the paths of the failure files** (only
   if there are failures), after the summary.

## Next step after implementation

Analyse the screen output of a run **with failures** (for example a
multi-MPI or GPU `--large` run of the `large7*` series on Corvina) to check
that the information is enough without being overwhelming.

## Constraints

- Keep `README.md` as the user-facing reference: document the new output
  and the failure files there.
- Keep the per-workflow `tester.log` and the run logger isolated
  (AGENTS.md: named loggers, no propagation).
- Behaviour must be the same in serial and `--parallel` mode, apart from
  what is specific to parallel (cores, child output).
- Add pytest coverage for the summary and for the failure file.
