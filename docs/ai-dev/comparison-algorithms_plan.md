# Reference Check Algorithms Plan

Branch `comparison-algorithms`, from `new-tests`. Progress and measurements are in
`comparison-algorithms_progress.md`.

## Context

`yambo-tester` used one algorithm for every kind of data (`compare_significant_values`): for each
value above 1e-3 of the maximum, `|out - ref| <= tol * |ref| + 1e-6`. For some data it fails with no
physical reason, for others it checks nothing. The goal is a small set of algorithms, each motivated
by the **type of data**, selected per reference file in `tests.toml`, with a strict default and
traceable second-level checks.

**Project rule.** The algorithm and the tolerance follow from the type of data and are decided before
looking at the result of the tests, with a written reason. A test that keeps failing is reported; its
tolerance is not enlarged to make it pass.

## Findings that motivate the change

Legacy suite (`<YAMBO_TESTS>/scripts/find_the_diff/`): the accepted error is 5% of the column maximum,
applied to the maximum, to four moments of the column and to every value; values below 1e-12 are
ignored; `config/RULES.h` changes the behavior per file (skip, average, last_row, sort, thresholds).
It is robust at zero crossings but blind on tails and small values. The precision given on the command
line is overwritten and has no effect.

False failures (December 2026 runs, Yambo 5.3 with 1/2/4 MPI tasks and 5.4 GPU):

- ALDA and BSE spectra: 1-9 points out of 400-2001, where Re or Im crosses zero; the reported
  differences are 0.03-2% of the maximum;
- GW: E-Eo or Im(Z) close to zero, differences of 1e-5 rejected by a relative tolerance of 1e-3;
- degenerate states: single values depend on the wavefunction gauge, the mean of the multiplet does not.

Blind checks (measured on the references):

- H2/RT: 24 of 24 columns of `current` and `polarization`, 23/24 of `carriers`, 20/23 of `energy` and
  30/45 of `thermodynamics` are below the fixed 1e-6 and always passed;
- `CD_*`, `E_IP_*`, `Esort_*`: 1e-6 hides all or many of the columns;
- the first column was never compared: it is the energy in `E_IP`, `Esort`, `E_INDX`, the grid elsewhere;
- integer indexes were compared with a 10% tolerance;
- a NaN in a reference column disabled the check of the whole column.

## Algorithms

Names describe the method, never the data.

| Algorithm | Criterion | Data |
| --- | --- | --- |
| `relative` (default) | `abs(out-ref) <= tol*abs(ref)` for significant values | unclassified data, positive quantities, form factors, Coulomb integrals |
| `exact` | same integer | indexes, counts |
| `absolute` | `abs(out-ref) <= tol` in the units of the file | energies (1 meV) |
| `complex` | `relative` on the complex number: a zero of Re is not a zero of the modulus | spectra, response matrices, Green's functions, renormalization factors |
| `signal` | norm of the error and largest error, on the scale of the vector | time series |
| `magnitude` | `relative` on the modulus: the phase is arbitrary | wavefunction coefficients |

Options: `noise_floor` (values that count as zero), `offset` (constant removed before the comparison,
e.g. the 1 of eps in a molecule, which would hide the response), `sort_by` (tables whose row order
has no meaning).

NaN, infinities, too large values and different shapes always fail, before any algorithm.

Second level (`cascade`, only where declared; the test passes with a warning in `tester.log` and in
the pytest summary):

- `group_sum`: rows with the same keys form a group; when a value fails, the sum over its group
  (the invariant trace) must agree within the tolerance of a single value. A mean would dilute the
  error of one value by the size of the group. For degenerate states: same k point, spin and Eo. The keys must
  match the reference and a group of one row stays failed.
- `axis_shift`: only if the measurements show that it is needed.

## Syntax

```toml
"REFERENCE/Y5/o-02_BSE.eps_q1_diago_bse" = { path = "...", algorithm = "complex", tolerance = 0.05, offset = { "3" = 1.0, "5" = 1.0 } }
"REFERENCE/Y5/o-02_hf.hf" = { path = "...", columns = { exact = [1, 2], absolute = [3, 4, 5, 6] }, tolerance = { absolute = 0.001 }, cascade = { group_sum = { by = [1, 3] } } }
"REFERENCE/Y5/o-04_ppa.ndb.QP" = { path = "...", variables = ["QP_E", "QP_Z"], columns = { absolute = ["QP_E"], complex = ["QP_Z"] }, tolerance = { absolute = 3.7e-5, complex = 0.001 } }
```

Everything is explicit in `tests.toml`: no presets and no choice hidden in the code. Unknown names,
missing columns and columns assigned twice are errors.

## Steps

0. Branch and documents.
1. Census of the checked files; runs of Yambo 5.3.0 and Yambo 6 with 1 and 2 MPI tasks, to measure the
   numerical dispersion and test the algorithms offline.
2. Engine: `src/yambo_tester/check_algorithms.py`; `reference_compare.py` keeps file reading and diagnostics.
3. Validator (`tests/test_reference.py`) and `tester --algorithm`.
4. Assignment in the `tests.toml` files, in `workflow_templates.toml` and in the GrCo benchmarks.
5. Validation and user documentation.

No reference is regenerated and no whitelist entry is added without the user's agreement.

## Validation

- Unit tests with cases that must pass and cases that **must fail**, for every algorithm.
- Metadata test: every algorithm, column and cascade named in the package is valid.
- Offline sensitivity test: known perturbations of each reference must be detected.
- Old and new results on the same outputs: every file that changes result is explained, in both directions.
- Real runs: Yambo 5.3.0, Yambo 6 and a GPU build.
