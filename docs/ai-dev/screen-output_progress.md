# Screen Output and Failure Reporting Progress

Plan: `docs/ai-dev/screen-output_plan.md`.

## Checklist

- [x] 0. Plan and progress documents, branch `screen-output`.
- [x] 1. Log levels.
- [x] 2. Structured failures.
- [x] 3. `report.py`.
- [x] 4. Common path for serial and parallel runs, exit code.
- [x] 5. Benchmark mode.
- [x] 6. Tests.
- [x] 7. Documentation.
- [x] 8. Verification on Corvina.

## Log

### 2026-12-26

- All steps implemented as in the plan. Differences:
  - the Total row gives the number of workflows per status (`36 OK, 11 FAILED`);
  - new status `SKIPPED` for a workflow with no test executed (e.g. its required workflow failed), which was
    `OK` before; it does not change the exit code.
- Tests: 338 passed, 2 skipped. `tests/test_report.py` runs the command line with a fake `yambo`, serial and parallel.
- Runs on Corvina, Yambo 5.3.0 single precision (`opt/yambo/5.3.0-tarball-single-cpu`), 2 MPI x 1 thread, run
  directories `scratch-yt/config/screen_output-{serial,parallel,large,verbose}-20261226`:

  | Run | Screen lines | Tests | Failed |
  | --- | --- | --- | --- |
  | `--small` | 175 | 402 | 6 |
  | `--small --parallel` | 87 (7789 with the old output and `-v`) | 402 | 6 |
  | `--large --parallel` | 230 | 1372 | 102 |
  | `-v`, 3 workflows | 2881 | 50 | 3 |

  Serial and parallel runs report the same failures, the same as `premerge_y53tar_sp-20261226`. The counts of
  the large run are equal to those of its `pytest-report.xml` files. The planned double-precision run was replaced
  by this one, which has failures with the current references.
- Found: `--nochecksum` was declared with `store_false`, so its default was true: the SHA-256 of the
  tarballs was checked only when the option was given. Corrected at the request of the user (`store_true`): the
  checksum is verified by default.
