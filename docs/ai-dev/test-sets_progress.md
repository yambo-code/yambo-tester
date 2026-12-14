# Test sets `--small` / `--medium` / `--large` — progress

Plan: [test-sets_plan.md](test-sets_plan.md).

## 2026-12-02 — timing run (step 1)

Every workflow of `new-tests` except GrCo/GW_bench and Si_bulk/GW-RUNTIME, Yambo 5.3.0
(`yambo/5.3.0--openmpi-5.0.8--gcc-14.3.0-xpd4glq`), `OPENBLAS_CORETYPE=Haswell`, 1 MPI task x
1 thread, `--parallel` with 14 cores (one workflow per core). Run dir
`/scratch/nspallan/claude/scratch-yt/config/sets_timing_y5`. All workflows OK: 13 min 59 s wall,
~52 min serial.

| Workflow | Time (min) | Passed / skipped | Tarball |
| --- | --- | --- | --- |
| Si_bulk/GW | 13.1 | 49 | 1 MB |
| Nickel/GW | 10.1 | 3 | 91 MB (DFT 92 MB) |
| Al_bulk/GW | 6.9 | 19 | 1 MB |
| hBN_2D/GW | 4.0 | 13 / 1 | 9 MB |
| hBN/GW-OPTICS | 3.8 | 363 | 11 MB (DFT) |
| Iron_Without-SOC/GW | 3.1 | 11 | 4 MB |
| SiH4/WORKFLOW | 1.3 | 29 | 60 MB (DFT) |
| H_chain/2.05, 2.5 | 1.1, 0.9 | 22, 22 | 78, 86 MB (DFT) |
| C6H3Cl3/GW-OPTICS | 1.1 | 48 | 13 MB (DFT) |
| PA_chain/GW-OPTICS | 1.1 | 92 | 11 MB |
| H2/RT | 0.8 | 117 | 7 MB (DFT) |
| CH4 (five variants) | 0.3-0.6 each | 40-66 | <= 2 MB |
| PA_chain/GW | 0.5 | 19 | 6 MB |
| AlAs/GW | 0.5 | 19 | 1 MB |
| He/GW | 0.4 | 15 | 1 MB |
| Al111/WORKFLOW | 0.3 | 12 | 13 MB (DFT) |
| Al_bulk/GW-OPTICS | 0.3 | 29 | 1 MB |
| H2/OPTICS | 0.3 | 35 | 7 MB (DFT) |
| H2/SC | 0.2 | 22 | 7 MB (DFT) |
| hBN/GW | 0.2 | 11 | 2 MB |
| Al_bulk/ELPH | 0.1 | 14 | 5 MB |
| DFT workflows | <= 0.2 each | | |

Al_bulk/ELPH had all 14 steps skipped in the first run: its steps use the project keys
`elph`/`elph_pp`, not registered. H2/RT and H2/SC used the binary names (`yambo_rt`, ...) as
keys; they now use `rt`/`rt_pp`, `sc`/`sc_pp` (see legacy-import_progress.md). Rerun with
`rt`, `rt_pp`, `sc`, `sc_pp`, `elph = "yambo_ph"`, `elph_pp = "ypp_ph"`: H2/RT 117, H2/SC 22,
Al_bulk/ELPH 14 passed.

Sets agreed with the user:

- small: AlAs/GW, Al_bulk/ELPH, Al_bulk/GW-OPTICS, H2/OPTICS, H2/RT, H2/SC, He/GW,
  PA_chain/GW, PA_chain/GW-OPTICS, hBN/GW (Al_bulk/GW moved to medium: 6.9 min alone).
- medium: Al111/WORKFLOW, Al_bulk/GW, C6H3Cl3/GW-OPTICS, CH4 x5, H_chain/2.05, H_chain/2.5,
  Iron_With-SOC/DFT, SiH4/WORKFLOW, Si_bulk/DFT, hBN/GW-OPTICS.
- large: Iron_Without-SOC/GW (failed 2 checks at 2x2 and 4x1 on 2026-11-30), Nickel/GW,
  Si_bulk/GW, hBN_2D/GW.
- not stable: GrCo/GW_bench, Si_bulk/GW-RUNTIME.

## 2026-12-02 — implementation (step 2)

- `set` key in the `tests.toml` of the 28 set members; `set` added to
  `WORKFLOW_METADATA_KEYS` (version overlay allowed).
- `selection.py`: `TEST_SETS`, `workflow_sets()`, `workflow_set_tests()` (cumulative,
  unsupported Yambo versions left out, unknown values rejected).
- `cli.py`: exclusive `--small`/`--medium`/`--large` (replace `[tests]` after the Yambo
  version is resolved; log "Test set: ..."), `--list-sets`.
- Default `[tests]` (`data/config.toml`, `config.py`) is the small set; pytest checks both.
- Docs: README "Test Sets", ADDING_TESTS.md (example and final checklist),
  docs/test-layout.md "Test Sets", AGENTS.md.
- pytest: 251 passed, 2 skipped.

## 2026-12-02 — verification

`[tests]` set to `Nickel = ["GW"]` in both run dirs, run with `--small --parallel`, 1x1,
`OPENBLAS_CORETYPE=Haswell`: the flag replaced `[tests]` (no Nickel run).

- Yambo 5.3.0 (`sets_small_y5`): "Test set: small (10 workflows for Yambo 5)", 15 workflows
  with the required DFT, all OK, 59 s wall.
- Yambo 6 r23880, `develop` (`sets_small_y6`): "Test set: small (5 workflows for Yambo 6)"
  (AlAs/GW, H2/OPTICS, He/GW, PA_chain/GW, hBN/GW). AlAs, H2, hBN OK; ypp steps of H2/OPTICS
  skipped (no ypp in that build). **He/GW fails 4 checks and PA_chain/GW 1 check** against
  their Y6 references: COHSEX/PPA ~1e-4 eV, FF up to 1.5% relative (He 05_ff, PA_chain 05_ff).
  Same result serially and without `OPENBLAS_CORETYPE`, so not caused by parallel mode or the
  test-set change; no earlier Y6 run of these two workflows on Corvina to compare with. Open.
- A fresh `yambo-tester -i` config has the small set as `[tests]`.

## 2026-12-09 — Al_bulk/ELPH out of the sets

Al_bulk/ELPH is set aside (its HDF5 SAVE rebuild is on hold, see
`qe-hdf5-dft_progress.md`): its `set = "small"` key was removed, so it is not stable and
runs only when listed in `[tests]` by hand. The packaged default `[tests]` table
(`config.py`, `data/config.toml`) follows the small set and drops it too.

## 2026-12-09 — `-i` with a test set

`-i --medium` and `-i --large` write the config.toml template with that set (and the
smaller ones) in `[tests]`; `-i` and `-i --small` copy the template as before (small
set). The set flags used to be ignored with `-i`. The workflows are not filtered by Yambo
version (none is detected at `-i`); at run time the usual `supported` check applies.
`set_tests_table()` in `config.py`; test `test_init_writes_the_requested_test_set`;
README (Usage, Test Sets) and `docs/test-layout.md` updated.
