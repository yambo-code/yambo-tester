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

- [ ] Measurement runs (Yambo 5.3.0 and 6, 1 and 2 MPI tasks): queued, the machine is full with jobs of
  other users. Run directories `<WORK>/config/algo_{y53,y6}_np{1,2}-20261222`; they use a snapshot of the
  sources of commit e38e0a2, so their pytest reports hold the results of the old algorithm.
- [ ] Old/new comparison on the same outputs.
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

To do after the runs: `/scratch/nspallan/tmp/agents/yambo-tester-algorithms/recheck.py -v RUN_DIR...`
compares old and new results on the same outputs; `sensitivity.py`, there too, repeats the test above.
The tolerances of the first table are not confirmed by any run yet.
