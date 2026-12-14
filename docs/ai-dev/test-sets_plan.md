# Test sets `--small` / `--medium` / `--large` — plan

## Context

Today the run is chosen only by the `[tests]` table of `config.toml` (or by the
default table in `config.py`). The user wants three ready-made sets chosen from the
CLI:

- `--small`: a minimal set for standard CI on GitHub-hosted runners (few cores, ~7 GB RAM,
  short jobs, every tarball downloaded each time);
- `--medium`: a larger set for self-hosted CI such as Corvina;
- `--large`: every stable workflow.

Each new workflow must join one set. A workflow in no set counts as **not stable**: it
runs only when the user lists it by hand in `[tests]`. The three flags take priority over
`[tests]`. Deliverables: `docs/ai-dev/test-sets_plan.md` and `_progress.md` (English).

## Step 1 — timing run (before choosing the sets)

- New run dir `<WORK>/config/sets_timing_y5/` with `yambo-tester -i`; `[tests]` lists every
  workflow of `new-tests` except `GrCo/GW_bench` and `Si_bulk/GW-RUNTIME`.
- Yambo 5.3.0 (`profile/gcc/14.3.0` + `yambo/5.3.0--openmpi-5.0.8--gcc-14.3.0-xpd4glq`),
  `OPENBLAS_CORETYPE=Haswell`, `nprocs = 1`, `thrs = 1`; `[executables]` registers `ypp`,
  `yambo_rt`, `ypp_rt`, `yambo_sc`, `ypp_sc`, `yambo_ph`, `ypp_ph`.
- Run with `--parallel` (each workflow on its own core, 1×1, as in the final legacy run),
  so the whole run takes ~30 min instead of ~80 min serial. Times per workflow stay
  comparable with a serial 1×1 run.
- Collect a table: workflow, time, passed/failed/skipped, tarball size, peak memory if
  available (from `/usr/bin/time` is not possible per workflow; skip unless cheap).
- **Stop here and discuss the sets with the user**, using the table.

## Preliminary proposal (from the timings of 30/11 and 2/12, 1×1)

| Workflow | 1×1 time | Note |
| --- | --- | --- |
| He/GW | 0:33 | |
| PA_chain/GW, PA_chain/GW-OPTICS | 0:31, 0:54 | |
| Al_bulk/GW-OPTICS | 0:22 | |
| Al_bulk/GW | **7:41** | too long for hosted CI |
| Al_bulk/ELPH | 0:01 | all 14 skipped on 30/11 (`yambo_ph` not registered): re-check |
| hBN/GW, AlAs/GW | 0:18, 0:29 | |
| H2/OPTICS, H2/SC, H2/RT | short, 0:12, 0:48 | RT/SC need `yambo_rt`/`yambo_sc` in the CI build |
| hBN/GW-OPTICS | 3:18 | 363 checks, wide coverage (BSE, SLEPc, ypp) |
| CH4 ×5, Al111, SiH4, H_chain ×2 | 0:20–1:15 each | H_chain tarballs 80–90 MB |
| hBN_2D/GW, Iron_Without-SOC/GW | 7:17, 6:01 | Iron fails 2 checks at 2×2 / 4×1 |
| Si_bulk/GW, Nickel/GW | 12:42, 27:20 | |

My first proposal (to revise after step 1):

- **small** (target ≤ ~5 min at 1×1, small tarballs, only `yambo`/`ypp`): He/GW,
  PA_chain/GW, PA_chain/GW-OPTICS, Al_bulk/GW-OPTICS, H2/OPTICS, hBN/GW, AlAs/GW, plus
  their DFT. Differs from the user's proposal on **Al_bulk/GW** (7:41 alone) and
  **H2/RT, H2/SC** (need the `_rt`/`_sc` builds): both to medium unless the CI build has them
  and the time is acceptable. Al_bulk/ELPH in small only if it really runs.
- **medium**: small + Al_bulk/GW, H2/RT, H2/SC, hBN/GW-OPTICS, C6H3Cl3/GW-OPTICS, CH4 ×5,
  Al111/WORKFLOW, SiH4/WORKFLOW, H_chain ×2, Iron_With-SOC/DFT.
- **large**: medium + hBN_2D/GW, Si_bulk/GW, Nickel/GW, Iron_Without-SOC/GW (if stable).
- **not stable** (no set): GrCo/GW_bench, Si_bulk/GW-RUNTIME, anything failing in step 1.

## Step 2 — implementation (after the sets are agreed)

Design:

- **Where the set lives**: a `set = "small" | "medium" | "large"` key in each workflow's
  `tests.toml` (AGENTS.md: `tests.toml` owns workflow metadata). No key = not stable.
  Sets are cumulative: `--medium` = small + medium, `--large` = all three.
- **DFT workflows**: no key needed. They are pulled in by `requires`
  (`expand_workflow_requirements` in `src/yambo_tester/selection.py`). A DFT workflow with
  no dependent (e.g. Iron_With-SOC/DFT) can carry its own `set`.
- **Version**: a workflow whose `supported` does not include the detected major version is
  left out of the set (no "unsupported" noise), as the current selection already does.
- **CLI** (`src/yambo_tester/cli.py`): mutually exclusive group `--small`, `--medium`,
  `--large`; when given, `config['tests']` is replaced by the set before
  `expand_workflow_requirements` (line ~187); log "Test set: medium (N workflows)".
  Also `--list-sets` in the existing list group, to print the members of each set.
- **Code**: new `workflow_set_tests(tests_dir, level, version)` in `selection.py` that scans
  `*/*/tests.toml` and returns a `{system: [types]}` table like `[tests]`.
- **Tests**: `tests/test_selection*.py` — cumulative sets, unknown value rejected,
  unsupported version left out, CLI priority over `[tests]`; a metadata test that every
  `set` value is valid.
- **Docs**: README (CLI section, "Test sets"), `ADDING_TESTS.md` (new workflows must pick a
  `set`, otherwise not stable), `docs/test-layout.md` (the key), AGENTS.md repo map/rules.
- Default `[tests]` in `config.py` / `data/config.toml`: made equal to the `small` set
  (top-level workflows only; their DFT is added by `requires`). A test checks that the
  packaged default and `config.py` match `workflow_set_tests(..., "small", ...)`, so
  they cannot drift when the small set changes.

## Verification

- `pytest`.
- `yambo-tester --list-sets` shows the agreed lists.
- `yambo-tester --small --parallel` with Yambo 5.3.0 1×1 on Corvina: all OK, total time
  reported; `--small` with Yambo 6 r23880: only Y6-supported members run, all OK.
- A config with a custom `[tests]` plus `--small` runs only the small set.
- A fresh `yambo-tester -i` config without flags runs the same workflows as `--small`.
