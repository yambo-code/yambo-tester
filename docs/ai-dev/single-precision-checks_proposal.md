# Checks for the files that fail in single precision: proposal

Status: **proposal, waiting for approval** (2026-12-22). No `tests.toml`, reference or source file has
been changed. It follows [comparison-algorithms_progress.md](comparison-algorithms_progress.md).

With the double precision references, a standard single precision build of Yambo 5.3.0 fails 55
references of the large set (module, 1 task). This proposal covers 45 of them, in four groups. The
other 10 have no known cause and are left failing (last section).

Every rule below was applied offline to the saved outputs of these builds: double tarball (2 tasks),
double module, single module (1 and 2 tasks), single tarball, and Yambo 5.4 on GPU where available.
"Measured" means the largest difference from the double precision reference.

## 1. Order of the G vectors (20 references)

**Cause.** Builds order the G vectors differently inside a shell of equal |G|. The data are the same,
in another position.

**Measured.** After sorting the G vectors with a fixed criterion (shell of |G|, then components):

| Data | Element by element, now | After the fixed order |
| --- | --- | --- |
| `kindx`: index of the q point | equal | equal |
| `kindx`: index of G0 | up to 69% of the entries differ | same G0 vector in every entry |
| `wf_fragments`, moduli | up to 0.7 of the maximum | equal (6e-8 for the `p2y` systems) |
| `cutoff` | 26% | 2e-7 |
| `em1s`, `pp`: the 50 complex values kept in the reference | factors of 10-200 | at most 6e-4 in single (C6H3Cl3, hBN, H2) |

**Proposal.** A new option `order_by`, not a new algorithm: rows and columns that run over G vectors
are put in the fixed order, both when the reference is written (`tester-dump`) and when the output is
read. The vectors are in the output itself: `X_RL_vecs` in `ndb.em1s` and `ndb.pp`, `G-VECTORS` in
`ns.db1` (with `WFC_GRID` for the wave functions). For `kindx` the G0 index is replaced by its
position in the fixed order. Algorithms and tolerances stay the same: `exact`, `magnitude` 0.001,
`relative` 0.001, `complex`.

This replaces my earlier idea of comparing singular values. Singular values do not see a change of
sign, a transposition or an exchange of rows; the ordered comparison does.

**Still detected** (tested): one G0 index changed by 1, one element with the wrong sign, one element
changed by 2% with a 1% tolerance, the exchange of any two elements that differ by more than 1%.

**Cost.** The references of these files must be written again, from the same double run. The two
AlAs/DFT whitelist entries that exist for this reason can be removed.

**Limit.** Iron `em1s` and `pp` (not among the references) still differ by 40% in small elements
between two double builds, and no cubic symmetry operation maps one onto the other. In Iron the
order is therefore not the whole explanation.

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

**Proposal.** A projector is a smooth curve that crosses zero, so the right algorithm is `signal`
(error measured on the scale of the curve), one curve for each projector and atom. The reference keeps
20 values of **every** projector, evenly spaced over the G vectors. Tolerance **1e-4**, ten times
stricter than now.

**Measured.** At most 3.5e-5 (Nickel) and 1e-6 (all the others). The 20 values reach at least 93% of the
maximum of every projector. Using the first 50 values of every projector instead fails in CH4: the
first projectors are still in their tail there.

**Cost.** `kb_pp_pwscf` references of the 12 `p2y` systems written again, up to 160 values each.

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

Offline, with all the rules, the files of the four groups pass for every CPU build above, except the
known PPA NaN of Si_bulk `05_rim_ppa` (single module, 2 tasks).

| Build | Failures now | After |
| --- | --- | --- |
| single module, 1 task | 55 | 10 |
| single tarball, 2 tasks | 57 | 12 |
| double module, 1 task | 29 | 9 |

## Not covered: left failing

- Iron `04_ppa` (2) and `03_cohsex.ndb.QP`;
- Al_bulk `02_Lifetimes`, `05_RPA_drude` (2); CH4 `CD_q1` (2);
- Si_bulk `08_cohsex_T` (2): 1.65 meV on Sc(Eo) itself, so rule 2a does not apply. It has the
  fractional occupations of `07_ppa_T`; the static limit of the PPA may be the common cause (not verified);
- the 6 PPA references that were not regenerated (they fail in double; `07_ppa_T` also with the
  single tarball).

## Work needed, if approved

1. Engine: `order_by`, `proportional`, `zero`, sampling of the projectors in `tester-dump`; unit tests
   with cases that must fail.
2. `tests.toml` and templates; references of groups 1 and 3 from the run `y53tar_dp_np1`.
   Yambo 6 references are not touched: they need a double precision build of Yambo 6.
3. Offline comparison and sensitivity test, then the small set with the single and double builds.

Scripts: `/scratch/nspallan/tmp/agents/yambo-tester-algorithms/{canon,groups2,propag,proto,proto2}.py`.
