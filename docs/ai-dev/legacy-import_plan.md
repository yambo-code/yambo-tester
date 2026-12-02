# Legacy Test Import Plan

## Context

`<YAMBO_TESTS>/TESTS/MAIN` (Corvina: `/scratch/nspallan/claude/old-test-suite/TESTS/MAIN`) holds
33 systems and 68 workflows. Only a few are in yambo-tester today (C6H3Cl3, H2/OPTICS,
PA_chain/GW-OPTICS, Al_bulk/GW-OPTICS and ELPH). Goal: import the remaining ones that can be
rebuilt from their DFT inputs, following `ADDING_TESTS.md` ("Importing A Legacy System"):
a DFT workflow (conversion + init) and dependent workflows with `requires`, references
for Yambo 5 and, for yambo-only workflows, Yambo 6. Unclear structures are skipped and
reported, not guessed.

Progress, per-workflow checklist and the final skip report are tracked in
`docs/ai-dev/legacy-import_progress.md`.

## Rules agreed with the user

- **DFT source**: QE (`pw.x`: scf, or scf then nscf, in that order) or ABINIT (one input,
  datasets inside). Modules: `module load spack/1.1` plus
  `quantum-espresso/7.5--openmpi-5.0.8--gcc-14.3.0-qd52igf` or
  `abinit/10.4.7--openmpi-5.0.8--gcc-14.3.0-672tcju`.
- **Naming**:
  - system folder that is itself a workflow (has `INPUTS/`): `<system>/DFT` + `<system>/WORKFLOW`
    (placeholder name, renamed later);
  - workflow with its DFT inside its own folder: `<system>/DFT-<workflow>` +
    `<system>/<workflow>` with `requires = "DFT-<workflow>"`;
  - workflow using a system-level DFT: `<system>/DFT` + `<system>/<workflow>`, or the existing
    repo `<system>/DFT` when its input is identical.
- **Skip and report**: DFT beyond scf/nscf (shifted grids, fine/double grids, DFPT el-ph,
  several DFT versions, extra scf runs), no DFT inputs, no `INPUTS`, missing executable,
  anything unclear.
- **Executables**: as the legacy driver (`libs/RUN_executables.pm`): marker file in the
  workflow folder `RT`/`PL` -> `yambo_rt` (ypp steps `ypp_rt`), `SC`/`MAGNETIC` -> `yambo_sc`
  (`ypp_sc`), `NL` -> `yambo_nl`, `ELPH` -> `yambo_ph`; ypp steps detected from the input
  runlevels (`RUN_get_runlevels.pm`). Yambo 5.3.0 provides yambo, ypp and the `_rt/_sc/_nl/_ph`
  pairs (no `yambo_qed`). Workflows using a non-`yambo` executable: `supported = ["5"]`.
- **Yambo 6**: yambo-only workflows are ported to Y6 too (BSE steps `skip`, inputs renamed
  as in H2/OPTICS and C6H3Cl3/GW-OPTICS, `develop` variant with r23880).
- **References**: Y5 from Yambo 5.3.0, 1 MPI x 1 thread, `OPENBLAS_CORETYPE=Haswell`; legacy
  references kept where 5.3.0 passes them, the others regenerated (`tester-dump` for
  databases), as for C6H3Cl3. Y6 after a Y5/Y6 comparison written in the `tests.toml` header.

## Triage (from the inventory)

**To port (20 workflows)**

| System | DFT (code, inputs) | New workflows | Exe | Y6 |
| --- | --- | --- | --- | --- |
| Al111 | ABINIT `Al111-kss.in` | `Al111/DFT`, `Al111/WORKFLOW` | yambo | yes |
| SiH4 | QE `pw_scf.inp` + `pw_nscf.inp` | `SiH4/DFT`, `SiH4/WORKFLOW` | yambo | yes |
| AlAs/RT | ABINIT, identical to repo `AlAs/DFT` | `AlAs/RT` (requires `DFT`) | yambo_rt | no |
| Black-Phosphorus/RT | QE scf + nscf | `DFT-RT`, `RT` | yambo_rt | no |
| CH4 (Distorted_A, Distorted_A_fcc, Distorted_B, Symmetric) | QE scf + nscf, pseudos in `CH4/psp` | `DFT-<variant>`, `<variant>` | yambo | yes |
| CH4/Symmetric_b3lyp | QE scf only (B3LYP) | `DFT-Symmetric_b3lyp`, `Symmetric_b3lyp` | yambo | yes |
| GaAs001-c4x4/YAMBO | QE scf + nscf (system-level `PWSCF`) | `DFT`, `YAMBO` | yambo | yes |
| GaAs/NonUniformK | QE scf + non-uniform-k nscf | `DFT-NonUniformK`, `NonUniformK` | yambo_rt | no |
| H2/RT, H2/SC | repo `H2/DFT` (same legacy DFT) | `RT`, `SC` (requires `DFT`) | yambo_rt, yambo_sc | no |
| hBN/GW-OPTICS | ABINIT `in` (differs from repo `hBN/DFT`) | `DFT-GW-OPTICS`, `GW-OPTICS` | yambo | yes |
| hBN/NONDIAGCELL | QE supercell scf | `DFT-NONDIAGCELL`, `NONDIAGCELL` | yambo | yes |
| H_chain (2.05, 2.5) | ABINIT `h2_chain.in` each | `DFT-2.05`, `2.05`, `DFT-2.5`, `2.5` | yambo | yes |
| Si_surface/OPTICS, Si_wire/OPTICS | ABINIT one input each | `DFT-OPTICS`, `OPTICS` | yambo | yes |

**Skipped (reason)**

- Already in the repo: C6H3Cl3, PA_chain, Al_bulk/GW-OPTICS, Al_bulk/ELPH, H2/OPTICS,
  Iron/abinit (Iron_With/Without-SOC).
- DFT beyond scf/nscf: hBN/RT (two ABINIT versions + DbGd), hBN/GW-SHIFTED (shifted nscf),
  Si_bulk/GW-OPTICS and Si_bulk/RT (shifted/fine grids, GKKP), Iron/pwscf (shifts, FineGd),
  LiF (QE and ABINIT with shifts, unclear which feeds which workflow), Si001-c4x2 (three QE
  runs), MoS2 (three-level nesting, shifts), Diamond/ELPH1 and Si_bulk/ELPH (DFPT).
- No DFT inputs: Benzene, Beryllium/YPP, Black-Phosphorus/GW-OPTICS, CH4/MAGNETIC,
  hBN/GW-ANISOTROPY, PHEL, PL, SC, YPP, NL, He/P2Y, NiBr2, MoS2/A2Y, MoS2/pwscf/RT,
  Si_bulk/SC, Si_bulk/PBE0, Si_bulk/ELPH/QP_CTL.
- No `INPUTS` / empty: Dummy, Silane, WS2, BeH, TO_BE_ADDED.
- Missing executable: Si_bulk/QED (`yambo_qed` not in Yambo 5.3.0).
- Doubtful: Na_bulk/GW-OPTICS (no legacy references), He/GW legacy (its DFT is the repo
  He/DFT, and the repo already has a different He/GW), Al111/INPUTGEN and SiH4/BROKEN_inputs
  (not run workflows).

## Steps

1. **Docs and code prerequisites**
   - write `docs/ai-dev/legacy-import_plan.md` and `_progress.md`;
   - `tests/test_workflow_metadata.py`: treat `DFT-*` folders like `DFT` (y6 tarball URL);
   - `ADDING_TESTS.md` / `docs/test-layout.md`: document `DFT-<workflow>`, the `WORKFLOW`
     placeholder, and the executable mapping from legacy markers;
   - check `[executables]` handling for `ypp_rt`, `ypp_sc`, `yambo_rt`, `yambo_sc`
     (`src/yambo_tester/data/workflow_keywords.toml`, registry in `config.py`).
2. **Per workflow, in this order** (small first): H2/RT, H2/SC, AlAs/RT, H_chain, Al111,
   SiH4, Si_wire, Si_surface, hBN/NONDIAGCELL, CH4 (5), Black-Phosphorus/RT,
   GaAs/NonUniformK, hBN/GW-OPTICS, GaAs001-c4x4:
   1. DFT: port the input (ABINIT 10 rules of `ADDING_TESTS.md`; QE 7.5 as is unless it
      fails), run in `<WORK>/QE/<system>` or `<WORK>/ABINIT/<system>`, compare etotal and
      eigenvalues with the legacy output when present; pack `<system>_<DFT type>.tar.gz`
      with the raw DFT output, put it in the cache, write `sha256`. Run failure or mismatch
      -> skip and report.
   2. `tests.toml` of the DFT workflow (template `p2y`/`a2y` + `init`, init input from the
      legacy `01_init` when it has variables), Y5 and Y6 references.
   3. Dependent workflow: legacy `INPUTS` to `INPUTS/Y5`, steps with `flags`/`actions` from
      the legacy `.flags`/`.actions`, `exe` from the markers, `dependencies`; run Y5, keep the
      legacy references that pass, regenerate the others.
   4. Yambo-only workflows: Y6 inputs, Y5/Y6 comparison, Y6 references, BSE steps `skip`.
   5. Update the progress file; commit per system on `new-tests` (no push without asking).
3. **Final**: default `[tests]` unchanged (new workflows opt-in) unless asked; update
   `docs/test-layout.md` (who requires what), `docs/ai-dev/imported-test-validation-progress.md`;
   final report in the progress file and to the user: ported, skipped with reason, tarballs
   to upload.

## Verification

- Each ported workflow: Yambo 5.3.0 run passes (1x1); yambo-only workflows also pass with
  Yambo 6 r23880 (`develop`); DFT reproduces the legacy etotal/eigenvalues when a legacy
  output exists.
- `pytest` after each system.
- At the end, one `--parallel` run of all new workflows with Yambo 5.3.0, compared with the
  per-workflow results.
