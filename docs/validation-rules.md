# Validation Rules Notes

The Python validator is in `src/yambo_tester/tests/test_reference.py`. The legacy behavior is mainly in:

- `<YAMBO_TESTS>/scripts/find_the_diff/`
- `<YAMBO_TESTS>/config/RULES.h`
- `<YAMBO_TESTS>/config/WHITELIST.h`

Use those files to understand behavior, not as implementation templates.

## Output Types

- `r-*`: Yambo report files. Validate existence and a successful-run marker near the end. Current Python checks for `Game Over & Game summary`, and imported fixtures should use that string explicitly rather than `[""]`.
- `o-*`: text output files with numerical columns. Compare generated data against `REFERENCE/o-*`.
- `STDOUT`: captured command stdout. Used mainly by conversion tools; checks may fall back to the step `l_<exe>` log file.
- `l_*`: log files, often in `LOG/` for parallel runs. No standalone validation is currently required, but `STDOUT` checks may fall back to `l_<exe>` when validating conversion tools like `p2y`.
- `ndb.*`: NetCDF/HDF5-compatible databases. Read with `netCDF4`; compare only variables listed in `tests.toml`.

## Legacy Concepts To Preserve

`RULES.h` defines file-pattern rules that may alter comparison behavior. Common actions include:

- `skip`: ignore specific columns, titles, variables, materials, or file patterns.
- `average`: compare averaged data for noisy columns.
- `no_statistics`: suppress or alter statistical checks.
- `double_precision`: use stricter precision behavior for selected outputs.
- `sort` or `align`: sort or align rows before comparison.
- `last_row`: compare only the final row for convergence histories.

`WHITELIST.h` identifies known failures or noisy outputs. A whitelist entry should not silently pass as a normal success; future behavior should make accepted failures visible in reports.

## Current Python Behavior

The current validator is intentionally simpler than the legacy tool:

- Every numeric reference is checked with the algorithms selected in `tests.toml` (next section). All
  the columns of a text file are checked, the first one included, unless they are in `skip_columns`.
- Bare generated-output filenames resolve relative to the step `output` directory; paths containing directories resolve from the workflow root.
- Per-reference metadata can set `algorithm`, `columns`, `tolerance`/`tollerance`, `noise_floor`, `offset`,
  `sort_by`, `proportional`, `cascade`, `skip_columns`, `variables`, and `whitelist`.
- For database references, it reads selected variables from the generated NetCDF file and compares their flattened values to reference data.
  A variable without indexes is compared for the values that the reference holds (the first ones, 100 by
  default). A slice in Python syntax, `"PP_KB_K1[:, :, ::74]"`, selects the values explicitly and is
  always compared in full; a slice that does not fit the variable or the reference is an error. In
  `columns` and `proportional` a slice is named exactly as in `variables`.
- For report references, it checks completion and, when a non-empty string is configured, checks that string in the report file.
- For `STDOUT`, it checks the expected string in captured stdout and the step `l_<exe>` log file when available.
- It rejects output NaN, infinity, and extremely large values before numerical comparison.
- Failed numerical comparisons report the total mismatch count and bounded element details. Indices are zero-based flat indices; text comparisons can also report zero-based rows and 1-based columns, and NetCDF comparisons can also report variable names and multidimensional indices. The default detail limit is 20 mismatches.

## Check Algorithms

Implemented in `src/yambo_tester/check_algorithms.py`. Names describe the method, never the data.

| Algorithm | A value is accepted when | Use it for |
| --- | --- | --- |
| `relative` (default) | `abs(out-ref) <= tol*abs(ref)` | positive quantities, data without a more specific type |
| `exact` | it is the same integer | indexes, counts, degeneracies |
| `absolute` | `abs(out-ref) <= tol`, in the units of the file | energies |
| `complex` | as `relative`, on the complex number formed by a pair of columns | Im/Re pairs: spectra, response matrices, Green's functions, Z |
| `signal` | `abs(out-ref) <= tol*max(length of the vector)`, and the norm of the error over the whole curve is within `tol` of the norm of the reference | time series, vectors with components that vanish by symmetry |
| `zero` | `abs(out) <= tol`, in the units of the file | quantities that must vanish and hold only noise |
| `magnitude` | as `relative`, on the modulus of the complex number | wavefunction coefficients (arbitrary phase) |

- `relative`, `complex` and `magnitude` do not compare values below 1e-3 of the largest reference value,
  when both output and reference are below it. There is no fixed absolute threshold: a column of
  1e-9 is checked like any other. A column that holds only noise needs a declared `noise_floor`.
- The rounding of the printed reference (half a unit of the last digit, at most 5e-4 of the value) is
  added to the accepted error of `relative`, `absolute`, `complex` and `magnitude` in text files. Many
  references have four significant digits: 10.01 stands for any value between 10.005 and 10.015.
- `absolute` and `zero` need an explicit tolerance. The global `tollerance` is used by the other algorithms only.
- `zero` is better than `skip_columns` for a quantity that vanishes: when it becomes finite the check
  fails. A reference value above the tolerance is an error.
- `proportional = [{ columns = [4, 5, 9], to = 5, factor = 0.005 }]` adds `0.005*abs(ref column 5)` to the
  accepted error of these `absolute` columns. `to = [a, b]` takes the difference of two columns. Use it when the
  error is known to grow with a quantity, and write why:
  - E-Eo = Z(Sc+Sx-Vxc) has the relative error of Z, so `factor` is the tolerance of Z in the same file.
    When dSc/dw is a finite difference (full frequency) the rounding of Sc is amplified by about 2/step;
  - Sx is a long sum: about 1e-4 of its value in single precision, or with a Monte Carlo integration (RIM).
- With `complex` or `signal` as the algorithm of a text file, column 1 is the abscissa and must agree
  within 1e-5 of its largest value. When the abscissa is a computed energy (`G_Sc`, centered on the QP
  energy) list it in `absolute` instead.
- `offset = { "3" = 1.0 }` subtracts a constant from column 3. The response of a molecule in a large
  cell is eps - 1: without the offset the 1 would hide it.
- `sort_by = [1, 2]` orders the rows by these integer columns first, for tables whose row order has no
  meaning (e.g. rows sorted by weights that are equal).
- NaN and infinities fail in the output and in the reference.

The real part of a spectrum crosses zero where the modulus does not: `complex` avoids the false
failures of `relative` there. An imaginary part with one sign has no such problem, and where it is much
smaller than the real part `complex` cannot see it, so it is checked by itself too:
`columns = { complex = [[2, 3]], relative = [2] }`.

Two quantities are deliberately not compared:

- the imaginary part of the energies in the `ndb.QP` of COHSEX steps (Yambo 5): it is the linewidth, which a
  static self-energy does not describe and which is already skipped in the `qp` files. The checks read
  `QP_E[:, 0]`;
- the dichroism `CD_q1` of the symmetric CH4 (`CH4/Symmetric`, `CH4/Symmetric_b3lyp`). The molecule is not chiral, so it
  must vanish. Yambo gives up to 0.17 (3.6e-4 in the distorted molecule), about 2% different between single
  and double precision: the magnetic dipole includes the dipoles between degenerate states, divided by
  splittings of about 0.01 meV. The distorted molecules still check it. Compare it again, with `zero`, if Yambo is corrected.

### Second-Level Checks

`cascade` declares what to do with a value that failed. When it is accepted the test passes, with a
warning in `tester.log` and in the pytest summary.

- `group_sum = { by = [1, 3] }`: rows with the same keys (equal integers, other columns within 1e-3, or
  `within`) form a group. The failed values are accepted when the sum over the group agrees within the
  tolerance of a single value. For degenerate states, whose single values depend on the wavefunction
  gauge while the trace does not. The key columns must have passed their own check, and a group of one
  row is never accepted. Text files only.

### Choosing An Algorithm

Choose from the type of data, before looking at the result of the test, and write the reason when it is
not the usual one. When a test fails, do not change algorithm or tolerance to make it pass: find out
why it fails. An algorithm named after a kind of data, or valid for one file only, does not belong here.

## Development Guidance

When a validation failure appears wrong:

1. Identify the exact reference key in `tests.toml`.
2. Check whether the file pattern, material, column title, or variable is covered by `RULES.h` or `WHITELIST.h`.
3. Implement the smallest Python rule needed for the imported test.
4. Keep rule matching explicit and testable; avoid hard-coded one-off exceptions buried in comparison loops.
5. Document newly supported semantics here if they affect future behavior.
