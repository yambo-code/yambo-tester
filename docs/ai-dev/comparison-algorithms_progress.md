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
