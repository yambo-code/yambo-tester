# Legacy Test Import Progress

Plan: `docs/ai-dev/legacy-import_plan.md`.

## Checklist

- [x] Inventory and triage of `<YAMBO_TESTS>/TESTS/MAIN` (plan).
- [x] 1. Prerequisites: metadata test for `DFT-*`, docs (`DFT-<workflow>`, `WORKFLOW`,
  legacy executable markers), executable registry for `yambo_rt`/`yambo_sc`/`ypp_*`.
- [x] H2/RT
- [x] H2/SC
- [ ] AlAs/RT
- [ ] H_chain/2.05
- [ ] H_chain/2.5
- [ ] Al111/WORKFLOW
- [ ] SiH4/WORKFLOW
- [ ] Si_wire/OPTICS
- [ ] Si_surface/OPTICS
- [ ] hBN/NONDIAGCELL
- [ ] CH4/Distorted_A
- [ ] CH4/Distorted_A_fcc
- [ ] CH4/Distorted_B
- [ ] CH4/Symmetric
- [ ] CH4/Symmetric_b3lyp
- [ ] Black-Phosphorus/RT
- [ ] GaAs/NonUniformK
- [ ] hBN/GW-OPTICS
- [ ] GaAs001-c4x4/YAMBO
- [ ] Final: docs, parallel run of all new workflows, skip report.

## Log

### 2026-12-02 (plan)

- Inventory of the legacy suite: 33 systems, 68 workflows. Executable selection read from
  the legacy driver (`libs/RUN_executables.pm`, `libs/RUN_get_runlevels.pm`): marker files
  `RT`, `PL`, `SC`, `MAGNETIC`, `NL`, `ELPH`, `QED` in the workflow folder pick
  `yambo_rt`, `yambo_sc`, `yambo_nl`, `yambo_ph`, `yambo_qed`; ypp variants follow the input
  runlevels. Yambo 5.3.0 has `yambo`, `ypp`, `yambo_rt/sc/nl/ph` and `ypp_rt/sc/nl/ph`, no
  `yambo_qed`.
- Decisions with the user: nested DFT folders become `<system>/DFT-<workflow>`; DFT beyond
  scf/nscf is skipped; workflows without DFT inputs are skipped; yambo-only workflows are
  ported to Yambo 6 too. Triage: 20 workflows to port, the rest skipped with a reason
  (see the plan).

### 2026-12-02 (prerequisites, H2/RT, H2/SC)

- `tests/test_workflow_metadata.py`: `DFT-*` folders follow the `DFT` rules
  (`is_dft_workflow()`).
- `ADDING_TESTS.md`: legacy layout names (`WORKFLOW`, `DFT-<workflow>`) and the executable
  table from the legacy markers; `actions` documentation updated.
- `runner.py` actions: `mkdir -p DIR` and `cp -r SRC DST` (directories, `cp` semantics),
  used by the legacy RT/SC actions; other commands (`rm -fr`, `mv`, `rmdir`) already ran
  through `subprocess`. Test in `tests/test_runner_p2y.py`.
- `data/workflow_keywords.toml` regenerated (new executables `yambo_rt`, `ypp_rt`,
  `yambo_sc`, `ypp_sc`; runlevels `rt`, `collisions`, `sc`, `ypp`); the `--list-*` tests now
  compare with the packaged file.
- Helper scripts (not in the repo): `legacy2toml.py` drafts a workflow from a legacy folder
  (steps from `INPUTS`, `flags`/`actions`, `exe` from the markers and ypp runlevels,
  dependencies from flags/actions and the last init/fixsyms step, legacy `o-` references
  mapped to steps); `finalize_refs.py` settles the Y5 references from a 5.3.0 run (legacy
  kept if it passes, otherwise regenerated; database variables matched to the legacy dump or
  standard per database; references to outputs that 5.3.0 no longer writes are dropped; one
  report reference per step).
- H2/RT (23 steps, `yambo_rt`/`ypp_rt`) and H2/SC (8 steps, `yambo_sc`/`ypp_sc`) on the
  existing H2/DFT (`requires = "DFT"`). The legacy `SAVE_backup` is rebuilt from the DFT SAVE
  (`ns.*`) by extra first actions; the legacy actions (`rm -fr SAVE`, `mv FixSymm/SAVE`,
  `cp -r SAVE_backup SAVE`) are kept. All steps finish with Game Over.
  - RT: 24 legacy references kept, 46 regenerated (time series have one more row in 5.3.0;
    x polarization agrees to 2e-5 relative; ypp_rt spectra within 2-4% of the maximum),
    3 dropped (`COLLISIONS_HXC_fragment_2` not written). Validation: 121 passed.
  - SC: 3 kept, 3 regenerated, 2 dropped. Validation: 24 passed.
  - Duplicate init references (they all check the final SAVE) kept only for the last init.
- `pytest`: 243 passed, 2 skipped.
