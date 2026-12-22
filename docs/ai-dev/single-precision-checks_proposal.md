# Checks for the files that fail in single precision: proposal

Status (2026-12-22): slices of variables (group 3) accepted by the user; group 1 postponed until the
order of the G vectors is fixed in Yambo; groups 2 and 4 waiting for approval. No `tests.toml`, reference or source file has
been changed. It follows [comparison-algorithms_progress.md](comparison-algorithms_progress.md).

With the double precision references, a standard single precision build of Yambo 5.3.0 fails 55
references of the large set (module, 1 task). 45 of them belong to four groups with a known
cause; this proposal acts on three groups (25 references). The other 10 have no known cause and are
left failing.

Every rule below was applied offline to the saved outputs of these builds: double tarball (2 tasks),
double module, single module (1 and 2 tasks), single tarball, and Yambo 5.4 on GPU where available.
"Measured" means the largest difference from the double precision reference.

## 1. Order of the G vectors (20 references): postponed

**Cause.** `a2y` orders the G vectors differently from build to build inside a shell of equal |G|
(see the progress file). The data are the same, in another position: after sorting the G vectors
with a fixed criterion, the affected values kept in the references agree within 6e-4 in single
(`em1s`, `pp`), 2e-7 (`cutoff`) and exactly (`kindx`, `wf_fragments`).

**Decision (user, 2026-12-22).** Wait for the fix in Yambo. The checks and the references are not
changed, and these files keep failing with builds that order the G vectors differently from the
reference: they are a known issue, not regressions. No whitelist is added.

- An option that sorts the G vectors (`order_by`) is dropped: it would tie the comparison to one
  kind of data.
- Checking only the parts that do not depend on the order (q index of `kindx`, the G=0 elements) is
  possible with slices, but it would weaken the checks to work around a problem that can be fixed.

**After the fix**: write these references again with a fixed build. Yambo 5.3.0 and older versions may
still fail. The two AlAs/DFT whitelist entries that exist for this reason can then be removed.

**Limit.** Iron `em1s` and `pp` (not among the references) still differ by 40% in small elements
between two double builds after sorting, and no cubic symmetry operation maps one onto the other. In
Iron the order is therefore not the whole explanation.

## 2. Quasiparticle energies (13 references)

There are two different causes. 1 meV stays on everything that is computed directly: Eo, Vxc, Sc(Eo).

### 2a. Error amplified by the derivative of Sc

**Cause.** E-Eo = Z (Sc + Sx - Vxc) and Z = 1/(1 - dSc/dw), with dSc/dw from a finite difference with
a step of 0.1 eV. An error on Sc is multiplied by about 2/(0.1 eV). Check on AlAs `05_ff`: the error
on Sc(Eo) is 0.22 meV, which predicts 0.0044 on dSc/dw; the measured one is 0.0046. The error on
E-Eo is then |E-Eo| times the relative error of Z: a fixed 1 meV on E-Eo is stricter than the check
on Z in the same file, and the two contradict each other.

(Column 10 of the `qp` files, dSc/dw, seems to be printed multiplied by 27.2: the value is
consistent with Z only after dividing by it. The column is already skipped.)

**Proposal.** For E, E-Eo and Sc(E) accept `1 meV + t |E-Eo|`, where `t` is also the tolerance of Z:

| File | t = tolerance of Z | Z now | Measured on Z (CPU / GPU) | Accepted on E-Eo, median / largest |
| --- | --- | --- | --- | --- |
| AlAs `05_ff` | 0.005 | 0.005 | 0.0039 / 0.0035 | 6.6 / 11 meV |
| Si_bulk `10_ff` | 0.005 | 0.001 | 0.0024 / - | 6.2 / 10 meV |
| Si_bulk `11_ff_s` | 0.005 | 0.01 | 0.0028 / - | 6.2 / 9 meV |
| PA_chain `05_ff` | 0.002 | 0.02 (`qp`), 0.005 (db) | 0.0004 / 0.0013 | 4.4 / 8 meV |
| He `05_ff` | 0.005 | 0.005 | 0.0019 / 0.0135 | 12 / 51 meV |
| Al_bulk `05_ff` | 0.015 | 0.005 | 0.0083 / - | 3.7 / 17 meV |
| hBN_2D `04_ppa` | 0.001 | 0.01 | 0.0004 / - | 2.6 / 4 meV |
| PA_chain `02_QP_MPA_samp3` | 0.001 | 0.01 | 0.0007 / 0.0004 | up to 8 meV |

Al_bulk needs a larger value: its error on Sc(Eo) is 0.78 meV, still within 1 meV, against
0.02-0.4 meV elsewhere. The 51 meV of He belong to one correction of 10 eV.

With these values He `05_ff` still fails on GPU (Z, and the imaginary part of the energy by 136 meV),
and passes on CPU. It stays visible.

### 2b. Error proportional to Sx

**Cause.** Sx is a long sum of about 20 eV. In single precision C6H3Cl3 has an error of 1.1 meV, which
is 6e-5 of the value. In Si_bulk `05_rim_ppa` it is the Monte Carlo integration of the Coulomb
potential: two double builds differ by 2e-4 in the integrals and by 0.84 meV in Sx (1.17 in single).
With 5 million random points the expected statistical error is 4e-4.

**Proposal.** Accept `1 meV + 1e-4 |Sx|` on Sx in C6H3Cl3 `04_QP`, `05_QP_RIM` (`HF_and_locXC`) and in
Si_bulk `05_rim_ppa`: 2.8-3.0 meV for the C6H3Cl3 states with the largest error.

### Implementation

One new option of `absolute` covers 2a and 2b: a part of the tolerance proportional to a column of the
reference, for example

```toml
proportional = [ { columns = [4, 5, 9], to = 5, factor = 0.005 }, { columns = [7], to = 7, factor = 1e-4 } ]
```

In `ndb.QP` the variable `QP_Eo` is added, so that E-Eo is available.

**Still detected** (tested on the eight `qp` files): an error of 2 meV on Eo, Vxc or Sc(Eo) of one state.

## 3. `kb_pp` of CH4 and Nickel (5 references)

**Cause.** The reference keeps the first 100 values, which belong to the first projector only. In CH4
they are a tail, 3e-4 against a maximum of 0.33, checked with a relative criterion of 0.1%. The
absolute error is 1e-6. The same cut hides a **blind check**: for CH4/DFT-Symmetric_b3lyp all the 100
values are zero, so the check can never fail on them.

**Proposal.** Two generic pieces, no algorithm for this kind of data:

- **slices of a variable**, with the Python syntax, in `variables` of `tests.toml` and in `tester-dump`.
  Today the first N values are compared, where N is the length of the reference. With a slice the
  selection is written in the test:

  ```toml
  variables = ["PP_KB_K1[:, :, ::74]"]
  ```

  A slice that does not fit the variable is an error;
- the existing algorithm `signal`, because a projector is a curve that crosses zero. Tolerance **1e-4**,
  ten times stricter than now, on the scale of the whole variable. The smallest projector is at
  least 0.16 of the largest, so for it the tolerance is at most 6e-4.

The step is chosen for each system so as to have about 50 values for each projector and atom. For
CH4/DFT-Symmetric_b3lyp the first block is H, with no projector (zeros), and the second is C. A
simulated local error of 1% of the maximum, as wide as 5% of the |G| range, is seen in 92% of the
positions with 20 values and in all of them with 50.

**Measured** with these slices, single and GPU builds against double:

| System | Slice step | Values | Largest error |
| --- | --- | --- | --- |
| Al_bulk | 3 | 84 | 2.7e-7 |
| CH4 Distorted_A, Distorted_B, Symmetric | 74 | 300 | 3.9e-7 |
| CH4 Distorted_A_fcc | 53 | 300 | 3.9e-7 |
| CH4 Symmetric_b3lyp | 74 | 100 | 2.5e-7 |
| He | 31 | 147 | 8.5e-7 |
| Nickel | 22 | 294 | 1.0e-5 |
| PA_chain | 54 | 100 | 3.8e-7 |
| SiH4 | 1809 | 200 | 3.1e-7 |
| Si_bulk | 9 | 300 | 3.9e-7 |
| hBN_2D | 48 | 400 | 7.1e-7 |

**Cost.** The Yambo 5 `kb_pp_pwscf` references of the 12 `p2y` systems are written again.

## 4. Noise (7 references)

| File | What it is | Proposal |
| --- | --- | --- |
| H2/RT `*.thermodynamics` (5 files), column 9, T(h) | dE(h)/dS(h) with dE(h) = 0: 1e-12 K in double, 2e-3 K in single, against 6600 K for T(e) | must vanish: at most 1 K |
| same files, columns 5 and 8, dS and T | dS is 4% larger in double, where it is not dS(h)+dS(e); in single the two agree within 1e-4. T = dE/dS follows it | skip; 2-4, 6, 7 and 10 stay at 1% |
| H2/RT `03_tdlda.energy` | variations of 4e-8 eV; the noise in single is 1.8e-6 eV | must vanish: at most 5e-6 eV |
| CH4/Distorted_A_fcc `04_TDDFT.Esort`, column 5 (CD) | 1e-18 in double, 1e-9 in single, 3e-4 in the BSE step of the same system | must vanish: at most 1e-8 |

**Proposal.** One new algorithm, `zero`: `|out| <= tolerance`, with an explicit tolerance in the units of
the file. It is better than skipping the column: a quantity that becomes finite is a regression, and
is seen.

**What is lost.** The energy of `03_tdlda` would no longer be compared with its value. The same
dynamics is checked at 1% in `03_tdlda_coll.energy`, which passes in single precision.
Why dS differs in double is not explained: I expect the occupations, 1 - 1e-10, which single precision
cannot represent, but I did not verify it.

## Expected result

Offline, the files of groups 2, 3 and 4 pass for every CPU build above, except the known PPA NaN of
Si_bulk `05_rim_ppa` (single module, 2 tasks).

| Build | Failures now | After | of which order of the G vectors |
| --- | --- | --- | --- |
| single module, 1 task | 55 | 30 | 20 |
| single tarball, 2 tasks | 57 | 31 | 19 |
| double module, 1 task | 29 | 28 | 19 |

## Not covered: left failing

- the references of group 1, until the fix in Yambo;
- Iron `04_ppa` (2) and `03_cohsex.ndb.QP`;
- Al_bulk `02_Lifetimes`, `05_RPA_drude` (2); CH4 `CD_q1` (2);
- Si_bulk `08_cohsex_T` (2): 1.65 meV on Sc(Eo) itself, so rule 2a does not apply. It has the
  fractional occupations of `07_ppa_T`; the static limit of the PPA may be the common cause (not verified);
- the 6 PPA references that were not regenerated (they fail in double; `07_ppa_T` also with the
  single tarball).

## Work needed, if approved

1. Engine: slices in `variables` and in `tester-dump`, `proportional`, `zero`; unit tests with cases
   that must fail.
2. `tests.toml` and templates; `kb_pp_pwscf` references from the run `y53tar_dp_np1`. Yambo 6
   references are not touched: they need a double precision build of Yambo 6.
3. Offline comparison and sensitivity test, then the small set with the single and double builds.

Scripts: `/scratch/nspallan/tmp/agents/yambo-tester-algorithms/{canon,groups2,propag,proto,proto2}.py`.
