# Legacy Test Import Progress

Plan: `docs/ai-dev/legacy-import_plan.md`.

## Checklist

- [x] Inventory and triage of `<YAMBO_TESTS>/TESTS/MAIN` (plan).
- [x] 1. Prerequisites: metadata test for `DFT-*`, docs (`DFT-<workflow>`, `WORKFLOW`,
  legacy executable markers), executable registry for `yambo_rt`/`yambo_sc`/`ypp_*`.
- [x] H2/RT
- [x] H2/SC
- [x] AlAs/RT (skipped)
- [x] H_chain/2.05
- [x] H_chain/2.5
- [x] Al111/WORKFLOW
- [x] SiH4/WORKFLOW
- [x] Si_wire/OPTICS (skipped)
- [x] Si_surface/OPTICS (skipped)
- [x] hBN/NONDIAGCELL (skipped)
- [x] CH4/Distorted_A
- [x] CH4/Distorted_A_fcc
- [x] CH4/Distorted_B
- [x] CH4/Symmetric
- [x] CH4/Symmetric_b3lyp
- [x] Black-Phosphorus/RT (skipped)
- [x] GaAs/NonUniformK (skipped)
- [x] hBN/GW-OPTICS (Y5; Y6 port pending)
- [x] GaAs001-c4x4/YAMBO (skipped)
- [x] Final: docs, parallel run of all new workflows, skip report.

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

### 2026-12-02 (AlAs/RT, H_chain)

- AlAs/RT skipped: its legacy DFT input is the one of the repo AlAs/DFT, but `yambo_rt`
  stops on the full-symmetry SAVE ("Detected 40 wrong symmetries (out of 48)", "Use ypp -y to
  repair the symmetry group"). The legacy workflow has no fixsyms step (its SAVE came
  pre-reduced in the tarball), so the field and options of that step are unknown.
- H_chain/2.05 and H_chain/2.5: `DFT-2.05` and `DFT-2.5` (ABINIT 10.4.7, legacy
  `h2_chain.in` ported: `iomode 3`, `prtkbff2 1`, `istwfk2 *1`, KSS dropped; no legacy DFT output
  to compare with), default init, Y5 and Y6. Tarballs `H_chain_DFT-2.05.tar.gz` (81 MB) and
  `H_chain_DFT-2.5.tar.gz` (90 MB): WFK with 80 k-points in a 25x25 bohr box. Y5 vs Y6:
  identical eigenvalues, same shells; for 2.05 the umklapp G indexes differ (a2y ordering).
- Workflows `2.05` and `2.5` (`requires = "DFT-<v>"`): ALDA r-space BSE, SEX BSE with and
  without RIM, LRC Dyson. Legacy SEX BSE, RIM and LRC references kept; ALDA spectra (10-36%
  off), em1s dumps and, for 2.5, the SEX jdos regenerated. Yambo 5 only: Y6 has no BSE, and
  its LRC input has no `LRC_alpha` nor `XfnQP_E`.
- Validation: Yambo 5.3.0 DFT 9/9 and workflow 22/22 for both; Yambo 6 r23880 DFT 10/10.

### 2026-12-02 (Al111)

- Al111/DFT: legacy Abinit 6.0.2 input ported (`abinit_port.py`: no `.files`, `iomode 3`, KSS
  dropped, `prtwf2`/`prtkbff2`, `istwfk2 *1`, `nshift` -> `nshiftk`, an old abbreviation
  Abinit 10 rejects); etotal identical to the legacy output. Tarball `Al111_DFT.tar.gz` (13 MB).
  Legacy `ndb.gops` kept, `ndb.kindx` regenerated (k ordering). Y5/Y6: identical eigenvalues,
  same shells, umklapp G indexes differ (a2y ordering).
- Al111/WORKFLOW (placeholder name): RPA EELS at q2, RPA eps with Drude term, HF. Legacy
  spectra and `.hf` kept; HF dump regenerated. Y6 inputs for EELS and HF (agree with Y5 within
  5e-5 of the maximum and 1e-5 eV). Drude step skipped in Y6: r23880 does not read
  `OPT_DrudeW` (report shows ~0 eV with both `eV` and `[eV]`).
- Validation: Y5 DFT 9/9, WORKFLOW 12/12; Y6 DFT 10/10, WORKFLOW 8 passed + 1 skipped.

### 2026-12-02 (SiH4)

- SiH4/DFT: legacy `pw_scf.inp`/`pw_nscf.inp` run with QE 7.5 (`spack/1.1` modules): total
  energy within 1e-7 Ry and the 40 eigenvalues within 3 meV of the legacy QE 5.0.2 outputs
  (kept as `scf_reference.out`, `nscf_reference.out`). Init from the legacy `01_init`
  (`MaxGvecs = 50447`). Tarball `SiH4_DFT.tar.gz` (62 MB, 35 bohr box). Legacy `ndb.gops`
  and `ndb.kindx` reproduced by Yambo 5.3.0.
- SiH4/WORKFLOW (placeholder name): all legacy spectra (IP, ALDA, SEX BSE) reproduced by
  Yambo 5.3.0; em1s dumps regenerated (G ordering). `BROKEN_inputs` not imported.
- Yambo 6: IP (G-space dipoles) and static W ported; Y6 vs Y5: IP eps within 0.4% of the
  maximum, static X within 0.2%. Skipped in Y6: the BSE steps and `02_IP-RPA_x_Rspace`,
  where r23880 crashes with a segmentation fault (`DipApproach = "R-space x"`) - a Yambo 6
  bug to report.
- Validation: Y5 DFT 9/9, WORKFLOW 29/29; Y6 DFT 10/10, WORKFLOW 7 passed + 5 skipped.

### 2026-12-02 (Si_wire, Si_surface, hBN/NONDIAGCELL, CH4)

- Si_wire/OPTICS and Si_surface/OPTICS skipped: their `.files` use
  `../../Pseudo_Potentials/Si-mt.fhi` and `H-mt.fhi`, which are not in the legacy checkout.
- hBN/NONDIAGCELL skipped: its DFT folder has no pseudopotentials (identical
  `[BN].pz-vbc.UPF` exist in hBN/GW-SHIFTED and VALIDATE/hBN/NL and were tried); with them the
  legacy `ndb.gops` is reproduced but `ndb.kindx` is not (192 vs 144 values: different q set)
  and the IP spectra differ by 10-40% at the same peaks. Too many unknowns.
- CH4: five `DFT-<variant>` (QE 7.5, legacy inputs with `pseudo_dir` pointing to the local
  copies of `CH4/psp`; total energies within 4e-7 Ry, eigenvalues within 4 meV of the legacy
  QE 6.5/6.6 outputs; B3LYP scf only) with Y5 and Y6 references (identical eigenvalues, same
  shells and indexes). Workflows Distorted_A, Distorted_A_fcc, Distorted_B, Symmetric,
  Symmetric_b3lyp: Yambo 5 only (every step uses the BSE solver). Legacy references kept
  where they pass (29/34 for Distorted_A, about half elsewhere); regenerated spectra are within
  2-6% of the legacy ones, except the coupling BSE (`02_BSE_CPL`) of Symmetric (72%) and
  Symmetric_b3lyp (95%, 24 instead of 22 sorted excitons): to be checked by a Yambo expert.
- Generator fix: legacy dot files (`INPUTS/.empty`) were taken as steps; ignored now, and
  the three affected CH4 workflows were rebuilt.
- Validation (parallel mode, 1 core per workflow): Y5 all OK (DFT 9/9, workflows 40/66/40/59/50);
  Y6 DFT 10/10.

### 2026-12-02 (Black-Phosphorus/RT, GaAs/NonUniformK, hBN/GW-OPTICS)

- Black-Phosphorus/RT skipped: a `do_it.sh` builds part of the inputs (steps 10/11 templated on
  `TIME`) and extra `eq`/`neq`/`dips` folders outside the step sequence; scf and nscf use
  different `pseudo_dir` and k grids.
- GaAs/NonUniformK skipped: scf and nscf have different QE prefixes (`gs_converged`,
  `sampling_1k-maxfreq`), so the nscf needs an undocumented copy of the scf data.
- hBN/GW-OPTICS: `DFT-GW-OPTICS` (legacy Abinit 5.6.4 input, etotal identical with Abinit
  10.4.7; tarball 11 MB; Y5 and Y6 references, umklapp indexes differ by the a2y ordering) and
  `GW-OPTICS` with 57 of the 63 legacy steps (39 yambo, 18 ypp). Not imported:
  `04_BSE_restart` (restarts from a BSE database interrupted on purpose and shipped in the
  legacy folder) and the four ypp exciton sort steps (the legacy driver ran `ypp -e s`; the input
  alone does nothing in 5.3.0). Exciton wavefunction plots: reports only (1D/2D outputs are
  empty with 5.3.0, xsf/cube are not columns). About 270 legacy references kept, 37
  regenerated. Validation Y5: DFT 9/9, GW-OPTICS 363 passed; Y6 DFT 10/10. The Y6 port of the
  GW and IP/RPA steps (about 7 inputs) is still to do.

### 2026-12-02 (GaAs001-c4x4, final runs, report)

- GaAs001-c4x4/YAMBO skipped: its DFT is reproduced by QE 7.5 (energy within 1e-8 Ry,
  eigenvalues within 0.7 meV), but its steps use the `sursp`/`ras` runlevels (reflectance
  anisotropy), which no Yambo 5.3.0 executable implements: the steps only run the setup.
- Final runs in parallel mode (12 cores, 1 per workflow), Yambo 5.3.0 and Yambo 6 r23880
  (`develop`), all new workflows: every workflow OK. Y5 wall time 3 min 19 s (hBN/GW-OPTICS
  alone 3.3 min), Y6 16 s.

## Report

Ported (Yambo 5; Yambo 6 where noted):

| Workflow | Requires | Y6 |
| --- | --- | --- |
| H2/RT, H2/SC | `DFT` (existing) | no (`yambo_rt`, `yambo_sc`) |
| H_chain/2.05, H_chain/2.5 | `DFT-2.05`, `DFT-2.5` (Y5+Y6) | no (BSE; LRC input not portable) |
| Al111/WORKFLOW | `DFT` (Y5+Y6) | yes, Drude step skipped (r23880 ignores `OPT_DrudeW`) |
| SiH4/WORKFLOW | `DFT` (Y5+Y6) | yes, BSE and R-space dipole step skipped (r23880 segfault) |
| CH4/Distorted_A, Distorted_A_fcc, Distorted_B, Symmetric, Symmetric_b3lyp | `DFT-<variant>` (Y5+Y6) | no (BSE solver only) |
| hBN/GW-OPTICS | `DFT-GW-OPTICS` (Y5+Y6) | not yet (GW and IP/RPA steps portable) |

To check: the coupling BSE (`02_BSE_CPL`) of CH4/Symmetric and CH4/Symmetric_b3lyp differs
strongly from the legacy references (72% and 95% of the maximum); the ALDA spectra of H_chain
differ by 10-36%.

Skipped, with the reason:

- already in the repository: C6H3Cl3, PA_chain, Al_bulk/GW-OPTICS, Al_bulk/ELPH, H2/OPTICS,
  Iron/abinit;
- AlAs/RT: needs a symmetry-reduced SAVE (the legacy one came pre-made, no fixsyms step);
- Si_wire/OPTICS, Si_surface/OPTICS: pseudopotentials missing from the legacy checkout;
- hBN/NONDIAGCELL: pseudopotentials missing, and with the hBN ones the q set and spectra differ;
- Black-Phosphorus/RT: inputs generated by `do_it.sh`, inconsistent scf/nscf setup;
- GaAs/NonUniformK: scf and nscf with different QE prefixes;
- GaAs001-c4x4/YAMBO: `sursp`/`ras` not implemented in Yambo 5.3.0;
- DFT beyond scf/nscf: hBN/RT, hBN/GW-SHIFTED, Si_bulk/GW-OPTICS, Si_bulk/RT, Iron/pwscf, LiF,
  Si001-c4x2, MoS2, Diamond/ELPH1, Si_bulk/ELPH;
- no DFT inputs: Benzene, Beryllium/YPP, Black-Phosphorus/GW-OPTICS, CH4/MAGNETIC,
  hBN/GW-ANISOTROPY, hBN/PHEL, hBN/PL, hBN/SC, hBN/YPP, hBN/NL, He/P2Y, NiBr2, MoS2/A2Y,
  MoS2/pwscf/RT, Si_bulk/SC, Si_bulk/PBE0, Si_bulk/ELPH/QP_CTL;
- no `INPUTS`: Dummy, Silane, WS2, BeH, TO_BE_ADDED;
- missing executable: Si_bulk/QED (`yambo_qed`);
- doubtful: Na_bulk/GW-OPTICS (no legacy references), legacy He/GW (covered by the repo He);
- partial: hBN/GW-OPTICS without `04_BSE_restart` and the ypp exciton sort steps.

Tarballs to upload to `https://media.yambo-code.eu/robots/databases/y6` (in the Corvina cache):
`H_chain_DFT-2.05.tar.gz` (81 MB), `H_chain_DFT-2.5.tar.gz` (90 MB), `Al111_DFT.tar.gz`
(13 MB), `SiH4_DFT.tar.gz` (62 MB), `CH4_DFT-<variant>.tar.gz` (five, under 1.4 MB each),
`hBN_DFT-GW-OPTICS.tar.gz` (11 MB).

## 2026-12-02 — project executable keys

Steps name project executables by key, not by binary: `rt`/`rt_pp`, `sc`/`sc_pp`,
`nl`/`nl_pp`, `elph`/`elph_pp`, mapped in `[executables]` (`rt = "yambo_rt"`,
`rt_pp = "ypp_rt"`, `elph = "yambo_ph"`, ...). H2/RT and H2/SC used the binary names as
keys; they now use `rt`/`rt_pp` and `sc`/`sc_pp`. ADDING_TESTS.md, README.md,
docs/test-layout.md, the packaged `config.toml` comments and `workflow_keywords.toml`
follow the convention. Check with Yambo 5.3.0 1x1: H2/RT 117, H2/SC 22, Al_bulk/ELPH 14
passed (ELPH had all steps skipped before, since `elph` was not registered).

## Rename of the placeholder workflows (2026-12-09)

Al111/WORKFLOW and SiH4/WORKFLOW were renamed to Al111/OPTICS and SiH4/OPTICS (both
are optics workflows). Earlier entries in this file and in the other `docs/ai-dev`
files keep the old name as history; `docs/test-layout.md`, `ADDING_TESTS.md` and the
two `tests.toml` headers use the new one.

## Rename of the H_chain workflows (2026-12-09)

H_chain/2.05 and H_chain/2.5 were renamed to H_chain/OPTICS-2.05 and H_chain/OPTICS-2.5.
Their DFT workflows keep the names DFT-2.05 and DFT-2.5 (`requires` unchanged); the
tarballs belong to the DFT workflows and are not affected. Earlier entries keep the old
names as history.
