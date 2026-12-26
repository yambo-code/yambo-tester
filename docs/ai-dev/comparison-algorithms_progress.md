# Reference Check Algorithms Progress

Plan: `comparison-algorithms_plan.md`.

## 2026-12-22

- [x] Branch `comparison-algorithms`.
- [x] Engine `check_algorithms.py`, validator and `tester --algorithm`, unit tests.
- [x] First assignment: 921 entries of 36 `tests.toml` files and of the templates. Tolerances chosen from the
  type of data, before any run:

| Data | Algorithm | Tolerance |
| --- | --- | --- |
| energies | `absolute` | 1 meV (3.7e-5 Ha in databases) |
| indexes, counts | `exact` | - |
| spectra and response matrices | `complex` | 0.05, or the value the file already had |
| renormalization factors | `complex` | the value the file already had, otherwise 0.01 |
| time series | `signal` | 0.01 |
| wavefunctions, form factors, Coulomb integrals of deterministic steps | `magnitude`, `relative` | 1e-3 |
| Monte Carlo integrals (RIM) | `relative` | 0.01, or the value the file already had |
| linewidths | `relative` | 0.1, `noise_floor` 1e-3 meV |

- [x] Measurement runs: Yambo 5.3.0 and 6, 1 and 2 MPI tasks, `--large`, with the old checks
  (snapshot of commit e38e0a2). Run directories `<WORK>/config/algo_{y53,y6}_np{1,2}-20261222`.
- [x] Old/new comparison on the same outputs (`recheck.py`), see below.
- [x] Final runs with the new code, `<WORK>/config/algo_final_*-20261222`, 2 tasks:

| Run | Passed | Failed | Skipped |
| --- | --- | --- | --- |
| `y53_np2`: Yambo 5.3.0, large set | 1311 | 61 | 2 |
| `y6_np2`: Yambo 6, large set | 312 | 17 | 20 |
| `y54gpu`: 5.4-6329df22b CUDA Fortran, small set | 238 | 23 | 141 |
| `y54cpu`: same commit on CPU, 5 workflows and the DFT ones they need | 157 | 16 | 1 |

  The failures of `y53_np2` and `y6_np2` are exactly those predicted offline (tables below).
  The GPU run has 9 failures that 5.3.0 does not have:
  - `05_ff.qp` and `ndb.QP`, largest E-Eo difference on 5.3.0 / 5.4 CPU / 5.4 GPU: AlAs 0.1 / 0.1 / 7.3 meV,
    He 0.6 / 3.3 / 8.8 meV, PA_chain 0.02 / 0.5 / 4.4 meV. Sc(Eo) agrees within 0.4 meV, the
    renormalization factor changes by 1e-3 to 4e-3: the difference is in the derivative of the
    full-frequency self-energy. GPU only for AlAs and PA_chain, partly the version for He;
  - PA_chain/GW-OPTICS `em1s` of `04_BSE`, `04_BSE_ws`: same values on CPU and GPU, so it is version 5.4;
  - hBN/DFT `ndb.kindx`: 5.4 differs also on CPU, and CPU and GPU differ from each other: the order of
    the points is not reproducible between builds.
- The second-level check `group_sum` did not accept any value in these runs: it is covered by the unit
  tests only.
- [x] Sensitivity test on the references alone (one column perturbed at a time, 7816 perturbations). It
  changed the design in two points:
  - the second-level check first compared the mean of a group: an error on one value was diluted by the
    size of the group (2 meV accepted for the triplets of He/GW). It now compares the sum
    (`group_sum`) with the tolerance of a single value;
  - `complex` does not see an imaginary part much smaller than the real one (Drude eps, transparent
    regions). Imaginary parts with one sign are now checked by themselves too, with the old 10%.
  Columns still not covered one by one, by design: Im(Z) (small against Re(Z)), the parts of the
  Green's functions that are small against the modulus, the components of `current`, `polarization`
  and `eps_along_E` that vanish by symmetry (measured on the scale of the vector).
- [x] User documentation.

## Old/new comparison

Number of references (text and NetCDF) for each change of result:

| Run | ok -> ok | fail -> ok | ok -> fail | fail -> fail |
| --- | --- | --- | --- | --- |
| Y5 5.3.0, 1 task | 812 | 0 | 50 | 0 |
| Y5 5.3.0, 2 tasks | 777 | 23 | 50 | 12 |
| Y6, 1 and 2 tasks (same results) | 154 | 6 | 5 | 12 |

(One whitelisted reference more in each direction for Y5. 20 Y6 steps are not supported and not run.)

**fail -> ok**: zero crossings of Re or Im in spectra, E-Eo close to zero, and the exciton weights of
hBN/GW-OPTICS, whose rows have equal weights and change order with 2 tasks (`sort_by`).

### Corrections made after the comparison

The first comparison gave 94 `ok -> fail`. 44 of them were errors of the new checks, not of the data:

- the tolerance of the abscissa assumed 6 printed digits, but many references have 4 (`10.01` for
  10.00802). The rounding of the printed reference is now part of the accepted error. The same holds
  after an `offset`: 1.005 - 1 has one digit left. Cost, from the sensitivity test: a shift of the
  abscissa smaller than the last printed digit is not seen in 14 files;
- the abscissa of `G_Sc` is centered on the computed QP energy: it is an energy, checked with 1 meV.

No tolerance was enlarged.

### ok -> fail that remain

The 1-2 task difference is the numerical dispersion. For the first group it is at least 10 times
smaller than the distance from the reference (0 in most columns): the reference does not describe
this executable with this tarball. The old 10% tolerance and the uncompared first column hid it.
The origin is in the notes of the `tests.toml` files: when the legacy workflows were imported, the
legacy references (old Yambo versions and SAVEs) were kept wherever Yambo 5.3.0 passed the old check.
Only the He, Al_bulk, PA_chain and Yambo 6 rows are not legacy imports of December 2026: there the
SAVE (or the code) changed after the reference. This is inferred from dates and notes, not verified by
rerunning the old executables.

| References | Largest difference | Notes |
| --- | --- | --- |
| CH4/Distorted_A_fcc, Distorted_B: energies of `E_IP`, `E_INDX`, `Esort` (17 files) | 1.4 and 3.2 meV | differences of KS energies: they depend on the SAVE only |
| CH4/Symmetric `02_BSE_CPL.Esort` | **84 meV** | legacy reference: the `alpha` spectra of the same step were regenerated in December because the legacy ones differ by 72%, `Esort` was not |
| CH4/Symmetric_b3lyp `E_IP` (2) | factor 3 and 6 in `04_TDDFT` | the factor equals the degeneracy in column 2: sum over the states instead of one state |
| CH4 `CD_q1` (3) | 8-23% of the local value | dichroism spectra, 1e-8 |
| He/DFT `ns.db1`, `ns.electrons` | 1.15 meV | `p2y` only converts: the reference comes from another SAVE |
| Nickel/DFT Y6 `kb_pp` | 0.5% of one small value | as He |
| Al111, H_chain/DFT-2.5, hBN/DFT-GW-OPTICS `ndb.gops` | one more shell | the output has a shell that the reference does not have (Al111: 2069, 7.377) |
| Al_bulk/GW-OPTICS COHSEX `qp` (2), `em1s` (2) | 12 meV | bands of a degenerate group that is only partly computed: `group_sum` cannot be applied |
| C6H3Cl3/GW-OPTICS `qp` (2), `HF_and_locXC` (2), `cutoff` | 7 meV | Vxc |
| PA_chain/GW-OPTICS `qp` (4), `HF_and_locXC` (6) | 6 meV | Vxc and Sx up to 1.3 meV |
| H2/RT `01_td_ip_qssin.current`, `_vel.polarization` | 1.26% of the norm (limit 1%) | never checked before |
| hBN_2D/GW Y6 `em1s`, `ppa`, `RIM_W` | 0.2-0.5% of a few values | the energies of the same workflow already failed (20 meV) |

Failures caused by the numerical dispersion:

| References | Dispersion | Notes |
| --- | --- | --- |
| Si_bulk/GW `11_ff_s.qp` | 6.9 meV on Sc(Eo) | larger than 1 meV with 1 and 2 tasks |
| hBN_2D/GW `03_cohsex.qp` | 1.2 meV | difference 1.7 meV |
| CH4/Distorted_A_fcc `04_TDDFT.Esort`, column 5 | 1e-9 | zero in the reference (1e-19): noise |
| H2/RT `02_tdh`, `03_tdlda.thermodynamics` | as large as the data | temperatures and entropies from energies of 1e-9 eV; with 2 tasks only, already failing |
| Iron_Without-SOC/GW `04_ppa`, Si_bulk/GW `07_ppa_T` | 6.6 and 1.6 meV | with 2 tasks only, already failing |
| Si_bulk/GW `04_ppa`, `05_rim_ppa`, `09_ppa_gf` | NaN | known PPA bug of Yambo 5.3.0 with 2 tasks, already failing |

`axis_shift` is not needed: no spectrum fails because of a shift.

### Decisions left to the user

1. Regenerate the references of the first table with Yambo 5.3.0 (and 6), 1 task.
2. `skip_columns` for the temperatures and entropies of `thermodynamics`, and for column 5 of
   `04_TDDFT.Esort` in CH4/Distorted_A_fcc.
3. Tolerance of the QP energies of `11_ff_s`, `03_cohsex` (hBN_2D), `04_ppa` (Iron) and `07_ppa_T`:
   1 meV is smaller than their numerical dispersion.

Scripts: `/scratch/nspallan/tmp/agents/yambo-tester-algorithms/{recheck,spread,sensitivity}.py`.

## Single and double precision, module and tarball (2026-12-22)

Yambo 5.3.0, large set, 864 `ok` references. Builds: Spack modules (single `xpd4glq`, double
`hvznrlc`) and a new build of the same release tarball in both precisions
(`opt/yambo/5.3.0-tarball-{single,double}-cpu`: `make all`, configure defaults, no FMA
instructions; the modules have them). No reference was changed.

| Compared runs | Within 1% of the accepted error | Beyond the accepted error |
| --- | --- | --- |
| single module, 1 and 2 tasks | 743 | 15 (6 are NaN) |
| double module, 1 and 2 tasks | 861 | 3 |
| single, module and tarball (2 tasks) | 416 | 43 (6 are NaN) |
| double, module and tarball (2 tasks) | 836 | 23 |
| single and double module (1 task) | 323 | 59 |

Tests, passed / failed / skipped: double module 1270/101/3 (1 and 2 tasks), tarball single
1290/81/3, tarball double 1268/103/3. No NaN in the `qp` files of the double module run with 2 tasks.

### Findings

1. **Static limit of the PPA with fractional occupations** (Al_bulk `04_ppa`, `06_ppa_T`; Si_bulk
   `07_ppa_T`). The static frequency is `epsilon(1._SP)` (`X_dielectric_matrix.F:108`, same line in
   Yambo 5.4 and 6): 1.2e-7 Ha in single and 2.2e-16 Ha in double precision. The static matrix is
   wrong at some q: in double the head of eps^-1 - 1 goes to -1 (Al q=6, 7; Si q=3, 4, 6, 7); in Si
   also in single at q=6, 7 (-0.99, COHSEX with the same occupations gives -0.76, -0.63). E-Eo
   changes by up to 680 meV. Test: the double build with only this number set to 1.19e-7 changes
   E-Eo by up to 1.1 eV (Al) and 0.4 eV (Si) and does not give back the single result, so the
   rounding of the energies matters too. The likely mechanism (not proven) is transitions between
   nearly degenerate partly occupied states, with an energy comparable to the frequency. The present
   reference of `07_ppa_T` is probably wrong.
2. **Full frequency**: Sc(Eo) of all builds agrees with double within 0.4 meV, but its numerical
   derivative (step 0.1 eV) amplifies the rounding: E-Eo differs by 6 meV on CPU in AlAs, 1-3 meV in
   He, 1 meV in PA_chain. The GPU run differs from double by 4, 9 and 3 meV: the same kind of error,
   not evidence of a GPU bug.
3. **Order of the G vectors**: it changes with the compiler and with the precision (hBN, H2, AlAs,
   Iron, C6H3Cl3), inside shells. `kindx`, `wf_fragments`, `cutoff` and the response matrices then
   differ element by element. Between the single and double module the singular values of these
   matrices agree within 4e-6: it is a permutation.
4. **Iron `04_ppa`**: Sc(Eo) differs by 4.5 meV and E-Eo by 119 meV also between the two double
   builds, while COHSEX agrees within 0.01 meV. The G order is different there. Not explained.
5. **PPA NaN of Si_bulk** (6 references): among these six runs only in the single module with 2 tasks;
   the tarball build of the same source with 2 tasks does not have it. All the others agree with the reference.
6. Al_bulk/GW-OPTICS: `02_Lifetimes` (one lifetime 1353 and 1902) and the low-energy part of
   `05_RPA_drude` (10%) differ between single and double. Not explained.

### References regenerated in double precision

Decided by the user (2026-12-22): regenerate all the Yambo 5 references with the double precision
build of the release tarball (`opt/yambo/5.3.0-tarball-double-cpu`), not only the stale ones.

- Source: large set, 1 MPI task, 1 thread, `OPENBLAS_CORETYPE=Haswell`, run `y53tar_dp_np1`.
  858 references (615 text, 243 from databases; same variables and number of values as before).
- **Not regenerated** (6): Al_bulk/GW `04_ppa` and `06_ppa_T`, Si_bulk/GW `07_ppa_T` (`qp` and
  `ndb.QP`): the static limit of the PPA is wrong in double (finding 1). This is not the NaN fixed in
  Yambo by 6ea91652f.
- The reports (`r-*`), the `STDOUT` strings and the Yambo 6 references are unchanged.

Failures with the new references (offline comparison, 864 references; the 6 above included):

| Build | Failures |
| --- | --- |
| double tarball, 1 / 2 tasks | 6 / 7 |
| double module, 1 task | 29 (order of the G vectors, Iron `04_ppa`) |
| single module, 1 task | 55 |
| single tarball, 2 tasks | 57 |

Real runs of the small set, 2 tasks: double tarball 402 passed, 0 failed; single tarball 384 passed,
17 failed, 1 skipped.

What fails in single precision, still to be decided (proposal for the first four groups:
[single-precision-checks_proposal.md](single-precision-checks_proposal.md)):

- order of the G vectors (`kindx`, `wf_fragments`, `cutoff`, `em1s`, `pp`);
- full frequency QP energies, Si_bulk `08_cohsex_T`, `05_rim_ppa`, PA_chain `02_QP_MPA_samp3`,
  C6H3Cl3 `HF_and_locXC` (1.0-1.2 times the tolerance, up to 6 for AlAs `05_ff`);
- `kb_pp` of CH4 and Nickel: relative check of values close to zero, absolute error 1e-6 to 2e-5;
- H2/RT `thermodynamics`, `03_tdlda.energy` and column 5 of `04_TDDFT.Esort`: noise;
- not explained: Iron `04_ppa` and `03_cohsex`, Al_bulk `02_Lifetimes` and `05_RPA_drude`, CH4 `CD_q1`.

### Order of the G vectors: origin

All the 10 systems converted by `a2y` change the order between builds, none of the 12 converted by
`p2y`. `a2y_db1.F:470-478` sorts the G vectors by |G| with no threshold for equal values, so inside
a shell the last bit decides. The two builds have the same source, compiler, libraries and flags
(`-O3 -mtune=native`), but the Spack compiler wrapper adds `-march=cascadelake`: 4693 FMA
instructions against 0. The build only makes the problem visible. **To be investigated in Yambo**
(sort with a threshold and a fixed criterion for equal |G|).

### PPA NaN: workaround until the fix is released

Si_bulk/GW with the single module and 2 tasks; the automatic choice distributes over `c`:

```bash
export YAMBO_X_and_IO_CPU="2.1.1.1.1" YAMBO_X_and_IO_ROLEs="q.g.k.c.v"
```

No NaN in `04_ppa`, `05_rim_ppa` and `09_ppa_gf`; `k` and `v` also work in `04_ppa`, `c` does not. Use
dots: with spaces Yambo reads only the first number, with no warning.

Table of all pairs: `/scratch/nspallan/tmp/agents/yambo-tester-algorithms/pairs_all-20261222.csv`.

## Checks for the single precision failures (2026-12-22)

Groups 2, 3 and 4 of [single-precision-checks_proposal.md](single-precision-checks_proposal.md), approved
by the user, are implemented. Group 1 (order of the G vectors) waits for the fix in Yambo.

- Engine: slices of NetCDF variables in `variables` and `tester-dump`; option `proportional` of
  `absolute`; algorithm `zero`.
- References written again from the run `y53tar_dp_np1`: `kb_pp_pwscf` of the 12 `p2y` systems (about 50
  values for each projector and atom) and five full frequency `ndb.QP` (AlAs, Al_bulk, He, PA_chain
  `05_ff`, Si_bulk `10_ff`), which now hold QP_E (real and imaginary part), QP_Eo and QP_Z.

Offline, large set, 864 references:

| Build | Failures before | Now |
| --- | --- | --- |
| double tarball, 1 / 2 tasks | 6 / 7 | 6 / 6 (the PPA references not regenerated) |
| double module, 1 task | 29 | 28 |
| single module, 1 / 2 tasks | 55 / - | 30 / 38 (with 2 tasks also the PPA NaN of Si_bulk) |
| single tarball, 2 tasks | 57 | 31 |

These counts include the whitelisted AlAs `kindx`. The Yambo 6 results do not change.

Real runs, small set, 2 tasks: double tarball 402 passed, 0 failed; single tarball 395 passed, 6 failed,
1 skipped (before: 384, 17, 1). The six are Al_bulk `02_Lifetimes` and `05_RPA_drude` (2), not explained,
and H2 `wf_fragments`, H2 `05_W.em1s`, hBN `kindx`, order of the G vectors.

Sensitivity: 16 changes applied to real outputs of the double build (2 meV on Eo, Vxc, Sc(Eo); 15 meV on E
and E-Eo; 4 meV on Sx; 2% on Z; one point of a projector by 0.1% of the maximum; a quantity that must
vanish and becomes finite; ...) all make the check fail (`sens_new.py`).

Still open: the 10 failures without a known cause, the 6 PPA references, the Yambo 6 references.

## Checks that were wrong for their data (2026-12-26)

Found by comparing the failures of the large set (Yambo 5.4.0, several builds) with the size of each quantity.
Approved by the user:

- COHSEX `ndb.QP` (8 files, Yambo 5): only the real part, `QP_E[:, 0]`. The old real parts are unchanged; Iron
  now holds all the 84 states instead of 50. Iron `03_cohsex` failed only for the imaginary part (1.6 meV; real part 0.012 meV).
- CH4/Distorted_A_fcc `04_TDDFT.E_IP_q1`: `zero` for the CD column, as in `04_TDDFT.Esort`. The reference is 0, so
  `relative` accepted no error (1e-18 on GPU and with oneAPI).
- CH4/Symmetric and Symmetric_b3lyp `CD_q1`: not compared, see [validation-rules.md](../validation-rules.md). The
  reference files are kept.

Offline, on the saved outputs of the large set:

| Build | Failures before | Now |
| --- | --- | --- |
| 5.3.0 double, 4 tasks | 8 | 8 |
| 5.4.0 double, 4 tasks | 15 | 14 |
| 5.4.0 single, 4 tasks | 34 | 31 |
| 5.4.0 GPU double / single, 2 tasks | 46 / 58 | 44 / 54 |
| 5.4.0 oneAPI single, 4 tasks | 46 | 42 |

No check that passed fails now.
